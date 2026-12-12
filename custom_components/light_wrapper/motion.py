"""Motion control: turn a light group on on motion and off without motion.

The group turns on when one of its motion/presence sensors detects motion and
it is dark enough, and off when none of them has detected motion for the
off delay. An optional illuminance sensor decides whether it is dark enough:

- In the room (default): it also measures the group's own light, so it is
  only used to decide about turning on. Right after the group turned off, the
  value measured before it turned on is used for a while.
- Outside the room: the group also turns off during motion when it gets
  brighter than a second threshold.

While one of the room's covers is not open, the illuminance sensor is ignored
(it counts as dark, and it does not turn the group off).

Only groups the motion control turned on are turned off by it. A group the
user turned on stays on. A group the user turned off while there is motion
stays off until no motion is detected anymore.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import logging
import time
from typing import TYPE_CHECKING, Any

from homeassistant.components.cover import CoverState
from homeassistant.components.light import DOMAIN as LIGHT_DOMAIN
from homeassistant.const import (
    ATTR_ENTITY_ID,
    SERVICE_TURN_OFF,
    SERVICE_TURN_ON,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import (
    CALLBACK_TYPE,
    Context,
    Event,
    EventStateChangedData,
    HomeAssistant,
    callback,
)
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_call_later, async_track_state_change_event

from .const import (
    AUTO_OFF_WINDOW,
    CONF_COVERS,
    CONF_ILLUMINANCE_IN_ROOM,
    CONF_ILLUMINANCE_OFF,
    CONF_ILLUMINANCE_ON,
    CONF_ILLUMINANCE_SENSOR,
    CONF_MOTION_ENABLED,
    CONF_MOTION_OFF_DELAY,
    CONF_MOTION_SENSORS,
    DEFAULT_ILLUMINANCE_IN_ROOM,
    DEFAULT_MOTION_ENABLED,
    FALLBACK_ILLUMINANCE_OFF,
    FALLBACK_ILLUMINANCE_ON,
    FALLBACK_MOTION_OFF_DELAY,
    ILLUMINANCE_SETTLE_TIME,
)

if TYPE_CHECKING:
    from . import LightWrapperData
    from .light import LightWrapperLight

_LOGGER = logging.getLogger(__name__)

# Attribute of the group light: the motion control turned it on
ATTR_TURNED_ON_BY_MOTION = "turned_on_by_motion"


def _monotonic() -> float:
    """Current monotonic time (a function of its own so tests can replace it)."""
    return time.monotonic()


@dataclass(frozen=True)
class MotionSettings:
    """Motion control settings of a light group."""

    sensors: tuple[str, ...]
    off_delay: float
    illuminance_sensor: str | None = None
    in_room: bool = DEFAULT_ILLUMINANCE_IN_ROOM
    illuminance_on: float = FALLBACK_ILLUMINANCE_ON
    illuminance_off: float = FALLBACK_ILLUMINANCE_OFF
    covers: tuple[str, ...] = ()

    @property
    def entities(self) -> list[str]:
        """All entities the motion control listens to."""
        sensor = [self.illuminance_sensor] if self.illuminance_sensor else []
        return [*self.sensors, *sensor, *self.covers]

    @property
    def turns_off_when_bright(self) -> bool:
        """Only a sensor outside the room turns the group off when it gets bright."""
        return self.illuminance_sensor is not None and not self.in_room

    def structure(self) -> tuple[Any, ...]:
        """Everything that requires a reload when it changes (entities depend on it)."""
        return (self.sensors, self.illuminance_sensor, self.in_room, self.covers)


def motion_settings_from_options(options: Mapping[str, Any]) -> MotionSettings | None:
    """Motion settings of a group; None if it has no motion sensors."""
    sensors = tuple(options.get(CONF_MOTION_SENSORS) or ())
    if not sensors:
        return None
    return MotionSettings(
        sensors=sensors,
        off_delay=float(options.get(CONF_MOTION_OFF_DELAY, FALLBACK_MOTION_OFF_DELAY)),
        illuminance_sensor=options.get(CONF_ILLUMINANCE_SENSOR) or None,
        in_room=bool(options.get(CONF_ILLUMINANCE_IN_ROOM, DEFAULT_ILLUMINANCE_IN_ROOM)),
        illuminance_on=float(options.get(CONF_ILLUMINANCE_ON, FALLBACK_ILLUMINANCE_ON)),
        illuminance_off=float(options.get(CONF_ILLUMINANCE_OFF, FALLBACK_ILLUMINANCE_OFF)),
        covers=tuple(options.get(CONF_COVERS) or ()),
    )


def motion_enabled_from_options(options: Mapping[str, Any]) -> bool:
    """The "motion control" switch; if it is missing, the default (on) applies."""
    return bool(options.get(CONF_MOTION_ENABLED, DEFAULT_MOTION_ENABLED))


class MotionController:
    """Turns the group light on and off depending on motion and illuminance."""

    def __init__(
        self,
        hass: HomeAssistant,
        light: LightWrapperLight,
        data: LightWrapperData,
        *,
        turned_on_by_motion: bool = False,
    ) -> None:
        self._hass = hass
        self._light = light
        self._data = data
        # The motion control turned the group on (and may turn it off again)
        self._auto_on = turned_on_by_motion
        # The user turned the group off during motion: stay off until no motion
        self._blocked = False
        self._was_on: bool | None = None
        self._off_timer: CALLBACK_TYPE | None = None
        self._unsub_states: CALLBACK_TYPE | None = None
        # A command of the motion control is running
        self._pending = False
        # monotonic times
        self._auto_off_at: float | None = None
        self._turned_off_at: float | None = None
        # Illuminance measured when the group turned on (sensor in the room)
        self._illuminance_before_on: float | None = None

    @property
    def turned_on_by_motion(self) -> bool:
        return self._auto_on

    @property
    def _settings(self) -> MotionSettings:
        settings = self._data.motion
        assert settings is not None
        return settings

    # ----------------------------------------------------------------- lifecycle

    @callback
    def async_start(self) -> None:
        """Listen to the sensors and covers and evaluate the current state once."""
        self._was_on = self._light.is_on
        settings = self._settings
        _LOGGER.debug(
            "%s: motion control started (sensors %s, illuminance sensor %s, in room %s, "
            "covers %s, turned on by motion %s)",
            self._light.entity_id,
            settings.sensors,
            settings.illuminance_sensor,
            settings.in_room,
            settings.covers,
            self._auto_on,
        )
        self._unsub_states = async_track_state_change_event(
            self._hass, settings.entities, self._async_state_changed
        )
        self._async_evaluate(log=True)

    @callback
    def async_stop(self) -> None:
        if self._unsub_states is not None:
            self._unsub_states()
            self._unsub_states = None
        self._async_cancel_timer()

    # ----------------------------------------------------------------- events

    @callback
    def _async_state_changed(self, event: Event[EventStateChangedData]) -> None:
        # Decisions are only logged when the motion changes, not for every
        # new illuminance value
        self._async_evaluate(log=event.data["entity_id"] in self._settings.sensors)

    @callback
    def async_settings_changed(self) -> None:
        """Settings changed without a reload: restart a running off delay."""
        self._async_cancel_timer()
        self.async_group_state_changed()
        self._async_evaluate(log=True)

    @callback
    def async_group_state_changed(self) -> None:
        """Track who turned the group on or off."""
        is_on = self._light.is_on
        was_on, self._was_on = self._was_on, is_on
        if is_on is None or was_on is None or is_on == was_on:
            return
        now = _monotonic()
        if is_on:
            # Turned on again right after turning off: the sensor may still
            # show the light, so keep the value from before
            if not self._recently_off() or self._illuminance_before_on is None:
                self._illuminance_before_on = self._illuminance()
            if not self._auto_on:
                _LOGGER.debug(
                    "%s: turned on, but not by the motion control; it will not turn it off",
                    self._light.entity_id,
                )
            self._async_evaluate(log=False)
            return

        self._turned_off_at = now
        by_motion = self._auto_off_at is not None and now - self._auto_off_at <= AUTO_OFF_WINDOW
        self._auto_off_at = None
        self._auto_on = False
        self._async_cancel_timer()
        if not by_motion and self._motion():
            self._blocked = True
            _LOGGER.debug(
                "%s: turned off during motion, not turning on again until no motion",
                self._light.entity_id,
            )

    # ----------------------------------------------------------------- decisions

    @callback
    def _async_evaluate(self, *, log: bool) -> None:
        if not self._data.motion_enabled:
            self._async_cancel_timer()
            return
        entity_id = self._light.entity_id
        is_on = self._light.is_on
        if not self._motion():
            if self._blocked:
                self._blocked = False
                _LOGGER.debug("%s: no motion anymore, may turn on again", entity_id)
            if is_on and self._auto_on and self._off_timer is None:
                self._async_start_timer()
            return

        self._async_cancel_timer()
        if self._pending:
            return
        if is_on is False:
            if self._blocked:
                if log:
                    _LOGGER.debug("%s: motion, but turned off by the user", entity_id)
                return
            if not self._is_dark(log=log):
                return
            _LOGGER.debug("%s: motion and dark enough, turning on", entity_id)
            self._auto_on = True
            self._async_run(SERVICE_TURN_ON)
        elif is_on and self._auto_on and self._is_bright():
            _LOGGER.debug("%s: bright enough during motion, turning off", entity_id)
            self._async_turn_off()

    def _motion(self) -> bool:
        return any(
            (state := self._hass.states.get(entity_id)) is not None and state.state == STATE_ON
            for entity_id in self._settings.sensors
        )

    def _closed_covers(self) -> list[str]:
        """Covers that are not open (unavailable or unknown ones are ignored)."""
        return [
            entity_id
            for entity_id in self._settings.covers
            if (state := self._hass.states.get(entity_id)) is not None
            and state.state not in (CoverState.OPEN, STATE_UNAVAILABLE, STATE_UNKNOWN)
        ]

    def _illuminance(self) -> float | None:
        sensor = self._settings.illuminance_sensor
        if sensor is None or (state := self._hass.states.get(sensor)) is None:
            return None
        try:
            return float(state.state)
        except ValueError:
            return None

    def _is_dark(self, *, log: bool) -> bool:
        """Dark enough to turn on (always without a usable illuminance sensor)."""
        settings = self._settings
        entity_id = self._light.entity_id
        if settings.illuminance_sensor is None:
            return True
        if closed := self._closed_covers():
            if log:
                _LOGGER.debug(
                    "%s: covers %s not open, ignoring the illuminance", entity_id, closed
                )
            return True
        value = self._illuminance()
        if settings.in_room and self._recently_off() and self._illuminance_before_on is not None:
            if log:
                _LOGGER.debug(
                    "%s: turned off recently, using the illuminance before it turned on "
                    "(%s lx instead of %s lx)",
                    entity_id,
                    self._illuminance_before_on,
                    value,
                )
            value = self._illuminance_before_on
        if value is None:
            if log:
                _LOGGER.debug("%s: illuminance unknown, counts as dark", entity_id)
            return True
        dark = value < settings.illuminance_on
        if log and not dark:
            _LOGGER.debug(
                "%s: motion, but too bright (%s lx, threshold %s lx)",
                entity_id,
                value,
                settings.illuminance_on,
            )
        return dark

    def _recently_off(self) -> bool:
        """The group turned off less than ILLUMINANCE_SETTLE_TIME ago."""
        return (
            self._turned_off_at is not None
            and _monotonic() - self._turned_off_at < ILLUMINANCE_SETTLE_TIME
        )

    def _is_bright(self) -> bool:
        """Bright enough to turn off during motion (only a sensor outside the room)."""
        settings = self._settings
        if not settings.turns_off_when_bright or self._closed_covers():
            return False
        value = self._illuminance()
        return value is not None and value > settings.illuminance_off

    # ----------------------------------------------------------------- timer and commands

    @callback
    def _async_start_timer(self) -> None:
        delay = self._settings.off_delay
        _LOGGER.debug("%s: no motion, turning off in %s s", self._light.entity_id, delay)

        @callback
        def _expired(_now: Any) -> None:
            self._off_timer = None
            if (
                self._data.motion_enabled
                and self._light.is_on
                and self._auto_on
                and not self._motion()
            ):
                _LOGGER.debug("%s: no motion for %s s, turning off", self._light.entity_id, delay)
                self._async_turn_off()

        self._off_timer = async_call_later(self._hass, delay, _expired)

    @callback
    def _async_cancel_timer(self) -> None:
        if self._off_timer is not None:
            _LOGGER.debug("%s: off delay cancelled", self._light.entity_id)
            self._off_timer()
            self._off_timer = None

    @callback
    def _async_turn_off(self) -> None:
        self._auto_off_at = _monotonic()
        self._async_run(SERVICE_TURN_OFF)

    @callback
    def _async_run(self, service: str) -> None:
        """Start a command; no further decisions until it is done."""
        self._pending = True
        # Not eager: at setup the light entity is still being added
        self._hass.async_create_task(self._async_command(service), eager_start=False)

    async def _async_command(self, service: str) -> None:
        """Call the group light itself, so its defaults and transitions apply."""
        try:
            await self._hass.services.async_call(
                LIGHT_DOMAIN,
                service,
                {ATTR_ENTITY_ID: self._light.entity_id},
                blocking=True,
                context=Context(),
            )
        except HomeAssistantError as err:
            _LOGGER.warning(
                "%s: motion control could not call light.%s: %s",
                self._light.entity_id,
                service,
                err,
            )
        finally:
            self._pending = False

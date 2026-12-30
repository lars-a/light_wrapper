"""Wake-up light: brighten a light group slowly before an alarm.

The alarm time comes from a timestamp sensor (e.g. the next alarm of a
phone's companion app) or from Sleep as Android (see wakeup_saa.py). With a
sensor, the wake-up light starts the configured duration before the alarm and
changes brightness and color temperature step by step from the start to the
end values; at the alarm time the end values are reached and the group stays
on.

- It only starts while the person (optional) is at home, and only if the
  group is off at the start time (a light someone turned on is left alone).
  A group that is still on from a previous wake-up counts as off, so a new
  alarm time can restart the wake-up light.
- Turning the group off during the wake-up stops it.
- A phone's alarm moves forward on snooze and only jumps to the next day when
  the alarm is dismissed. Once a wake-up has started, a new alarm time that is
  less than "restart jump" minutes later than the previous one is ignored, so
  snoozing does not restart the wake-up light. Without a restart jump every
  new alarm time starts a new wake-up.
- The "Wake-up light" switch pauses it: a running wake-up stops, and none
  starts while it is off. Switched on again during the window, the wake-up
  starts at the point it would have reached by now.
- If the window has already begun when a new alarm time arrives (or after a
  restart during a wake-up), the wake-up starts at the point it would have
  reached by now.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
import logging
from typing import TYPE_CHECKING, Any, NamedTuple

from homeassistant.const import (
    ATTR_ENTITY_ID,
    STATE_HOME,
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
from homeassistant.helpers.event import (
    async_call_later,
    async_track_point_in_utc_time,
    async_track_state_change_event,
)
from homeassistant.util import dt as dt_util

from .const import (
    ATTR_ALARM,
    ATTR_REASON,
    CONF_WAKEUP_ALARM_SENSOR,
    CONF_WAKEUP_BRIGHTNESS_END,
    CONF_WAKEUP_BRIGHTNESS_START,
    CONF_WAKEUP_BRIGHTNESS_WINDOW,
    CONF_WAKEUP_COLOR_TEMP_END,
    CONF_WAKEUP_COLOR_TEMP_START,
    CONF_WAKEUP_DISMISS,
    CONF_WAKEUP_DURATION,
    CONF_WAKEUP_ENABLED,
    CONF_WAKEUP_PERSON,
    CONF_WAKEUP_RESTART_JUMP,
    CONF_WAKEUP_RING_TRANSITION,
    CONF_WAKEUP_SAA_DEVICE,
    CONF_WAKEUP_SNOOZE,
    CONF_WAKEUP_SNOOZE_BRIGHTNESS,
    CONF_WAKEUP_SOURCE,
    DEFAULT_WAKEUP_ENABLED,
    EVENT_WAKEUP,
    FALLBACK_WAKEUP_BRIGHTNESS_END,
    FALLBACK_WAKEUP_BRIGHTNESS_START,
    FALLBACK_WAKEUP_BRIGHTNESS_WINDOW,
    FALLBACK_WAKEUP_COLOR_TEMP_END,
    FALLBACK_WAKEUP_COLOR_TEMP_START,
    FALLBACK_WAKEUP_DURATION,
    FALLBACK_WAKEUP_RING_TRANSITION,
    FALLBACK_WAKEUP_SNOOZE_BRIGHTNESS,
    WAKEUP_ACTION_KEEP,
    WAKEUP_SOURCE_SAA,
    WAKEUP_SOURCE_SENSOR,
    WAKEUP_STEP_INTERVAL,
)

if TYPE_CHECKING:
    from . import LightWrapperData
    from .light import LightWrapperLight

_LOGGER = logging.getLogger(__name__)

# Attribute of the group light: a wake-up is running (restored after a restart)
ATTR_WAKEUP_ACTIVE = "wakeup_active"
# States of the person entity that count as "at home"
HOME_STATES = (STATE_HOME, STATE_ON)


def _utcnow() -> datetime:
    """Current time (a function of its own so tests can replace it)."""
    return dt_util.utcnow()


def parse_time(value: Any) -> datetime | None:
    """A timestamp string as a UTC time; None if it is not one."""
    if not isinstance(value, str) or value in (STATE_UNAVAILABLE, STATE_UNKNOWN, ""):
        return None
    if (parsed := dt_util.parse_datetime(value)) is None:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt_util.get_default_time_zone())
    return dt_util.as_utc(parsed)


class Point(NamedTuple):
    """Values the ramp reaches at a time."""

    time: datetime
    brightness: float  # %
    kelvin: float


def interpolate(points: list[Point], when: datetime) -> tuple[float, float]:
    """(brightness %, color temperature K) of a ramp at a time, linear between points."""
    if when <= points[0].time:
        return points[0].brightness, points[0].kelvin
    for previous, point in zip(points, points[1:]):
        if when < point.time:
            part = (when - previous.time) / (point.time - previous.time)
            return (
                previous.brightness + (point.brightness - previous.brightness) * part,
                previous.kelvin + (point.kelvin - previous.kelvin) * part,
            )
    return points[-1].brightness, points[-1].kelvin


def to_brightness(percent: float) -> int:
    """Percent as a brightness of 1–255."""
    return max(1, round(percent * 255 / 100))


@dataclass(frozen=True)
class WakeupSettings:
    """Wake-up light settings of a light group."""

    # Source "sensor": the alarm sensor; None with Sleep as Android
    alarm_sensor: str | None = None
    restart_jump: int = 0  # minutes, 0 = every new alarm time restarts
    person: str | None = None
    duration: int = FALLBACK_WAKEUP_DURATION  # minutes
    brightness_start: int = FALLBACK_WAKEUP_BRIGHTNESS_START  # %
    brightness_end: int = FALLBACK_WAKEUP_BRIGHTNESS_END  # %
    color_temp_start: int = FALLBACK_WAKEUP_COLOR_TEMP_START  # K
    color_temp_end: int = FALLBACK_WAKEUP_COLOR_TEMP_END  # K
    # The "Wake-up light" switch (no reload when it changes)
    enabled: bool = DEFAULT_WAKEUP_ENABLED
    source: str = WAKEUP_SOURCE_SENSOR
    # Source "Sleep as Android"
    saa_device: str | None = None
    brightness_window: int = FALLBACK_WAKEUP_BRIGHTNESS_WINDOW  # %
    ring_transition: int = FALLBACK_WAKEUP_RING_TRANSITION  # seconds
    snooze: str = WAKEUP_ACTION_KEEP
    snooze_brightness: int = FALLBACK_WAKEUP_SNOOZE_BRIGHTNESS  # %
    dismiss: str = WAKEUP_ACTION_KEEP

    @property
    def window(self) -> timedelta:
        return timedelta(minutes=self.duration)

    def structure(self) -> tuple[Any, ...]:
        """Everything that requires a reload when it changes (listeners depend on it)."""
        return (self.source, self.alarm_sensor, self.saa_device)

    @property
    def start_point(self) -> tuple[float, float]:
        return self.brightness_start, self.color_temp_start

    @property
    def end_point(self) -> tuple[float, float]:
        return self.brightness_end, self.color_temp_end

    @property
    def window_point(self) -> tuple[float, float]:
        """Values at the begin of the smart wake-up window.

        The color temperature is as far on its way as the brightness.
        """
        span = self.brightness_end - self.brightness_start
        part = (self.brightness_window - self.brightness_start) / span if span else 0.5
        part = min(1.0, max(0.0, part))
        kelvin = self.color_temp_start + (self.color_temp_end - self.color_temp_start) * part
        return self.brightness_window, kelvin


def wakeup_settings_from_options(options: Mapping[str, Any]) -> WakeupSettings | None:
    """Wake-up settings of a group; None if it has no alarm source."""
    source = options.get(CONF_WAKEUP_SOURCE, WAKEUP_SOURCE_SENSOR)
    sensor = device = None
    if source == WAKEUP_SOURCE_SAA:
        device = options.get(CONF_WAKEUP_SAA_DEVICE)
    else:
        sensor = options.get(CONF_WAKEUP_ALARM_SENSOR)
    if not sensor and not device:
        return None
    return WakeupSettings(
        alarm_sensor=sensor,
        restart_jump=int(options.get(CONF_WAKEUP_RESTART_JUMP, 0)) if sensor else 0,
        person=options.get(CONF_WAKEUP_PERSON) or None,
        duration=int(options.get(CONF_WAKEUP_DURATION, FALLBACK_WAKEUP_DURATION)),
        brightness_start=int(
            options.get(CONF_WAKEUP_BRIGHTNESS_START, FALLBACK_WAKEUP_BRIGHTNESS_START)
        ),
        brightness_end=int(options.get(CONF_WAKEUP_BRIGHTNESS_END, FALLBACK_WAKEUP_BRIGHTNESS_END)),
        color_temp_start=int(
            options.get(CONF_WAKEUP_COLOR_TEMP_START, FALLBACK_WAKEUP_COLOR_TEMP_START)
        ),
        color_temp_end=int(options.get(CONF_WAKEUP_COLOR_TEMP_END, FALLBACK_WAKEUP_COLOR_TEMP_END)),
        enabled=bool(options.get(CONF_WAKEUP_ENABLED, DEFAULT_WAKEUP_ENABLED)),
        source=source,
        saa_device=device,
        brightness_window=int(
            options.get(CONF_WAKEUP_BRIGHTNESS_WINDOW, FALLBACK_WAKEUP_BRIGHTNESS_WINDOW)
        ),
        ring_transition=int(
            options.get(CONF_WAKEUP_RING_TRANSITION, FALLBACK_WAKEUP_RING_TRANSITION)
        ),
        snooze=options.get(CONF_WAKEUP_SNOOZE, WAKEUP_ACTION_KEEP),
        snooze_brightness=int(
            options.get(CONF_WAKEUP_SNOOZE_BRIGHTNESS, FALLBACK_WAKEUP_SNOOZE_BRIGHTNESS)
        ),
        dismiss=options.get(CONF_WAKEUP_DISMISS, WAKEUP_ACTION_KEEP),
    )


class WakeupController:
    """Schedules and runs the wake-up light of a group with an alarm sensor."""

    def __init__(self, hass: HomeAssistant, light: LightWrapperLight, data: LightWrapperData) -> None:
        self._hass = hass
        self._light = light
        self._data = data
        # Last valid alarm time (also kept while the sensor is unavailable, so
        # a snooze can still be recognized afterwards)
        self._alarm: datetime | None = None
        self._alarm_valid = False
        self._unsubs: list[CALLBACK_TYPE] = []
        self._start_timer: CALLBACK_TYPE | None = None
        self._step_timer: CALLBACK_TYPE | None = None
        # The group was on since the last wake-up began (turning it off then
        # stops a running wake-up)
        self._seen_on = False
        # The group is on because of a wake-up (not known after a restart
        # once the wake-up has finished)
        self._lit = False
        self._last_sent: tuple[int, int] | None = None
        # (brightness %, color temperature K) of the last step
        self._level: tuple[float, float] | None = None
        # Context of the running wake-up, shared with its activity entry
        self._context: Context | None = None

    @property
    def active(self) -> bool:
        return self._data.wakeup_active

    @property
    def attributes(self) -> dict[str, Any]:
        """Attributes of the group light."""
        return {ATTR_WAKEUP_ACTIVE: self.active}

    @property
    def _settings(self) -> WakeupSettings:
        settings = self._data.wakeup
        assert settings is not None
        return settings

    # ----------------------------------------------------------------- lifecycle

    @callback
    def async_start(
        self, *, resume: bool = False, restored: Mapping[str, Any] | None = None
    ) -> None:
        """Listen to the alarm sensor and schedule the current alarm.

        resume: a wake-up was running before the restart; continue it even
        though the group is on.
        restored: attributes of the group light before the restart.
        """
        settings = self._settings
        assert settings.alarm_sensor is not None
        self._async_log_start(settings.alarm_sensor, resume)
        self._unsubs.append(
            async_track_state_change_event(
                self._hass, [settings.alarm_sensor], self._async_sensor_changed
            )
        )
        if (alarm := self._read_alarm()) is not None:
            self._alarm, self._alarm_valid = alarm, True
            self._async_schedule(resume=resume)

    @callback
    def _async_log_start(self, source: str, resume: bool) -> None:
        settings = self._settings
        _LOGGER.debug(
            "%s: wake-up light started (alarm from %s, person %s, %s min, %s-%s %%, "
            "%s-%s K, restart jump %s min, resume %s)",
            self._light.entity_id,
            source,
            settings.person,
            settings.duration,
            settings.brightness_start,
            settings.brightness_end,
            settings.color_temp_start,
            settings.color_temp_end,
            settings.restart_jump,
            resume,
        )

    @callback
    def async_stop(self) -> None:
        while self._unsubs:
            self._unsubs.pop()()
        self._async_cancel_start()
        self._async_cancel_step()
        # No state write: the entity is being removed
        self._data.async_set_wakeup_active(False)

    # ----------------------------------------------------------------- events

    @callback
    def _async_sensor_changed(self, _event: Event[EventStateChangedData]) -> None:
        entity_id = self._light.entity_id
        alarm = self._read_alarm()
        if alarm is None:
            if self._start_timer is not None:
                _LOGGER.debug("%s: no alarm anymore, wake-up cancelled", entity_id)
                self._async_cancel_start()
            self._alarm_valid = False
            return

        previous, was_valid = self._alarm, self._alarm_valid
        self._alarm, self._alarm_valid = alarm, True
        if alarm == previous:
            # The sensor was unavailable for a while: schedule again, unless
            # the wake-up for this alarm has already begun
            if not was_valid and not self._has_begun(alarm):
                self._async_schedule()
            return
        if previous is not None and self._is_snooze(previous, alarm):
            _LOGGER.debug(
                "%s: alarm moved from %s to %s (less than %s min after a started "
                "wake-up), not restarting",
                entity_id,
                previous,
                alarm,
                self._settings.restart_jump,
            )
            return
        _LOGGER.debug("%s: alarm changed from %s to %s", entity_id, previous, alarm)
        self._async_stop_ramp()
        self._async_schedule()

    @callback
    def async_settings_changed(self) -> None:
        """Settings changed without a reload: apply them to a running or scheduled wake-up."""
        if not self._settings.enabled:
            if self._data.wakeup_active:
                _LOGGER.debug("%s: wake-up light paused, stopping", self._light.entity_id)
                self._async_stop_ramp(log=False)
            return
        if self._data.wakeup_active:
            self._async_cancel_step()
            self._async_step()
        elif self._alarm_valid:
            self._async_schedule()

    @callback
    def async_group_state_changed(self) -> None:
        """Stop a running wake-up when the group is turned off."""
        is_on = self._light.is_on
        if is_on:
            self._seen_on = True
        elif is_on is False and self._seen_on:
            self._seen_on = False
            self._lit = False
            self._async_turned_off_by_user()

    @callback
    def _async_turned_off_by_user(self) -> None:
        if self._data.wakeup_active:
            _LOGGER.debug("%s: turned off during the wake-up, stopping it", self._light.entity_id)
            self._async_stop_ramp(log=False)

    # ----------------------------------------------------------------- decisions

    def _read_alarm(self) -> datetime | None:
        state = self._hass.states.get(self._settings.alarm_sensor)
        return None if state is None else parse_time(state.state)

    def _has_begun(self, alarm: datetime) -> bool:
        """The wake-up window of this alarm has begun."""
        return _utcnow() >= alarm - self._settings.window

    def _is_snooze(self, previous: datetime, alarm: datetime) -> bool:
        """The alarm moved forward by less than the restart jump after its wake-up began."""
        jump = self._settings.restart_jump
        return (
            jump > 0
            and self._has_begun(previous)
            and timedelta(0) < alarm - previous < timedelta(minutes=jump)
        )

    def _person_home(self) -> bool:
        person = self._settings.person
        if person is None:
            return True
        state = self._hass.states.get(person)
        return state is not None and state.state in HOME_STATES

    def _points(self) -> list[Point] | None:
        """The ramp: from the start values to the end values at the alarm time."""
        if self._alarm is None:
            return None
        settings = self._settings
        return [
            Point(self._alarm - settings.window, *settings.start_point),
            Point(self._alarm, *settings.end_point),
        ]

    def _may_begin(self, *, resume: bool) -> bool:
        entity_id = self._light.entity_id
        if not self._settings.enabled:
            _LOGGER.debug("%s: wake-up light paused, no wake-up", entity_id)
            return False
        if not self._person_home():
            _LOGGER.debug("%s: %s is not at home, no wake-up", entity_id, self._settings.person)
            return False
        if self._light.is_on and not resume and not self._lit:
            _LOGGER.debug("%s: already on, no wake-up", entity_id)
            return False
        return True

    # ----------------------------------------------------------------- schedule and steps

    @callback
    def _async_schedule(self, *, resume: bool = False) -> None:
        """Start the wake-up at the start time, or now if the window has begun."""
        self._async_cancel_start()
        points = self._points()
        if points is None:
            return
        entity_id = self._light.entity_id
        now = _utcnow()
        start, end = points[0].time, points[-1].time
        if now >= end:
            _LOGGER.debug("%s: alarm %s has passed, no wake-up", entity_id, end)
            return
        if now >= start:
            _LOGGER.debug("%s: wake-up window of alarm %s has begun", entity_id, end)
            self._async_begin(resume=resume)
            return
        _LOGGER.debug("%s: wake-up for alarm %s starts at %s", entity_id, end, start)

        @callback
        def _start(_now: datetime) -> None:
            self._start_timer = None
            self._async_begin(resume=False)

        self._start_timer = async_track_point_in_utc_time(self._hass, _start, start)

    @callback
    def _async_begin(self, *, resume: bool) -> None:
        assert self._alarm is not None
        if not self._may_begin(resume=resume):
            return
        _LOGGER.debug("%s: wake-up for alarm %s begins", self._light.entity_id, self._alarm)
        self._async_activate(self._alarm)
        self._async_step()

    @callback
    def _async_activate(self, alarm: datetime) -> None:
        """Mark a wake-up as running and tell the activity list why."""
        self._data.async_set_wakeup_active(True)
        self._lit = True
        self._seen_on = bool(self._light.is_on)
        self._last_sent = None
        self._level = None
        self._async_fire(alarm)
        self._light.async_write_ha_state()

    @callback
    def _async_fire(self, alarm: datetime, reason: str | None = None) -> None:
        """Event with the context of the following commands (see logbook.py)."""
        entity_id = self._light.entity_id
        self._context = Context()
        data = {ATTR_ENTITY_ID: entity_id, ATTR_ALARM: alarm.isoformat()}
        if reason is not None:
            data[ATTR_REASON] = reason
        _LOGGER.debug("%s: firing %s %s", entity_id, EVENT_WAKEUP, data)
        self._hass.bus.async_fire(EVENT_WAKEUP, data, context=self._context)
        self._light.async_set_context(self._context)

    @property
    def _glides_at_once(self) -> bool:
        """The first step already moves towards the next value."""
        return False

    @callback
    def _async_step(self, _now: Any = None) -> None:
        """Send the next step; each step glides (transition) to the value at its end."""
        self._step_timer = None
        points = self._points()
        if not self._data.wakeup_active or points is None:
            return
        now = _utcnow()
        end = points[-1].time
        # The first step usually sets the current value at once; all others
        # target the value at their end, without passing a point of the ramp
        target = now
        if self._last_sent is not None or (self._glides_at_once and end > now):
            target = now + timedelta(seconds=WAKEUP_STEP_INTERVAL)
            target = min([target, *(point.time for point in points if point.time > now)])
        transition = (target - now).total_seconds() or None
        self._level = interpolate(points, target)
        values = to_brightness(self._level[0]), round(self._level[1])
        if values != self._last_sent:
            self._last_sent = values
            self._hass.async_create_task(self._async_send(*values, transition), eager_start=False)
        if target >= end:
            self._async_ramp_finished()
            return
        delay = transition or min(WAKEUP_STEP_INTERVAL, (end - now).total_seconds())
        self._step_timer = async_call_later(self._hass, delay, self._async_step)

    @callback
    def _async_ramp_finished(self) -> None:
        _LOGGER.debug("%s: wake-up finished", self._light.entity_id)
        self._async_stop_ramp(log=False)

    async def _async_send(self, brightness: int, kelvin: int, transition: float | None) -> None:
        # The entity forgets a context after a few seconds: set it for every step
        assert self._context is not None
        self._light.async_set_context(self._context)
        try:
            await self._light.async_wakeup_step(brightness, kelvin, transition)
        except HomeAssistantError as err:
            _LOGGER.warning("%s: wake-up step failed: %s", self._light.entity_id, err)

    @callback
    def _async_stop_ramp(self, *, log: bool = True) -> None:
        self._async_cancel_step()
        if not self._data.wakeup_active:
            return
        if log:
            _LOGGER.debug("%s: wake-up stopped", self._light.entity_id)
        self._data.async_set_wakeup_active(False)
        self._light.async_write_ha_state()

    @callback
    def _async_cancel_start(self) -> None:
        if self._start_timer is not None:
            self._start_timer()
            self._start_timer = None

    @callback
    def _async_cancel_step(self) -> None:
        if self._step_timer is not None:
            self._step_timer()
            self._step_timer = None

"""Wake-up light driven by Sleep as Android.

Sleep as Android reports through its Home Assistant integration: the next
alarm (a sensor), "45 minutes before the smart wake-up period" and the start
of that period (event entity "smart wake-up"), and ringing, snoozing and
dismissing (event entity "alarm clock").

- Without smart events the wake-up starts the duration before the alarm, as
  with an alarm sensor.
- With a smart alarm the ramp reaches the window brightness when the period
  begins (the duration counts back from there) and the end values at the alarm
  time.
- When the alarm rings, the end values are reached within the ring transition,
  however far the ramp is.
- The wake-up lasts until the alarm is dismissed. Snoozing keeps, dims or
  turns off the light; turning the group off by hand ends the wake-up for this
  alarm.

The next alarm sensor moves to a later alarm when the alarm rings or is
snoozed, so the alarm time is kept once a wake-up has begun. It is only
dropped if the sensor changes and the alarm does not ring shortly after (the
alarm was turned off or moved).
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timedelta
import logging
from typing import Any

from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import (
    CALLBACK_TYPE,
    Event,
    EventStateChangedData,
    HomeAssistant,
    callback,
)
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import (
    async_call_later,
    async_track_point_in_utc_time,
    async_track_state_change_event,
)

from . import wakeup
from .const import (
    REASON_DISMISS,
    REASON_RING,
    REASON_SNOOZE_DIM,
    REASON_SNOOZE_OFF,
    SAA_DOMAIN,
    WAKEUP_ACTION_DIM,
    WAKEUP_ACTION_OFF,
)
from .wakeup import Point, WakeupController, parse_time, to_brightness

_LOGGER = logging.getLogger(__name__)

# Attributes of the group light, restored after a restart
ATTR_WAKEUP_ALARM = "wakeup_alarm"
ATTR_WAKEUP_WINDOW_START = "wakeup_window_start"
ATTR_WAKEUP_RANG = "wakeup_rang"

# Keys of the Sleep as Android entities (the end of their unique IDs)
SAA_NEXT_ALARM = "next_alarm"
SAA_ALARM_CLOCK = "alarm_clock"
SAA_SMART_WAKEUP = "smart_wakeup"
SAA_ENTITIES = {
    SAA_NEXT_ALARM: "sensor",
    SAA_ALARM_CLOCK: "event",
    SAA_SMART_WAKEUP: "event",
}

# "before_smart_period" comes this long before the smart period
SMART_PERIOD_NOTICE = timedelta(minutes=45)
# Longest smart period Sleep as Android can be set to (with room to spare)
MAX_SMART_PERIOD = timedelta(hours=2)
# Older events are replays, e.g. restored after a restart
MAX_EVENT_AGE = timedelta(minutes=5)
# A change of the next alarm during a wake-up also comes right before the
# alarm rings: wait this long for the ring
RING_GRACE = 20  # seconds
# A wake-up ends this long after the last alarm event (e.g. the phone left the
# network and "dismissed" never arrived)
SESSION_TIMEOUT = timedelta(minutes=60)
SNOOZE_TRANSITION = 3  # seconds
# A skipped alarm this close must not start a wake-up anymore
SKIP_HORIZON = timedelta(hours=2)


@callback
def saa_entities(hass: HomeAssistant, device_id: str) -> dict[str, str]:
    """{key: entity_id} of the entities of a Sleep as Android device that are used."""
    result: dict[str, str] = {}
    registry = er.async_get(hass)
    for entry in er.async_entries_for_device(registry, device_id, include_disabled_entities=True):
        if entry.platform != SAA_DOMAIN:
            continue
        for key, domain in SAA_ENTITIES.items():
            if entry.domain == domain and entry.unique_id.endswith(f"_{key}"):
                result[key] = entry.entity_id
    return result


class SleepAsAndroidWakeupController(WakeupController):
    """Runs the wake-up light of a group from the events of Sleep as Android."""

    def __init__(self, *args: Any) -> None:
        super().__init__(*args)
        self._entities: dict[str, str] = {}
        self._unsub_entities: CALLBACK_TYPE | None = None
        # Start of the smart wake-up period of the alarm in self._alarm
        self._window_start: datetime | None = None
        # Ramp to the end values after the alarm rang: (start, brightness, kelvin)
        self._ring: tuple[datetime, float, float] | None = None
        # The light is dimmed or off for a snooze
        self._snoozed = False
        # Dismissed while the ring ramp ran: end the wake-up when it is done
        self._dismissed = False
        # Alarm of a wake-up that is over (it must not start again)
        self._done_alarm: datetime | None = None
        # Turned off by hand: no light until the alarm is dismissed
        self._muted_until: datetime | None = None
        self._muted_alarm: datetime | None = None
        # The group is being turned off by the wake-up light itself
        self._own_off = False
        self._grace_timer: CALLBACK_TYPE | None = None
        self._timeout_timer: CALLBACK_TYPE | None = None

    @property
    def attributes(self) -> dict[str, Any]:
        attrs = super().attributes
        if self._alarm is not None:
            attrs[ATTR_WAKEUP_ALARM] = self._alarm.isoformat()
        if self._window_start is not None:
            attrs[ATTR_WAKEUP_WINDOW_START] = self._window_start.isoformat()
        if self._ring is not None:
            attrs[ATTR_WAKEUP_RANG] = True
        return attrs

    # ----------------------------------------------------------------- lifecycle

    @callback
    def async_start(
        self, *, resume: bool = False, restored: Mapping[str, Any] | None = None
    ) -> None:
        """Listen to the Sleep as Android entities and schedule the next alarm."""
        device_id = self._settings.saa_device
        assert device_id is not None
        self._async_log_start(f"Sleep as Android device {device_id}", resume)
        self._async_listen()
        self._unsubs.append(
            self._hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, self._async_registry_changed)
        )

        now = wakeup._utcnow()
        restored = restored or {}
        alarm = self._read_alarm()
        previous = parse_time(restored.get(ATTR_WAKEUP_ALARM))
        window_start = parse_time(restored.get(ATTR_WAKEUP_WINDOW_START))

        if resume and previous is not None and now < previous + SESSION_TIMEOUT:
            _LOGGER.debug(
                "%s: resuming the wake-up of alarm %s", self._light.entity_id, previous
            )
            self._alarm, self._window_start = previous, window_start
            if not self._may_begin(resume=True):
                return
            self._async_activate(previous)
            if restored.get(ATTR_WAKEUP_RANG):
                self._ring = (
                    now - timedelta(seconds=self._settings.ring_transition),
                    *self._settings.start_point,
                )
            self._async_arm_timeout(max(previous, now))
            self._async_step()
            return

        if alarm is None and previous is not None and previous > now:
            # The sensor is not there yet
            alarm = previous
        if alarm is None:
            return
        self._alarm, self._alarm_valid = alarm, True
        if previous == alarm:
            self._window_start = window_start
        self._async_schedule()
        self._light.async_write_ha_state()

    @callback
    def _async_listen(self) -> None:
        assert self._settings.saa_device is not None
        self._entities = saa_entities(self._hass, self._settings.saa_device)
        _LOGGER.debug("%s: Sleep as Android entities %s", self._light.entity_id, self._entities)
        if self._unsub_entities is not None:
            self._unsub_entities()
        self._unsub_entities = async_track_state_change_event(
            self._hass, list(self._entities.values()), self._async_saa_changed
        )

    @callback
    def _async_registry_changed(self, _event: Event[Any]) -> None:
        """Follow renamed (or newly added) entities of the device."""
        assert self._settings.saa_device is not None
        if saa_entities(self._hass, self._settings.saa_device) != self._entities:
            self._async_listen()

    @callback
    def async_stop(self) -> None:
        if self._unsub_entities is not None:
            self._unsub_entities()
            self._unsub_entities = None
        self._async_cancel_grace()
        self._async_cancel_timeout()
        super().async_stop()

    # ----------------------------------------------------------------- events

    @callback
    def _async_saa_changed(self, event: Event[EventStateChangedData]) -> None:
        entity_id = event.data["entity_id"]
        new_state, old_state = event.data["new_state"], event.data["old_state"]
        if new_state is None or new_state.state == STATE_UNAVAILABLE:
            return
        if entity_id == self._entities.get(SAA_NEXT_ALARM):
            self._async_next_alarm(parse_time(new_state.state))
            return
        # An event entity: its state is the time of the event. A state that
        # reappears (restart, reload) is not a new event
        if old_state is None or old_state.state in (STATE_UNAVAILABLE, new_state.state):
            return
        when = parse_time(new_state.state)
        if when is None or abs(wakeup._utcnow() - when) > MAX_EVENT_AGE:
            return
        event_type = new_state.attributes.get("event_type")
        _LOGGER.debug("%s: Sleep as Android reports %s", self._light.entity_id, event_type)
        match event_type:
            case "before_smart_period":
                self._async_smart_window(when + SMART_PERIOD_NOTICE)
            case "smart_period":
                self._async_smart_window(when)
            case "alert_start":
                self._async_ring()
            case "snooze_clicked":
                self._async_snooze()
            case "alert_dismiss" | "snooze_canceled" | "skip_next":
                self._async_dismiss(skipped=event_type == "skip_next")

    @callback
    def _async_next_alarm(self, alarm: datetime | None) -> None:
        """The next alarm changed (None: there is none)."""
        entity_id = self._light.entity_id
        if self.active:
            if self._ring is not None or self._snoozed:
                return
            if alarm == self._alarm:
                self._async_cancel_grace()
                return
            if self._grace_timer is None:
                _LOGGER.debug(
                    "%s: next alarm is %s during the wake-up for %s, waiting %s s for the ring",
                    entity_id,
                    alarm,
                    self._alarm,
                    RING_GRACE,
                )
                self._grace_timer = async_call_later(
                    self._hass, RING_GRACE, self._async_alarm_changed
                )
            return
        if alarm == self._alarm:
            return
        _LOGGER.debug("%s: next alarm changed from %s to %s", entity_id, self._alarm, alarm)
        self._done_alarm = None
        self._async_cancel_start()
        self._alarm, self._window_start = alarm, None
        self._alarm_valid = alarm is not None
        self._async_schedule()
        self._light.async_write_ha_state()

    @callback
    def _async_alarm_changed(self, _now: Any) -> None:
        """The alarm of the running wake-up did not ring: it was turned off or moved."""
        self._grace_timer = None
        alarm = self._read_alarm()
        if alarm is not None and alarm - self._settings.window <= wakeup._utcnow():
            _LOGGER.debug("%s: alarm moved to %s, going on", self._light.entity_id, alarm)
            self._alarm, self._window_start = alarm, None
            self._async_cancel_step()
            self._async_step()
            return
        _LOGGER.debug("%s: the alarm was turned off or moved", self._light.entity_id)
        self._async_dismiss(skipped=True)

    @callback
    def _async_smart_window(self, window_start: datetime) -> None:
        """The start of the smart wake-up period is known."""
        entity_id = self._light.entity_id
        alarm = self._alarm
        if alarm is None or not timedelta(0) <= alarm - window_start <= MAX_SMART_PERIOD:
            _LOGGER.debug(
                "%s: smart period at %s does not fit the next alarm %s", entity_id, window_start, alarm
            )
            return
        if self._ring is not None or self._snoozed:
            return
        # A new alarm: an earlier "turned off by hand" does not apply to it
        if alarm != self._muted_alarm:
            self._muted_until = None
        if self._window_start is not None and abs(window_start - self._window_start) < timedelta(
            minutes=1
        ):
            return
        _LOGGER.debug("%s: smart period of alarm %s starts at %s", entity_id, alarm, window_start)
        self._window_start = window_start
        if self.active:
            self._async_cancel_step()
            self._async_step()
        else:
            self._async_schedule()
        self._light.async_write_ha_state()

    @callback
    def _async_ring(self) -> None:
        """The alarm rings: reach the end values within the ring transition."""
        entity_id = self._light.entity_id
        settings = self._settings
        now = wakeup._utcnow()
        self._async_cancel_grace()
        self._async_cancel_start()
        if self._muted_until is not None and now < self._muted_until:
            _LOGGER.debug("%s: turned off by hand for this alarm, no light", entity_id)
            self._muted_until = now + SESSION_TIMEOUT
            return
        if not settings.enabled or not self._person_home():
            _LOGGER.debug("%s: paused or nobody at home, no light for the alarm", entity_id)
            return
        was_on = bool(self._light.is_on)
        if not self.active:
            if not self._may_begin(resume=False):
                return
            self._data.async_set_wakeup_active(True)
            self._level = None
            # The next alarm sensor may show a later alarm already
            self._alarm, self._window_start = now, None
        level = self._level if was_on and self._level is not None else settings.start_point
        self._async_cancel_step()
        self._own_off = False
        self._lit = True
        self._seen_on = was_on
        self._snoozed = self._dismissed = False
        self._last_sent = None
        self._ring = (now, *level)
        self._async_fire(now, REASON_RING)
        self._light.async_write_ha_state()
        self._async_arm_timeout(now)
        self._async_step()

    @callback
    def _async_snooze(self) -> None:
        entity_id = self._light.entity_id
        settings = self._settings
        now = wakeup._utcnow()
        if not self.active:
            if self._muted_until is not None:
                self._muted_until = now + SESSION_TIMEOUT
            return
        self._async_cancel_grace()
        self._async_arm_timeout(now)
        if settings.snooze == WAKEUP_ACTION_DIM:
            self._snoozed = True
            self._async_cancel_step()
            # Only dim: a jump to another color temperature would wake
            kelvin = settings.color_temp_end if self._level is None else self._level[1]
            self._level = (settings.snooze_brightness, kelvin)
            self._async_fire(now, REASON_SNOOZE_DIM)
            _LOGGER.debug(
                "%s: snooze, dimming to %s %% at %s K",
                entity_id,
                settings.snooze_brightness,
                round(kelvin),
            )
            self._hass.async_create_task(
                self._async_send(
                    to_brightness(settings.snooze_brightness),
                    round(kelvin),
                    SNOOZE_TRANSITION,
                ),
                eager_start=False,
            )
        elif settings.snooze == WAKEUP_ACTION_OFF:
            self._snoozed = True
            self._async_cancel_step()
            _LOGGER.debug("%s: snooze, turning off", entity_id)
            self._async_turn_off(REASON_SNOOZE_OFF)
        else:
            _LOGGER.debug("%s: snooze, the light keeps going", entity_id)

    @callback
    def _async_dismiss(self, *, skipped: bool) -> None:
        """The alarm is over (dismissed, skipped or turned off before ringing)."""
        entity_id = self._light.entity_id
        settings = self._settings
        self._async_cancel_grace()
        self._muted_until = None
        if not self.active:
            soon = self._alarm is not None and self._alarm - wakeup._utcnow() < SKIP_HORIZON
            if skipped and soon:
                _LOGGER.debug("%s: alarm %s skipped, no wake-up", entity_id, self._alarm)
                self._done_alarm = self._alarm
                self._window_start = None
                self._async_cancel_start()
            return
        if settings.dismiss == WAKEUP_ACTION_OFF:
            _LOGGER.debug("%s: alarm over, turning off", entity_id)
            self._async_turn_off(REASON_DISMISS)
        elif self._ring is not None and not skipped:
            if self._snoozed and settings.snooze == WAKEUP_ACTION_DIM:
                # Back up to the end values
                now = wakeup._utcnow()
                self._snoozed = False
                self._last_sent = None
                self._ring = (now, *(self._level or settings.start_point))
                self._dismissed = True
                self._async_step()
                return
            if self._step_timer is not None:
                _LOGGER.debug("%s: alarm over, finishing the ramp", entity_id)
                self._dismissed = True
                return
        self._async_end_session("alarm over")

    @callback
    def _async_turned_off_by_user(self) -> None:
        if not self.active:
            return
        _LOGGER.debug(
            "%s: turned off during the wake-up, no light until the alarm is dismissed",
            self._light.entity_id,
        )
        self._muted_until = max(self._alarm or wakeup._utcnow(), wakeup._utcnow()) + SESSION_TIMEOUT
        self._muted_alarm = self._alarm
        self._async_end_session("turned off")

    @callback
    def async_group_state_changed(self) -> None:
        if self._own_off:
            if self._light.is_on is False:
                self._own_off = False
                self._seen_on = False
            return
        super().async_group_state_changed()

    @callback
    def async_settings_changed(self) -> None:
        if not self._settings.enabled:
            self._async_cancel_start()
            if self.active:
                _LOGGER.debug("%s: wake-up light paused, stopping", self._light.entity_id)
                self._async_end_session("paused", done=False)
            return
        if self.active:
            if not self._snoozed:
                self._async_cancel_step()
                self._async_step()
        else:
            self._async_schedule()

    # ----------------------------------------------------------------- ramp

    @property
    def _glides_at_once(self) -> bool:
        # The ramp after the ring is short: no time to hold the current value
        return self._ring is not None

    def _read_alarm(self) -> datetime | None:
        if (entity_id := self._entities.get(SAA_NEXT_ALARM)) is None:
            return None
        state = self._hass.states.get(entity_id)
        return None if state is None else parse_time(state.state)

    def _points(self) -> list[Point] | None:
        settings = self._settings
        if self._ring is not None:
            start, brightness, kelvin = self._ring
            end = start + timedelta(seconds=settings.ring_transition)
            if end == start:
                return [Point(end, *settings.end_point)]
            return [Point(start, brightness, kelvin), Point(end, *settings.end_point)]
        if (alarm := self._alarm) is None:
            return None
        if (window_start := self._window_start) is None:
            return super()._points()
        points = [Point(window_start - settings.window, *settings.start_point)]
        if window_start < alarm:
            points.append(Point(window_start, *settings.window_point))
        points.append(Point(alarm, *settings.end_point))
        return points

    @callback
    def _async_begin(self, *, resume: bool) -> None:
        assert self._alarm is not None
        entity_id = self._light.entity_id
        if self._alarm == self._done_alarm:
            _LOGGER.debug("%s: alarm %s is already over, no wake-up", entity_id, self._alarm)
            return
        if self._muted_until is not None:
            if self._alarm == self._muted_alarm and wakeup._utcnow() < self._muted_until:
                _LOGGER.debug("%s: turned off by hand for this alarm, no wake-up", entity_id)
                return
            self._muted_until = None
        if not self._may_begin(resume=resume):
            return
        _LOGGER.debug("%s: wake-up for alarm %s begins", entity_id, self._alarm)
        self._own_off = False
        self._async_activate(self._alarm)
        self._async_arm_timeout(self._alarm)
        self._async_step()

    @callback
    def _async_ramp_finished(self) -> None:
        """The end values are reached; the wake-up lasts until the alarm is over."""
        _LOGGER.debug("%s: wake-up reached the end values", self._light.entity_id)
        self._async_cancel_step()
        if self._dismissed:
            self._async_end_session("alarm over")

    # ----------------------------------------------------------------- session

    @callback
    def _async_end_session(self, reason: str, *, done: bool = True) -> None:
        """End the running wake-up; done: its alarm must not start one again."""
        _LOGGER.debug("%s: wake-up ends (%s)", self._light.entity_id, reason)
        self._async_cancel_grace()
        self._async_cancel_timeout()
        self._async_cancel_start()
        if done:
            self._done_alarm = self._alarm
            self._window_start = None
        self._ring = None
        self._snoozed = self._dismissed = False
        self._async_stop_ramp(log=False)
        self._alarm = self._read_alarm()
        self._alarm_valid = self._alarm is not None
        if self._settings.enabled:
            self._async_schedule()
        self._light.async_write_ha_state()

    @callback
    def _async_turn_off(self, reason: str) -> None:
        """Turn the group off without counting it as turned off by hand."""
        self._async_fire(wakeup._utcnow(), reason)
        self._own_off = bool(self._light.is_on)
        self._lit = False
        self._seen_on = False
        self._hass.async_create_task(self._async_send_off(), eager_start=False)

    async def _async_send_off(self) -> None:
        assert self._context is not None
        self._light.async_set_context(self._context)
        try:
            await self._light.async_turn_off()
        except HomeAssistantError as err:
            _LOGGER.warning("%s: wake-up light could not turn off: %s", self._light.entity_id, err)

    @callback
    def _async_arm_timeout(self, since: datetime) -> None:
        """End the wake-up if no alarm event follows."""
        self._async_cancel_timeout()

        @callback
        def _timeout(_now: datetime) -> None:
            self._timeout_timer = None
            self._async_end_session("no alarm event anymore")

        self._timeout_timer = async_track_point_in_utc_time(
            self._hass, _timeout, since + SESSION_TIMEOUT
        )

    @callback
    def _async_cancel_timeout(self) -> None:
        if self._timeout_timer is not None:
            self._timeout_timer()
            self._timeout_timer = None

    @callback
    def _async_cancel_grace(self) -> None:
        if self._grace_timer is not None:
            self._grace_timer()
            self._grace_timer = None

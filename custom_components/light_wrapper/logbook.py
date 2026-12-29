"""Activity (logbook) entries: why the motion control or the wake-up light switched.

Before switching, the group fires an event with the same context as the
following commands. The activity list then names this event as the cause of the
state changes of the group and of its members.

The activity list shows the name of the entry as the cause ("via <name>") and
leaves out the message, so the name carries the reason. Home Assistant has no
translations for these texts, so they follow the configured language here.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from homeassistant.components.logbook import (
    LOGBOOK_ENTRY_ENTITY_ID,
    LOGBOOK_ENTRY_MESSAGE,
    LOGBOOK_ENTRY_NAME,
)
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.util import dt as dt_util

from .const import (
    ATTR_ALARM,
    ATTR_DELAY,
    ATTR_ILLUMINANCE,
    ATTR_REASON,
    ATTR_SENSORS,
    DOMAIN,
    EVENT_MOTION,
    EVENT_WAKEUP,
    REASON_BRIGHT,
    REASON_DISMISS,
    REASON_MOTION,
    REASON_NO_MOTION,
    REASON_RING,
    REASON_SNOOZE_DIM,
    REASON_SNOOZE_OFF,
)

TEXTS = {
    "en": {
        REASON_MOTION: "motion control: motion at {sensors}",
        REASON_NO_MOTION: "motion control: no motion for {delay} s",
        REASON_BRIGHT: "motion control: bright enough outside ({illuminance} lx)",
        "wakeup": "wake-up light (alarm at {alarm})",
        f"wakeup_{REASON_RING}": "wake-up light: alarm is ringing",
        f"wakeup_{REASON_SNOOZE_DIM}": "wake-up light: snoozing",
        f"wakeup_{REASON_SNOOZE_OFF}": "wake-up light: snoozing",
        f"wakeup_{REASON_DISMISS}": "wake-up light: alarm dismissed",
        "dims": "dims",
        "turns_on": "turns on",
        "turns_off": "turns off",
        "starts": "starts",
    },
    "de": {
        REASON_MOTION: "Bewegungssteuerung: Bewegung an {sensors}",
        REASON_NO_MOTION: "Bewegungssteuerung: keine Bewegung seit {delay} s",
        REASON_BRIGHT: "Bewegungssteuerung: draußen hell genug ({illuminance} lx)",
        "wakeup": "Lichtwecker (Weckzeit {alarm})",
        f"wakeup_{REASON_RING}": "Lichtwecker: Wecker klingelt",
        f"wakeup_{REASON_SNOOZE_DIM}": "Lichtwecker: Schlummern",
        f"wakeup_{REASON_SNOOZE_OFF}": "Lichtwecker: Schlummern",
        f"wakeup_{REASON_DISMISS}": "Lichtwecker: Wecker beendet",
        "dims": "dimmt",
        "turns_on": "schaltet ein",
        "turns_off": "schaltet aus",
        "starts": "startet",
    },
}


@callback
def async_describe_events(
    hass: HomeAssistant,
    async_describe_event: Callable[[str, str, Callable[[Event], dict[str, str]]], None],
) -> None:
    """Describe the events of Light Wrapper."""

    def _texts() -> dict[str, str]:
        return TEXTS["de" if hass.config.language.startswith("de") else "en"]

    def _name(entity_id: str) -> str:
        state = hass.states.get(entity_id)
        return state.name if state is not None else entity_id

    def _entry(event: Event, name: str, message: str) -> dict[str, Any]:
        return {
            LOGBOOK_ENTRY_NAME: name,
            LOGBOOK_ENTRY_MESSAGE: message,
            LOGBOOK_ENTRY_ENTITY_ID: event.data.get(ATTR_ENTITY_ID),
        }

    @callback
    def _describe_motion(event: Event) -> dict[str, Any]:
        texts = _texts()
        reason = event.data[ATTR_REASON]
        name = texts[reason].format(
            sensors=", ".join(_name(s) for s in event.data.get(ATTR_SENSORS, ())),
            delay=f"{event.data.get(ATTR_DELAY, 0):g}",
            illuminance=f"{event.data.get(ATTR_ILLUMINANCE, 0):g}",
        )
        message = texts["turns_on" if reason == REASON_MOTION else "turns_off"]
        return _entry(event, name, message)

    @callback
    def _describe_wakeup(event: Event) -> dict[str, Any]:
        texts = _texts()
        alarm = dt_util.parse_datetime(event.data[ATTR_ALARM])
        assert alarm is not None
        reason = event.data.get(ATTR_REASON)
        name = texts["wakeup" if reason is None else f"wakeup_{reason}"].format(
            alarm=f"{dt_util.as_local(alarm):%H:%M}"
        )
        message = {
            REASON_SNOOZE_DIM: "dims",
            REASON_SNOOZE_OFF: "turns_off",
            REASON_DISMISS: "turns_off",
        }.get(reason, "starts")
        return _entry(event, name, texts[message])

    async_describe_event(DOMAIN, EVENT_MOTION, _describe_motion)
    async_describe_event(DOMAIN, EVENT_WAKEUP, _describe_wakeup)

"""Tests for the activity entries of the motion control and the wake-up light."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from homeassistant.components.light import DOMAIN as LIGHT_DOMAIN
from homeassistant.const import ATTR_ENTITY_ID, EVENT_CALL_SERVICE, STATE_OFF, STATE_ON
from homeassistant.core import Event, HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant.common import async_capture_events

from custom_components.light_wrapper.const import DOMAIN, EVENT_MOTION, EVENT_WAKEUP
from custom_components.light_wrapper.logbook import async_describe_events

from .conftest import WRAPPER_ID
from .test_motion import MOTION, _set, _set_light, _setup as _setup_motion, _wait
from .test_wakeup import _advance, _setup as _setup_wakeup, clock  # noqa: F401


def _describe(hass: HomeAssistant, event: Event) -> dict[str, Any]:
    """The activity entry of an event."""
    describers: dict[str, Callable[[Event], dict[str, Any]]] = {}

    def _register(domain: str, event_type: str, describe: Callable) -> None:
        assert domain == DOMAIN
        describers[event_type] = describe

    async_describe_events(hass, _register)
    return describers[event.event_type](event)


def _group_calls(calls: list[Event]) -> list[Event]:
    """The light actions called on the group itself."""
    return [
        call
        for call in calls
        if call.data["domain"] == LIGHT_DOMAIN
        and call.data["service_data"].get(ATTR_ENTITY_ID) == WRAPPER_ID
    ]


async def test_motion_entries(hass: HomeAssistant, member_calls) -> None:
    await _setup_motion(hass)
    events = async_capture_events(hass, EVENT_MOTION)
    calls = async_capture_events(hass, EVENT_CALL_SERVICE)

    await _set(hass, MOTION, STATE_ON)
    (event,) = events
    (call,) = _group_calls(calls)
    # The same context: the activity list shows the event as the cause
    assert event.context.id == call.context.id
    assert _describe(hass, event) == {
        "name": "motion control: motion at bewegung",
        "message": "turns on",
        "entity_id": WRAPPER_ID,
    }
    await _set_light(hass, "on")

    events.clear()
    calls.clear()
    await _set(hass, MOTION, STATE_OFF)
    await _wait(hass, 61)
    (event,) = events
    (call,) = _group_calls(calls)
    assert event.context.id == call.context.id
    hass.config.language = "de"
    assert _describe(hass, event) == {
        "name": "Bewegungssteuerung: keine Bewegung seit 60 s",
        "message": "schaltet aus",
        "entity_id": WRAPPER_ID,
    }


async def test_wakeup_entry(hass: HomeAssistant, clock, member_calls) -> None:  # noqa: F811
    _entry, alarm = await _setup_wakeup(hass, clock)
    events = async_capture_events(hass, EVENT_WAKEUP)

    await _advance(hass, clock, 11 * 60)
    (event,) = events
    assert hass.states.get(WRAPPER_ID).context.id == event.context.id
    assert _describe(hass, event) == {
        "name": f"wake-up light (alarm at {dt_util.as_local(alarm):%H:%M})",
        "message": "starts",
        "entity_id": WRAPPER_ID,
    }

"""Tests for the wake-up light of a light group."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any
from unittest.mock import patch

import pytest

from homeassistant import config_entries
from homeassistant.components.number import DOMAIN as NUMBER_DOMAIN
from homeassistant.components.switch import DOMAIN as SWITCH_DOMAIN
from homeassistant.const import (
    ATTR_ENTITY_ID,
    CONF_ENTITIES,
    CONF_NAME,
    SERVICE_TURN_OFF,
    SERVICE_TURN_ON,
    STATE_OFF,
    STATE_ON,
)
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import entity_registry as er
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.util import dt as dt_util
from pytest_homeassistant.common import async_fire_time_changed, mock_restore_cache

from custom_components.light_wrapper import wakeup as wakeup_module
from custom_components.light_wrapper.const import (
    CONF_WAKEUP_ALARM_SENSOR,
    CONF_WAKEUP_BRIGHTNESS_END,
    CONF_WAKEUP_BRIGHTNESS_START,
    CONF_WAKEUP_COLOR_TEMP_END,
    CONF_WAKEUP_COLOR_TEMP_START,
    CONF_WAKEUP_DURATION,
    CONF_WAKEUP_ENABLED,
    CONF_WAKEUP_PERSON,
    CONF_WAKEUP_RESTART_JUMP,
    CONF_WAKEUP_SECTION,
    DOMAIN,
    SUBENTRY_TYPE_GROUP,
)
from custom_components.light_wrapper.wakeup import ATTR_WAKEUP_ACTIVE

from .conftest import (
    WRAPPER_ID,
    form_input,
    group_data,
    group_id,
    group_settings,
    number_entity_id,
    set_member,
    setup_groups,
    setup_wrapper,
    suggested_values,
    switch_entity_id,
)

LIGHT = "light.decke"
PLAIN = "light.stehlampe"  # brightness only, no transitions
ALARM = "sensor.naechster_wecker"
PERSON = "person.anna"
TRANSITION = 32  # LightEntityFeature.TRANSITION


class Clock:
    """Controllable time of the wake-up light."""

    def __init__(self) -> None:
        self.now = dt_util.utcnow()


@pytest.fixture
def clock():
    clock = Clock()
    with patch.object(wakeup_module, "_utcnow", side_effect=lambda: clock.now):
        yield clock


def _calls(member_calls) -> list[tuple[str, list[str], dict[str, Any]]]:
    return [(call.args[1], list(call.args[2]), dict(call.args[3])) for call in member_calls.call_args_list]


def _active_sensor(hass: HomeAssistant, entry) -> str | None:
    """Entity ID of the "Wake-up light active" sensor of the only group."""
    return er.async_get(hass).async_get_entity_id(
        "binary_sensor", DOMAIN, f"{group_id(entry)}_wakeup_active"
    )


async def _advance(hass: HomeAssistant, clock: Clock, seconds: float) -> None:
    clock.now += timedelta(seconds=seconds)
    async_fire_time_changed(hass, clock.now)
    await hass.async_block_till_done()


async def _run_until(hass: HomeAssistant, clock: Clock, until: datetime) -> None:
    """Advance in small steps so every step of the wake-up light fires."""
    while clock.now < until:
        await _advance(hass, clock, 16)


async def _set_alarm(hass: HomeAssistant, alarm: datetime | str) -> None:
    hass.states.async_set(
        ALARM,
        alarm.isoformat() if isinstance(alarm, datetime) else alarm,
        {"device_class": "timestamp"},
    )
    await hass.async_block_till_done()


async def _setup(
    hass: HomeAssistant, clock: Clock, alarm_in: float = 40, light: str = "off", **data: Any
):
    """Group with LIGHT; the alarm is alarm_in minutes from now, duration 30 min."""
    set_member(hass, LIGHT, light, features=TRANSITION, brightness=100 if light == "on" else None)
    alarm = clock.now + timedelta(minutes=alarm_in)
    await _set_alarm(hass, alarm)
    entry = await setup_wrapper(
        hass,
        data.pop("entities", [LIGHT]),
        **{
            CONF_WAKEUP_ALARM_SENSOR: ALARM,
            CONF_WAKEUP_DURATION: 30,
            CONF_WAKEUP_BRIGHTNESS_START: 1,
            CONF_WAKEUP_BRIGHTNESS_END: 100,
            CONF_WAKEUP_COLOR_TEMP_START: 2200,
            CONF_WAKEUP_COLOR_TEMP_END: 4000,
            **data,
        },
    )
    return entry, alarm


# --------------------------------------------------------------------------- wake-up


async def test_wakeup_brightens_until_alarm(hass: HomeAssistant, clock, member_calls) -> None:
    entry, alarm = await _setup(hass, clock)
    sensor = _active_sensor(hass, entry)
    assert hass.states.get(sensor).state == STATE_OFF

    # Nothing before the start (alarm - 30 min)
    await _advance(hass, clock, 9 * 60)
    assert member_calls.call_count == 0

    await _advance(hass, clock, 61)
    ((service, entity_ids, data),) = _calls(member_calls)
    assert service == SERVICE_TURN_ON
    assert entity_ids == [LIGHT]
    # Start values, sent at once without a transition
    assert data["brightness"] <= 4
    assert 2200 <= data["color_temp_kelvin"] <= 2220
    assert "transition" not in data
    assert hass.states.get(WRAPPER_ID).attributes[ATTR_WAKEUP_ACTIVE] is True
    assert hass.states.get(sensor).state == STATE_ON
    set_member(hass, LIGHT, "on", features=TRANSITION, brightness=data["brightness"])
    await hass.async_block_till_done()

    await _run_until(hass, clock, alarm + timedelta(seconds=30))
    calls = _calls(member_calls)
    assert len(calls) > 50
    brightness = [data["brightness"] for _s, _e, data in calls]
    kelvin = [data["color_temp_kelvin"] for _s, _e, data in calls]
    assert brightness == sorted(brightness)
    assert kelvin == sorted(kelvin)
    # Later steps glide to their value with a transition
    assert all(0 < data["transition"] <= 15 for _s, _e, data in calls[1:])
    # End values at the alarm time
    assert (brightness[-1], kelvin[-1]) == (255, 4000)
    assert hass.states.get(WRAPPER_ID).attributes[ATTR_WAKEUP_ACTIVE] is False
    assert hass.states.get(sensor).state == STATE_OFF

    # Stays on and sends nothing more
    member_calls.reset_mock()
    await _advance(hass, clock, 600)
    assert member_calls.call_count == 0


async def test_color_temp_and_transition_only_if_supported(
    hass: HomeAssistant, clock, member_calls
) -> None:
    set_member(hass, PLAIN, "off", modes=("brightness",))
    _entry, alarm = await _setup(hass, clock, alarm_in=20, entities=[LIGHT, PLAIN])

    # The window has begun already: starts at once
    first = {eid: data for _s, eids, data in _calls(member_calls) for eid in eids}
    assert "color_temp_kelvin" in first[LIGHT]
    assert "color_temp_kelvin" not in first[PLAIN]
    # Started at a third of the window
    assert 75 <= first[LIGHT]["brightness"] <= 95

    member_calls.reset_mock()
    await _advance(hass, clock, 16)
    by_entity = {eid: data for _s, eids, data in _calls(member_calls) for eid in eids}
    assert "transition" in by_entity[LIGHT]
    assert "transition" not in by_entity[PLAIN]
    assert "color_temp_kelvin" not in by_entity[PLAIN]


async def test_not_at_home(hass: HomeAssistant, clock, member_calls) -> None:
    hass.states.async_set(PERSON, "not_home")
    await _setup(hass, clock, alarm_in=20, **{CONF_WAKEUP_PERSON: PERSON})
    assert member_calls.call_count == 0

    # Only checked at the start: coming home later does not start it
    hass.states.async_set(PERSON, "home")
    await _advance(hass, clock, 60)
    assert member_calls.call_count == 0


async def test_at_home(hass: HomeAssistant, clock, member_calls) -> None:
    hass.states.async_set(PERSON, "home")
    await _setup(hass, clock, alarm_in=20, **{CONF_WAKEUP_PERSON: PERSON})
    assert member_calls.call_count == 1


async def test_already_on_is_left_alone(hass: HomeAssistant, clock, member_calls) -> None:
    await _setup(hass, clock, light="on")

    await _advance(hass, clock, 10 * 60 + 1)
    assert member_calls.call_count == 0
    assert hass.states.get(WRAPPER_ID).attributes[ATTR_WAKEUP_ACTIVE] is False


async def test_turning_off_stops(hass: HomeAssistant, clock, member_calls) -> None:
    entry, _alarm = await _setup(hass, clock, alarm_in=20)
    assert member_calls.call_count == 1
    assert hass.states.get(_active_sensor(hass, entry)).state == STATE_ON
    set_member(hass, LIGHT, "on", features=TRANSITION, brightness=80)
    await hass.async_block_till_done()
    await _advance(hass, clock, 16)

    set_member(hass, LIGHT, "off", features=TRANSITION)
    await hass.async_block_till_done()
    assert hass.states.get(WRAPPER_ID).attributes[ATTR_WAKEUP_ACTIVE] is False
    assert hass.states.get(_active_sensor(hass, entry)).state == STATE_OFF
    member_calls.reset_mock()
    await _run_until(hass, clock, clock.now + timedelta(minutes=5))
    assert member_calls.call_count == 0


async def test_alarm_removed_cancels(hass: HomeAssistant, clock, member_calls) -> None:
    await _setup(hass, clock)
    await _set_alarm(hass, "unavailable")
    await _advance(hass, clock, 10 * 60 + 1)
    assert member_calls.call_count == 0


async def test_alarm_moved_earlier_and_later(hass: HomeAssistant, clock, member_calls) -> None:
    _entry, alarm = await _setup(hass, clock)

    # Later: starts later
    await _set_alarm(hass, alarm + timedelta(minutes=20))
    await _advance(hass, clock, 10 * 60 + 1)
    assert member_calls.call_count == 0
    await _advance(hass, clock, 20 * 60)
    assert member_calls.call_count == 1


async def _finish_wakeup(hass: HomeAssistant, clock: Clock, alarm: datetime) -> None:
    # Duration 1 min: begins one minute before the alarm
    await _advance(hass, clock, (alarm - clock.now).total_seconds() - 59)
    set_member(hass, LIGHT, "on", features=TRANSITION, brightness=10)
    await hass.async_block_till_done()
    await _run_until(hass, clock, alarm + timedelta(seconds=30))


@pytest.mark.parametrize(("restart_jump", "restarts"), [(10, False), (None, True)])
async def test_snooze(
    hass: HomeAssistant, clock, member_calls, restart_jump: int | None, restarts: bool
) -> None:
    data: dict[str, Any] = {CONF_WAKEUP_DURATION: 1}
    if restart_jump is not None:
        data[CONF_WAKEUP_RESTART_JUMP] = restart_jump
    _entry, alarm = await _setup(hass, clock, **data)
    await _finish_wakeup(hass, clock, alarm)
    assert member_calls.call_count > 1

    # Snooze: the alarm moves forward by 9 minutes
    member_calls.reset_mock()
    snoozed = alarm + timedelta(minutes=9)
    await _set_alarm(hass, snoozed)
    await _run_until(hass, clock, snoozed + timedelta(seconds=30))
    assert (member_calls.call_count > 0) is restarts

    # Dismissed: the next alarm is tomorrow and starts the wake-up light again
    set_member(hass, LIGHT, "off", features=TRANSITION)
    member_calls.reset_mock()
    tomorrow = alarm + timedelta(days=1)
    await _set_alarm(hass, tomorrow)
    await _advance(hass, clock, 60)
    assert member_calls.call_count == 0
    await _advance(hass, clock, (tomorrow - clock.now).total_seconds() - 30)
    assert member_calls.call_count == 1


async def test_resumes_after_restart(hass: HomeAssistant, clock, member_calls) -> None:
    mock_restore_cache(hass, [State(WRAPPER_ID, STATE_ON, {ATTR_WAKEUP_ACTIVE: True})])
    await _setup(hass, clock, alarm_in=20, light="on")
    # The light is on, but the wake-up was running before: it continues
    assert member_calls.call_count == 1


async def test_settings_change_without_reload(hass: HomeAssistant, clock, member_calls) -> None:
    entry, _alarm = await _setup(hass, clock)
    runtime = entry.runtime_data
    subentry = entry.subentries[group_id(entry)]
    hass.config_entries.async_update_subentry(
        entry, subentry, data={**subentry.data, CONF_WAKEUP_DURATION: 40}
    )
    await hass.async_block_till_done()
    assert entry.runtime_data is runtime
    assert group_settings(entry).wakeup.duration == 40
    # The window (40 min before the alarm) has begun
    assert member_calls.call_count == 1


# --------------------------------------------------------------------------- entities


async def _switch(hass: HomeAssistant, entity_id: str, service: str) -> None:
    await hass.services.async_call(
        SWITCH_DOMAIN, service, {ATTR_ENTITY_ID: entity_id}, blocking=True
    )
    await hass.async_block_till_done()


async def test_switch_pauses_wakeup(hass: HomeAssistant, clock, member_calls) -> None:
    entry, _alarm = await _setup(hass, clock)
    switch_id = switch_entity_id(hass, entry, CONF_WAKEUP_ENABLED)
    assert hass.states.get(switch_id).state == STATE_ON
    runtime = entry.runtime_data

    await _switch(hass, switch_id, SERVICE_TURN_OFF)
    assert group_data(entry)[CONF_WAKEUP_ENABLED] is False
    assert entry.runtime_data is runtime  # no reload
    assert hass.states.get(switch_id).state == STATE_OFF

    await _advance(hass, clock, 10 * 60 + 1)
    assert member_calls.call_count == 0

    # Switched on during the window: starts at once
    await _switch(hass, switch_id, SERVICE_TURN_ON)
    assert CONF_WAKEUP_ENABLED not in group_data(entry)
    assert member_calls.call_count == 1


async def test_switch_stops_running_wakeup(hass: HomeAssistant, clock, member_calls) -> None:
    entry, _alarm = await _setup(hass, clock, alarm_in=20)
    assert member_calls.call_count == 1
    assert hass.states.get(WRAPPER_ID).attributes[ATTR_WAKEUP_ACTIVE] is True

    await _switch(hass, switch_entity_id(hass, entry, CONF_WAKEUP_ENABLED), SERVICE_TURN_OFF)
    assert hass.states.get(WRAPPER_ID).attributes[ATTR_WAKEUP_ACTIVE] is False
    member_calls.reset_mock()
    await _run_until(hass, clock, clock.now + timedelta(minutes=2))
    assert member_calls.call_count == 0


async def test_number_entities(hass: HomeAssistant, clock, member_calls) -> None:
    entry, _alarm = await _setup(hass, clock)
    runtime = entry.runtime_data
    values = {
        CONF_WAKEUP_BRIGHTNESS_START: 10,
        CONF_WAKEUP_BRIGHTNESS_END: 90,
        CONF_WAKEUP_COLOR_TEMP_START: 2500,
        CONF_WAKEUP_COLOR_TEMP_END: 5000,
        # Last: the window (40 min before the alarm) begins at once
        CONF_WAKEUP_DURATION: 40,
    }
    for key, value in values.items():
        entity_id = number_entity_id(hass, entry, key)
        assert entity_id is not None, key
        await hass.services.async_call(
            NUMBER_DOMAIN, "set_value", {ATTR_ENTITY_ID: entity_id, "value": value}, blocking=True
        )
        await hass.async_block_till_done()
        assert group_data(entry)[key] == value
        assert float(hass.states.get(entity_id).state) == value
    assert entry.runtime_data is runtime  # no reload

    wakeup = group_settings(entry).wakeup
    assert (wakeup.duration, wakeup.brightness_start, wakeup.color_temp_end) == (40, 10, 5000)
    ((_service, _entity_ids, data),) = _calls(member_calls)
    # Start values: 10 % and 2500 K
    assert 25 <= data["brightness"] <= 27
    assert 2500 <= data["color_temp_kelvin"] <= 2510


async def test_no_wakeup_entities_without_sensor(hass: HomeAssistant) -> None:
    set_member(hass, LIGHT, "off")
    entry = await setup_wrapper(hass, [LIGHT])
    assert switch_entity_id(hass, entry, CONF_WAKEUP_ENABLED) is None
    assert _active_sensor(hass, entry) is None
    for key in (CONF_WAKEUP_DURATION, CONF_WAKEUP_BRIGHTNESS_START, CONF_WAKEUP_COLOR_TEMP_END):
        assert number_entity_id(hass, entry, key) is None


# --------------------------------------------------------------------------- dialog


async def _add_group(hass: HomeAssistant, entry, wakeup: dict[str, Any]):
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_TYPE_GROUP),
        context={"source": config_entries.SOURCE_USER},
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        form_input({CONF_NAME: "Wohnzimmer", CONF_ENTITIES: [LIGHT], CONF_WAKEUP_SECTION: wakeup}),
    )
    await hass.async_block_till_done()
    return result


async def test_add_group_with_wakeup(hass: HomeAssistant) -> None:
    set_member(hass, LIGHT, "off")
    entry = await setup_groups(hass)

    result = await _add_group(
        hass,
        entry,
        {
            CONF_WAKEUP_ALARM_SENSOR: ALARM,
            CONF_WAKEUP_RESTART_JUMP: 15,
            CONF_WAKEUP_PERSON: PERSON,
            CONF_WAKEUP_DURATION: 20,
            CONF_WAKEUP_BRIGHTNESS_START: 5,
            CONF_WAKEUP_BRIGHTNESS_END: 80,
            CONF_WAKEUP_COLOR_TEMP_START: 2000,
            CONF_WAKEUP_COLOR_TEMP_END: 5000,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert group_data(entry) == {
        CONF_ENTITIES: [LIGHT],
        CONF_WAKEUP_ALARM_SENSOR: ALARM,
        CONF_WAKEUP_RESTART_JUMP: 15,
        CONF_WAKEUP_PERSON: PERSON,
        CONF_WAKEUP_DURATION: 20,
        CONF_WAKEUP_BRIGHTNESS_START: 5,
        CONF_WAKEUP_BRIGHTNESS_END: 80,
        # Limited to the range of the light (2200–6500 K)
        CONF_WAKEUP_COLOR_TEMP_START: 2200,
        CONF_WAKEUP_COLOR_TEMP_END: 5000,
    }
    assert group_settings(entry).wakeup is not None
    assert ATTR_WAKEUP_ACTIVE in hass.states.get(WRAPPER_ID).attributes


async def test_add_group_wakeup_dropped_without_sensor(hass: HomeAssistant) -> None:
    set_member(hass, LIGHT, "off")
    entry = await setup_groups(hass)

    # The form always sends the section with its start values
    result = await _add_group(
        hass,
        entry,
        {
            CONF_WAKEUP_RESTART_JUMP: 0,
            CONF_WAKEUP_DURATION: 30,
            CONF_WAKEUP_BRIGHTNESS_START: 1,
            CONF_WAKEUP_BRIGHTNESS_END: 100,
            CONF_WAKEUP_COLOR_TEMP_START: 2200,
            CONF_WAKEUP_COLOR_TEMP_END: 4000,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert group_data(entry) == {CONF_ENTITIES: [LIGHT]}
    assert ATTR_WAKEUP_ACTIVE not in hass.states.get(WRAPPER_ID).attributes


async def test_add_group_wakeup_person_needs_sensor(hass: HomeAssistant) -> None:
    set_member(hass, LIGHT, "off")
    entry = await setup_groups(hass)

    result = await _add_group(hass, entry, {CONF_WAKEUP_PERSON: PERSON})
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "wakeup_sensor_required"}


async def test_reconfigure_prefills_wakeup(hass: HomeAssistant, clock) -> None:
    entry, _alarm = await _setup(hass, clock, **{CONF_WAKEUP_RESTART_JUMP: 10})

    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_TYPE_GROUP),
        context={"source": config_entries.SOURCE_RECONFIGURE, "subentry_id": group_id(entry)},
    )
    suggested = suggested_values(result)
    assert suggested[CONF_WAKEUP_ALARM_SENSOR] == ALARM
    assert suggested[CONF_WAKEUP_RESTART_JUMP] == 10
    assert suggested[CONF_WAKEUP_DURATION] == 30
    assert CONF_WAKEUP_PERSON not in suggested

    # Removing the sensor removes the wake-up light (reload)
    await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        form_input({CONF_NAME: "Wohnzimmer", CONF_ENTITIES: [LIGHT], CONF_WAKEUP_SECTION: {}}),
    )
    await hass.async_block_till_done()
    assert group_data(entry) == {CONF_ENTITIES: [LIGHT]}
    assert group_settings(entry).wakeup is None


async def test_reconfigure_keeps_paused_wakeup(hass: HomeAssistant, clock) -> None:
    entry, _alarm = await _setup(hass, clock, **{CONF_WAKEUP_ENABLED: False})

    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_TYPE_GROUP),
        context={"source": config_entries.SOURCE_RECONFIGURE, "subentry_id": group_id(entry)},
    )
    await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        form_input({
            CONF_NAME: "Wohnzimmer",
            CONF_ENTITIES: [LIGHT],
            CONF_WAKEUP_SECTION: {CONF_WAKEUP_ALARM_SENSOR: ALARM, CONF_WAKEUP_DURATION: 20},
        }),
    )
    await hass.async_block_till_done()
    assert group_data(entry)[CONF_WAKEUP_ENABLED] is False
    assert group_data(entry)[CONF_WAKEUP_DURATION] == 20

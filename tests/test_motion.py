"""Tests for the motion control of a light group."""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from unittest.mock import patch

from homeassistant import config_entries
from homeassistant.components.light import DOMAIN as LIGHT_DOMAIN
from homeassistant.components.number import DOMAIN as NUMBER_DOMAIN
from homeassistant.components.switch import DOMAIN as SWITCH_DOMAIN
from homeassistant.config_entries import ConfigEntryState, ConfigSubentryData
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
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant.common import (
    MockConfigEntry,
    async_fire_time_changed,
    mock_restore_cache,
)

from custom_components.light_wrapper import motion as motion_module
from custom_components.light_wrapper.const import (
    CONF_COVER_MIN_POSITION,
    CONF_COVERS,
    CONF_DEFAULT_BRIGHTNESS,
    CONF_ENTRY_TYPE,
    CONF_ILLUMINANCE_ON,
    CONF_ILLUMINANCE_SENSOR,
    CONF_MOTION_ENABLED,
    CONF_MOTION_OFF_DELAY,
    CONF_MOTION_SECTION,
    CONF_MOTION_SENSORS,
    CONF_OUTDOOR_OFF,
    CONF_OUTDOOR_ON,
    CONF_OUTDOOR_SENSOR,
    DOMAIN,
    ENTRY_TYPE_GLOBAL,
    ENTRY_TYPE_GROUPS,
    LEGACY_ILLUMINANCE_IN_ROOM,
    LEGACY_ILLUMINANCE_OFF,
    SUBENTRY_TYPE_GROUP,
)
from custom_components.light_wrapper.motion import ATTR_TURNED_ON_BY_MOTION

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
MOTION = "binary_sensor.bewegung"
PRESENCE = "binary_sensor.praesenz"
LUX = "sensor.helligkeit"
OUTDOOR = "sensor.helligkeit_aussen"
COVER = "cover.rollo"


def _services(member_calls) -> list[tuple[str, dict[str, Any]]]:
    """Services sent to the members, in order."""
    return [(call.args[1], dict(call.args[3])) for call in member_calls.call_args_list]


async def _set(hass: HomeAssistant, entity_id: str, state: str) -> None:
    hass.states.async_set(entity_id, state)
    await hass.async_block_till_done()


async def _set_light(hass: HomeAssistant, state: str) -> None:
    """Simulate the member reacting to a command."""
    set_member(hass, LIGHT, state)
    await hass.async_block_till_done()


async def _wait(hass: HomeAssistant, seconds: float) -> None:
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=seconds))
    await hass.async_block_till_done()


async def _setup(hass: HomeAssistant, **data: Any):
    set_member(hass, LIGHT, "off")
    hass.states.async_set(MOTION, STATE_OFF)
    return await setup_wrapper(
        hass,
        [LIGHT],
        **{CONF_MOTION_SENSORS: [MOTION], CONF_MOTION_OFF_DELAY: 60, **data},
    )


# --------------------------------------------------------------------------- on/off


async def test_motion_turns_on_and_off_after_delay(hass: HomeAssistant, member_calls) -> None:
    await _setup(hass, **{CONF_DEFAULT_BRIGHTNESS: 70})

    await _set(hass, MOTION, STATE_ON)
    # Turned on through the group light, so its defaults apply
    assert _services(member_calls) == [(SERVICE_TURN_ON, {"brightness_pct": 70})]
    await _set_light(hass, "on")
    assert hass.states.get(WRAPPER_ID).attributes[ATTR_TURNED_ON_BY_MOTION] is True

    member_calls.reset_mock()
    await _set(hass, MOTION, STATE_OFF)
    await _wait(hass, 30)
    assert _services(member_calls) == []

    # New motion cancels the delay
    await _set(hass, MOTION, STATE_ON)
    await _set(hass, MOTION, STATE_OFF)
    await _wait(hass, 50)
    assert _services(member_calls) == []

    await _wait(hass, 61)
    assert _services(member_calls) == [(SERVICE_TURN_OFF, {})]
    await _set_light(hass, "off")
    assert hass.states.get(WRAPPER_ID).attributes[ATTR_TURNED_ON_BY_MOTION] is False


async def test_any_sensor_counts_as_motion(hass: HomeAssistant, member_calls) -> None:
    hass.states.async_set(PRESENCE, STATE_OFF)
    await _setup(hass, **{CONF_MOTION_SENSORS: [MOTION, PRESENCE]})

    await _set(hass, PRESENCE, STATE_ON)
    await _set_light(hass, "on")
    await _set(hass, MOTION, STATE_ON)
    await _set(hass, MOTION, STATE_OFF)
    member_calls.reset_mock()

    # The presence sensor still reports presence
    await _wait(hass, 120)
    assert _services(member_calls) == []

    await _set(hass, PRESENCE, STATE_OFF)
    await _wait(hass, 61)
    assert _services(member_calls) == [(SERVICE_TURN_OFF, {})]


async def test_manual_on_is_not_turned_off(hass: HomeAssistant, member_calls) -> None:
    await _setup(hass)

    await _set_light(hass, "on")  # e.g. a wall switch
    await _set(hass, MOTION, STATE_ON)
    await _set(hass, MOTION, STATE_OFF)
    await _wait(hass, 120)
    assert _services(member_calls) == []


async def test_manual_off_during_motion_stays_off(hass: HomeAssistant, member_calls) -> None:
    await _setup(hass)

    await _set(hass, MOTION, STATE_ON)
    await _set_light(hass, "on")
    member_calls.reset_mock()

    # The user turns the group off while there is still motion
    await hass.services.async_call(
        LIGHT_DOMAIN, SERVICE_TURN_OFF, {ATTR_ENTITY_ID: WRAPPER_ID}, blocking=True
    )
    await _set_light(hass, "off")
    member_calls.reset_mock()

    # Still motion (e.g. a presence sensor that changes attributes): stays off
    hass.states.async_set(MOTION, STATE_ON, {"changed": True})
    await hass.async_block_till_done()
    assert _services(member_calls) == []

    # After the motion ended, new motion turns it on again
    await _set(hass, MOTION, STATE_OFF)
    await _set(hass, MOTION, STATE_ON)
    assert _services(member_calls) == [(SERVICE_TURN_ON, {})]


async def test_auto_off_does_not_block(hass: HomeAssistant, member_calls) -> None:
    await _setup(hass)

    await _set(hass, MOTION, STATE_ON)
    await _set_light(hass, "on")
    await _set(hass, MOTION, STATE_OFF)
    await _wait(hass, 61)
    await _set_light(hass, "off")
    member_calls.reset_mock()

    await _set(hass, MOTION, STATE_ON)
    assert _services(member_calls) == [(SERVICE_TURN_ON, {})]


async def test_motion_at_startup_turns_on(hass: HomeAssistant, member_calls) -> None:
    set_member(hass, LIGHT, "off")
    hass.states.async_set(MOTION, STATE_ON)
    await setup_wrapper(hass, [LIGHT], **{CONF_MOTION_SENSORS: [MOTION]})
    assert _services(member_calls) == [(SERVICE_TURN_ON, {})]


async def test_restores_turned_on_by_motion(hass: HomeAssistant, member_calls) -> None:
    mock_restore_cache(
        hass, [State(WRAPPER_ID, STATE_ON, {ATTR_TURNED_ON_BY_MOTION: True})]
    )
    set_member(hass, LIGHT, "on")
    hass.states.async_set(MOTION, STATE_OFF)
    await setup_wrapper(
        hass, [LIGHT], **{CONF_MOTION_SENSORS: [MOTION], CONF_MOTION_OFF_DELAY: 60}
    )
    assert hass.states.get(WRAPPER_ID).attributes[ATTR_TURNED_ON_BY_MOTION] is True

    await _wait(hass, 61)
    assert _services(member_calls) == [(SERVICE_TURN_OFF, {})]


# --------------------------------------------------------------------------- illuminance

OUTDOOR_SETTINGS = {
    CONF_OUTDOOR_SENSOR: OUTDOOR,
    CONF_OUTDOOR_ON: 500,
    CONF_OUTDOOR_OFF: 1500,
}


async def test_too_bright_in_room_does_not_turn_on(hass: HomeAssistant, member_calls) -> None:
    hass.states.async_set(LUX, "80")
    await _setup(hass, **{CONF_ILLUMINANCE_SENSOR: LUX, CONF_ILLUMINANCE_ON: 30})

    await _set(hass, MOTION, STATE_ON)
    assert _services(member_calls) == []

    # Gets dark while there is still motion
    await _set(hass, LUX, "20")
    assert _services(member_calls) == [(SERVICE_TURN_ON, {})]


async def test_unknown_illuminance_counts_as_dark(hass: HomeAssistant, member_calls) -> None:
    hass.states.async_set(LUX, "unavailable")
    hass.states.async_set(OUTDOOR, "unknown")
    await _setup(
        hass, **{CONF_ILLUMINANCE_SENSOR: LUX, CONF_ILLUMINANCE_ON: 30, **OUTDOOR_SETTINGS}
    )

    await _set(hass, MOTION, STATE_ON)
    assert _services(member_calls) == [(SERVICE_TURN_ON, {})]


async def test_sensor_in_room_does_not_turn_off(hass: HomeAssistant, member_calls) -> None:
    hass.states.async_set(LUX, "10")
    await _setup(hass, **{CONF_ILLUMINANCE_SENSOR: LUX, CONF_ILLUMINANCE_ON: 30})

    await _set(hass, MOTION, STATE_ON)
    await _set_light(hass, "on")
    member_calls.reset_mock()

    # The sensor sees the group's own light
    await _set(hass, LUX, "5000")
    assert _services(member_calls) == []


async def test_sensor_in_room_uses_value_before_on(hass: HomeAssistant, member_calls) -> None:
    hass.states.async_set(LUX, "10")
    await _setup(hass, **{CONF_ILLUMINANCE_SENSOR: LUX, CONF_ILLUMINANCE_ON: 30})

    await _set(hass, MOTION, STATE_ON)
    await _set_light(hass, "on")
    await _set(hass, LUX, "200")  # own light
    await _set(hass, MOTION, STATE_OFF)
    await _wait(hass, 61)
    await _set_light(hass, "off")
    member_calls.reset_mock()

    # The sensor has not updated yet: the value before turning on applies
    await _set(hass, MOTION, STATE_ON)
    assert _services(member_calls) == [(SERVICE_TURN_ON, {})]
    await _set_light(hass, "on")
    await _set(hass, MOTION, STATE_OFF)
    await _wait(hass, 61)
    await _set_light(hass, "off")
    member_calls.reset_mock()

    # Long after turning off, the current value applies again
    later = motion_module.time.monotonic() + 120
    with patch.object(motion_module, "_monotonic", return_value=later):
        await _set(hass, MOTION, STATE_ON)
    assert _services(member_calls) == []


async def test_outdoor_sensor_turns_on_and_off(hass: HomeAssistant, member_calls) -> None:
    hass.states.async_set(OUTDOOR, "600")
    await _setup(hass, **OUTDOOR_SETTINGS)

    await _set(hass, MOTION, STATE_ON)
    assert _services(member_calls) == []  # too bright outside

    await _set(hass, OUTDOOR, "100")
    assert _services(member_calls) == [(SERVICE_TURN_ON, {})]
    await _set_light(hass, "on")
    member_calls.reset_mock()

    await _set(hass, OUTDOOR, "1000")  # between the thresholds
    assert _services(member_calls) == []

    await _set(hass, OUTDOOR, "2000")
    assert _services(member_calls) == [(SERVICE_TURN_OFF, {})]
    await _set_light(hass, "off")
    member_calls.reset_mock()

    # Turned off by the motion control: turns on again when it gets dark
    await _set(hass, OUTDOOR, "100")
    assert _services(member_calls) == [(SERVICE_TURN_ON, {})]


async def test_both_sensors_must_be_dark(hass: HomeAssistant, member_calls) -> None:
    hass.states.async_set(LUX, "10")
    hass.states.async_set(OUTDOOR, "800")
    await _setup(
        hass, **{CONF_ILLUMINANCE_SENSOR: LUX, CONF_ILLUMINANCE_ON: 30, **OUTDOOR_SETTINGS}
    )

    await _set(hass, MOTION, STATE_ON)
    assert _services(member_calls) == []  # dark inside, bright outside

    await _set(hass, LUX, "50")
    await _set(hass, OUTDOOR, "100")
    assert _services(member_calls) == []  # dark outside, bright inside

    await _set(hass, LUX, "10")
    assert _services(member_calls) == [(SERVICE_TURN_ON, {})]


async def test_outdoor_sensor_does_not_turn_off_manual_light(
    hass: HomeAssistant, member_calls
) -> None:
    hass.states.async_set(OUTDOOR, "100")
    await _setup(hass, **OUTDOOR_SETTINGS)
    await _set_light(hass, "on")
    await _set(hass, MOTION, STATE_ON)
    await _set(hass, OUTDOOR, "2000")
    assert _services(member_calls) == []


async def test_covers_below_min_position_ignore_outdoor_sensor(
    hass: HomeAssistant, member_calls
) -> None:
    hass.states.async_set(OUTDOOR, "2000")
    hass.states.async_set(COVER, "open", {"current_position": 30})
    await _setup(
        hass, **{**OUTDOOR_SETTINGS, CONF_COVERS: [COVER], CONF_COVER_MIN_POSITION: 50}
    )

    # Bright outside, but the cover is open less than 50 %: counts as dark
    await _set(hass, MOTION, STATE_ON)
    assert _services(member_calls) == [(SERVICE_TURN_ON, {})]
    await _set_light(hass, "on")
    member_calls.reset_mock()

    hass.states.async_set(COVER, "opening", {"current_position": 40})
    await hass.async_block_till_done()
    assert _services(member_calls) == []

    # Open far enough: the outdoor sensor counts again and turns the group off
    hass.states.async_set(COVER, "open", {"current_position": 50})
    await hass.async_block_till_done()
    assert _services(member_calls) == [(SERVICE_TURN_OFF, {})]


async def test_cover_without_position_uses_state(hass: HomeAssistant, member_calls) -> None:
    hass.states.async_set(OUTDOOR, "2000")
    hass.states.async_set(COVER, "closed")
    await _setup(
        hass, **{**OUTDOOR_SETTINGS, CONF_COVERS: [COVER], CONF_COVER_MIN_POSITION: 100}
    )

    await _set(hass, MOTION, STATE_ON)
    assert _services(member_calls) == [(SERVICE_TURN_ON, {})]
    await _set_light(hass, "on")
    member_calls.reset_mock()

    await _set(hass, COVER, "open")  # counts as fully open
    assert _services(member_calls) == [(SERVICE_TURN_OFF, {})]


async def test_cover_min_position_zero(hass: HomeAssistant, member_calls) -> None:
    hass.states.async_set(OUTDOOR, "2000")
    hass.states.async_set(COVER, "closed", {"current_position": 0})
    await _setup(hass, **{**OUTDOOR_SETTINGS, CONF_COVERS: [COVER], CONF_COVER_MIN_POSITION: 0})

    # 0 %: the covers do not matter
    await _set(hass, MOTION, STATE_ON)
    assert _services(member_calls) == []


async def test_unavailable_cover_is_ignored(hass: HomeAssistant, member_calls) -> None:
    hass.states.async_set(OUTDOOR, "2000")
    hass.states.async_set(COVER, "unavailable")
    await _setup(hass, **{**OUTDOOR_SETTINGS, CONF_COVERS: [COVER]})
    await _set(hass, MOTION, STATE_ON)
    assert _services(member_calls) == []


async def test_covers_do_not_affect_sensor_in_room(hass: HomeAssistant, member_calls) -> None:
    hass.states.async_set(LUX, "80")
    hass.states.async_set(OUTDOOR, "100")
    hass.states.async_set(COVER, "closed", {"current_position": 0})
    await _setup(
        hass,
        **{
            CONF_ILLUMINANCE_SENSOR: LUX,
            CONF_ILLUMINANCE_ON: 30,
            **OUTDOOR_SETTINGS,
            CONF_COVERS: [COVER],
        },
    )
    await _set(hass, MOTION, STATE_ON)
    assert _services(member_calls) == []


async def test_number_entities_outdoor(hass: HomeAssistant) -> None:
    hass.states.async_set(OUTDOOR, "100")
    entry = await _setup(
        hass, **{**OUTDOOR_SETTINGS, CONF_COVERS: [COVER], CONF_COVER_MIN_POSITION: 70}
    )
    assert number_entity_id(hass, entry, CONF_ILLUMINANCE_ON) is None
    assert hass.states.get(number_entity_id(hass, entry, CONF_OUTDOOR_ON)).state == "500.0"
    assert hass.states.get(number_entity_id(hass, entry, CONF_OUTDOOR_OFF)).state == "1500.0"
    position_id = number_entity_id(hass, entry, CONF_COVER_MIN_POSITION)
    assert hass.states.get(position_id).state == "70.0"

    await hass.services.async_call(
        NUMBER_DOMAIN, "set_value", {ATTR_ENTITY_ID: position_id, "value": 20}, blocking=True
    )
    await hass.async_block_till_done()
    assert group_data(entry)[CONF_COVER_MIN_POSITION] == 20
    assert group_settings(entry).motion.cover_min_position == 20


# --------------------------------------------------------------------------- migration


async def _setup_legacy(hass: HomeAssistant, data: dict[str, Any]):
    """Load a group stored by 0.17.0, with its number entities already registered."""
    set_member(hass, LIGHT, "off")
    hass.states.async_set(MOTION, STATE_OFF)
    global_entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=ENTRY_TYPE_GLOBAL,
        data={CONF_ENTRY_TYPE: ENTRY_TYPE_GLOBAL},
    )
    groups_entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=ENTRY_TYPE_GROUPS,
        data={CONF_ENTRY_TYPE: ENTRY_TYPE_GROUPS},
        subentries_data=[
            ConfigSubentryData(
                data={CONF_ENTITIES: [LIGHT], CONF_MOTION_SENSORS: [MOTION], **data},
                subentry_type=SUBENTRY_TYPE_GROUP,
                title="Wohnzimmer",
                unique_id=None,
            )
        ],
    )
    global_entry.add_to_hass(hass)
    groups_entry.add_to_hass(hass)
    subentry_id = group_id(groups_entry)
    registry = er.async_get(hass)
    old_ids = {
        key: registry.async_get_or_create(
            "number",
            DOMAIN,
            f"{subentry_id}_{key}",
            config_entry=groups_entry,
            config_subentry_id=subentry_id,
            suggested_object_id=f"wohnzimmer_{key}",
        ).entity_id
        for key in (CONF_ILLUMINANCE_ON, LEGACY_ILLUMINANCE_OFF)
    }
    # Setting up the integration loads both entries
    assert await hass.config_entries.async_setup(global_entry.entry_id)
    await hass.async_block_till_done()
    assert groups_entry.state is ConfigEntryState.LOADED
    return groups_entry, old_ids


async def test_migrates_sensor_outside_the_room(hass: HomeAssistant) -> None:
    entry, old_ids = await _setup_legacy(
        hass,
        {
            CONF_ILLUMINANCE_SENSOR: LUX,
            LEGACY_ILLUMINANCE_IN_ROOM: False,
            CONF_ILLUMINANCE_ON: 25,
            LEGACY_ILLUMINANCE_OFF: 250,
            CONF_COVERS: [COVER],
        },
    )
    assert group_data(entry) == {
        CONF_ENTITIES: [LIGHT],
        CONF_MOTION_SENSORS: [MOTION],
        CONF_OUTDOOR_SENSOR: LUX,
        CONF_OUTDOOR_ON: 25,
        CONF_OUTDOOR_OFF: 250,
        CONF_COVERS: [COVER],
    }
    # The number entities keep their entity IDs
    assert number_entity_id(hass, entry, CONF_OUTDOOR_ON) == old_ids[CONF_ILLUMINANCE_ON]
    assert number_entity_id(hass, entry, CONF_OUTDOOR_OFF) == old_ids[LEGACY_ILLUMINANCE_OFF]
    assert number_entity_id(hass, entry, CONF_ILLUMINANCE_ON) is None
    assert hass.states.get(old_ids[CONF_ILLUMINANCE_ON]).state == "25.0"


async def test_migrates_sensor_in_the_room(hass: HomeAssistant) -> None:
    entry, old_ids = await _setup_legacy(
        hass,
        {
            CONF_ILLUMINANCE_SENSOR: LUX,
            LEGACY_ILLUMINANCE_IN_ROOM: True,
            CONF_ILLUMINANCE_ON: 25,
            LEGACY_ILLUMINANCE_OFF: 250,
        },
    )
    assert group_data(entry) == {
        CONF_ENTITIES: [LIGHT],
        CONF_MOTION_SENSORS: [MOTION],
        CONF_ILLUMINANCE_SENSOR: LUX,
        CONF_ILLUMINANCE_ON: 25,
    }
    assert number_entity_id(hass, entry, CONF_ILLUMINANCE_ON) == old_ids[CONF_ILLUMINANCE_ON]
    assert er.async_get(hass).async_get(old_ids[LEGACY_ILLUMINANCE_OFF]) is None


# --------------------------------------------------------------------------- entities


async def test_switch_pauses_motion_control(hass: HomeAssistant, member_calls) -> None:
    entry = await _setup(hass)
    switch_id = switch_entity_id(hass, entry, CONF_MOTION_ENABLED)
    assert hass.states.get(switch_id).state == STATE_ON
    runtime_before = entry.runtime_data

    await hass.services.async_call(
        SWITCH_DOMAIN, SERVICE_TURN_OFF, {ATTR_ENTITY_ID: switch_id}, blocking=True
    )
    await hass.async_block_till_done()
    assert group_data(entry)[CONF_MOTION_ENABLED] is False
    assert entry.runtime_data is runtime_before  # no reload
    assert hass.states.get(switch_id).state == STATE_OFF

    await _set(hass, MOTION, STATE_ON)
    assert _services(member_calls) == []

    await hass.services.async_call(
        SWITCH_DOMAIN, SERVICE_TURN_ON, {ATTR_ENTITY_ID: switch_id}, blocking=True
    )
    await hass.async_block_till_done()
    assert CONF_MOTION_ENABLED not in group_data(entry)
    # Motion is still there: turns on right away
    assert _services(member_calls) == [(SERVICE_TURN_ON, {})]


async def test_number_entities(hass: HomeAssistant, member_calls) -> None:
    hass.states.async_set(LUX, "10")
    entry = await _setup(hass, **{CONF_ILLUMINANCE_SENSOR: LUX, CONF_ILLUMINANCE_ON: 30})
    delay_id = number_entity_id(hass, entry, CONF_MOTION_OFF_DELAY)
    on_id = number_entity_id(hass, entry, CONF_ILLUMINANCE_ON)
    assert hass.states.get(delay_id).state == "60.0"
    assert hass.states.get(on_id).state == "30.0"
    # Only with an outdoor sensor (and covers)
    assert number_entity_id(hass, entry, CONF_OUTDOOR_ON) is None
    assert number_entity_id(hass, entry, CONF_COVER_MIN_POSITION) is None
    runtime_before = entry.runtime_data

    await hass.services.async_call(
        NUMBER_DOMAIN, "set_value", {ATTR_ENTITY_ID: delay_id, "value": 10}, blocking=True
    )
    await hass.async_block_till_done()
    assert group_data(entry)[CONF_MOTION_OFF_DELAY] == 10
    assert entry.runtime_data is runtime_before
    assert group_settings(entry).motion.off_delay == 10

    await _set(hass, MOTION, STATE_ON)
    await _set_light(hass, "on")
    await _set(hass, MOTION, STATE_OFF)
    member_calls.reset_mock()
    await _wait(hass, 11)
    assert _services(member_calls) == [(SERVICE_TURN_OFF, {})]


async def test_no_motion_entities_without_sensors(hass: HomeAssistant) -> None:
    set_member(hass, LIGHT, "off")
    entry = await setup_wrapper(hass, [LIGHT])
    assert switch_entity_id(hass, entry, CONF_MOTION_ENABLED) is None
    assert number_entity_id(hass, entry, CONF_MOTION_OFF_DELAY) is None
    assert ATTR_TURNED_ON_BY_MOTION not in hass.states.get(WRAPPER_ID).attributes


# --------------------------------------------------------------------------- dialog


async def _add_group(hass: HomeAssistant, entry, motion: dict[str, Any]):
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_TYPE_GROUP),
        context={"source": config_entries.SOURCE_USER},
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        form_input({CONF_NAME: "Wohnzimmer", CONF_ENTITIES: [LIGHT], CONF_MOTION_SECTION: motion}),
    )
    await hass.async_block_till_done()
    return result


async def test_add_group_with_motion(hass: HomeAssistant) -> None:
    set_member(hass, LIGHT, "off")
    hass.states.async_set(MOTION, STATE_OFF)
    entry = await setup_groups(hass)

    result = await _add_group(
        hass,
        entry,
        {
            CONF_MOTION_SENSORS: [MOTION],
            CONF_MOTION_OFF_DELAY: 90,
            CONF_ILLUMINANCE_SENSOR: LUX,
            CONF_ILLUMINANCE_ON: 25,
            CONF_OUTDOOR_SENSOR: OUTDOOR,
            CONF_OUTDOOR_ON: 400,
            CONF_OUTDOOR_OFF: 1200,
            CONF_COVERS: [COVER],
            CONF_COVER_MIN_POSITION: 80,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert group_data(entry) == {
        CONF_ENTITIES: [LIGHT],
        CONF_MOTION_SENSORS: [MOTION],
        CONF_MOTION_OFF_DELAY: 90,
        CONF_ILLUMINANCE_SENSOR: LUX,
        CONF_ILLUMINANCE_ON: 25,
        CONF_OUTDOOR_SENSOR: OUTDOOR,
        CONF_OUTDOOR_ON: 400,
        CONF_OUTDOOR_OFF: 1200,
        CONF_COVERS: [COVER],
        CONF_COVER_MIN_POSITION: 80,
    }
    for key in (CONF_ILLUMINANCE_ON, CONF_OUTDOOR_ON, CONF_OUTDOOR_OFF, CONF_COVER_MIN_POSITION):
        assert number_entity_id(hass, entry, key) is not None


async def test_add_group_motion_defaults_dropped_without_sensors(hass: HomeAssistant) -> None:
    set_member(hass, LIGHT, "off")
    entry = await setup_groups(hass)

    # The form always sends the section with its start values
    result = await _add_group(
        hass,
        entry,
        {
            CONF_MOTION_SENSORS: [],
            CONF_MOTION_OFF_DELAY: 120,
            CONF_ILLUMINANCE_ON: 30,
            CONF_OUTDOOR_ON: 500,
            CONF_OUTDOOR_OFF: 1500,
            CONF_COVERS: [],
            CONF_COVER_MIN_POSITION: 50,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert group_data(entry) == {CONF_ENTITIES: [LIGHT]}


async def test_add_group_motion_errors(hass: HomeAssistant) -> None:
    set_member(hass, LIGHT, "off")
    entry = await setup_groups(hass)

    result = await _add_group(hass, entry, {CONF_OUTDOOR_SENSOR: OUTDOOR})
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "motion_sensor_required"}

    result = await _add_group(
        hass,
        entry,
        {
            CONF_MOTION_SENSORS: [MOTION],
            CONF_OUTDOOR_SENSOR: OUTDOOR,
            CONF_OUTDOOR_ON: 300,
            CONF_OUTDOOR_OFF: 300,
        },
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "illuminance_thresholds"}

    result = await _add_group(
        hass,
        entry,
        {CONF_MOTION_SENSORS: [MOTION], CONF_ILLUMINANCE_SENSOR: LUX, CONF_COVERS: [COVER]},
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "covers_need_outdoor_sensor"}


async def test_reconfigure_keeps_paused_motion_control(hass: HomeAssistant) -> None:
    entry = await _setup(hass, **{CONF_MOTION_ENABLED: False})

    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_TYPE_GROUP),
        context={"source": config_entries.SOURCE_RECONFIGURE, "subentry_id": group_id(entry)},
    )
    suggested = suggested_values(result)
    assert suggested[CONF_MOTION_SENSORS] == [MOTION]
    assert suggested[CONF_MOTION_OFF_DELAY] == 60
    assert suggested[CONF_OUTDOOR_ON] == 500
    assert suggested[CONF_COVER_MIN_POSITION] == 50

    await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        form_input({
            CONF_NAME: "Wohnzimmer",
            CONF_ENTITIES: [LIGHT],
            CONF_MOTION_SECTION: {CONF_MOTION_SENSORS: [MOTION], CONF_MOTION_OFF_DELAY: 30},
        }),
    )
    await hass.async_block_till_done()
    assert group_data(entry)[CONF_MOTION_ENABLED] is False
    assert group_data(entry)[CONF_MOTION_OFF_DELAY] == 30
    assert entry.state is ConfigEntryState.LOADED

    # Removing the sensors removes the motion control and its entities (reload)
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_TYPE_GROUP),
        context={"source": config_entries.SOURCE_RECONFIGURE, "subentry_id": group_id(entry)},
    )
    await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        form_input({CONF_NAME: "Wohnzimmer", CONF_ENTITIES: [LIGHT], CONF_MOTION_SECTION: {}}),
    )
    await hass.async_block_till_done()
    assert group_data(entry) == {CONF_ENTITIES: [LIGHT]}
    assert group_settings(entry).motion is None

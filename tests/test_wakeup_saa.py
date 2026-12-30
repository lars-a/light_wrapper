"""Tests for the wake-up light driven by Sleep as Android."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from homeassistant import config_entries
from homeassistant.const import CONF_ENTITIES, CONF_NAME, STATE_OFF, STATE_ON
from homeassistant.core import HomeAssistant, State
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from pytest_homeassistant.common import MockConfigEntry, async_capture_events, mock_restore_cache

from custom_components.light_wrapper.const import (
    CONF_WAKEUP_ALARM_SENSOR,
    CONF_WAKEUP_BRIGHTNESS_END,
    CONF_WAKEUP_BRIGHTNESS_START,
    CONF_WAKEUP_BRIGHTNESS_WINDOW,
    CONF_WAKEUP_COLOR_TEMP_END,
    CONF_WAKEUP_COLOR_TEMP_START,
    CONF_WAKEUP_DISMISS,
    CONF_WAKEUP_DURATION,
    CONF_WAKEUP_RING_TRANSITION,
    CONF_WAKEUP_SAA_DEVICE,
    CONF_WAKEUP_SECTION,
    CONF_WAKEUP_SNOOZE,
    CONF_WAKEUP_SNOOZE_BRIGHTNESS,
    CONF_WAKEUP_SOURCE,
    DOMAIN,
    EVENT_WAKEUP,
)
from custom_components.light_wrapper.wakeup import ATTR_WAKEUP_ACTIVE
from custom_components.light_wrapper.wakeup_saa import ATTR_WAKEUP_ALARM

from .conftest import (
    WRAPPER_ID,
    added_group,
    form_input,
    group_data,
    group_id,
    number_entity_id,
    set_member,
    setup_wrapper,
    suggested_values,
)
from .test_logbook import _describe
from .test_wakeup import (  # noqa: F401
    LIGHT,
    TRANSITION,
    Clock,
    _advance,
    _calls,
    _run_until,
    clock,
)

NEXT_ALARM = "sensor.phone_next_alarm"
ALARM_CLOCK = "event.phone_alarm_clock"
SMART = "event.phone_smart_wake_up"


def _saa_device(hass: HomeAssistant) -> str:
    """A Sleep as Android device with the entities that are used; returns its ID."""
    saa = MockConfigEntry(domain="sleep_as_android", title="Phone")
    saa.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=saa.entry_id, identifiers={("sleep_as_android", saa.entry_id)}
    )
    registry = er.async_get(hass)
    for entity_id, key in ((NEXT_ALARM, "next_alarm"), (ALARM_CLOCK, "alarm_clock"), (SMART, "smart_wakeup")):
        domain, object_id = entity_id.split(".")
        registry.async_get_or_create(
            domain,
            "sleep_as_android",
            f"{saa.entry_id}_{key}",
            config_entry=saa,
            device_id=device.id,
            suggested_object_id=object_id,
        )
    for entity_id in (ALARM_CLOCK, SMART):
        hass.states.async_set(entity_id, "unknown")
    return device.id


async def _next_alarm(hass: HomeAssistant, alarm: datetime) -> None:
    hass.states.async_set(NEXT_ALARM, alarm.isoformat())
    await hass.async_block_till_done()


async def _event(hass: HomeAssistant, clock: Clock, entity_id: str, event_type: str) -> None:
    # Every event has its own time (two with the same state would look like one)
    clock.now += timedelta(milliseconds=1)
    hass.states.async_set(entity_id, clock.now.isoformat(), {"event_type": event_type})
    await hass.async_block_till_done()


async def _group_state(hass: HomeAssistant, state: str) -> None:
    set_member(hass, LIGHT, state, features=TRANSITION, brightness=50 if state == "on" else None)
    await hass.async_block_till_done()


async def _setup(hass: HomeAssistant, clock: Clock, alarm_in: float = 90, **data: Any):
    """Group with LIGHT; duration 20 min, ramp 0 -> 40 % (smart period) -> 100 %."""
    set_member(hass, LIGHT, "off", features=TRANSITION)
    device_id = _saa_device(hass)
    alarm = clock.now + timedelta(minutes=alarm_in)
    await _next_alarm(hass, alarm)
    entry = await setup_wrapper(
        hass,
        [LIGHT],
        **{
            CONF_WAKEUP_SOURCE: "sleep_as_android",
            CONF_WAKEUP_SAA_DEVICE: device_id,
            CONF_WAKEUP_DURATION: 20,
            CONF_WAKEUP_BRIGHTNESS_START: 1,
            CONF_WAKEUP_BRIGHTNESS_WINDOW: 40,
            CONF_WAKEUP_BRIGHTNESS_END: 100,
            CONF_WAKEUP_COLOR_TEMP_START: 2200,
            CONF_WAKEUP_COLOR_TEMP_END: 4000,
            **data,
        },
    )
    return entry, alarm


def _active(hass: HomeAssistant) -> bool:
    return hass.states.get(WRAPPER_ID).attributes[ATTR_WAKEUP_ACTIVE]


def _last(member_calls) -> tuple[str, dict[str, Any]]:
    service, _entities, data = _calls(member_calls)[-1]
    return service, data


async def _begin(hass: HomeAssistant, clock: Clock, alarm: datetime) -> None:
    """Run into the ramp before the alarm and report the light as on."""
    await _advance(hass, clock, (alarm - clock.now).total_seconds() - 19 * 60)
    await _group_state(hass, "on")


async def test_without_smart_events_like_a_sensor(hass: HomeAssistant, clock, member_calls) -> None:
    _entry, alarm = await _setup(hass, clock)
    await _advance(hass, clock, 69 * 60)
    assert member_calls.call_count == 0

    await _begin(hass, clock, alarm)
    assert _active(hass)
    await _run_until(hass, clock, alarm + timedelta(seconds=30))
    assert _last(member_calls)[1]["brightness"] == 255
    # Lasts until the alarm is over
    assert _active(hass)


async def test_ramp_follows_smart_period(hass: HomeAssistant, clock, member_calls) -> None:
    _entry, alarm = await _setup(hass, clock, alarm_in=90)
    window = alarm - timedelta(minutes=30)
    # 45 minutes before the smart period
    await _advance(hass, clock, (window - timedelta(minutes=45) - clock.now).total_seconds())
    await _event(hass, clock, SMART, "before_smart_period")

    await _advance(hass, clock, 24 * 60)
    assert member_calls.call_count == 0
    await _advance(hass, clock, 61)
    assert _active(hass)
    await _group_state(hass, "on")

    await _run_until(hass, clock, window)
    assert abs(_last(member_calls)[1]["brightness"] - 102) <= 4
    await _run_until(hass, clock, alarm + timedelta(seconds=30))
    assert _last(member_calls)[1]["brightness"] == 255


async def test_alarm_rings_early(hass: HomeAssistant, clock, member_calls) -> None:
    _entry, alarm = await _setup(hass, clock)
    await _begin(hass, clock, alarm)

    # The next alarm sensor moves on right before the ring
    await _next_alarm(hass, alarm + timedelta(days=1))
    await _event(hass, clock, ALARM_CLOCK, "alert_start")
    assert _active(hass)
    await _run_until(hass, clock, clock.now + timedelta(seconds=90))
    service, data = _last(member_calls)
    assert (service, data["brightness"], data["color_temp_kelvin"]) == ("turn_on", 255, 4000)

    # Dismissed: the light stays on
    member_calls.reset_mock()
    await _event(hass, clock, ALARM_CLOCK, "alert_dismiss")
    assert not _active(hass)
    assert member_calls.call_count == 0


async def test_ring_before_the_ramp(hass: HomeAssistant, clock, member_calls) -> None:
    _entry, alarm = await _setup(hass, clock, **{CONF_WAKEUP_RING_TRANSITION: 0})
    await _advance(hass, clock, 60 * 60)
    await _next_alarm(hass, alarm + timedelta(days=1))
    await _event(hass, clock, ALARM_CLOCK, "alert_start")
    assert _last(member_calls)[1]["brightness"] == 255
    await _group_state(hass, "on")
    await _event(hass, clock, ALARM_CLOCK, "alert_dismiss")
    await _group_state(hass, "off")

    # The next day is not affected
    member_calls.reset_mock()
    await _advance(hass, clock, (alarm + timedelta(days=1) - clock.now).total_seconds() - 60)
    assert member_calls.call_count > 0


async def test_ring_ramp_starts_at_once(hass: HomeAssistant, clock, member_calls) -> None:
    _entry, alarm = await _setup(hass, clock)
    await _begin(hass, clock, alarm)
    before = _last(member_calls)[1]["brightness"]

    await _event(hass, clock, ALARM_CLOCK, "alert_start")
    data = _last(member_calls)[1]
    assert data["transition"] == 15
    # A quarter of the way to the end values after the first step
    assert abs(data["brightness"] - (before + (255 - before) / 4)) <= 4


async def test_snooze_keeps_color_temperature(hass: HomeAssistant, clock, member_calls) -> None:
    _entry, alarm = await _setup(
        hass, clock, **{CONF_WAKEUP_SNOOZE: "dim", CONF_WAKEUP_SNOOZE_BRIGHTNESS: 20}
    )
    await _begin(hass, clock, alarm)
    await _event(hass, clock, ALARM_CLOCK, "alert_start")
    kelvin = _last(member_calls)[1]["color_temp_kelvin"]
    assert kelvin < 4000

    await _event(hass, clock, ALARM_CLOCK, "snooze_clicked")
    data = _last(member_calls)[1]
    assert (data["brightness"], data["color_temp_kelvin"]) == (51, kelvin)


async def test_snooze_dims_and_ring_brightens(hass: HomeAssistant, clock, member_calls) -> None:
    _entry, alarm = await _setup(
        hass, clock, **{CONF_WAKEUP_SNOOZE: "dim", CONF_WAKEUP_SNOOZE_BRIGHTNESS: 20}
    )
    await _begin(hass, clock, alarm)
    await _event(hass, clock, ALARM_CLOCK, "alert_start")
    await _run_until(hass, clock, clock.now + timedelta(seconds=90))

    member_calls.reset_mock()
    await _event(hass, clock, ALARM_CLOCK, "snooze_clicked")
    assert _last(member_calls)[1]["brightness"] == 51
    member_calls.reset_mock()
    await _run_until(hass, clock, clock.now + timedelta(minutes=5))
    assert member_calls.call_count == 0

    await _event(hass, clock, ALARM_CLOCK, "alert_start")
    await _run_until(hass, clock, clock.now + timedelta(seconds=90))
    assert _last(member_calls)[1]["brightness"] == 255


async def test_snooze_and_dismiss_turn_off(hass: HomeAssistant, clock, member_calls) -> None:
    _entry, alarm = await _setup(
        hass, clock, **{CONF_WAKEUP_SNOOZE: "off", CONF_WAKEUP_DISMISS: "off"}
    )
    await _begin(hass, clock, alarm)
    await _event(hass, clock, ALARM_CLOCK, "alert_start")

    member_calls.reset_mock()
    await _event(hass, clock, ALARM_CLOCK, "snooze_clicked")
    assert _last(member_calls)[0] == "turn_off"
    await _group_state(hass, "off")
    assert _active(hass)

    # Turned off by the wake-up light itself: the next ring turns it on again
    member_calls.reset_mock()
    await _event(hass, clock, ALARM_CLOCK, "alert_start")
    assert _last(member_calls)[0] == "turn_on"
    await _group_state(hass, "on")

    await _event(hass, clock, ALARM_CLOCK, "alert_dismiss")
    assert _last(member_calls)[0] == "turn_off"
    assert not _active(hass)


async def test_turned_off_by_hand_stays_off(hass: HomeAssistant, clock, member_calls) -> None:
    _entry, alarm = await _setup(hass, clock)
    await _begin(hass, clock, alarm)

    await _group_state(hass, "off")
    assert not _active(hass)
    member_calls.reset_mock()
    await _event(hass, clock, ALARM_CLOCK, "alert_start")
    await _advance(hass, clock, 60)
    await _event(hass, clock, ALARM_CLOCK, "snooze_clicked")
    await _event(hass, clock, ALARM_CLOCK, "alert_start")
    assert member_calls.call_count == 0


async def test_alarm_turned_off_before_ringing(hass: HomeAssistant, clock, member_calls) -> None:
    _entry, alarm = await _setup(hass, clock)
    await _begin(hass, clock, alarm)

    await _next_alarm(hass, alarm + timedelta(days=1))
    await _advance(hass, clock, 21)
    assert not _active(hass)
    member_calls.reset_mock()
    await _run_until(hass, clock, clock.now + timedelta(minutes=2))
    assert member_calls.call_count == 0


async def test_session_times_out(hass: HomeAssistant, clock, member_calls) -> None:
    _entry, alarm = await _setup(hass, clock)
    await _begin(hass, clock, alarm)
    await _run_until(hass, clock, alarm + timedelta(seconds=30))
    await _advance(hass, clock, 61 * 60)
    assert not _active(hass)


async def test_restored_events_are_ignored(hass: HomeAssistant, clock, member_calls) -> None:
    await _setup(hass, clock)
    old = (clock.now - timedelta(hours=1)).isoformat()
    hass.states.async_set(ALARM_CLOCK, old, {"event_type": "alert_start"})
    await hass.async_block_till_done()
    hass.states.async_set(ALARM_CLOCK, "unavailable")
    hass.states.async_set(ALARM_CLOCK, clock.now.isoformat(), {"event_type": "alert_start"})
    await hass.async_block_till_done()
    assert member_calls.call_count == 0


async def test_resumes_after_restart(hass: HomeAssistant, clock, member_calls) -> None:
    # The sensor shows tomorrow already; the restored alarm is the running one
    alarm = clock.now + timedelta(minutes=10)
    mock_restore_cache(
        hass,
        [State(WRAPPER_ID, STATE_ON, {ATTR_WAKEUP_ACTIVE: True, ATTR_WAKEUP_ALARM: alarm.isoformat()})],
    )
    set_member(hass, LIGHT, "on", features=TRANSITION, brightness=50)
    device_id = _saa_device(hass)
    await _next_alarm(hass, alarm + timedelta(days=1))
    await setup_wrapper(
        hass,
        [LIGHT],
        **{CONF_WAKEUP_SOURCE: "sleep_as_android", CONF_WAKEUP_SAA_DEVICE: device_id},
    )
    assert member_calls.call_count == 1
    assert _active(hass)


async def test_entities_and_missing_issue(hass: HomeAssistant, clock, member_calls) -> None:
    entry, _alarm = await _setup(hass, clock)
    assert number_entity_id(hass, entry, CONF_WAKEUP_BRIGHTNESS_WINDOW) is not None
    issue_id = f"missing_entities_{group_id(entry)}"
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is None

    er.async_get(hass).async_remove(SMART)
    hass.states.async_remove(SMART)
    await hass.async_block_till_done()
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is not None


# --------------------------------------------------------------------------- dialog


async def _add_group(hass: HomeAssistant, wakeup: dict[str, Any]):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        form_input({CONF_NAME: "Wohnzimmer", CONF_ENTITIES: [LIGHT], CONF_WAKEUP_SECTION: wakeup}),
    )
    await hass.async_block_till_done()
    return result


async def test_add_group_with_sleep_as_android(hass: HomeAssistant) -> None:
    set_member(hass, LIGHT, "off")
    device_id = _saa_device(hass)

    result = await _add_group(
        hass, {CONF_WAKEUP_SOURCE: "sleep_as_android", CONF_WAKEUP_SAA_DEVICE: device_id}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    data = group_data(added_group(hass))
    assert data[CONF_WAKEUP_SOURCE] == "sleep_as_android"
    assert data[CONF_WAKEUP_SAA_DEVICE] == device_id
    assert data[CONF_WAKEUP_SNOOZE] == "keep"
    assert data[CONF_WAKEUP_DISMISS] == "keep"
    assert CONF_WAKEUP_ALARM_SENSOR not in data


async def test_sleep_as_android_needs_device(hass: HomeAssistant) -> None:
    set_member(hass, LIGHT, "off")

    result = await _add_group(hass, {CONF_WAKEUP_SOURCE: "sleep_as_android"})
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "wakeup_device_required"}


async def test_switching_source_keeps_other_settings(hass: HomeAssistant, clock) -> None:
    entry, _alarm = await _setup(hass, clock)
    device_id = group_data(entry)[CONF_WAKEUP_SAA_DEVICE]

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert suggested_values(result)[CONF_WAKEUP_SOURCE] == "sleep_as_android"
    await hass.config_entries.options.async_configure(
        result["flow_id"],
        form_input({
            CONF_NAME: "Wohnzimmer",
            CONF_ENTITIES: [LIGHT],
            CONF_WAKEUP_SECTION: {
                CONF_WAKEUP_SOURCE: "sensor",
                CONF_WAKEUP_ALARM_SENSOR: "sensor.alarm",
            },
        }),
    )
    await hass.async_block_till_done()
    data = group_data(entry)
    assert CONF_WAKEUP_SOURCE not in data
    assert data[CONF_WAKEUP_ALARM_SENSOR] == "sensor.alarm"
    assert data[CONF_WAKEUP_SAA_DEVICE] == device_id
    assert number_entity_id(hass, entry, CONF_WAKEUP_DURATION) is not None
    assert hass.states.get(WRAPPER_ID).state == STATE_OFF


async def test_activity_names_the_reason(hass: HomeAssistant, clock, member_calls) -> None:
    _entry, alarm = await _setup(hass, clock, **{CONF_WAKEUP_SNOOZE: "off"})
    events = async_capture_events(hass, EVENT_WAKEUP)
    await _begin(hass, clock, alarm)
    await _event(hass, clock, ALARM_CLOCK, "alert_start")
    await _event(hass, clock, ALARM_CLOCK, "snooze_clicked")
    assert [
        (entry["name"], entry["message"]) for entry in (_describe(hass, e) for e in events[1:])
    ] == [
        ("wake-up light: alarm is ringing", "starts"),
        ("wake-up light: snoozing", "turns off"),
    ]

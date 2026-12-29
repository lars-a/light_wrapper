"""Tests for the repair issues about missing entities."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntryDisabler
from homeassistant.const import CONF_ENTITIES
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir

from custom_components.light_wrapper.const import (
    CONF_AREA,
    CONF_MOTION_SENSORS,
    CONF_WAKEUP_ALARM_SENSOR,
    CONF_WAKEUP_PERSON,
    DOMAIN,
)

from .conftest import find_device, group_id, set_member, setup_wrapper

MEMBERS = ["light.decke", "light.stehlampe"]


def _issue(hass: HomeAssistant, subentry_id: str) -> ir.IssueEntry | None:
    return ir.async_get(hass).async_get_issue(DOMAIN, f"missing_entities_{subentry_id}")


def _listed(issue: ir.IssueEntry) -> str:
    return issue.translation_placeholders["entities"]


async def test_no_issue_when_all_exist_or_are_unavailable(hass: HomeAssistant) -> None:
    set_member(hass, "light.decke")
    set_member(hass, "light.stehlampe", "unavailable")
    entry = await setup_wrapper(hass, MEMBERS)

    assert _issue(hass, group_id(entry)) is None


async def test_issue_follows_removed_and_returned_entities(hass: HomeAssistant) -> None:
    set_member(hass, "light.decke")
    set_member(hass, "light.stehlampe")
    entry = await setup_wrapper(hass, MEMBERS)

    hass.states.async_remove("light.stehlampe")
    await hass.async_block_till_done()
    issue = _issue(hass, group_id(entry))
    assert issue is not None
    assert issue.translation_placeholders["group"] == "Wohnzimmer"
    assert _listed(issue) == "- `light.stehlampe`"

    set_member(hass, "light.stehlampe")
    await hass.async_block_till_done()
    assert _issue(hass, group_id(entry)) is None


async def test_sensors_and_person_are_checked(hass: HomeAssistant) -> None:
    set_member(hass, "light.decke")
    entry = await setup_wrapper(
        hass,
        ["light.decke"],
        **{
            CONF_MOTION_SENSORS: ["binary_sensor.flur"],
            CONF_WAKEUP_ALARM_SENSOR: "sensor.wecker",
            CONF_WAKEUP_PERSON: "person.anna",
        },
    )

    listed = _listed(_issue(hass, group_id(entry)))
    assert "binary_sensor.flur" in listed
    assert "sensor.wecker" in listed
    assert "person.anna" in listed
    assert "light.decke" not in listed


async def test_disabled_and_renamed_entities(hass: HomeAssistant) -> None:
    registry = er.async_get(hass)
    for name in ("decke", "stehlampe"):
        registry.async_get_or_create("light", "test", name, suggested_object_id=name)
        set_member(hass, f"light.{name}")
    entry = await setup_wrapper(hass, MEMBERS)
    assert _issue(hass, group_id(entry)) is None

    registry.async_update_entity("light.decke", disabled_by=er.RegistryEntryDisabler.USER)
    await hass.async_block_till_done()
    assert _listed(_issue(hass, group_id(entry))) == "- `light.decke`"

    registry.async_update_entity("light.decke", disabled_by=None)
    await hass.async_block_till_done()
    assert _issue(hass, group_id(entry)) is None

    registry.async_update_entity("light.stehlampe", new_entity_id="light.leselampe")
    hass.states.async_remove("light.stehlampe")
    await hass.async_block_till_done()
    assert _listed(_issue(hass, group_id(entry))) == "- `light.stehlampe`"


async def test_no_issue_for_disabled_group(hass: HomeAssistant) -> None:
    entry = await setup_wrapper(hass, ["light.decke"])
    subentry_id = group_id(entry)
    assert _issue(hass, subentry_id) is not None

    device = find_device(hass, subentry_id)
    dr.async_get(hass).async_update_device(device.id, disabled_by=dr.DeviceEntryDisabler.USER)
    await hass.async_block_till_done()
    assert _issue(hass, subentry_id) is None


async def test_reload_keeps_ignored_issue(hass: HomeAssistant) -> None:
    entry = await setup_wrapper(hass, ["light.decke"])
    subentry_id = group_id(entry)
    ir.async_ignore_issue(hass, DOMAIN, f"missing_entities_{subentry_id}", True)

    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert _issue(hass, subentry_id).dismissed_version is not None


async def test_issue_removed_with_group_or_entry(hass: HomeAssistant) -> None:
    entry = await setup_wrapper(hass, ["light.decke"])
    subentry_id = group_id(entry)

    hass.config_entries.async_remove_subentry(entry, subentry_id)
    await hass.async_block_till_done()
    assert _issue(hass, subentry_id) is None


async def test_issue_removed_when_entry_disabled(hass: HomeAssistant) -> None:
    entry = await setup_wrapper(hass, ["light.decke"])
    subentry_id = group_id(entry)

    await hass.config_entries.async_set_disabled_by(entry.entry_id, ConfigEntryDisabler.USER)
    await hass.async_block_till_done()
    assert _issue(hass, subentry_id) is None


async def test_member_list_setting_is_read_on_change(hass: HomeAssistant) -> None:
    set_member(hass, "light.decke")
    entry = await setup_wrapper(hass, MEMBERS)
    subentry = entry.subentries[group_id(entry)]

    hass.config_entries.async_update_subentry(
        entry, subentry, data={CONF_ENTITIES: ["light.decke"]}
    )
    await hass.async_block_till_done()
    assert _issue(hass, subentry.subentry_id) is None


async def test_issue_names_the_area(hass: HomeAssistant) -> None:
    areas = ar.async_get(hass)
    kitchen = areas.async_create("Kitchen")
    office = areas.async_create("Office")
    entry = await setup_wrapper(hass, ["light.decke"], **{CONF_AREA: kitchen.id})
    subentry_id = group_id(entry)

    def label() -> str:
        return _issue(hass, subentry_id).translation_placeholders["group"]

    assert label() == "Wohnzimmer (Kitchen)"

    device = find_device(hass, subentry_id)
    dr.async_get(hass).async_update_device(device.id, area_id=office.id)
    await hass.async_block_till_done()
    assert label() == "Wohnzimmer (Office)"

    areas.async_update(office.id, name="Study")
    await hass.async_block_till_done()
    assert label() == "Wohnzimmer (Study)"

    dr.async_get(hass).async_update_device(device.id, area_id=None)
    await hass.async_block_till_done()
    assert label() == "Wohnzimmer"


async def test_issue_links_to_the_groups_entry(hass: HomeAssistant) -> None:
    entry = await setup_wrapper(hass, ["light.decke"])

    assert _issue(hass, group_id(entry)).translation_placeholders["link"] == (
        f"/config/integrations/integration/light_wrapper#config_entry={entry.entry_id}"
    )

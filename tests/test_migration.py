"""Tests for splitting the "Light groups" entry of 0.19 into one entry per group."""

from __future__ import annotations

from homeassistant.config_entries import ConfigSubentryData
from homeassistant.const import CONF_ENTITIES
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry

from custom_components.light_wrapper.const import (
    CONF_DEFAULT_BRIGHTNESS,
    CONF_ENTRY_TYPE,
    CONF_HIDE_MEMBERS,
    DOMAIN,
    ENTRY_TYPE_GLOBAL,
    ENTRY_TYPE_GROUPS,
    SUBENTRY_TYPE_GROUP,
)

from .conftest import find_device, group_by_title, group_entries, group_id, set_member


async def test_groups_get_their_own_entry(hass: HomeAssistant) -> None:
    registry = er.async_get(hass)
    registry.async_get_or_create("light", "test", "decke", suggested_object_id="decke")
    set_member(hass, "light.decke")
    global_entry = MockConfigEntry(
        domain=DOMAIN, unique_id=ENTRY_TYPE_GLOBAL, data={CONF_ENTRY_TYPE: ENTRY_TYPE_GLOBAL}
    )
    legacy = MockConfigEntry(
        domain=DOMAIN,
        title="Light groups",
        unique_id=ENTRY_TYPE_GROUPS,
        data={CONF_ENTRY_TYPE: ENTRY_TYPE_GROUPS},
        subentries_data=[
            ConfigSubentryData(
                data={
                    CONF_ENTITIES: ["light.decke"],
                    CONF_DEFAULT_BRIGHTNESS: 40,
                    CONF_HIDE_MEMBERS: True,
                },
                subentry_type=SUBENTRY_TYPE_GROUP,
                title=title,
                unique_id=None,
            )
            for title in ("Kitchen ceiling", "Office ceiling")
        ],
    )
    global_entry.add_to_hass(hass)
    legacy.add_to_hass(hass)
    keys = {subentry.title: key for key, subentry in legacy.subentries.items()}

    # What 0.19 registered for the first group, with changes by the user
    devices = dr.async_get(hass)
    area = ar.async_get(hass).async_create("Kitchen")
    old_device = devices.async_get_or_create(
        config_entry_id=legacy.entry_id,
        config_subentry_id=keys["Kitchen ceiling"],
        identifiers={(DOMAIN, keys["Kitchen ceiling"])},
        name="Kitchen ceiling",
    )
    devices.async_update_device(old_device.id, area_id=area.id, name_by_user="Ceiling")
    old_light = registry.async_get_or_create(
        "light",
        DOMAIN,
        keys["Kitchen ceiling"],
        config_entry=legacy,
        config_subentry_id=keys["Kitchen ceiling"],
        device_id=old_device.id,
        suggested_object_id="my_own_id",
    )

    assert await hass.config_entries.async_setup(global_entry.entry_id)
    await hass.async_block_till_done()

    assert hass.config_entries.async_get_entry(legacy.entry_id) is None
    assert {entry.title for entry in group_entries(hass)} == {"Kitchen ceiling", "Office ceiling"}
    entry = group_by_title(hass, "Kitchen ceiling")
    assert group_id(entry) == keys["Kitchen ceiling"]
    assert entry.options[CONF_DEFAULT_BRIGHTNESS] == 40

    light = registry.async_get(old_light.entity_id)
    assert light.config_entry_id == entry.entry_id
    assert light.config_subentry_id is None
    device = find_device(hass, group_id(entry))
    assert device.id == old_device.id
    assert device.area_id == area.id
    assert device.name_by_user == "Ceiling"
    assert hass.states.get(old_light.entity_id) is not None
    assert registry.async_get("light.decke").hidden_by is er.RegistryEntryHider.INTEGRATION

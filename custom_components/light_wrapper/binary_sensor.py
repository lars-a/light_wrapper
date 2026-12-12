"""Binary sensor platform: shows whether the wake-up light of a group is running."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import LightWrapperConfigEntry
from .entity import device_info


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LightWrapperConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the "Wake-up light active" sensor of each group with an alarm sensor."""
    for subentry_id, data in entry.runtime_data.groups.items():
        if data.wakeup is not None:
            async_add_entities(
                [WakeupActiveBinarySensor(entry, subentry_id)], config_subentry_id=subentry_id
            )


class WakeupActiveBinarySensor(BinarySensorEntity):
    """On while a wake-up is running (from its start until the alarm time)."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_device_class = BinarySensorDeviceClass.RUNNING
    _attr_translation_key = "wakeup_active"
    _attr_icon = "mdi:weather-sunset-up"

    def __init__(self, entry: LightWrapperConfigEntry, subentry_id: str) -> None:
        self._data = entry.runtime_data.groups[subentry_id]
        self._attr_unique_id = f"{subentry_id}_wakeup_active"
        self._attr_device_info = device_info(entry, entry.subentries[subentry_id])

    @property
    def is_on(self) -> bool:
        return self._data.wakeup_active

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._data.async_add_state_listener(self.async_write_ha_state))

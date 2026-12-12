"""Switch platform: apply defaults even if the group is already on, motion control, wake-up light."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import LightWrapperConfigEntry
from .const import (
    CONF_APPLY_WHEN_ON,
    CONF_MOTION_ENABLED,
    DEFAULT_APPLY_WHEN_ON,
    CONF_WAKEUP_ENABLED,
    DEFAULT_MOTION_ENABLED,
    DEFAULT_WAKEUP_ENABLED,
)
from .entity import LightWrapperSettingEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LightWrapperConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the switches of each light group.

    Motion control only with motion sensors, wake-up light only with an alarm sensor.
    """
    for subentry_id, data in entry.runtime_data.groups.items():
        switches: list[LightWrapperSettingEntity] = [ApplyWhenOnSwitch(entry, subentry_id)]
        if data.motion is not None:
            switches.append(MotionEnabledSwitch(entry, subentry_id))
        if data.wakeup is not None:
            switches.append(WakeupEnabledSwitch(entry, subentry_id))
        async_add_entities(switches, config_subentry_id=subentry_id)


class ApplyWhenOnSwitch(LightWrapperSettingEntity, SwitchEntity):
    """On: a turn_on without parameters applies the defaults even if the group is on.

    On by default. The value is only stored in the group's settings when the
    switch is off.
    """

    _option_key = CONF_APPLY_WHEN_ON
    _attr_translation_key = "apply_defaults_when_on"
    _attr_icon = "mdi:lightbulb-auto"

    @property
    def is_on(self) -> bool:
        return self._data.apply_when_on

    async def async_turn_on(self, **kwargs: Any) -> None:
        self._store(None if DEFAULT_APPLY_WHEN_ON else True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        self._store(False if DEFAULT_APPLY_WHEN_ON else None)


class MotionEnabledSwitch(LightWrapperSettingEntity, SwitchEntity):
    """On: the motion control turns the group on and off.

    On by default. The value is only stored in the group's settings when the
    switch is off.
    """

    _option_key = CONF_MOTION_ENABLED
    _attr_translation_key = "motion_enabled"
    _attr_icon = "mdi:motion-sensor"

    @property
    def is_on(self) -> bool:
        return self._data.motion_enabled

    async def async_turn_on(self, **kwargs: Any) -> None:
        self._store(None if DEFAULT_MOTION_ENABLED else True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        self._store(False if DEFAULT_MOTION_ENABLED else None)


class WakeupEnabledSwitch(LightWrapperSettingEntity, SwitchEntity):
    """On: the wake-up light runs before the alarm.

    On by default. The value is only stored in the group's settings when the
    switch is off.
    """

    _option_key = CONF_WAKEUP_ENABLED
    _attr_translation_key = "wakeup_enabled"
    _attr_icon = "mdi:weather-sunset-up"

    @property
    def is_on(self) -> bool:
        return self._data.wakeup is not None and self._data.wakeup.enabled

    async def async_turn_on(self, **kwargs: Any) -> None:
        self._store(None if DEFAULT_WAKEUP_ENABLED else True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        self._store(False if DEFAULT_WAKEUP_ENABLED else None)

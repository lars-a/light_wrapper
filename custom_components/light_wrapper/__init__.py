"""Light Wrapper: combines several lights into one light entity with defaults.

There are two config entries: "Global settings" (its options are the default
transitions for all groups) and "Light groups" (each light group is a subentry).
"""

from __future__ import annotations

from collections.abc import Callable, Hashable, Mapping
from dataclasses import dataclass, field
from functools import partial
import logging
from typing import Any

from homeassistant.config_entries import (
    SOURCE_IMPORT,
    SOURCE_SYSTEM,
    ConfigEntry,
    ConfigEntryState,
    ConfigSubentry,
)
from homeassistant.const import CONF_ENTITIES, Platform
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import (
    area_registry as ar,
    config_validation as cv,
    device_registry as dr,
    entity_registry as er,
)
from homeassistant.helpers.typing import ConfigType

from .capabilities import async_keep_capabilities, async_setup_capabilities
from .missing import async_check_missing, async_delete_missing_issues, async_watch_missing
from .motion import MotionSettings, motion_enabled_from_options, motion_settings_from_options
from .wakeup import WakeupSettings, wakeup_settings_from_options
from .const import (
    CONF_APPLY_WHEN_ON,
    CONF_AREA,
    CONF_ENTRY_TYPE,
    CONF_HIDE_MEMBERS,
    CONF_ILLUMINANCE_ON,
    CONF_ILLUMINANCE_SENSOR,
    CONF_ON_WHEN_ALL_ON,
    CONF_OUTDOOR_OFF,
    CONF_OUTDOOR_ON,
    CONF_OUTDOOR_SENSOR,
    DEFAULT_APPLY_WHEN_ON,
    DEFAULT_ON_WHEN_ALL_ON,
    DEFAULT_KEYS,
    DOMAIN,
    ENTRY_TYPE_GLOBAL,
    IMPORT_OPTIONS,
    IMPORT_TITLE,
    LEGACY_ILLUMINANCE_IN_ROOM,
    LEGACY_ILLUMINANCE_OFF,
    MAX_TRANSITION,
    MIN_TRANSITION,
    SUBENTRY_TYPE_GROUP,
    TRANSITION_KEYS,
    TRANSITION_STEP,
)

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.LIGHT,
    Platform.NUMBER,
    Platform.SWITCH,
]
# The "Global settings" entry only has number entities
GLOBAL_PLATFORMS: list[Platform] = [Platform.NUMBER]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

_LOGGER = logging.getLogger(__name__)


@dataclass
class LightWrapperData:
    """Settings of a light group or the global settings."""

    entities: list[str]
    defaults: dict[str, float]
    apply_when_on: bool = DEFAULT_APPLY_WHEN_ON
    on_when_all_on: bool = DEFAULT_ON_WHEN_ALL_ON
    # Motion control; None if the group has no motion sensors
    motion: MotionSettings | None = None
    motion_enabled: bool = True
    # Wake-up light; None if the group has no alarm sensor
    wakeup: WakeupSettings | None = None
    # A wake-up is running (state, not a setting; set by the wake-up controller)
    wakeup_active: bool = False
    _listeners: list[Callable[[], None]] = field(default_factory=list)
    _state_listeners: list[Callable[[], None]] = field(default_factory=list)

    @callback
    def async_add_listener(self, update_callback: Callable[[], None]) -> Callable[[], None]:
        """Register a callback that is called when the settings change."""
        self._listeners.append(update_callback)

        @callback
        def _remove() -> None:
            if update_callback in self._listeners:
                self._listeners.remove(update_callback)

        return _remove

    @callback
    def async_add_state_listener(
        self, update_callback: Callable[[], None]
    ) -> Callable[[], None]:
        """Register a callback that is called when wakeup_active changes."""
        self._state_listeners.append(update_callback)

        @callback
        def _remove() -> None:
            if update_callback in self._state_listeners:
                self._state_listeners.remove(update_callback)

        return _remove

    @callback
    def async_set_wakeup_active(self, active: bool) -> None:
        """Set whether a wake-up is running and notify the state listeners on a change."""
        if active == self.wakeup_active:
            return
        self.wakeup_active = active
        for update_callback in list(self._state_listeners):
            update_callback()

    @callback
    def async_set_settings(
        self,
        defaults: dict[str, float],
        apply_when_on: bool = DEFAULT_APPLY_WHEN_ON,
        on_when_all_on: bool = DEFAULT_ON_WHEN_ALL_ON,
        motion: MotionSettings | None = None,
        motion_enabled: bool = True,
        wakeup: WakeupSettings | None = None,
    ) -> None:
        """Replace the defaults and the behavior when on, then notify listeners."""
        self.defaults = defaults
        self.apply_when_on = apply_when_on
        self.on_when_all_on = on_when_all_on
        self.motion = motion
        self.motion_enabled = motion_enabled
        self.wakeup = wakeup
        for update_callback in list(self._listeners):
            update_callback()


@dataclass
class LightWrapperRuntime:
    """Runtime data of a config entry.

    Global entry: global_settings holds the settings, groups is empty.
    Groups entry: groups holds one entry per light group, global_settings is unused.
    """

    global_settings: LightWrapperData
    groups: dict[str, LightWrapperData]  # subentry_id -> settings
    structure: Hashable


type LightWrapperConfigEntry = ConfigEntry[LightWrapperRuntime]


def normalize_default(key: str, value: Any) -> float | int:
    """Convert a default value to its stored format.

    Transitions: seconds, rounded to 0.1 s and limited to 0–10 s.
    Everything else: integer.
    """
    if key in TRANSITION_KEYS:
        seconds = round(round(float(value) / TRANSITION_STEP) * TRANSITION_STEP, 1)
        return max(MIN_TRANSITION, min(MAX_TRANSITION, seconds))
    return int(round(value))


def defaults_from_options(options: Mapping[str, Any]) -> dict[str, float]:
    """Take over only the defaults that are set."""
    return {
        key: normalize_default(key, options[key])
        for key in DEFAULT_KEYS
        if options.get(key) is not None
    }


def on_when_all_on_from_options(options: Mapping[str, Any]) -> bool:
    """The "on only when all are on" setting; if it is missing, the default (off) applies."""
    return bool(options.get(CONF_ON_WHEN_ALL_ON, DEFAULT_ON_WHEN_ALL_ON))


def apply_when_on_from_options(options: Mapping[str, Any]) -> bool:
    """The "apply when on" switch; if it is missing, the default (on) applies."""
    return bool(options.get(CONF_APPLY_WHEN_ON, DEFAULT_APPLY_WHEN_ON))


def is_global(entry: ConfigEntry) -> bool:
    """True for the "Global settings" entry."""
    return entry.data.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_GLOBAL


@callback
def global_defaults(hass: HomeAssistant) -> dict[str, float]:
    """Defaults of the loaded "Global settings" entry (empty if there is none)."""
    for entry in hass.config_entries.async_entries(DOMAIN):
        if is_global(entry) and entry.state is ConfigEntryState.LOADED:
            return entry.runtime_data.global_settings.defaults
    return {}


def group_subentries(entry: ConfigEntry) -> dict[str, ConfigSubentry]:
    """All light groups of the entry."""
    return {
        subentry_id: subentry
        for subentry_id, subentry in entry.subentries.items()
        if subentry.subentry_type == SUBENTRY_TYPE_GROUP
    }


def _group_settings(subentry: ConfigSubentry) -> LightWrapperData:
    return LightWrapperData(
        entities=list(subentry.data.get(CONF_ENTITIES, [])),
        defaults=defaults_from_options(subentry.data),
        apply_when_on=apply_when_on_from_options(subentry.data),
        on_when_all_on=on_when_all_on_from_options(subentry.data),
        motion=motion_settings_from_options(subentry.data),
        motion_enabled=motion_enabled_from_options(subentry.data),
        wakeup=wakeup_settings_from_options(subentry.data),
    )


def _members(entry: ConfigEntry, *, hidden_only: bool = False) -> set[str]:
    """Member lights of all groups (only of groups that hide them, if hidden_only)."""
    return {
        entity_id
        for subentry in group_subentries(entry).values()
        if not hidden_only or subentry.data.get(CONF_HIDE_MEMBERS)
        for entity_id in subentry.data.get(CONF_ENTITIES, [])
    }


@callback
def _disabled_groups(hass: HomeAssistant, entry: ConfigEntry) -> set[str]:
    """subentry_ids of the groups whose device is disabled."""
    return {
        identifier
        for device in dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
        if device.disabled_by is not None
        for domain, identifier in device.identifiers
        if domain == DOMAIN
    }


@callback
def _hidden_members(hass: HomeAssistant, entry: ConfigEntry) -> set[str]:
    """Member lights to hide: those of enabled groups that hide their members.

    While a group's device is disabled, its lights are shown again (unless
    another enabled group hides them).
    """
    disabled = _disabled_groups(hass, entry)
    return {
        entity_id
        for subentry_id, subentry in group_subentries(entry).items()
        if subentry.data.get(CONF_HIDE_MEMBERS) and subentry_id not in disabled
        for entity_id in subentry.data.get(CONF_ENTITIES, [])
    }


@callback
def _async_update_hidden_members(
    hass: HomeAssistant, hide: set[str], candidates: set[str]
) -> None:
    """Hide the lights in `hide`, show the other candidates again.

    Only entities hidden by an integration are shown again; lights the user
    hid themselves stay hidden. Lights without a registry entry are skipped.
    """
    registry = er.async_get(hass)
    for entity_id in candidates | hide:
        if (registry_entry := registry.async_get(entity_id)) is None:
            continue
        if entity_id in hide:
            if registry_entry.hidden_by is None:
                _LOGGER.debug("Hiding member %s", entity_id)
                registry.async_update_entity(
                    entity_id, hidden_by=er.RegistryEntryHider.INTEGRATION
                )
        elif registry_entry.hidden_by is er.RegistryEntryHider.INTEGRATION:
            _LOGGER.debug("Showing member %s again", entity_id)
            registry.async_update_entity(entity_id, hidden_by=None)


@callback
def _async_create_group_devices(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Create the devices of new groups in the area chosen when adding them.

    This runs before the entities are added, so Home Assistant already builds
    their entity IDs with the area. Existing devices are left alone: their area
    is managed by the user from then on.
    """
    device_registry = dr.async_get(hass)
    area_registry = ar.async_get(hass)
    # async_get_device is deprecated from 2026.10, its successor is missing in 2025.3
    existing = {
        identifier
        for device in dr.async_entries_for_config_entry(device_registry, entry.entry_id)
        for identifier in device.identifiers
    }
    for subentry_id, subentry in group_subentries(entry).items():
        area_id = subentry.data.get(CONF_AREA)
        if not area_id or area_registry.async_get_area(area_id) is None:
            continue
        if (DOMAIN, subentry_id) in existing:
            continue
        device = device_registry.async_get_or_create(
            config_entry_id=entry.entry_id,
            config_subentry_id=subentry_id,
            identifiers={(DOMAIN, subentry_id)},
            name=subentry.title,
            entry_type=dr.DeviceEntryType.SERVICE,
            manufacturer="Light Wrapper",
            model="Light group",
        )
        device_registry.async_update_device(device.id, area_id=area_id)
        _LOGGER.debug("Created the device of group %s in area %s", subentry.title, area_id)


@callback
def _async_migrate_illuminance(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Convert the single illuminance sensor of 0.17.0 to the indoor/outdoor sensors.

    A sensor marked as "not in the room" becomes the outdoor sensor, with its
    thresholds and number entities (their entity IDs stay). The "in room"
    setting is dropped; a sensor in the room stays the indoor sensor.
    """
    registry = er.async_get(hass)
    for subentry_id, subentry in group_subentries(entry).items():
        data = dict(subentry.data)
        if LEGACY_ILLUMINANCE_IN_ROOM not in data and LEGACY_ILLUMINANCE_OFF not in data:
            continue
        in_room = data.pop(LEGACY_ILLUMINANCE_IN_ROOM, True)
        off = data.pop(LEGACY_ILLUMINANCE_OFF, None)
        if not in_room and data.get(CONF_ILLUMINANCE_SENSOR):
            data[CONF_OUTDOOR_SENSOR] = data.pop(CONF_ILLUMINANCE_SENSOR)
            if (on := data.pop(CONF_ILLUMINANCE_ON, None)) is not None:
                data[CONF_OUTDOOR_ON] = on
            if off is not None:
                data[CONF_OUTDOOR_OFF] = off
            for old_key, new_key in (
                (CONF_ILLUMINANCE_ON, CONF_OUTDOOR_ON),
                (LEGACY_ILLUMINANCE_OFF, CONF_OUTDOOR_OFF),
            ):
                if entity_id := registry.async_get_entity_id(
                    Platform.NUMBER, DOMAIN, f"{subentry_id}_{old_key}"
                ):
                    registry.async_update_entity(
                        entity_id, new_unique_id=f"{subentry_id}_{new_key}"
                    )
                    _LOGGER.debug("Migrated %s to the outdoor sensor", entity_id)
        else:
            # Its number entity is not created anymore
            if entity_id := registry.async_get_entity_id(
                Platform.NUMBER, DOMAIN, f"{subentry_id}_{LEGACY_ILLUMINANCE_OFF}"
            ):
                registry.async_remove(entity_id)
        _LOGGER.debug("Migrated the illuminance settings of group %s", subentry.title)
        hass.config_entries.async_update_subentry(entry, subentry, data=data)


def _structure(entry: ConfigEntry) -> Hashable:
    """Everything that requires a reload when it changes.

    That is: which groups exist, their names and lights, which defaults are
    enabled (the number entities depend on that), which sensors and covers
    the motion control uses (its entities and listeners depend on that) and
    the alarm sensor of the wake-up light.
    Pure value changes are not part of it.
    """
    return (
        frozenset(defaults_from_options(entry.options)),
        tuple(
            (
                subentry_id,
                subentry.title,
                tuple(subentry.data.get(CONF_ENTITIES, [])),
                frozenset(defaults_from_options(subentry.data)),
                (motion.structure() if (motion := motion_settings_from_options(subentry.data)) else None),
                (wakeup.structure() if (wakeup := wakeup_settings_from_options(subentry.data)) else None),
            )
            for subentry_id, subentry in group_subentries(entry).items()
        ),
    )


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Replace a global entry created by 0.7.x once.

    Up to 0.7.1 the global entry was created with SOURCE_SYSTEM, for which the UI
    offers no "Delete". The source cannot be changed afterwards, so the entry is
    replaced by a new one (same title and options) created with SOURCE_IMPORT.
    Also loads the remembered capabilities of the member lights.
    """
    await async_setup_capabilities(hass)
    for entry in hass.config_entries.async_entries(DOMAIN):
        if not (is_global(entry) and entry.source == SOURCE_SYSTEM):
            continue
        data = {
            CONF_ENTRY_TYPE: ENTRY_TYPE_GLOBAL,
            IMPORT_TITLE: entry.title,
            IMPORT_OPTIONS: dict(entry.options),
        }
        await hass.config_entries.async_remove(entry.entry_id)
        hass.async_create_task(
            hass.config_entries.flow.async_init(
                DOMAIN, context={"source": SOURCE_IMPORT}, data=data
            )
        )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: LightWrapperConfigEntry) -> bool:
    """Set up the config entry."""
    if not is_global(entry):
        # Before the update listener is registered, so it does not reload
        _async_migrate_illuminance(hass, entry)
    entry.runtime_data = LightWrapperRuntime(
        global_settings=LightWrapperData(entities=[], defaults=defaults_from_options(entry.options)),
        groups={
            subentry_id: _group_settings(subentry)
            for subentry_id, subentry in group_subentries(entry).items()
        },
        structure=_structure(entry),
    )
    if not is_global(entry):
        # Members of disabled groups are candidates so they are shown again
        _async_update_hidden_members(
            hass, _hidden_members(hass, entry), _members(entry, hidden_only=True)
        )
        _async_create_group_devices(hass, entry)
        async_keep_capabilities(hass, _members(entry))
        entry.async_on_unload(
            hass.bus.async_listen(
                dr.EVENT_DEVICE_REGISTRY_UPDATED, _device_listener(hass, entry)
            )
        )
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    await hass.config_entries.async_forward_entry_setups(entry, _platforms(entry))
    if not is_global(entry):
        check = partial(_async_check_missing, hass, entry)
        for unsub in async_watch_missing(hass, entry, check):
            entry.async_on_unload(unsub)
    return True


@callback
def _async_check_missing(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Update the repair issues about missing entities."""
    async_check_missing(hass, entry, _disabled_groups(hass, entry))


def _device_listener(
    hass: HomeAssistant, entry: ConfigEntry
) -> Callable[[Event[dr.EventDeviceRegistryUpdatedData]], None]:
    """Show or hide the members again when a group's device is disabled or enabled."""

    @callback
    def _changed(event: Event[dr.EventDeviceRegistryUpdatedData]) -> None:
        if event.data["action"] != "update" or "disabled_by" not in event.data["changes"]:
            return
        # DeviceEntry.config_entries is deprecated, config_entry_id is missing in 2025.3
        registry = dr.async_get(hass)
        if not any(
            device.id == event.data["device_id"]
            for device in dr.async_entries_for_config_entry(registry, entry.entry_id)
        ):
            return
        _LOGGER.debug(
            "Device %s was %s",
            event.data["device_id"],
            "enabled" if event.data["changes"]["disabled_by"] else "disabled",
        )
        _async_update_hidden_members(
            hass, _hidden_members(hass, entry), _members(entry, hidden_only=True)
        )
        _async_check_missing(hass, entry)

    return _changed


async def _async_update_listener(hass: HomeAssistant, entry: LightWrapperConfigEntry) -> None:
    """React to changed settings.

    If only values change (e.g. via the number entities or the "apply when on"
    switch), nothing is reloaded, so the light entities do not disappear briefly.
    If a group is added, removed or renamed, its lights change, a default is
    enabled or disabled, or the sensors or covers of the motion control change,
    the entry is reloaded.
    """
    runtime = entry.runtime_data
    if not is_global(entry):
        # Lights that left a group (or whose group was removed) are candidates too
        previous = {eid for group in runtime.groups.values() for eid in group.entities}
        _async_update_hidden_members(
            hass, _hidden_members(hass, entry), previous | _members(entry)
        )

    if _structure(entry) != runtime.structure:
        _LOGGER.debug("%s: groups, lights, enabled defaults motion sensors or alarm sensor changed, reloading", entry.title)
        await hass.config_entries.async_reload(entry.entry_id)
        return
    _LOGGER.debug("%s: settings changed, applying without a reload", entry.title)

    runtime.global_settings.async_set_settings(
        defaults_from_options(entry.options), DEFAULT_APPLY_WHEN_ON
    )
    for subentry_id, subentry in group_subentries(entry).items():
        runtime.groups[subentry_id].async_set_settings(
            defaults_from_options(subentry.data),
            apply_when_on_from_options(subentry.data),
            on_when_all_on_from_options(subentry.data),
            motion_settings_from_options(subentry.data),
            motion_enabled_from_options(subentry.data),
            wakeup_settings_from_options(subentry.data),
        )
    if not is_global(entry):
        # E.g. the person of the wake-up light changes without a reload
        _async_check_missing(hass, entry)


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Show the member lights again when the groups entry is deleted."""
    if not is_global(entry):
        async_delete_missing_issues(hass)
        _async_update_hidden_members(hass, set(), _members(entry))


async def async_unload_entry(hass: HomeAssistant, entry: LightWrapperConfigEntry) -> bool:
    """Unload the config entry."""
    # Not on a reload, which would forget that the user ignored an issue
    if not is_global(entry) and entry.disabled_by is not None:
        async_delete_missing_issues(hass)
    return await hass.config_entries.async_unload_platforms(entry, _platforms(entry))


def _platforms(entry: ConfigEntry) -> list[Platform]:
    return GLOBAL_PLATFORMS if is_global(entry) else PLATFORMS

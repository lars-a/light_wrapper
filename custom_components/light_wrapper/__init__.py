"""Light Wrapper: combines several lights into one light entity with defaults.

There is one config entry per light group and one "Global settings" entry (its
options are the default transitions for all groups). Up to 0.19 the groups were
subentries of a "Light groups" entry, which is split up on the first start.
"""

from __future__ import annotations

from collections.abc import Callable, Hashable, Mapping
from dataclasses import dataclass, field
from functools import partial
import inspect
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
from .missing import async_check_missing, async_delete_missing_issue, async_watch_missing
from .motion import MotionSettings, motion_enabled_from_options, motion_settings_from_options
from .wakeup import WakeupSettings, wakeup_settings_from_options
from .const import (
    CONF_APPLY_WHEN_ON,
    CONF_AREA,
    CONF_ENTRY_TYPE,
    CONF_GROUP_ID,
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
    ENTRY_TYPE_GROUP,
    ENTRY_TYPE_GROUPS,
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
    Group entry: groups holds its settings by group_id, global_settings is unused.
    """

    global_settings: LightWrapperData
    groups: dict[str, LightWrapperData]  # group_id -> settings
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


def is_group(entry: ConfigEntry) -> bool:
    """True for the entry of a light group."""
    return entry.data.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_GROUP


def group_id_of(entry: ConfigEntry) -> str:
    """Key of a group for unique_ids and the device identifier."""
    return entry.data.get(CONF_GROUP_ID, entry.entry_id)


@callback
def group_entries(hass: HomeAssistant) -> list[ConfigEntry]:
    """The entries of all light groups."""
    return [entry for entry in hass.config_entries.async_entries(DOMAIN) if is_group(entry)]


def legacy_subentries(entry: ConfigEntry) -> dict[str, ConfigSubentry]:
    """Light groups still stored in a "Light groups" entry (up to 0.19)."""
    return {
        subentry_id: subentry
        for subentry_id, subentry in entry.subentries.items()
        if subentry.subentry_type == SUBENTRY_TYPE_GROUP
    }


def _group_settings(options: Mapping[str, Any]) -> LightWrapperData:
    return LightWrapperData(
        entities=list(options.get(CONF_ENTITIES, [])),
        defaults=defaults_from_options(options),
        apply_when_on=apply_when_on_from_options(options),
        on_when_all_on=on_when_all_on_from_options(options),
        motion=motion_settings_from_options(options),
        motion_enabled=motion_enabled_from_options(options),
        wakeup=wakeup_settings_from_options(options),
    )


def _members(entries: list[ConfigEntry], *, hidden_only: bool = False) -> set[str]:
    """Member lights of the groups (only of groups that hide them, if hidden_only)."""
    return {
        entity_id
        for entry in entries
        if not hidden_only or entry.options.get(CONF_HIDE_MEMBERS)
        for entity_id in entry.options.get(CONF_ENTITIES, [])
    }


@callback
def _all_members(hass: HomeAssistant) -> set[str]:
    """Member lights of all groups, also of those not yet split off."""
    return _members(group_entries(hass)) | {
        entity_id
        for entry in hass.config_entries.async_entries(DOMAIN)
        for subentry in legacy_subentries(entry).values()
        for entity_id in subentry.data.get(CONF_ENTITIES, [])
    }


@callback
def _device_disabled(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """True if the group's device is disabled."""
    return any(
        device.disabled_by is not None
        for device in dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    )


@callback
def _group_disabled(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """True if the group's entry or device is disabled."""
    return entry.disabled_by is not None or _device_disabled(hass, entry)


@callback
def _hidden_members(hass: HomeAssistant) -> set[str]:
    """Member lights to hide: those of enabled groups that hide their members.

    While a group is disabled, its lights are shown again (unless another
    enabled group hides them).
    """
    return _members(
        [entry for entry in group_entries(hass) if not _group_disabled(hass, entry)],
        hidden_only=True,
    )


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
def _async_create_group_device(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Create the device of a new group in the area chosen when adding it.

    This runs before the entities are added, so Home Assistant already builds
    their entity IDs with the area. An existing device is left alone: its area
    is managed by the user from then on.
    """
    device_registry = dr.async_get(hass)
    area_id = entry.options.get(CONF_AREA)
    if not area_id or ar.async_get(hass).async_get_area(area_id) is None:
        return
    if dr.async_entries_for_config_entry(device_registry, entry.entry_id):
        return
    device = device_registry.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, group_id_of(entry))},
        name=entry.title,
        entry_type=dr.DeviceEntryType.SERVICE,
        manufacturer="Light Wrapper",
        model="Light group",
    )
    device_registry.async_update_device(device.id, area_id=area_id)
    _LOGGER.debug("Created the device of group %s in area %s", entry.title, area_id)


@callback
def _async_move_device(
    hass: HomeAssistant, device_id: str, old_entry_id: str, subentry_id: str, entry_id: str
) -> None:
    """Move a device from a subentry to another config entry."""
    registry = dr.async_get(hass)
    # A device belongs to a single entry from 2026.10; before, one adds and removes
    if "new_config_entry_id" in inspect.signature(registry.async_update_device).parameters:
        registry.async_update_device(
            device_id, new_config_entry_id=entry_id, new_config_subentry_id=None
        )
        return
    registry.async_update_device(
        device_id,
        add_config_entry_id=entry_id,
        remove_config_entry_id=old_entry_id,
        remove_config_subentry_id=subentry_id,
    )


@callback
def _async_adopt_group(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Take over entities and device of a group from the "Light groups" entry.

    Entity IDs, names, areas and history stay, as the unique_ids do not change.
    """
    group_id = group_id_of(entry)
    for legacy in hass.config_entries.async_entries(DOMAIN):
        if group_id not in legacy_subentries(legacy):
            continue
        _LOGGER.debug("Taking over group %s from %s", entry.title, legacy.title)
        entity_registry = er.async_get(hass)
        # Entities first: moving the device removes entities left behind
        for entity in er.async_entries_for_config_entry(entity_registry, legacy.entry_id):
            if entity.config_subentry_id == group_id:
                entity_registry.async_update_entity(
                    entity.entity_id, config_entry_id=entry.entry_id, config_subentry_id=None
                )
        for device in dr.async_entries_for_config_entry(dr.async_get(hass), legacy.entry_id):
            if (DOMAIN, group_id) in device.identifiers:
                _async_move_device(hass, device.id, legacy.entry_id, group_id, entry.entry_id)
        hass.config_entries.async_remove_subentry(legacy, group_id)
        if not legacy_subentries(legacy):
            _async_remove_legacy(hass, legacy)


@callback
def _async_remove_legacy(hass: HomeAssistant, legacy: ConfigEntry) -> None:
    _LOGGER.debug("Removing the entry %s, all groups have their own entry", legacy.title)
    hass.async_create_task(hass.config_entries.async_remove(legacy.entry_id))


@callback
def _async_split_groups(hass: HomeAssistant, legacy: ConfigEntry) -> None:
    """Create an entry for each group of the "Light groups" entry.

    The new entry takes over entities and device in its setup, so an
    interrupted migration continues on the next start.
    """
    subentries = legacy_subentries(legacy)
    if not subentries:
        _async_remove_legacy(hass, legacy)
    for subentry_id, subentry in subentries.items():
        _LOGGER.debug("Creating an entry for group %s", subentry.title)
        hass.async_create_task(
            hass.config_entries.flow.async_init(
                DOMAIN,
                context={"source": SOURCE_IMPORT},
                data={
                    CONF_ENTRY_TYPE: ENTRY_TYPE_GROUP,
                    CONF_GROUP_ID: subentry_id,
                    IMPORT_TITLE: subentry.title,
                    IMPORT_OPTIONS: dict(subentry.data),
                },
            )
        )


@callback
def _async_migrate_illuminance(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Convert the single illuminance sensor of 0.17.0 to the indoor/outdoor sensors.

    A sensor marked as "not in the room" becomes the outdoor sensor, with its
    thresholds and number entities (their entity IDs stay). The "in room"
    setting is dropped; a sensor in the room stays the indoor sensor.
    """
    registry = er.async_get(hass)
    for subentry_id, subentry in legacy_subentries(entry).items():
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

    That is: a group's name and lights, which defaults are enabled (the number
    entities depend on that), which sensors and covers the motion control uses
    (its entities and listeners depend on that) and the alarm sensor of the
    wake-up light. Pure value changes are not part of it.
    """
    options = entry.options
    if is_global(entry):
        return frozenset(defaults_from_options(options))
    motion = motion_settings_from_options(options)
    wakeup = wakeup_settings_from_options(options)
    return (
        entry.title,
        tuple(options.get(CONF_ENTITIES, [])),
        frozenset(defaults_from_options(options)),
        motion.structure() if motion else None,
        wakeup.structure() if wakeup else None,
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
    if entry.data.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_GROUPS:
        _async_migrate_illuminance(hass, entry)
        _async_split_groups(hass, entry)
        return True
    group = is_group(entry)
    entry.runtime_data = LightWrapperRuntime(
        global_settings=LightWrapperData(entities=[], defaults=defaults_from_options(entry.options)),
        groups={group_id_of(entry): _group_settings(entry.options)} if group else {},
        structure=_structure(entry),
    )
    if group:
        _async_adopt_group(hass, entry)
        # Disabled groups are candidates so their members are shown again
        _async_update_hidden_members(
            hass, _hidden_members(hass), _members(group_entries(hass), hidden_only=True)
        )
        _async_create_group_device(hass, entry)
        async_keep_capabilities(hass, _all_members(hass))
        entry.async_on_unload(
            hass.bus.async_listen(
                dr.EVENT_DEVICE_REGISTRY_UPDATED, _device_listener(hass, entry)
            )
        )
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    await hass.config_entries.async_forward_entry_setups(entry, _platforms(entry))
    if group:
        check = partial(_async_check_missing, hass, entry)
        for unsub in async_watch_missing(hass, entry, check):
            entry.async_on_unload(unsub)
    return True


@callback
def _async_check_missing(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Update the repair issue about missing entities."""
    async_check_missing(
        hass, entry, group_id_of(entry), disabled=_group_disabled(hass, entry)
    )


def _device_listener(
    hass: HomeAssistant, entry: ConfigEntry
) -> Callable[[Event[dr.EventDeviceRegistryUpdatedData]], None]:
    """Show or hide the members again when the group's device is disabled or enabled."""

    @callback
    def _changed(event: Event[dr.EventDeviceRegistryUpdatedData]) -> None:
        if event.data["action"] != "update" or "disabled_by" not in event.data["changes"]:
            return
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
            hass, _hidden_members(hass), _members(group_entries(hass), hidden_only=True)
        )
        _async_check_missing(hass, entry)

    return _changed


async def _async_update_listener(hass: HomeAssistant, entry: LightWrapperConfigEntry) -> None:
    """React to changed settings.

    If only values change (e.g. via the number entities or the "apply when on"
    switch), nothing is reloaded, so the light entities do not disappear briefly.
    If a group is renamed, its lights change, a default is enabled or disabled,
    or the sensors or covers of the motion control change, the entry is reloaded.
    """
    runtime = entry.runtime_data
    if is_group(entry):
        # Lights that left the group are candidates too
        previous = {eid for group in runtime.groups.values() for eid in group.entities}
        _async_update_hidden_members(
            hass, _hidden_members(hass), previous | _members(group_entries(hass))
        )

    if _structure(entry) != runtime.structure:
        _LOGGER.debug("%s: name, lights, enabled defaults, motion sensors or alarm sensor changed, reloading", entry.title)
        await hass.config_entries.async_reload(entry.entry_id)
        return
    _LOGGER.debug("%s: settings changed, applying without a reload", entry.title)

    if is_global(entry):
        runtime.global_settings.async_set_settings(
            defaults_from_options(entry.options), DEFAULT_APPLY_WHEN_ON
        )
        return
    runtime.groups[group_id_of(entry)].async_set_settings(
        defaults_from_options(entry.options),
        apply_when_on_from_options(entry.options),
        on_when_all_on_from_options(entry.options),
        motion_settings_from_options(entry.options),
        motion_enabled_from_options(entry.options),
        wakeup_settings_from_options(entry.options),
    )
    # E.g. the person of the wake-up light changes without a reload
    _async_check_missing(hass, entry)


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Show the member lights again and drop the repair issue of a deleted group."""
    if is_group(entry):
        async_delete_missing_issue(hass, group_id_of(entry))
        _async_update_hidden_members(hass, _hidden_members(hass), _members([entry]))
        return
    # A "Light groups" entry deleted before it was split up
    _async_update_hidden_members(
        hass,
        _hidden_members(hass),
        {
            entity_id
            for subentry in legacy_subentries(entry).values()
            for entity_id in subentry.data.get(CONF_ENTITIES, [])
        },
    )


async def async_unload_entry(hass: HomeAssistant, entry: LightWrapperConfigEntry) -> bool:
    """Unload the config entry."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, _platforms(entry))
    # Not on a reload, which would forget that the user ignored an issue
    if unloaded and is_group(entry) and entry.disabled_by is not None:
        async_delete_missing_issue(hass, group_id_of(entry))
        _async_update_hidden_members(hass, _hidden_members(hass), _members([entry]))
    return unloaded


def _platforms(entry: ConfigEntry) -> list[Platform]:
    if is_global(entry):
        return GLOBAL_PLATFORMS
    return PLATFORMS if is_group(entry) else []

"""Repair issues for configured entities that are gone.

Per light group there is at most one issue listing the configured lights,
sensors, covers and persons that were deleted, renamed or disabled. Entities
that are only unavailable (e.g. a light switched off at the wall) do not count.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ENTITIES, EVENT_STATE_CHANGED
from homeassistant.core import CALLBACK_TYPE, CoreState, Event, HomeAssistant, callback
from homeassistant.helpers import (
    area_registry as ar,
    device_registry as dr,
    entity_registry as er,
    issue_registry as ir,
)
from homeassistant.helpers.start import async_at_started

from .const import DOMAIN, WAKEUP_SOURCE_SAA
from .motion import motion_settings_from_options
from .wakeup import wakeup_settings_from_options
from .wakeup_saa import SAA_ENTITIES, saa_entities

_LOGGER = logging.getLogger(__name__)

ISSUE_PREFIX = "missing_entities_"


def _configured(hass: HomeAssistant, data: Mapping[str, Any]) -> list[str]:
    """All entities a light group uses, without duplicates.

    For Sleep as Android these are the used entities of the selected device; an
    entity the device does not have is listed by its name and counts as missing.
    """
    entities: list[str] = list(data.get(CONF_ENTITIES, []))
    if motion := motion_settings_from_options(data):
        entities += motion.entities
    if wakeup := wakeup_settings_from_options(data):
        if wakeup.source == WAKEUP_SOURCE_SAA:
            assert wakeup.saa_device is not None
            found = saa_entities(hass, wakeup.saa_device)
            entities += [
                found.get(key, f"Sleep as Android: {domain} {key}")
                for key, domain in SAA_ENTITIES.items()
            ]
        else:
            assert wakeup.alarm_sensor is not None
            entities.append(wakeup.alarm_sensor)
        if wakeup.person:
            entities.append(wakeup.person)
    return list(dict.fromkeys(entities))


@callback
def _is_missing(hass: HomeAssistant, entity_id: str) -> bool:
    """Deleted, renamed or disabled (unavailable alone is not missing)."""
    if (registry_entry := er.async_get(hass).async_get(entity_id)) is not None:
        return registry_entry.disabled_by is not None
    # Entities without a unique ID only exist in the state machine
    return hass.states.get(entity_id) is None


@callback
def _group_label(hass: HomeAssistant, entry: ConfigEntry) -> str:
    """Name of the group, with the area of its device if it has one.

    Groups in different areas often have the same name.
    """
    for device in dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id):
        if device.area_id and (area := ar.async_get(hass).async_get_area(device.area_id)):
            return f"{entry.title} ({area.name})"
    return entry.title


@callback
def async_check_missing(
    hass: HomeAssistant, entry: ConfigEntry, group_id: str, *, disabled: bool
) -> None:
    """Create, update or delete the issue of a group.

    Does nothing while Home Assistant is starting, as entities still appear.
    Disabled groups have no issue.
    """
    if hass.state is not CoreState.running:
        return
    missing = [e for e in _configured(hass, entry.options) if _is_missing(hass, e)]
    if disabled or not missing:
        async_delete_missing_issue(hass, group_id)
        return
    issue_id = f"{ISSUE_PREFIX}{group_id}"
    placeholders = {
        "group": _group_label(hass, entry),
        "entities": "\n".join(f"- `{entity_id}`" for entity_id in missing),
        # Highlights the group's entry on the integration's page
        "link": f"/config/integrations/integration/{DOMAIN}#config_entry={entry.entry_id}",
    }
    previous = ir.async_get(hass).async_get_issue(DOMAIN, issue_id)
    if previous is None or previous.translation_placeholders != placeholders:
        _LOGGER.debug("Group %s: missing entities %s", entry.title, missing)
    ir.async_create_issue(
        hass,
        DOMAIN,
        issue_id,
        is_fixable=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key="missing_entities",
        translation_placeholders=placeholders,
    )


@callback
def async_delete_missing_issue(hass: HomeAssistant, group_id: str) -> None:
    """Delete the issue of a group, if there is one."""
    issue_id = f"{ISSUE_PREFIX}{group_id}"
    if ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is None:
        return
    _LOGGER.debug("Removing the repair issue %s", issue_id)
    ir.async_delete_issue(hass, DOMAIN, issue_id)


@callback
def async_watch_missing(
    hass: HomeAssistant, entry: ConfigEntry, check: Callable[[], None]
) -> list[CALLBACK_TYPE]:
    """Call `check` once started and when a configured entity appears or goes.

    Also when an area or the area of a device changes, as the issues name it.

    The configured entities are read on every event, so changes that do not
    reload the entry are covered too. Returns the callbacks to stop watching.
    """

    @callback
    def _is_configured(*entity_ids: str | None) -> bool:
        configured = _configured(hass, entry.options)
        return any(entity_id in configured for entity_id in entity_ids)

    @callback
    def _state_filter(data: Mapping[str, Any]) -> bool:
        if data["old_state"] is not None and data["new_state"] is not None:
            return False
        return _is_configured(data["entity_id"])

    @callback
    def _registry_filter(data: Mapping[str, Any]) -> bool:
        wakeup = wakeup_settings_from_options(entry.options)
        # A removed entity is not resolved from the device anymore
        if wakeup and wakeup.saa_device and data["entity_id"].startswith(("event.", "sensor.")):
            return True
        return _is_configured(data["entity_id"], data.get("old_entity_id"))

    @callback
    def _area_filter(data: Mapping[str, Any]) -> bool:
        return data["action"] == "update" and "area_id" in data["changes"]

    @callback
    def _changed(_event: Event[Any]) -> None:
        check()

    @callback
    def _started(_hass: HomeAssistant) -> None:
        check()

    return [
        hass.bus.async_listen(EVENT_STATE_CHANGED, _changed, event_filter=_state_filter),
        hass.bus.async_listen(
            er.EVENT_ENTITY_REGISTRY_UPDATED, _changed, event_filter=_registry_filter
        ),
        hass.bus.async_listen(
            dr.EVENT_DEVICE_REGISTRY_UPDATED, _changed, event_filter=_area_filter
        ),
        hass.bus.async_listen(ar.EVENT_AREA_REGISTRY_UPDATED, _changed),
        async_at_started(hass, _started),
    ]

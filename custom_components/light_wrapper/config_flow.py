"""Config, options and subentry flows for Light Wrapper."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import voluptuous as vol

from homeassistant.components.light import DOMAIN as LIGHT_DOMAIN
from homeassistant.config_entries import (
    SOURCE_IMPORT,
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.const import CONF_ENTITIES, CONF_NAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import section
from homeassistant.helpers import entity_registry as er, selector

from . import (
    apply_when_on_from_options,
    is_global,
    normalize_default,
    on_when_all_on_from_options,
)
from .const import (
    CONF_APPLY_WHEN_ON,
    CONF_AREA,
    CONF_COVERS,
    CONF_DEFAULTS_SECTION,
    CONF_COVER_MIN_POSITION,
    CONF_ILLUMINANCE_ON,
    CONF_ILLUMINANCE_SENSOR,
    CONF_LIGHTS_SECTION,
    CONF_MOTION_ENABLED,
    CONF_MOTION_OFF_DELAY,
    CONF_MOTION_SECTION,
    CONF_MOTION_SENSORS,
    CONF_OUTDOOR_OFF,
    CONF_OUTDOOR_ON,
    CONF_OUTDOOR_SENSOR,
    FALLBACK_COVER_MIN_POSITION,
    FALLBACK_ILLUMINANCE_ON,
    FALLBACK_OUTDOOR_OFF,
    FALLBACK_OUTDOOR_ON,
    MAX_COVER_POSITION,
    MIN_COVER_POSITION,
    FALLBACK_MOTION_OFF_DELAY,
    MAX_ILLUMINANCE,
    MAX_MOTION_OFF_DELAY,
    MIN_ILLUMINANCE,
    MIN_MOTION_OFF_DELAY,
    MOTION_DEVICE_CLASSES,
    CONF_HIDE_MEMBERS,
    CONF_ON_WHEN_ALL_ON,
    ICON_KEYS,
    CONF_DEFAULT_BRIGHTNESS,
    CONF_DEFAULT_COLOR_TEMP,
    CONF_DEFAULT_TRANSITION_OFF,
    CONF_DEFAULT_TRANSITION_ON,
    CONF_ENTRY_TYPE,
    DEFAULT_ICON,
    DOMAIN,
    ENTRY_TITLES,
    ENTRY_TYPE_GROUPS,
    ENTRY_TYPES,
    IMPORT_OPTIONS,
    IMPORT_TITLE,
    FALLBACK_BRIGHTNESS_PCT,
    FALLBACK_COLOR_TEMP_KELVIN,
    FALLBACK_TRANSITION,
    MAX_BRIGHTNESS_PCT,
    MAX_COLOR_TEMP_KELVIN,
    MAX_TRANSITION,
    MIN_BRIGHTNESS_PCT,
    MIN_COLOR_TEMP_KELVIN,
    MIN_TRANSITION,
    SUBENTRY_TYPE_GROUP,
    TRANSITION_STEP,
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
    FALLBACK_WAKEUP_BRIGHTNESS_END,
    FALLBACK_WAKEUP_BRIGHTNESS_START,
    FALLBACK_WAKEUP_COLOR_TEMP_END,
    FALLBACK_WAKEUP_COLOR_TEMP_START,
    FALLBACK_WAKEUP_DURATION,
    MAX_WAKEUP_DURATION,
    MAX_WAKEUP_RESTART_JUMP,
    MIN_WAKEUP_DURATION,
    MIN_WAKEUP_RESTART_JUMP,
    WAKEUP_PERSON_DOMAINS,
)
from .entity import clamp, color_temp_range

# Toggles that decide whether a default is used (they are not stored)
CONF_USE_DEFAULT_BRIGHTNESS = "use_default_brightness"
CONF_USE_DEFAULT_COLOR_TEMP = "use_default_color_temp"
CONF_USE_DEFAULT_TRANSITION_ON = "use_default_transition_on"
CONF_USE_DEFAULT_TRANSITION_OFF = "use_default_transition_off"

# Toggle -> value, with the slider's start value while nothing is stored yet
_TRANSITION_TOGGLES: dict[str, tuple[str, float]] = {
    CONF_USE_DEFAULT_TRANSITION_ON: (CONF_DEFAULT_TRANSITION_ON, FALLBACK_TRANSITION),
    CONF_USE_DEFAULT_TRANSITION_OFF: (CONF_DEFAULT_TRANSITION_OFF, FALLBACK_TRANSITION),
}
_GROUP_TOGGLES: dict[str, tuple[str, float]] = {
    CONF_USE_DEFAULT_BRIGHTNESS: (CONF_DEFAULT_BRIGHTNESS, FALLBACK_BRIGHTNESS_PCT),
    CONF_USE_DEFAULT_COLOR_TEMP: (CONF_DEFAULT_COLOR_TEMP, FALLBACK_COLOR_TEMP_KELVIN),
    **_TRANSITION_TOGGLES,
}


def _transition_fields() -> dict[vol.Marker, Any]:
    """Toggle + slider (0–10 s in 0.1 s steps) for turning on and off."""
    slider = selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=MIN_TRANSITION,
            max=MAX_TRANSITION,
            step=TRANSITION_STEP,
            unit_of_measurement="s",
            mode=selector.NumberSelectorMode.SLIDER,
        )
    )
    return {
        vol.Optional(CONF_USE_DEFAULT_TRANSITION_ON): selector.BooleanSelector(),
        vol.Optional(CONF_DEFAULT_TRANSITION_ON): slider,
        vol.Optional(CONF_USE_DEFAULT_TRANSITION_OFF): selector.BooleanSelector(),
        vol.Optional(CONF_DEFAULT_TRANSITION_OFF): slider,
    }


def _motion_schema() -> vol.Schema:
    """Fields of the motion control section."""
    illuminance = selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=MIN_ILLUMINANCE,
            max=MAX_ILLUMINANCE,
            step=1,
            unit_of_measurement="lx",
            mode=selector.NumberSelectorMode.BOX,
        )
    )
    illuminance_sensor = selector.EntitySelector(
        selector.EntitySelectorConfig(domain="sensor", device_class="illuminance")
    )
    return vol.Schema(
        {
            vol.Optional(CONF_MOTION_SENSORS): selector.EntitySelector(
                selector.EntitySelectorConfig(
                    domain="binary_sensor", device_class=MOTION_DEVICE_CLASSES, multiple=True
                )
            ),
            vol.Optional(CONF_MOTION_OFF_DELAY): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=MIN_MOTION_OFF_DELAY,
                    max=MAX_MOTION_OFF_DELAY,
                    step=1,
                    unit_of_measurement="s",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Optional(CONF_ILLUMINANCE_SENSOR): illuminance_sensor,
            vol.Optional(CONF_ILLUMINANCE_ON): illuminance,
            vol.Optional(CONF_OUTDOOR_SENSOR): illuminance_sensor,
            vol.Optional(CONF_OUTDOOR_ON): illuminance,
            vol.Optional(CONF_OUTDOOR_OFF): illuminance,
            vol.Optional(CONF_COVERS): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="cover", multiple=True)
            ),
            vol.Optional(CONF_COVER_MIN_POSITION): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=MIN_COVER_POSITION,
                    max=MAX_COVER_POSITION,
                    step=1,
                    unit_of_measurement="%",
                    mode=selector.NumberSelectorMode.SLIDER,
                )
            ),
        }
    )


def _slider(low: float, high: float, step: float, unit: str) -> selector.NumberSelector:
    return selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=low,
            max=high,
            step=step,
            unit_of_measurement=unit,
            mode=selector.NumberSelectorMode.SLIDER,
        )
    )


def _wakeup_schema(color_temp_bounds: tuple[int, int]) -> vol.Schema:
    """Fields of the wake-up light section."""
    brightness = _slider(MIN_BRIGHTNESS_PCT, MAX_BRIGHTNESS_PCT, 1, "%")
    color_temp = _slider(color_temp_bounds[0], color_temp_bounds[1], 50, "K")
    return vol.Schema(
        {
            vol.Optional(CONF_WAKEUP_ALARM_SENSOR): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor", device_class="timestamp")
            ),
            vol.Optional(CONF_WAKEUP_RESTART_JUMP): _slider(
                MIN_WAKEUP_RESTART_JUMP, MAX_WAKEUP_RESTART_JUMP, 1, "min"
            ),
            vol.Optional(CONF_WAKEUP_PERSON): selector.EntitySelector(
                selector.EntitySelectorConfig(domain=WAKEUP_PERSON_DOMAINS)
            ),
            vol.Optional(CONF_WAKEUP_DURATION): _slider(
                MIN_WAKEUP_DURATION, MAX_WAKEUP_DURATION, 1, "min"
            ),
            vol.Optional(CONF_WAKEUP_BRIGHTNESS_START): brightness,
            vol.Optional(CONF_WAKEUP_BRIGHTNESS_END): brightness,
            vol.Optional(CONF_WAKEUP_COLOR_TEMP_START): color_temp,
            vol.Optional(CONF_WAKEUP_COLOR_TEMP_END): color_temp,
        }
    )


def _lights_schema(exclude_entities: list[str]) -> vol.Schema:
    """Fields of the "Lights" section: members, icons and group state."""
    return vol.Schema(
        {
            vol.Required(CONF_ENTITIES): selector.EntitySelector(
                selector.EntitySelectorConfig(
                    domain=LIGHT_DOMAIN,
                    multiple=True,
                    exclude_entities=exclude_entities,
                )
            ),
            **{
                vol.Optional(key): selector.IconSelector(
                    selector.IconSelectorConfig(placeholder=DEFAULT_ICON)
                )
                for key in ICON_KEYS
            },
            vol.Optional(CONF_ON_WHEN_ALL_ON): selector.BooleanSelector(),
            vol.Optional(CONF_HIDE_MEMBERS): selector.BooleanSelector(),
        }
    )


def _defaults_schema(color_temp_bounds: tuple[int, int]) -> vol.Schema:
    """Fields of the "Defaults" section."""
    return vol.Schema(
        {
            vol.Optional(CONF_USE_DEFAULT_BRIGHTNESS): selector.BooleanSelector(),
            vol.Optional(CONF_DEFAULT_BRIGHTNESS): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=MIN_BRIGHTNESS_PCT,
                    max=MAX_BRIGHTNESS_PCT,
                    step=1,
                    unit_of_measurement="%",
                    mode=selector.NumberSelectorMode.SLIDER,
                )
            ),
            vol.Optional(CONF_USE_DEFAULT_COLOR_TEMP): selector.BooleanSelector(),
            vol.Optional(CONF_DEFAULT_COLOR_TEMP): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=color_temp_bounds[0],
                    max=color_temp_bounds[1],
                    step=50,
                    unit_of_measurement="K",
                    mode=selector.NumberSelectorMode.SLIDER,
                )
            ),
            **_transition_fields(),
            vol.Optional(CONF_APPLY_WHEN_ON): selector.BooleanSelector(),
        }
    )


# Fields of each section of the group dialog. The settings are stored flat in
# subentry.data; the sections only exist in the form.
SECTION_FIELDS: dict[str, tuple[str, ...]] = {
    name: tuple(str(key) for key in schema.schema)
    for name, schema in (
        (CONF_LIGHTS_SECTION, _lights_schema([])),
        (CONF_DEFAULTS_SECTION, _defaults_schema((MIN_COLOR_TEMP_KELVIN, MAX_COLOR_TEMP_KELVIN))),
        (CONF_MOTION_SECTION, _motion_schema()),
        (CONF_WAKEUP_SECTION, _wakeup_schema((MIN_COLOR_TEMP_KELVIN, MAX_COLOR_TEMP_KELVIN))),
    )
}


def _group_schema(
    exclude_entities: list[str],
    color_temp_bounds: tuple[int, int],
    *,
    motion_collapsed: bool = True,
    wakeup_collapsed: bool = True,
) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_LIGHTS_SECTION): section(_lights_schema(exclude_entities)),
            vol.Optional(CONF_DEFAULTS_SECTION): section(_defaults_schema(color_temp_bounds)),
            vol.Optional(CONF_MOTION_SECTION): section(
                _motion_schema(), {"collapsed": motion_collapsed}
            ),
            vol.Optional(CONF_WAKEUP_SECTION): section(
                _wakeup_schema(color_temp_bounds), {"collapsed": wakeup_collapsed}
            ),
        }
    )


def _flatten(user_input: Mapping[str, Any]) -> dict[str, Any]:
    """Form values with the sections resolved into one level."""
    values: dict[str, Any] = {}
    for key, value in user_input.items():
        if key in SECTION_FIELDS and isinstance(value, Mapping):
            values.update(value)
        else:
            values[key] = value
    return values


def _nest(values: Mapping[str, Any]) -> dict[str, Any]:
    """Flat form values split into the sections (other keys stay on top)."""
    nested: dict[str, Any] = {
        key: value
        for key, value in values.items()
        if not any(key in fields for fields in SECTION_FIELDS.values())
    }
    for name, fields in SECTION_FIELDS.items():
        nested[name] = {key: values[key] for key in fields if key in values}
    return nested


def _global_schema() -> vol.Schema:
    return vol.Schema(_transition_fields())


def _toggle_values(
    options: Mapping[str, Any], toggles: Mapping[str, tuple[str, float]]
) -> dict[str, Any]:
    """Prefill stored defaults as toggle + slider."""
    values: dict[str, Any] = {}
    for toggle, (key, fallback) in toggles.items():
        values[toggle] = options.get(key) is not None
        values[key] = options[key] if options.get(key) is not None else fallback
    return values


def _toggle_options(
    user_input: Mapping[str, Any], toggles: Mapping[str, tuple[str, float]]
) -> dict[str, Any]:
    """Take over only defaults whose toggle is on."""
    options: dict[str, Any] = {}
    for toggle, (key, fallback) in toggles.items():
        if user_input.get(toggle):
            value = user_input.get(key)
            options[key] = normalize_default(key, value if value is not None else fallback)
    return options


def _group_form_values(
    options: Mapping[str, Any], color_temp_bounds: tuple[int, int]
) -> dict[str, Any]:
    """Convert a group's stored settings to form values (split into the sections).

    The color temperature is limited to the slider's range; otherwise the form
    could not be submitted with the prefilled value.
    """
    values: dict[str, Any] = {CONF_ENTITIES: list(options.get(CONF_ENTITIES, []))}
    values.update(_toggle_values(options, _GROUP_TOGGLES))
    values[CONF_DEFAULT_COLOR_TEMP] = clamp(values[CONF_DEFAULT_COLOR_TEMP], color_temp_bounds)
    values[CONF_APPLY_WHEN_ON] = apply_when_on_from_options(options)
    values[CONF_ON_WHEN_ALL_ON] = on_when_all_on_from_options(options)
    values[CONF_HIDE_MEMBERS] = bool(options.get(CONF_HIDE_MEMBERS))
    for key in ICON_KEYS:
        if options.get(key):
            values[key] = options[key]
    values.update({
        CONF_MOTION_SENSORS: list(options.get(CONF_MOTION_SENSORS, [])),
        CONF_MOTION_OFF_DELAY: options.get(CONF_MOTION_OFF_DELAY, FALLBACK_MOTION_OFF_DELAY),
        CONF_ILLUMINANCE_ON: options.get(CONF_ILLUMINANCE_ON, FALLBACK_ILLUMINANCE_ON),
        CONF_OUTDOOR_ON: options.get(CONF_OUTDOOR_ON, FALLBACK_OUTDOOR_ON),
        CONF_OUTDOOR_OFF: options.get(CONF_OUTDOOR_OFF, FALLBACK_OUTDOOR_OFF),
        CONF_COVERS: list(options.get(CONF_COVERS, [])),
        CONF_COVER_MIN_POSITION: options.get(
            CONF_COVER_MIN_POSITION, FALLBACK_COVER_MIN_POSITION
        ),
    })
    for key in (CONF_ILLUMINANCE_SENSOR, CONF_OUTDOOR_SENSOR):
        if options.get(key):
            values[key] = options[key]
    values.update({
        CONF_WAKEUP_RESTART_JUMP: options.get(CONF_WAKEUP_RESTART_JUMP, 0),
        CONF_WAKEUP_DURATION: options.get(CONF_WAKEUP_DURATION, FALLBACK_WAKEUP_DURATION),
        CONF_WAKEUP_BRIGHTNESS_START: options.get(
            CONF_WAKEUP_BRIGHTNESS_START, FALLBACK_WAKEUP_BRIGHTNESS_START
        ),
        CONF_WAKEUP_BRIGHTNESS_END: options.get(
            CONF_WAKEUP_BRIGHTNESS_END, FALLBACK_WAKEUP_BRIGHTNESS_END
        ),
        CONF_WAKEUP_COLOR_TEMP_START: clamp(
            options.get(CONF_WAKEUP_COLOR_TEMP_START, FALLBACK_WAKEUP_COLOR_TEMP_START),
            color_temp_bounds,
        ),
        CONF_WAKEUP_COLOR_TEMP_END: clamp(
            options.get(CONF_WAKEUP_COLOR_TEMP_END, FALLBACK_WAKEUP_COLOR_TEMP_END),
            color_temp_bounds,
        ),
    })
    for key in (CONF_WAKEUP_ALARM_SENSOR, CONF_WAKEUP_PERSON):
        if options.get(key):
            values[key] = options[key]
    return _nest(values)


def _wakeup_options(
    wakeup: Mapping[str, Any], color_temp_bounds: tuple[int, int]
) -> tuple[dict[str, Any], str | None]:
    """Convert the wake-up fields (flat form values) to settings; returns (settings, error).

    Without an alarm sensor nothing is stored. The restart jump and the person
    are only stored when set; the color temperatures are limited to the common
    range of the lights.
    """
    sensor = wakeup.get(CONF_WAKEUP_ALARM_SENSOR) or None
    person = wakeup.get(CONF_WAKEUP_PERSON) or None
    if not sensor:
        return {}, "wakeup_sensor_required" if person else None

    options: dict[str, Any] = {
        CONF_WAKEUP_ALARM_SENSOR: sensor,
        CONF_WAKEUP_DURATION: int(wakeup.get(CONF_WAKEUP_DURATION, FALLBACK_WAKEUP_DURATION)),
        CONF_WAKEUP_BRIGHTNESS_START: int(
            wakeup.get(CONF_WAKEUP_BRIGHTNESS_START, FALLBACK_WAKEUP_BRIGHTNESS_START)
        ),
        CONF_WAKEUP_BRIGHTNESS_END: int(
            wakeup.get(CONF_WAKEUP_BRIGHTNESS_END, FALLBACK_WAKEUP_BRIGHTNESS_END)
        ),
        CONF_WAKEUP_COLOR_TEMP_START: clamp(
            int(wakeup.get(CONF_WAKEUP_COLOR_TEMP_START, FALLBACK_WAKEUP_COLOR_TEMP_START)),
            color_temp_bounds,
        ),
        CONF_WAKEUP_COLOR_TEMP_END: clamp(
            int(wakeup.get(CONF_WAKEUP_COLOR_TEMP_END, FALLBACK_WAKEUP_COLOR_TEMP_END)),
            color_temp_bounds,
        ),
    }
    if jump := int(wakeup.get(CONF_WAKEUP_RESTART_JUMP) or 0):
        options[CONF_WAKEUP_RESTART_JUMP] = jump
    if person:
        options[CONF_WAKEUP_PERSON] = person
    return options, None


def _motion_options(motion: Mapping[str, Any]) -> tuple[dict[str, Any], str | None]:
    """Convert the motion fields (flat form values) to settings; returns (settings, error).

    Without motion sensors nothing is stored. The off delay is stored with the
    sensors, each threshold with its sensor, the covers and their minimum
    position only with the outdoor sensor.
    """
    sensors = list(motion.get(CONF_MOTION_SENSORS) or [])
    indoor = motion.get(CONF_ILLUMINANCE_SENSOR) or None
    outdoor = motion.get(CONF_OUTDOOR_SENSOR) or None
    covers = list(motion.get(CONF_COVERS) or [])
    if not sensors:
        if indoor or outdoor or covers:
            return {}, "motion_sensor_required"
        return {}, None
    if covers and not outdoor:
        return {}, "covers_need_outdoor_sensor"

    options: dict[str, Any] = {
        CONF_MOTION_SENSORS: sensors,
        CONF_MOTION_OFF_DELAY: int(motion.get(CONF_MOTION_OFF_DELAY, FALLBACK_MOTION_OFF_DELAY)),
    }
    if indoor:
        options[CONF_ILLUMINANCE_SENSOR] = indoor
        options[CONF_ILLUMINANCE_ON] = int(motion.get(CONF_ILLUMINANCE_ON, FALLBACK_ILLUMINANCE_ON))
    if outdoor:
        on = int(motion.get(CONF_OUTDOOR_ON, FALLBACK_OUTDOOR_ON))
        off = int(motion.get(CONF_OUTDOOR_OFF, FALLBACK_OUTDOOR_OFF))
        if off <= on:
            return {}, "illuminance_thresholds"
        options[CONF_OUTDOOR_SENSOR] = outdoor
        options[CONF_OUTDOOR_ON] = on
        options[CONF_OUTDOOR_OFF] = off
    if covers:
        options[CONF_COVERS] = covers
        options[CONF_COVER_MIN_POSITION] = int(
            motion.get(CONF_COVER_MIN_POSITION, FALLBACK_COVER_MIN_POSITION)
        )
    return options, None


def _group_options(
    hass: HomeAssistant, user_input: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, str]]:
    """Convert a group's form values to settings; disabled defaults are dropped.

    The "apply when on" switch is only stored when it is off, the "on only when
    all are on" and "hide members" settings only when they are on (all only
    when not the default), the icons only when they are set.

    The color temperature is limited to the common range of the selected lights
    (the selection may have changed in the same form).

    Returns (settings, errors). Errors are reported for the whole form, because
    the fields are inside sections.
    """
    user_input = _flatten(user_input)
    errors: dict[str, str] = {}
    options: dict[str, Any] = {CONF_ENTITIES: list(user_input.get(CONF_ENTITIES, []))}
    if not options[CONF_ENTITIES]:
        errors["base"] = "no_entities"
    options.update(_toggle_options(user_input, _GROUP_TOGGLES))
    if not apply_when_on_from_options(user_input):
        options[CONF_APPLY_WHEN_ON] = False
    if on_when_all_on_from_options(user_input):
        options[CONF_ON_WHEN_ALL_ON] = True
    if user_input.get(CONF_HIDE_MEMBERS):
        options[CONF_HIDE_MEMBERS] = True
    for key in ICON_KEYS:
        if icon := (user_input.get(key) or "").strip():
            options[key] = icon
    if CONF_DEFAULT_COLOR_TEMP in options:
        options[CONF_DEFAULT_COLOR_TEMP] = clamp(
            options[CONF_DEFAULT_COLOR_TEMP],
            color_temp_range(hass, options[CONF_ENTITIES]),
        )
    motion, motion_error = _motion_options(user_input)
    if motion_error and not errors:
        errors["base"] = motion_error
    options.update(motion)
    wakeup, wakeup_error = _wakeup_options(
        user_input, color_temp_range(hass, options[CONF_ENTITIES])
    )
    if wakeup_error and not errors:
        errors["base"] = wakeup_error
    options.update(wakeup)
    return options, errors


def _with_name(name: str | None, schema: vol.Schema, *, area: bool = False) -> vol.Schema:
    """Put the name (and, when adding a group, the area) in front of the form."""
    fields: dict[vol.Marker, Any] = {
        vol.Required(CONF_NAME, default=name or vol.UNDEFINED): selector.TextSelector()
    }
    if area:
        fields[vol.Optional(CONF_AREA)] = selector.AreaSelector()
    return vol.Schema(fields).extend(schema.schema)


class LightWrapperConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up the integration: creates the "Light groups" and "Global settings" entries.

    Both are created right away without questions. Light groups are added
    afterwards as subentries of "Light groups".
    """

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return LightWrapperOptionsFlow()

    @classmethod
    @callback
    def async_supports_options_flow(cls, config_entry: ConfigEntry) -> bool:
        # Only the global entry has a "Configure" dialog
        return is_global(config_entry)

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        # "Add light group" only on the groups entry
        if config_entry.data.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_GROUPS:
            return {SUBENTRY_TYPE_GROUP: LightGroupSubentryFlow}
        return {}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Create the missing entries; the second one via its own flow."""
        existing = {
            entry.data.get(CONF_ENTRY_TYPE) for entry in self._async_current_entries()
        }
        missing = [entry_type for entry_type in ENTRY_TYPES if entry_type not in existing]
        if not missing:
            return self.async_abort(reason="already_configured")

        first, *others = missing
        for entry_type in others:
            self.hass.async_create_task(
                self.hass.config_entries.flow.async_init(
                    DOMAIN,
                    # Not SOURCE_SYSTEM: the UI hides "Delete" for system entries
                    context={"source": SOURCE_IMPORT},
                    data={CONF_ENTRY_TYPE: entry_type},
                )
            )
        return await self._async_create(first)

    async def async_step_import(self, data: dict[str, Any]) -> ConfigFlowResult:
        """Create an entry started by async_step_user or async_setup.

        Title and options are optional (used when an old entry is replaced).
        """
        return await self._async_create(
            data[CONF_ENTRY_TYPE], data.get(IMPORT_TITLE), data.get(IMPORT_OPTIONS)
        )

    async def _async_create(
        self,
        entry_type: str,
        title: str | None = None,
        options: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        await self.async_set_unique_id(entry_type)
        self._abort_if_unique_id_configured()
        if title is None:
            titles = ENTRY_TITLES[entry_type]
            language = (self.hass.config.language or "en").split("-")[0]
            title = titles.get(language, titles["en"])
        return self.async_create_entry(
            title=title, data={CONF_ENTRY_TYPE: entry_type}, options=options or {}
        )


class LightWrapperOptionsFlow(OptionsFlow):
    """Change the global settings (default transitions for all groups)."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(
                data=_toggle_options(user_input, _TRANSITION_TOGGLES)
            )
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                _global_schema(),
                _toggle_values(self.config_entry.options, _TRANSITION_TOGGLES),
            ),
        )


class LightGroupSubentryFlow(ConfigSubentryFlow):
    """Add or edit a light group."""

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            options, errors = _group_options(self.hass, user_input)
            if not errors:
                # Only needed to create the device; changed later on the device itself
                if user_input.get(CONF_AREA):
                    options[CONF_AREA] = user_input[CONF_AREA]
                return self.async_create_entry(title=user_input[CONF_NAME], data=options)

        # No lights are selected yet: fixed range for the slider
        bounds = color_temp_range(self.hass, [])
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                _with_name(None, _group_schema([], bounds), area=True),
                user_input or _group_form_values({}, bounds),
            ),
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        entry = self._get_entry()
        subentry = self._get_reconfigure_subentry()
        errors: dict[str, str] = {}
        if user_input is not None:
            options, errors = _group_options(self.hass, user_input)
            if not errors:
                # The "motion control" and "wake-up light" switches are not part of the dialog
                if CONF_MOTION_ENABLED in subentry.data and CONF_MOTION_SENSORS in options:
                    options[CONF_MOTION_ENABLED] = subentry.data[CONF_MOTION_ENABLED]
                if CONF_WAKEUP_ENABLED in subentry.data and CONF_WAKEUP_ALARM_SENSOR in options:
                    options[CONF_WAKEUP_ENABLED] = subentry.data[CONF_WAKEUP_ENABLED]
                return self.async_update_and_abort(
                    entry, subentry, title=user_input[CONF_NAME], data=options
                )

        # Do not offer the group's own light entity (avoid loops)
        own_entity = er.async_get(self.hass).async_get_entity_id(
            LIGHT_DOMAIN, DOMAIN, subentry.subentry_id
        )
        # Slider range: common range of the currently stored lights
        bounds = color_temp_range(self.hass, subentry.data.get(CONF_ENTITIES, []))
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                _with_name(
                    subentry.title,
                    _group_schema(
                        [own_entity] if own_entity else [],
                        bounds,
                        motion_collapsed=not subentry.data.get(CONF_MOTION_SENSORS),
                        wakeup_collapsed=not subentry.data.get(CONF_WAKEUP_ALARM_SENSOR),
                    ),
                ),
                user_input or _group_form_values(subentry.data, bounds),
            ),
            errors=errors,
        )

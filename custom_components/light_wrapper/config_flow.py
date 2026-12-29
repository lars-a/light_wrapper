"""Config and options flows for Light Wrapper."""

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
    OptionsFlow,
)
from homeassistant.const import CONF_ENTITIES, CONF_NAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import (
    Optional as VisibleOptional,
    section,
)
from homeassistant.helpers import entity_registry as er, selector

from . import (
    apply_when_on_from_options,
    group_id_of,
    is_global,
    is_group,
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
    CONF_GROUP_ID,
    ENTRY_TYPE_GLOBAL,
    ENTRY_TYPE_GROUP,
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
    CONF_WAKEUP_BRIGHTNESS_WINDOW,
    CONF_WAKEUP_DISMISS,
    CONF_WAKEUP_RING_TRANSITION,
    CONF_WAKEUP_SAA_DEVICE,
    CONF_WAKEUP_SNOOZE,
    CONF_WAKEUP_SNOOZE_BRIGHTNESS,
    CONF_WAKEUP_SOURCE,
    FALLBACK_WAKEUP_BRIGHTNESS_WINDOW,
    FALLBACK_WAKEUP_RING_TRANSITION,
    FALLBACK_WAKEUP_SNOOZE_BRIGHTNESS,
    MAX_WAKEUP_RING_TRANSITION,
    SAA_DOMAIN,
    WAKEUP_ACTION_DIM,
    WAKEUP_ACTION_KEEP,
    WAKEUP_DISMISS_ACTIONS,
    WAKEUP_SAA_KEYS,
    WAKEUP_SENSOR_KEYS,
    WAKEUP_SNOOZE_ACTIONS,
    WAKEUP_SOURCE_SAA,
    WAKEUP_SOURCE_SENSOR,
    WAKEUP_SOURCES,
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
from .wakeup import wakeup_settings_from_options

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


def _choice(translation_key: str, options: list[str]) -> selector.SelectSelector:
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=options,
            translation_key=translation_key,
            mode=selector.SelectSelectorMode.LIST,
        )
    )


def _wakeup_schema(color_temp_bounds: tuple[int, int]) -> vol.Schema:
    """Fields of the wake-up light section; those of the other source are hidden."""
    brightness = _slider(MIN_BRIGHTNESS_PCT, MAX_BRIGHTNESS_PCT, 1, "%")
    color_temp = _slider(color_temp_bounds[0], color_temp_bounds[1], 50, "K")
    sensor_only = {"field": CONF_WAKEUP_SOURCE, "value": WAKEUP_SOURCE_SENSOR}
    saa_only = {"field": CONF_WAKEUP_SOURCE, "value": WAKEUP_SOURCE_SAA}
    return vol.Schema(
        {
            # The default also decides the visibility if nothing is submitted
            vol.Optional(CONF_WAKEUP_SOURCE, default=WAKEUP_SOURCE_SENSOR): _choice(
                CONF_WAKEUP_SOURCE, WAKEUP_SOURCES
            ),
            VisibleOptional(
                CONF_WAKEUP_ALARM_SENSOR, visible=sensor_only
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor", device_class="timestamp")
            ),
            VisibleOptional(CONF_WAKEUP_RESTART_JUMP, visible=sensor_only): _slider(
                MIN_WAKEUP_RESTART_JUMP, MAX_WAKEUP_RESTART_JUMP, 1, "min"
            ),
            VisibleOptional(CONF_WAKEUP_SAA_DEVICE, visible=saa_only): selector.DeviceSelector(
                selector.DeviceSelectorConfig(
                    filter=selector.DeviceFilterSelectorConfig(integration=SAA_DOMAIN)
                )
            ),
            vol.Optional(CONF_WAKEUP_PERSON): selector.EntitySelector(
                selector.EntitySelectorConfig(domain=WAKEUP_PERSON_DOMAINS)
            ),
            vol.Optional(CONF_WAKEUP_DURATION): _slider(
                MIN_WAKEUP_DURATION, MAX_WAKEUP_DURATION, 1, "min"
            ),
            vol.Optional(CONF_WAKEUP_BRIGHTNESS_START): brightness,
            VisibleOptional(CONF_WAKEUP_BRIGHTNESS_WINDOW, visible=saa_only): brightness,
            vol.Optional(CONF_WAKEUP_BRIGHTNESS_END): brightness,
            vol.Optional(CONF_WAKEUP_COLOR_TEMP_START): color_temp,
            vol.Optional(CONF_WAKEUP_COLOR_TEMP_END): color_temp,
            VisibleOptional(CONF_WAKEUP_RING_TRANSITION, visible=saa_only): _slider(
                0, MAX_WAKEUP_RING_TRANSITION, 5, "s"
            ),
            VisibleOptional(
                CONF_WAKEUP_SNOOZE, default=WAKEUP_ACTION_KEEP, visible=saa_only
            ): _choice(CONF_WAKEUP_SNOOZE, WAKEUP_SNOOZE_ACTIONS),
            VisibleOptional(
                CONF_WAKEUP_SNOOZE_BRIGHTNESS,
                visible=[saa_only, {"field": CONF_WAKEUP_SNOOZE, "value": WAKEUP_ACTION_DIM}],
            ): brightness,
            VisibleOptional(
                CONF_WAKEUP_DISMISS, default=WAKEUP_ACTION_KEEP, visible=saa_only
            ): _choice(CONF_WAKEUP_DISMISS, WAKEUP_DISMISS_ACTIONS),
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
# entry.options; the sections only exist in the form.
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
        CONF_WAKEUP_SOURCE: options.get(CONF_WAKEUP_SOURCE, WAKEUP_SOURCE_SENSOR),
        CONF_WAKEUP_BRIGHTNESS_WINDOW: options.get(
            CONF_WAKEUP_BRIGHTNESS_WINDOW, FALLBACK_WAKEUP_BRIGHTNESS_WINDOW
        ),
        CONF_WAKEUP_RING_TRANSITION: options.get(
            CONF_WAKEUP_RING_TRANSITION, FALLBACK_WAKEUP_RING_TRANSITION
        ),
        CONF_WAKEUP_SNOOZE: options.get(CONF_WAKEUP_SNOOZE, WAKEUP_ACTION_KEEP),
        CONF_WAKEUP_SNOOZE_BRIGHTNESS: options.get(
            CONF_WAKEUP_SNOOZE_BRIGHTNESS, FALLBACK_WAKEUP_SNOOZE_BRIGHTNESS
        ),
        CONF_WAKEUP_DISMISS: options.get(CONF_WAKEUP_DISMISS, WAKEUP_ACTION_KEEP),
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
    for key in (CONF_WAKEUP_ALARM_SENSOR, CONF_WAKEUP_SAA_DEVICE, CONF_WAKEUP_PERSON):
        if options.get(key):
            values[key] = options[key]
    return _nest(values)


def _wakeup_options(
    wakeup: Mapping[str, Any], color_temp_bounds: tuple[int, int]
) -> tuple[dict[str, Any], str | None]:
    """Convert the wake-up fields (flat form values) to settings; returns (settings, error).

    Only the fields of the selected source are taken. Without an alarm sensor
    nothing is stored; Sleep as Android needs a device. The restart jump and
    the person are only stored when set, the source only if it is not the
    sensor; the color temperatures are limited to the common range of the
    lights.
    """
    source = wakeup.get(CONF_WAKEUP_SOURCE, WAKEUP_SOURCE_SENSOR)
    person = wakeup.get(CONF_WAKEUP_PERSON) or None
    options: dict[str, Any] = {}
    if source == WAKEUP_SOURCE_SAA:
        if not (device := wakeup.get(CONF_WAKEUP_SAA_DEVICE) or None):
            return {}, "wakeup_device_required"
        options[CONF_WAKEUP_SOURCE] = source
        options[CONF_WAKEUP_SAA_DEVICE] = device
        options[CONF_WAKEUP_BRIGHTNESS_WINDOW] = int(
            wakeup.get(CONF_WAKEUP_BRIGHTNESS_WINDOW, FALLBACK_WAKEUP_BRIGHTNESS_WINDOW)
        )
        options[CONF_WAKEUP_RING_TRANSITION] = int(
            wakeup.get(CONF_WAKEUP_RING_TRANSITION, FALLBACK_WAKEUP_RING_TRANSITION)
        )
        options[CONF_WAKEUP_SNOOZE] = snooze = wakeup.get(CONF_WAKEUP_SNOOZE, WAKEUP_ACTION_KEEP)
        if snooze == WAKEUP_ACTION_DIM:
            options[CONF_WAKEUP_SNOOZE_BRIGHTNESS] = int(
                wakeup.get(CONF_WAKEUP_SNOOZE_BRIGHTNESS, FALLBACK_WAKEUP_SNOOZE_BRIGHTNESS)
            )
        options[CONF_WAKEUP_DISMISS] = wakeup.get(CONF_WAKEUP_DISMISS, WAKEUP_ACTION_KEEP)
    else:
        if not (sensor := wakeup.get(CONF_WAKEUP_ALARM_SENSOR) or None):
            return {}, "wakeup_sensor_required" if person else None
        options[CONF_WAKEUP_ALARM_SENSOR] = sensor
        if jump := int(wakeup.get(CONF_WAKEUP_RESTART_JUMP) or 0):
            options[CONF_WAKEUP_RESTART_JUMP] = jump

    options.update({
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
    })
    if person:
        options[CONF_WAKEUP_PERSON] = person
    return options, None


def _keep_other_source(options: dict[str, Any], previous: Mapping[str, Any]) -> None:
    """Keep the settings of the source that is not selected (its fields are hidden)."""
    if wakeup_settings_from_options(options) is None:
        return
    saa = options.get(CONF_WAKEUP_SOURCE) == WAKEUP_SOURCE_SAA
    for key in WAKEUP_SENSOR_KEYS if saa else WAKEUP_SAA_KEYS:
        if key in previous:
            options[key] = previous[key]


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
    """Add a light group; each group is a config entry.

    The "Global settings" entry is created along with a group if it is missing.
    """

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return LightWrapperOptionsFlow()

    @classmethod
    @callback
    def async_supports_options_flow(cls, config_entry: ConfigEntry) -> bool:
        return is_global(config_entry) or is_group(config_entry)

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            options, errors = _group_options(self.hass, user_input)
            if not errors:
                # Only needed to create the device; changed later on the device itself
                if user_input.get(CONF_AREA):
                    options[CONF_AREA] = user_input[CONF_AREA]
                self._async_add_global_settings()
                return self.async_create_entry(
                    title=user_input[CONF_NAME],
                    data={CONF_ENTRY_TYPE: ENTRY_TYPE_GROUP},
                    options=options,
                )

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

    @callback
    def _async_add_global_settings(self) -> None:
        if any(is_global(entry) for entry in self._async_current_entries()):
            return
        self.hass.async_create_task(
            self.hass.config_entries.flow.async_init(
                DOMAIN,
                # Not SOURCE_SYSTEM: the UI hides "Delete" for system entries
                context={"source": SOURCE_IMPORT},
                data={CONF_ENTRY_TYPE: ENTRY_TYPE_GLOBAL},
            )
        )

    async def async_step_import(self, data: dict[str, Any]) -> ConfigFlowResult:
        """Create the global settings, or the entry of an existing group.

        Title and options are optional for the global settings.
        """
        if data[CONF_ENTRY_TYPE] == ENTRY_TYPE_GROUP:
            await self.async_set_unique_id(data[CONF_GROUP_ID])
            self._abort_if_unique_id_configured()
            return self.async_create_entry(
                title=data[IMPORT_TITLE],
                data={CONF_ENTRY_TYPE: ENTRY_TYPE_GROUP, CONF_GROUP_ID: data[CONF_GROUP_ID]},
                options=data[IMPORT_OPTIONS],
            )

        await self.async_set_unique_id(ENTRY_TYPE_GLOBAL)
        self._abort_if_unique_id_configured()
        title = data.get(IMPORT_TITLE)
        if title is None:
            titles = ENTRY_TITLES[ENTRY_TYPE_GLOBAL]
            language = (self.hass.config.language or "en").split("-")[0]
            title = titles.get(language, titles["en"])
        return self.async_create_entry(
            title=title,
            data={CONF_ENTRY_TYPE: ENTRY_TYPE_GLOBAL},
            options=data.get(IMPORT_OPTIONS) or {},
        )


class LightWrapperOptionsFlow(OptionsFlow):
    """Edit a light group or the global settings (default transitions for all groups)."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if is_group(self.config_entry):
            return await self.async_step_group()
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

    async def async_step_group(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        entry = self.config_entry
        errors: dict[str, str] = {}
        if user_input is not None:
            options, errors = _group_options(self.hass, user_input)
            if not errors:
                # The "motion control" and "wake-up light" switches and the area
                # are not part of the dialog
                if CONF_MOTION_ENABLED in entry.options and CONF_MOTION_SENSORS in options:
                    options[CONF_MOTION_ENABLED] = entry.options[CONF_MOTION_ENABLED]
                if CONF_WAKEUP_ENABLED in entry.options and wakeup_settings_from_options(options):
                    options[CONF_WAKEUP_ENABLED] = entry.options[CONF_WAKEUP_ENABLED]
                _keep_other_source(options, entry.options)
                if CONF_AREA in entry.options:
                    options[CONF_AREA] = entry.options[CONF_AREA]
                # Name and settings at once, so the entry is updated only once
                self.hass.config_entries.async_update_entry(
                    entry, title=user_input[CONF_NAME], options=options
                )
                return self.async_create_entry(data=options)

        # Do not offer the group's own light entity (avoid loops)
        own_entity = er.async_get(self.hass).async_get_entity_id(
            LIGHT_DOMAIN, DOMAIN, group_id_of(entry)
        )
        # Slider range: common range of the currently stored lights
        bounds = color_temp_range(self.hass, entry.options.get(CONF_ENTITIES, []))
        return self.async_show_form(
            step_id="group",
            data_schema=self.add_suggested_values_to_schema(
                _with_name(
                    entry.title,
                    _group_schema(
                        [own_entity] if own_entity else [],
                        bounds,
                        motion_collapsed=not entry.options.get(CONF_MOTION_SENSORS),
                        wakeup_collapsed=wakeup_settings_from_options(entry.options) is None,
                    ),
                ),
                user_input or _group_form_values(entry.options, bounds),
            ),
            errors=errors,
        )

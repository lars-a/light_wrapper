"""Number platform: defaults, motion control and wake-up light settings in the UI and in automations."""

from __future__ import annotations

from homeassistant.components.light import ATTR_SUPPORTED_COLOR_MODES, ColorMode
from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import LIGHT_LUX, PERCENTAGE, UnitOfTemperature, UnitOfTime
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_state_change_event

from . import LightWrapperConfigEntry, is_global, normalize_default
from .const import (
    CONF_DEFAULT_BRIGHTNESS,
    CONF_DEFAULT_COLOR_TEMP,
    CONF_DEFAULT_TRANSITION_OFF,
    CONF_DEFAULT_TRANSITION_ON,
    CONF_COVER_MIN_POSITION,
    CONF_ILLUMINANCE_ON,
    CONF_MOTION_OFF_DELAY,
    CONF_OUTDOOR_OFF,
    CONF_OUTDOOR_ON,
    CONF_WAKEUP_BRIGHTNESS_END,
    CONF_WAKEUP_BRIGHTNESS_START,
    CONF_WAKEUP_BRIGHTNESS_WINDOW,
    CONF_WAKEUP_COLOR_TEMP_END,
    CONF_WAKEUP_COLOR_TEMP_START,
    CONF_WAKEUP_DURATION,
    MAX_WAKEUP_DURATION,
    MIN_WAKEUP_DURATION,
    MAX_BRIGHTNESS_PCT,
    MAX_COVER_POSITION,
    MAX_ILLUMINANCE,
    MAX_MOTION_OFF_DELAY,
    MIN_ILLUMINANCE,
    MIN_MOTION_OFF_DELAY,
    MAX_COLOR_TEMP_KELVIN,
    MAX_TRANSITION,
    MIN_BRIGHTNESS_PCT,
    MIN_COVER_POSITION,
    MIN_COLOR_TEMP_KELVIN,
    MIN_TRANSITION,
    TRANSITION_KEYS,
    TRANSITION_STEP,
    WAKEUP_SOURCE_SAA,
)
from .capabilities import member_capabilities
from .entity import LightWrapperSettingEntity, clamp, color_temp_range
from .motion import MotionSettings


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LightWrapperConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create a number entity only for enabled defaults.

    The global entry only has the transitions; groups have all defaults,
    with motion sensors the off delay and the illuminance thresholds they use,
    and with an alarm sensor the wake-up light's duration, brightness and
    color temperature.
    """
    runtime = entry.runtime_data
    if is_global(entry):
        async_add_entities(
            _NUMBER_CLASSES[key](entry, None)
            for key in TRANSITION_KEYS
            if key in runtime.global_settings.defaults
        )
        return
    for group_id, data in runtime.groups.items():
        async_add_entities(
            (
                number_class(entry, group_id)
                for key, number_class in _NUMBER_CLASSES.items()
                if key in data.defaults
            )
        )
        if (motion := data.motion) is not None:
            async_add_entities(
                (
                    number_class(entry, group_id)
                    for number_class in _motion_number_classes(motion)
                )
            )
        if data.wakeup is not None:
            classes = list(_WAKEUP_NUMBER_CLASSES)
            if data.wakeup.source == WAKEUP_SOURCE_SAA:
                classes.append(WakeupBrightnessWindowNumber)
            async_add_entities((number_class(entry, group_id) for number_class in classes))


def _motion_number_classes(motion: MotionSettings) -> list[type[_MotionNumber]]:
    classes: list[type[_MotionNumber]] = [MotionOffDelayNumber]
    if motion.illuminance_sensor is not None:
        classes.append(IlluminanceOnNumber)
    if motion.outdoor_sensor is not None:
        classes += [OutdoorOnNumber, OutdoorOffNumber]
    if motion.uses_covers:
        classes.append(CoverMinPositionNumber)
    return classes


class _DefaultValueNumber(LightWrapperSettingEntity, NumberEntity):
    """Default value as a slider; changes are stored in the settings."""

    _attr_mode = NumberMode.SLIDER

    @property
    def native_value(self) -> float | None:
        return self._data.defaults.get(self._option_key)

    async def async_set_native_value(self, value: float) -> None:
        self._store(normalize_default(self._option_key, value))


class DefaultBrightnessNumber(_DefaultValueNumber):
    _option_key = CONF_DEFAULT_BRIGHTNESS
    _attr_translation_key = "default_brightness"
    _attr_icon = "mdi:brightness-6"
    _attr_native_min_value = MIN_BRIGHTNESS_PCT
    _attr_native_max_value = MAX_BRIGHTNESS_PCT
    _attr_native_step = 1
    _attr_native_unit_of_measurement = PERCENTAGE


class _MemberColorTempNumber(LightWrapperSettingEntity, NumberEntity):
    """Color temperature: only available if at least one member supports it.

    The range is the common range of all members with color temperature and
    is recalculated on every state change of a member.
    """

    _attr_icon = "mdi:thermometer"
    _attr_native_min_value = MIN_COLOR_TEMP_KELVIN
    _attr_native_max_value = MAX_COLOR_TEMP_KELVIN
    _attr_native_step = 50
    _attr_native_unit_of_measurement = UnitOfTemperature.KELVIN

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()

        @callback
        def _member_changed(event: Event[EventStateChangedData]) -> None:
            self._update_from_members()
            self.async_write_ha_state()

        self.async_on_remove(
            async_track_state_change_event(self.hass, self._data.entities, _member_changed)
        )
        self._update_from_members()

    @callback
    def _update_from_members(self) -> None:
        low, high = color_temp_range(self.hass, self._data.entities)
        self._attr_native_min_value = low
        self._attr_native_max_value = high
        self._attr_available = any(
            ColorMode.COLOR_TEMP
            in member_capabilities(self.hass, entity_id).get(ATTR_SUPPORTED_COLOR_MODES, [])
            for entity_id in self._data.entities
        )


class _DefaultTransitionNumber(_DefaultValueNumber):
    """Default transition in seconds (0–10 s, 0.1 s steps)."""

    _attr_icon = "mdi:timer-outline"
    _attr_native_min_value = MIN_TRANSITION
    _attr_native_max_value = MAX_TRANSITION
    _attr_native_step = TRANSITION_STEP
    _attr_native_unit_of_measurement = UnitOfTime.SECONDS


class DefaultTransitionOnNumber(_DefaultTransitionNumber):
    _option_key = CONF_DEFAULT_TRANSITION_ON
    _attr_translation_key = "default_transition_on"


class DefaultTransitionOffNumber(_DefaultTransitionNumber):
    _option_key = CONF_DEFAULT_TRANSITION_OFF
    _attr_translation_key = "default_transition_off"


class DefaultColorTempNumber(_MemberColorTempNumber, _DefaultValueNumber):
    _option_key = CONF_DEFAULT_COLOR_TEMP
    _attr_translation_key = "default_color_temp"


_NUMBER_CLASSES: dict[str, type[_DefaultValueNumber]] = {
    CONF_DEFAULT_BRIGHTNESS: DefaultBrightnessNumber,
    CONF_DEFAULT_COLOR_TEMP: DefaultColorTempNumber,
    CONF_DEFAULT_TRANSITION_ON: DefaultTransitionOnNumber,
    CONF_DEFAULT_TRANSITION_OFF: DefaultTransitionOffNumber,
}


class _MotionNumber(LightWrapperSettingEntity, NumberEntity):
    """Motion control setting as a box; changes are stored in the group's settings."""

    _attr_mode = NumberMode.BOX
    _attr_native_step = 1
    _attribute: str

    @property
    def native_value(self) -> float | None:
        if (motion := self._data.motion) is None:
            return None
        return getattr(motion, self._attribute)

    async def async_set_native_value(self, value: float) -> None:
        self._store(int(round(value)))


class MotionOffDelayNumber(_MotionNumber):
    _option_key = CONF_MOTION_OFF_DELAY
    _attribute = "off_delay"
    _attr_translation_key = "motion_off_delay"
    _attr_icon = "mdi:timer-sand"
    _attr_native_min_value = MIN_MOTION_OFF_DELAY
    _attr_native_max_value = MAX_MOTION_OFF_DELAY
    _attr_native_unit_of_measurement = UnitOfTime.SECONDS


class IlluminanceOnNumber(_MotionNumber):
    _option_key = CONF_ILLUMINANCE_ON
    _attribute = "illuminance_on"
    _attr_translation_key = "illuminance_on"
    _attr_icon = "mdi:brightness-4"
    _attr_native_min_value = MIN_ILLUMINANCE
    _attr_native_max_value = MAX_ILLUMINANCE
    _attr_native_unit_of_measurement = LIGHT_LUX


class OutdoorOnNumber(_MotionNumber):
    _option_key = CONF_OUTDOOR_ON
    _attribute = "outdoor_on"
    _attr_translation_key = "outdoor_illuminance_on"
    _attr_icon = "mdi:weather-sunset"
    _attr_native_min_value = MIN_ILLUMINANCE
    _attr_native_max_value = MAX_ILLUMINANCE
    _attr_native_unit_of_measurement = LIGHT_LUX


class OutdoorOffNumber(_MotionNumber):
    _option_key = CONF_OUTDOOR_OFF
    _attribute = "outdoor_off"
    _attr_translation_key = "outdoor_illuminance_off"
    _attr_icon = "mdi:weather-sunny"
    _attr_native_min_value = MIN_ILLUMINANCE
    _attr_native_max_value = MAX_ILLUMINANCE
    _attr_native_unit_of_measurement = LIGHT_LUX


class CoverMinPositionNumber(_MotionNumber):
    _option_key = CONF_COVER_MIN_POSITION
    _attribute = "cover_min_position"
    _attr_translation_key = "cover_min_position"
    _attr_icon = "mdi:window-shutter-open"
    _attr_mode = NumberMode.SLIDER
    _attr_native_min_value = MIN_COVER_POSITION
    _attr_native_max_value = MAX_COVER_POSITION
    _attr_native_unit_of_measurement = PERCENTAGE


class _WakeupNumber(LightWrapperSettingEntity, NumberEntity):
    """Wake-up light setting as a slider; changes are stored in the group's settings."""

    _attr_mode = NumberMode.SLIDER
    _attr_native_step = 1
    _attribute: str

    @property
    def native_value(self) -> float | None:
        if (wakeup := self._data.wakeup) is None:
            return None
        return getattr(wakeup, self._attribute)

    async def async_set_native_value(self, value: float) -> None:
        self._store(int(round(value)))


class WakeupDurationNumber(_WakeupNumber):
    _option_key = CONF_WAKEUP_DURATION
    _attribute = "duration"
    _attr_translation_key = "wakeup_duration"
    _attr_icon = "mdi:timer-outline"
    _attr_native_min_value = MIN_WAKEUP_DURATION
    _attr_native_max_value = MAX_WAKEUP_DURATION
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES


class _WakeupBrightnessNumber(_WakeupNumber):
    _attr_native_min_value = MIN_BRIGHTNESS_PCT
    _attr_native_max_value = MAX_BRIGHTNESS_PCT
    _attr_native_unit_of_measurement = PERCENTAGE


class WakeupBrightnessStartNumber(_WakeupBrightnessNumber):
    _option_key = CONF_WAKEUP_BRIGHTNESS_START
    _attribute = "brightness_start"
    _attr_translation_key = "wakeup_brightness_start"
    _attr_icon = "mdi:brightness-4"


class WakeupBrightnessEndNumber(_WakeupBrightnessNumber):
    _option_key = CONF_WAKEUP_BRIGHTNESS_END
    _attribute = "brightness_end"
    _attr_translation_key = "wakeup_brightness_end"
    _attr_icon = "mdi:brightness-7"


class WakeupBrightnessWindowNumber(_WakeupBrightnessNumber):
    """Brightness at the start of the smart wake-up period (Sleep as Android only)."""

    _option_key = CONF_WAKEUP_BRIGHTNESS_WINDOW
    _attribute = "brightness_window"
    _attr_translation_key = "wakeup_brightness_window"
    _attr_icon = "mdi:brightness-5"


class _WakeupColorTempNumber(_MemberColorTempNumber, _WakeupNumber):
    """Wake-up color temperature, limited to the common range of the members."""

    _attr_native_step = 50

    async def async_set_native_value(self, value: float) -> None:
        self._store(clamp(int(round(value)), color_temp_range(self.hass, self._data.entities)))


class WakeupColorTempStartNumber(_WakeupColorTempNumber):
    _option_key = CONF_WAKEUP_COLOR_TEMP_START
    _attribute = "color_temp_start"
    _attr_translation_key = "wakeup_color_temp_start"


class WakeupColorTempEndNumber(_WakeupColorTempNumber):
    _option_key = CONF_WAKEUP_COLOR_TEMP_END
    _attribute = "color_temp_end"
    _attr_translation_key = "wakeup_color_temp_end"


_WAKEUP_NUMBER_CLASSES: tuple[type[_WakeupNumber], ...] = (
    WakeupDurationNumber,
    WakeupBrightnessStartNumber,
    WakeupBrightnessEndNumber,
    WakeupColorTempStartNumber,
    WakeupColorTempEndNumber,
)

"""Light platform: group of several lights with defaults when turning on."""

from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import Callable, Iterable
import itertools
import logging
from typing import Any

import voluptuous as vol

from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_BRIGHTNESS_PCT,
    ATTR_COLOR_MODE,
    ATTR_COLOR_TEMP_KELVIN,
    ATTR_EFFECT,
    ATTR_EFFECT_LIST,
    ATTR_FLASH,
    ATTR_HS_COLOR,
    ATTR_MAX_COLOR_TEMP_KELVIN,
    ATTR_MIN_COLOR_TEMP_KELVIN,
    ATTR_RGB_COLOR,
    ATTR_RGBW_COLOR,
    ATTR_RGBWW_COLOR,
    ATTR_SUPPORTED_COLOR_MODES,
    ATTR_TRANSITION,
    ATTR_WHITE,
    ATTR_XY_COLOR,
    DOMAIN as LIGHT_DOMAIN,
    ColorMode,
    LightEntity,
    LightEntityFeature,
)
from homeassistant.const import (
    ATTR_ENTITY_ID,
    ATTR_SUPPORTED_FEATURES,
    SERVICE_TURN_OFF,
    SERVICE_TURN_ON,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, State, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv, entity_platform
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_call_later, async_track_state_change_event
from homeassistant.helpers.restore_state import RestoreEntity

from . import LightWrapperConfigEntry, global_defaults, normalize_default
from .const import (
    CONF_DEFAULT_BRIGHTNESS,
    CONF_DEFAULT_COLOR_TEMP,
    CONF_DEFAULT_TRANSITION_OFF,
    CONF_DEFAULT_TRANSITION_ON,
    CONF_ICON_OFF,
    CONF_ICON_ON,
    WAKEUP_SOURCE_SAA,
    DEFAULT_ICON,
    DEFAULT_KEYS,
    MAX_BRIGHTNESS_PCT,
    MAX_COLOR_TEMP_KELVIN,
    MAX_TRANSITION,
    MIN_BRIGHTNESS_PCT,
    MIN_COLOR_TEMP_KELVIN,
    MIN_TRANSITION,
    RESEND_COLOR_TEMP_TIMEOUT,
    RESEND_COLOR_TEMP_TOLERANCE,
    SERVICE_SET_DEFAULTS,
)
from .capabilities import member_capabilities
from .entity import clamp, color_temp_range, device_info
from .motion import ATTR_TURNED_ON_BY_MOTION, MotionController
from .wakeup import ATTR_WAKEUP_ACTIVE, WakeupController
from .wakeup_saa import SleepAsAndroidWakeupController

_LOGGER = logging.getLogger(__name__)

# Parameters that set a brightness -> default brightness is not applied
BRIGHTNESS_PARAMS = {ATTR_BRIGHTNESS, ATTR_WHITE}
# Parameters that set a color/color temperature -> default color temperature is not applied
COLOR_PARAMS = {
    ATTR_COLOR_TEMP_KELVIN,
    ATTR_HS_COLOR,
    ATTR_RGB_COLOR,
    ATTR_RGBW_COLOR,
    ATTR_RGBWW_COLOR,
    ATTR_XY_COLOR,
    ATTR_WHITE,
    ATTR_EFFECT,
}

# Parameters that still count as "no parameters" when the group is already on
PASSIVE_PARAMS = {ATTR_TRANSITION}
# Parameters for which no default transition is added
TRANSITION_PARAMS = {ATTR_TRANSITION, ATTR_FLASH}


def _optional(validator: vol.All) -> vol.Any:
    """A value, or None to disable the default."""
    return vol.Any(None, validator)


# Action light_wrapper.set_defaults: same keys as the attributes of the light
SET_DEFAULTS_SCHEMA = vol.All(
    cv.make_entity_service_schema(
        {
            vol.Optional(CONF_DEFAULT_BRIGHTNESS): _optional(
                vol.All(vol.Coerce(int), vol.Range(MIN_BRIGHTNESS_PCT, MAX_BRIGHTNESS_PCT))
            ),
            vol.Optional(CONF_DEFAULT_COLOR_TEMP): _optional(
                vol.All(vol.Coerce(int), vol.Range(MIN_COLOR_TEMP_KELVIN, MAX_COLOR_TEMP_KELVIN))
            ),
            vol.Optional(CONF_DEFAULT_TRANSITION_ON): _optional(
                vol.All(vol.Coerce(float), vol.Range(MIN_TRANSITION, MAX_TRANSITION))
            ),
            vol.Optional(CONF_DEFAULT_TRANSITION_OFF): _optional(
                vol.All(vol.Coerce(float), vol.Range(MIN_TRANSITION, MAX_TRANSITION))
            ),
        }
    ),
    cv.has_at_least_one_key(*DEFAULT_KEYS),
)

SUPPORTED_FEATURES_MASK = (
    LightEntityFeature.EFFECT | LightEntityFeature.FLASH | LightEntityFeature.TRANSITION
)

# Order used if no member reports a matching color mode
COLOR_MODE_FALLBACK_ORDER = (
    ColorMode.COLOR_TEMP,
    ColorMode.HS,
    ColorMode.XY,
    ColorMode.RGB,
    ColorMode.RGBW,
    ColorMode.RGBWW,
    ColorMode.WHITE,
    ColorMode.BRIGHTNESS,
    ColorMode.ONOFF,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LightWrapperConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create one light entity per light group and register the set_defaults action."""
    entity_platform.async_get_current_platform().async_register_entity_service(
        SERVICE_SET_DEFAULTS, SET_DEFAULTS_SCHEMA, "async_set_defaults"
    )
    for group_id in entry.runtime_data.groups:
        async_add_entities(
            [LightWrapperLight(entry, group_id)]
        )


# --------------------------------------------------------------------------- helpers


def _values(states: Iterable[State], key: str) -> list[Any]:
    return [value for state in states if (value := state.attributes.get(key)) is not None]


def _caps(capabilities: Iterable[dict[str, Any]], key: str) -> list[Any]:
    return [value for caps in capabilities if (value := caps.get(key)) is not None]


def _mean_int(values: list[Any]) -> int | None:
    if not values:
        return None
    return round(sum(values) / len(values))


def _mean_tuple(values: list[Any], as_int: bool = False) -> tuple | None:
    if not values:
        return None
    means = (sum(component) / len(values) for component in zip(*values, strict=False))
    if as_int:
        return tuple(round(m) for m in means)
    return tuple(means)


def _to_color_mode(value: Any) -> ColorMode | None:
    try:
        mode = ColorMode(value)
    except ValueError:
        return None
    return None if mode == ColorMode.UNKNOWN else mode


def _filter_color_modes(modes: set[ColorMode]) -> set[ColorMode]:
    """ONOFF/BRIGHTNESS must not be combined with richer modes."""
    simple = {ColorMode.ONOFF, ColorMode.BRIGHTNESS}
    if modes - simple:
        return modes - simple
    if ColorMode.BRIGHTNESS in modes:
        return {ColorMode.BRIGHTNESS}
    return modes


# --------------------------------------------------------------------------- entity


class LightWrapperLight(LightEntity, RestoreEntity):
    """Light group that behaves like a regular light.

    The last state is only restored to remember whether the motion control
    turned the group on and whether a wake-up was running.
    """

    _attr_has_entity_name = True
    _attr_name = None
    _attr_should_poll = False

    def __init__(self, entry: LightWrapperConfigEntry, group_id: str) -> None:
        self._entry = entry
        self._data = entry.runtime_data.groups[group_id]
        self._entity_ids: list[str] = list(self._data.entities)
        self._attr_unique_id = group_id
        self._attr_device_info = device_info(entry)
        self._attr_supported_color_modes = {ColorMode.ONOFF}
        self._attr_color_mode = None
        self._attr_is_on = None
        # Pending second color temperature commands: entity_id -> cancel
        self._pending_color_temp: dict[str, Callable[[], None]] = {}
        self._motion: MotionController | None = None
        self._wakeup: WakeupController | None = None

    # ----------------------------------------------------------------- lifecycle

    async def async_added_to_hass(self) -> None:
        @callback
        def _member_changed(event: Event[EventStateChangedData]) -> None:
            self._async_update_group_state()
            if self._motion is not None:
                self._motion.async_group_state_changed()
            if self._wakeup is not None:
                self._wakeup.async_group_state_changed()
            self.async_write_ha_state()

        self.async_on_remove(
            async_track_state_change_event(self.hass, self._entity_ids, _member_changed)
        )
        @callback
        def _settings_changed() -> None:
            # "on only when all are on", the icons and the motion settings
            # change without a reload
            self._async_update_group_state()
            if self._motion is not None:
                self._motion.async_settings_changed()
            if self._wakeup is not None:
                self._wakeup.async_settings_changed()
            self.async_write_ha_state()

        self.async_on_remove(self._data.async_add_listener(_settings_changed))
        self.async_on_remove(lambda: self._async_cancel_color_temp(list(self._pending_color_temp)))
        self._async_update_group_state()

        last_state = None
        if self._data.motion is not None or self._data.wakeup is not None:
            last_state = await self.async_get_last_state()
        if self._data.motion is not None:
            turned_on_by_motion = bool(
                last_state is not None
                and last_state.state == STATE_ON
                and self._attr_is_on
                and last_state.attributes.get(ATTR_TURNED_ON_BY_MOTION)
            )
            self._motion = MotionController(
                self.hass, self, self._data, turned_on_by_motion=turned_on_by_motion
            )
            self.async_on_remove(self._motion.async_stop)
            self._motion.async_start()

        if self._data.wakeup is not None:
            # A wake-up that was running before the restart is continued
            resume = bool(
                last_state is not None
                and last_state.state == STATE_ON
                and self._attr_is_on
                and last_state.attributes.get(ATTR_WAKEUP_ACTIVE)
            )
            controller = (
                SleepAsAndroidWakeupController
                if self._data.wakeup.source == WAKEUP_SOURCE_SAA
                else WakeupController
            )
            self._wakeup = controller(self.hass, self, self._data)
            self.async_on_remove(self._wakeup.async_stop)
            self._wakeup.async_start(
                resume=resume, restored=last_state.attributes if last_state else None
            )

    # ----------------------------------------------------------------- state

    @property
    def icon(self) -> str:
        """The group's own icon for on or off, otherwise the default icon."""
        key = CONF_ICON_ON if self.is_on else CONF_ICON_OFF
        if icon := self._entry.options.get(key):
            return icon
        return DEFAULT_ICON

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        attrs: dict[str, Any] = {ATTR_ENTITY_ID: self._entity_ids}
        attrs.update(self._data.defaults)
        if self._motion is not None:
            attrs[ATTR_TURNED_ON_BY_MOTION] = self._motion.turned_on_by_motion
        if self._wakeup is not None:
            attrs.update(self._wakeup.attributes)
        return attrs

    @callback
    def _async_update_group_state(self) -> None:
        states = [s for eid in self._entity_ids if (s := self.hass.states.get(eid)) is not None]
        valid = [s for s in states if s.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN)]
        on_states = [s for s in valid if s.state == STATE_ON]

        self._attr_available = any(s.state != STATE_UNAVAILABLE for s in states)
        # On when any member is on, or only when all are (members that are
        # unavailable or unknown are not counted)
        if not valid:
            self._attr_is_on = None
        elif self._data.on_when_all_on:
            self._attr_is_on = len(on_states) == len(valid)
        else:
            self._attr_is_on = bool(on_states)

        # Average the values of the members that are on
        self._attr_brightness = _mean_int(_values(on_states, ATTR_BRIGHTNESS))
        self._attr_color_temp_kelvin = _mean_int(_values(on_states, ATTR_COLOR_TEMP_KELVIN))
        self._attr_hs_color = _mean_tuple(_values(on_states, ATTR_HS_COLOR))
        self._attr_xy_color = _mean_tuple(_values(on_states, ATTR_XY_COLOR))
        self._attr_rgb_color = _mean_tuple(_values(on_states, ATTR_RGB_COLOR), as_int=True)
        self._attr_rgbw_color = _mean_tuple(_values(on_states, ATTR_RGBW_COLOR), as_int=True)
        self._attr_rgbww_color = _mean_tuple(_values(on_states, ATTR_RGBWW_COLOR), as_int=True)

        # Capabilities, also of members that only report them while on
        capabilities = [member_capabilities(self.hass, s.entity_id) for s in states]

        # Color temperature range across all members
        if mins := _caps(capabilities, ATTR_MIN_COLOR_TEMP_KELVIN):
            self._attr_min_color_temp_kelvin = min(mins)
        if maxs := _caps(capabilities, ATTR_MAX_COLOR_TEMP_KELVIN):
            self._attr_max_color_temp_kelvin = max(maxs)

        # Effects
        effect_lists = _caps(capabilities, ATTR_EFFECT_LIST)
        self._attr_effect_list = (
            list(dict.fromkeys(itertools.chain.from_iterable(effect_lists))) or None
        )
        effects = _values(on_states, ATTR_EFFECT)
        self._attr_effect = Counter(effects).most_common(1)[0][0] if effects else None

        # Color modes
        modes: set[ColorMode] = set()
        for caps in capabilities:
            for raw in caps.get(ATTR_SUPPORTED_COLOR_MODES, []):
                if (mode := _to_color_mode(raw)) is not None:
                    modes.add(mode)
        supported = _filter_color_modes(modes) or {ColorMode.ONOFF}
        self._attr_supported_color_modes = supported
        self._attr_color_mode = (
            self._pick_color_mode(on_states, supported) if self._attr_is_on else None
        )

        # Features (effect, flash, transition)
        features = 0
        for caps in capabilities:
            features |= caps.get(ATTR_SUPPORTED_FEATURES, 0)
        self._attr_supported_features = LightEntityFeature(features) & SUPPORTED_FEATURES_MASK

    @staticmethod
    def _pick_color_mode(on_states: list[State], supported: set[ColorMode]) -> ColorMode:
        counts = Counter(
            mode
            for raw in _values(on_states, ATTR_COLOR_MODE)
            if (mode := _to_color_mode(raw)) is not None and mode in supported
        )
        ranked = [mode for mode, _ in counts.most_common()]
        rich = [m for m in ranked if m not in (ColorMode.ONOFF, ColorMode.BRIGHTNESS)]
        if rich:
            return rich[0]
        if ranked:
            return ranked[0]
        for mode in COLOR_MODE_FALLBACK_ORDER:
            if mode in supported:
                return mode
        return next(iter(supported))

    # ----------------------------------------------------------------- actions

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn on with defaults.

        If the group was off, every default whose quantity is not given applies.
        If it is already on, the defaults only apply if the "apply when on" switch
        is on and no parameters except a transition are given.
        The default transition applies to every turn-on without transition/flash.
        """
        defaults = self._data.defaults
        apply_defaults = self.is_on is not True or (
            self._data.apply_when_on and not kwargs.keys() - PASSIVE_PARAMS
        )

        brightness_pct = (
            defaults.get(CONF_DEFAULT_BRIGHTNESS)
            if apply_defaults and not kwargs.keys() & BRIGHTNESS_PARAMS
            else None
        )
        color_temp = (
            defaults.get(CONF_DEFAULT_COLOR_TEMP)
            if apply_defaults and not kwargs.keys() & COLOR_PARAMS
            else None
        )
        transition = self._default_transition(CONF_DEFAULT_TRANSITION_ON, kwargs)
        _LOGGER.debug(
            "%s: turn_on %s (was on: %s, defaults applied: %s, brightness %s %%, "
            "color temperature %s K, transition %s s)",
            self.entity_id,
            kwargs,
            self.is_on,
            apply_defaults,
            brightness_pct,
            color_temp,
            transition,
        )
        hiding = self._members_hiding_color_temp()
        sent: dict[str, dict[str, Any]] = {}

        def payload(entity_id: str) -> dict[str, Any]:
            data = self._with_transition(entity_id, kwargs, transition)
            if brightness_pct is not None:
                data[ATTR_BRIGHTNESS_PCT] = brightness_pct
            if color_temp is not None and (
                kelvin := self._member_color_temp(entity_id, color_temp)
            ) is not None:
                data[ATTR_COLOR_TEMP_KELVIN] = kelvin
            sent[entity_id] = data
            return data

        payloads: dict[str, dict[str, Any]] = {}
        for entity_id in self._entity_ids:
            payloads[entity_id] = payload(entity_id)
        # A new color replaces a pending color temperature; brightness alone does not
        self._async_cancel_color_temp(
            [eid for eid, data in payloads.items() if data.keys() & COLOR_PARAMS]
        )
        await self._async_call_members(SERVICE_TURN_ON, payloads.__getitem__)
        for entity_id in hiding:
            if (kelvin := sent[entity_id].get(ATTR_COLOR_TEMP_KELVIN)) is not None:
                self._async_send_color_temp_when_ready(entity_id, kelvin)

    def _members_hiding_color_temp(self) -> set[str]:
        """Members that are off and do not report color temperature support right now.

        Their support is only known from memory (see capabilities.py).
        """
        return {
            entity_id
            for entity_id in self._entity_ids
            if (state := self.hass.states.get(entity_id)) is not None
            and state.state != STATE_ON
            and ColorMode.COLOR_TEMP not in (state.attributes.get(ATTR_SUPPORTED_COLOR_MODES) or [])
        }

    async def async_wakeup_step(
        self, brightness: int, kelvin: int, transition: float | None
    ) -> None:
        """One step of the wake-up light, sent to the members directly.

        No defaults apply. The color temperature only goes to members that
        support it (limited to their range), the transition only to members
        that support transitions.
        """
        hiding = self._members_hiding_color_temp()
        payloads: dict[str, dict[str, Any]] = {}
        for entity_id in self._entity_ids:
            data: dict[str, Any] = {ATTR_BRIGHTNESS: brightness}
            if (member_kelvin := self._member_color_temp(entity_id, kelvin)) is not None:
                data[ATTR_COLOR_TEMP_KELVIN] = member_kelvin
            if transition is not None and self._member_supports_transition(entity_id):
                data[ATTR_TRANSITION] = transition
            payloads[entity_id] = data
        _LOGGER.debug(
            "%s: wake-up step (brightness %s, color temperature %s K, transition %s s)",
            self.entity_id,
            brightness,
            kelvin,
            transition,
        )
        self._async_cancel_color_temp(
            [eid for eid, data in payloads.items() if ATTR_COLOR_TEMP_KELVIN in data]
        )
        await self._async_call_members(SERVICE_TURN_ON, payloads.__getitem__)
        for entity_id in hiding:
            if (member_kelvin := payloads[entity_id].get(ATTR_COLOR_TEMP_KELVIN)) is not None:
                self._async_send_color_temp_when_ready(entity_id, member_kelvin)

    @callback
    def _async_send_color_temp_when_ready(self, entity_id: str, kelvin: int) -> None:
        """Workaround for lights that hide their color temperature support while off.

        Such lights often ignore the color temperature in the command that
        switches them on. As soon as the light reports color temperature support
        again, it gets the color temperature in a second turn_on, unless it
        already shows it. Gives up after RESEND_COLOR_TEMP_TIMEOUT seconds.
        """
        self._async_cancel_color_temp([entity_id])

        @callback
        def _check(_event: Event[EventStateChangedData] | None = None) -> None:
            state = self.hass.states.get(entity_id)
            if state is None or state.state != STATE_ON:
                return
            if ColorMode.COLOR_TEMP not in (state.attributes.get(ATTR_SUPPORTED_COLOR_MODES) or []):
                return
            self._async_cancel_color_temp([entity_id])
            current = state.attributes.get(ATTR_COLOR_TEMP_KELVIN)
            if current is not None and abs(int(current) - kelvin) <= RESEND_COLOR_TEMP_TOLERANCE:
                _LOGGER.debug(
                    "%s: %s reports color temperature again and already shows %s K",
                    self.entity_id,
                    entity_id,
                    current,
                )
                return
            _LOGGER.debug(
                "%s: %s reports color temperature again (%s K), sending %s K again",
                self.entity_id,
                entity_id,
                current,
                kelvin,
            )
            self.hass.async_create_task(self._async_resend_color_temp(entity_id, kelvin))

        @callback
        def _timeout(_now: Any) -> None:
            _LOGGER.debug(
                "%s: %s did not report color temperature within %s s, giving up",
                self.entity_id,
                entity_id,
                RESEND_COLOR_TEMP_TIMEOUT,
            )
            self._async_cancel_color_temp([entity_id])

        _LOGGER.debug(
            "%s: %s hides its color temperature support while off, "
            "waiting to send %s K again",
            self.entity_id,
            entity_id,
            kelvin,
        )
        unsub_state = async_track_state_change_event(self.hass, [entity_id], _check)
        unsub_timer = async_call_later(self.hass, RESEND_COLOR_TEMP_TIMEOUT, _timeout)

        def _cancel() -> None:
            unsub_state()
            unsub_timer()

        self._pending_color_temp[entity_id] = _cancel
        # The light may already report it right after the call
        _check()

    async def _async_resend_color_temp(self, entity_id: str, kelvin: int) -> None:
        """The second turn_on of the workaround; runs as a task, so failures are logged."""
        try:
            await self._async_call(SERVICE_TURN_ON, [entity_id], {ATTR_COLOR_TEMP_KELVIN: kelvin})
        except HomeAssistantError as err:
            _LOGGER.warning(
                "%s: sending the color temperature again to %s failed: %s",
                self.entity_id,
                entity_id,
                err,
            )

    @callback
    def _async_cancel_color_temp(self, entity_ids: Iterable[str]) -> None:
        for entity_id in entity_ids:
            if (cancel := self._pending_color_temp.pop(entity_id, None)) is not None:
                cancel()

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn off; without transition/flash, use the default transition."""
        self._async_cancel_color_temp(list(self._pending_color_temp))
        transition = self._default_transition(CONF_DEFAULT_TRANSITION_OFF, kwargs)
        _LOGGER.debug("%s: turn_off %s (transition %s s)", self.entity_id, kwargs, transition)
        await self._async_call_members(
            SERVICE_TURN_OFF,
            lambda entity_id: self._with_transition(entity_id, kwargs, transition),
        )

    async def async_set_defaults(self, **values: Any) -> None:
        """Change the group's defaults (action light_wrapper.set_defaults).

        A value sets the default and enables it if needed; None disables it.
        The color temperature is limited to the common range of the members.
        """
        data = dict(self._entry.options)
        for key, value in values.items():
            if value is None:
                data.pop(key, None)
                continue
            value = normalize_default(key, value)
            if key == CONF_DEFAULT_COLOR_TEMP:
                value = clamp(value, color_temp_range(self.hass, self._entity_ids))
            data[key] = value
        _LOGGER.debug("%s: set_defaults %s", self.entity_id, values)
        self.hass.config_entries.async_update_entry(self._entry, options=data)

    def _default_transition(self, key: str, kwargs: dict[str, Any]) -> float | None:
        """The group's own default transition, otherwise the global one.

        None if the call already contains transition or flash.
        """
        if kwargs.keys() & TRANSITION_PARAMS:
            return None
        if key in self._data.defaults:
            return self._data.defaults[key]
        return global_defaults(self.hass).get(key)

    def _with_transition(
        self, entity_id: str, kwargs: dict[str, Any], transition: float | None
    ) -> dict[str, Any]:
        """Call data for a member; transition only if it supports transitions."""
        data = dict(kwargs)
        if transition is not None and self._member_supports_transition(entity_id):
            data[ATTR_TRANSITION] = transition
        return data

    def _member_supports_transition(self, entity_id: str) -> bool:
        features = member_capabilities(self.hass, entity_id).get(ATTR_SUPPORTED_FEATURES, 0)
        return bool(features & LightEntityFeature.TRANSITION)

    async def _async_call_members(
        self, service: str, payload: Callable[[str], dict[str, Any]]
    ) -> None:
        """Combine members with an identical payload into one call."""
        batches: dict[str, tuple[dict[str, Any], list[str]]] = {}
        for entity_id in self._entity_ids:
            data = payload(entity_id)
            key = repr(sorted(data.items()))
            batches.setdefault(key, (data, []))[1].append(entity_id)

        await asyncio.gather(
            *(
                self._async_call(service, entity_ids, data)
                for data, entity_ids in batches.values()
            )
        )

    def _member_color_temp(self, entity_id: str, kelvin: int) -> int | None:
        """Color temperature only for members that support it, limited to their range."""
        caps = member_capabilities(self.hass, entity_id)
        if ColorMode.COLOR_TEMP not in caps.get(ATTR_SUPPORTED_COLOR_MODES, []):
            return None
        low = caps.get(ATTR_MIN_COLOR_TEMP_KELVIN)
        high = caps.get(ATTR_MAX_COLOR_TEMP_KELVIN)
        if low is not None:
            kelvin = max(kelvin, int(low))
        if high is not None:
            kelvin = min(kelvin, int(high))
        return kelvin

    async def _async_call(self, service: str, entity_ids: list[str], data: dict[str, Any]) -> None:
        _LOGGER.debug("%s: light.%s %s %s", self.entity_id, service, entity_ids, data)
        await self.hass.services.async_call(
            LIGHT_DOMAIN,
            service,
            {ATTR_ENTITY_ID: entity_ids, **data},
            blocking=True,
            context=self._context,
        )

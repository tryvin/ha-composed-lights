"""Light platform for Composed Light."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Self, override

from homeassistant.components.light import (
    DEFAULT_MAX_KELVIN,
    DEFAULT_MIN_KELVIN,
    EFFECT_OFF,
    ColorMode,
    LightEntity,
    LightEntityCapabilityAttribute,
    LightEntityFeature,
    LightEntityStateAttribute,
    LightServiceArgument,
    filter_supported_color_modes,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import Event, HomeAssistant, State, callback, split_entity_id
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.restore_state import ExtraStoredData, RestoreEntity

from .const import (
    CONF_CAPABILITY_ENTITY,
    CONF_POWER_ENTITY,
    CONF_READY_TIMEOUT,
    CONF_STARTUP_DELAY,
    DEFAULT_READY_TIMEOUT,
    DEFAULT_STARTUP_DELAY,
    DOMAIN,
    POWER_ENTITY_DOMAINS,
)

_LOGGER = logging.getLogger(__name__)

FORWARDED_TURN_ON_ARGUMENTS = frozenset(
    {
        LightServiceArgument.BRIGHTNESS,
        LightServiceArgument.COLOR_TEMP_KELVIN,
        LightServiceArgument.EFFECT,
        LightServiceArgument.FLASH,
        LightServiceArgument.HS_COLOR,
        LightServiceArgument.RGB_COLOR,
        LightServiceArgument.RGBW_COLOR,
        LightServiceArgument.RGBWW_COLOR,
        LightServiceArgument.TRANSITION,
        LightServiceArgument.WHITE,
        LightServiceArgument.XY_COLOR,
    }
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the composed light platform."""
    async_add_entities([ComposedLight(entry)])


@dataclass(kw_only=True)
class ComposedLightExtraStoredData(ExtraStoredData):
    """Extra state data stored by Composed Light."""

    brightness: int | None = None
    color_mode: ColorMode | None = None
    color_temp_kelvin: int | None = None
    effect: str | None = None
    effect_list: list[str] | None = None
    hs_color: tuple[float, float] | None = None
    max_color_temp_kelvin: int | None = None
    min_color_temp_kelvin: int | None = None
    rgb_color: tuple[int, int, int] | None = None
    rgbw_color: tuple[int, int, int, int] | None = None
    rgbww_color: tuple[int, int, int, int, int] | None = None
    supported_color_modes: set[ColorMode] | None = None
    supported_features: int | None = None
    xy_color: tuple[float, float] | None = None

    @override
    def as_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable representation."""
        return {
            "brightness": self.brightness,
            "color_mode": self.color_mode.value if self.color_mode else None,
            "color_temp_kelvin": self.color_temp_kelvin,
            "effect": self.effect,
            "effect_list": self.effect_list,
            "hs_color": list(self.hs_color) if self.hs_color else None,
            "max_color_temp_kelvin": self.max_color_temp_kelvin,
            "min_color_temp_kelvin": self.min_color_temp_kelvin,
            "rgb_color": list(self.rgb_color) if self.rgb_color else None,
            "rgbw_color": list(self.rgbw_color) if self.rgbw_color else None,
            "rgbww_color": list(self.rgbww_color) if self.rgbww_color else None,
            "supported_color_modes": (
                sorted(mode.value for mode in self.supported_color_modes)
                if self.supported_color_modes
                else None
            ),
            "supported_features": self.supported_features,
            "xy_color": list(self.xy_color) if self.xy_color else None,
        }

    @classmethod
    def from_dict(cls, restored: dict[str, Any]) -> Self | None:
        """Build stored data from a dict."""
        try:
            color_mode = (
                ColorMode(restored["color_mode"])
                if restored.get("color_mode")
                else None
            )
            supported_color_modes = (
                {ColorMode(value) for value in restored["supported_color_modes"]}
                if restored.get("supported_color_modes")
                else None
            )
            return cls(
                brightness=_as_int(restored.get("brightness")),
                color_mode=color_mode,
                color_temp_kelvin=_as_int(restored.get("color_temp_kelvin")),
                effect=(
                    restored["effect"]
                    if isinstance(restored.get("effect"), str)
                    else None
                ),
                effect_list=(
                    [
                        value
                        for value in restored["effect_list"]
                        if isinstance(value, str)
                    ]
                    if isinstance(restored.get("effect_list"), list)
                    else None
                ),
                hs_color=_as_float_tuple(restored.get("hs_color"), 2),
                max_color_temp_kelvin=_as_int(restored.get("max_color_temp_kelvin")),
                min_color_temp_kelvin=_as_int(restored.get("min_color_temp_kelvin")),
                rgb_color=_as_int_tuple(restored.get("rgb_color"), 3),
                rgbw_color=_as_int_tuple(restored.get("rgbw_color"), 4),
                rgbww_color=_as_int_tuple(restored.get("rgbww_color"), 5),
                supported_color_modes=supported_color_modes,
                supported_features=_as_int(restored.get("supported_features")),
                xy_color=_as_float_tuple(restored.get("xy_color"), 2),
            )
        except TypeError, ValueError:
            return None


class ComposedLight(LightEntity, RestoreEntity):
    """A light combining a power entity and a capability light."""

    _attr_has_entity_name = True
    _attr_name = None
    _attr_should_poll = False

    def __init__(self, entry: ConfigEntry) -> None:
        """Initialize the composed light."""
        self._entry = entry
        self._power_entity: str = entry.data[CONF_POWER_ENTITY]
        self._capability_entity: str = entry.data[CONF_CAPABILITY_ENTITY]

        config = {**entry.data, **entry.options}
        self._startup_delay = max(
            0.0,
            float(config.get(CONF_STARTUP_DELAY, DEFAULT_STARTUP_DELAY)),
        )
        self._ready_timeout = max(
            0.0,
            float(config.get(CONF_READY_TIMEOUT, DEFAULT_READY_TIMEOUT)),
        )

        self._command_lock = asyncio.Lock()
        self._command_generation = 0

        self._attr_unique_id = f"{entry.entry_id}_light"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="Composed Light",
            model="Composed Light",
        )

        self._attr_available = False
        self._attr_supported_color_modes = {ColorMode.BRIGHTNESS}
        self._attr_color_mode = ColorMode.BRIGHTNESS
        self._attr_min_color_temp_kelvin = DEFAULT_MIN_KELVIN
        self._attr_max_color_temp_kelvin = DEFAULT_MAX_KELVIN
        self._attr_supported_features = LightEntityFeature(0)

    @property
    @override
    def extra_restore_state_data(self) -> ComposedLightExtraStoredData:
        """Return extra state data to restore."""
        return ComposedLightExtraStoredData(
            brightness=self._attr_brightness,
            color_mode=self._attr_color_mode,
            color_temp_kelvin=self._attr_color_temp_kelvin,
            effect=self._attr_effect,
            effect_list=self._attr_effect_list,
            hs_color=self._attr_hs_color,
            max_color_temp_kelvin=self._attr_max_color_temp_kelvin,
            min_color_temp_kelvin=self._attr_min_color_temp_kelvin,
            rgb_color=self._attr_rgb_color,
            rgbw_color=self._attr_rgbw_color,
            rgbww_color=self._attr_rgbww_color,
            supported_color_modes=self._attr_supported_color_modes,
            supported_features=(
                int(self._attr_supported_features)
                if self._attr_supported_features is not None
                else None
            ),
            xy_color=self._attr_xy_color,
        )

    async def async_added_to_hass(self) -> None:
        """Run when the entity is added to Home Assistant."""
        await super().async_added_to_hass()
        await self._async_restore()

        self._update_from_sources()
        self.async_on_remove(
            async_track_state_change_event(
                self.hass,
                [self._power_entity, self._capability_entity],
                self._handle_state_change,
            )
        )
        self.async_write_ha_state()

    @callback
    def _handle_state_change(self, event: Event[Any]) -> None:
        """Handle a source entity state change."""
        self._update_from_sources()
        self.async_write_ha_state()

    async def _async_restore(self) -> None:
        """Restore the last known capability attributes."""
        if (last_data := await self.async_get_last_extra_data()) is None:
            return
        if (
            restored := ComposedLightExtraStoredData.from_dict(last_data.as_dict())
        ) is None:
            return

        if restored.brightness is not None:
            self._attr_brightness = restored.brightness
        if restored.color_mode is not None:
            self._attr_color_mode = restored.color_mode
        if restored.color_temp_kelvin is not None:
            self._attr_color_temp_kelvin = restored.color_temp_kelvin
        if restored.effect is not None:
            self._attr_effect = restored.effect
        if restored.effect_list is not None:
            self._attr_effect_list = restored.effect_list
        if restored.hs_color is not None:
            self._attr_hs_color = restored.hs_color
        if restored.max_color_temp_kelvin is not None:
            self._attr_max_color_temp_kelvin = restored.max_color_temp_kelvin
        if restored.min_color_temp_kelvin is not None:
            self._attr_min_color_temp_kelvin = restored.min_color_temp_kelvin
        if restored.rgb_color is not None:
            self._attr_rgb_color = restored.rgb_color
        if restored.rgbw_color is not None:
            self._attr_rgbw_color = restored.rgbw_color
        if restored.rgbww_color is not None:
            self._attr_rgbww_color = restored.rgbww_color
        if restored.supported_color_modes and (
            modes := _sanitize_color_modes(restored.supported_color_modes)
        ):
            self._attr_supported_color_modes = modes
        if restored.supported_features is not None:
            self._attr_supported_features = _sanitize_features(
                restored.supported_features
            )
        if restored.xy_color is not None:
            self._attr_xy_color = restored.xy_color

        self._ensure_kelvin_range()

    @callback
    def _update_from_sources(self) -> None:
        """Update cached attributes from the source entities."""
        power_state = self.hass.states.get(self._power_entity)
        if power_state is None or power_state.state in (
            STATE_UNAVAILABLE,
            STATE_UNKNOWN,
        ):
            self._attr_available = False
            self._attr_is_on = None
        else:
            self._attr_available = True
            self._attr_is_on = power_state.state == STATE_ON

        self._update_capability_state()
        self._ensure_kelvin_range()
        self._ensure_valid_color_mode()

    @callback
    def _update_capability_state(self) -> None:
        """Update cached attributes from the capability light."""
        state = self.hass.states.get(self._capability_entity)
        if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return

        attributes = state.attributes

        if (
            raw_modes := attributes.get(
                LightEntityCapabilityAttribute.SUPPORTED_COLOR_MODES
            )
        ) is not None and (modes := _sanitize_color_modes(raw_modes)):
            self._attr_supported_color_modes = modes

        if (raw_features := attributes.get("supported_features")) is not None and (
            features := _sanitize_features(raw_features)
        ) is not None:
            self._attr_supported_features = features

        if isinstance(raw_effect_list := attributes.get("effect_list"), list):
            self._attr_effect_list = [
                value for value in raw_effect_list if isinstance(value, str)
            ]

        if isinstance(
            raw_effect := attributes.get(LightEntityStateAttribute.EFFECT), str
        ):
            self._attr_effect = raw_effect

        if (
            brightness := _as_int(attributes.get(LightEntityStateAttribute.BRIGHTNESS))
        ) is not None:
            self._attr_brightness = brightness

        if (
            color_temp_kelvin := _as_int(
                attributes.get(LightEntityStateAttribute.COLOR_TEMP_KELVIN)
            )
        ) is not None:
            self._attr_color_temp_kelvin = color_temp_kelvin

        if (
            min_kelvin := _as_int(
                attributes.get(LightEntityCapabilityAttribute.MIN_COLOR_TEMP_KELVIN)
            )
        ) is not None:
            self._attr_min_color_temp_kelvin = min_kelvin

        if (
            max_kelvin := _as_int(
                attributes.get(LightEntityCapabilityAttribute.MAX_COLOR_TEMP_KELVIN)
            )
        ) is not None:
            self._attr_max_color_temp_kelvin = max_kelvin

        if (
            raw_color_mode := attributes.get(LightEntityStateAttribute.COLOR_MODE)
        ) is not None:
            try:
                color_mode = ColorMode(raw_color_mode)
            except TypeError, ValueError:
                pass
            else:
                if color_mode != ColorMode.UNKNOWN:
                    self._attr_color_mode = color_mode

        if (
            hs_color := _as_float_tuple(
                attributes.get(LightEntityStateAttribute.HS_COLOR), 2
            )
        ) is not None:
            self._attr_hs_color = hs_color

        if (
            rgb_color := _as_int_tuple(
                attributes.get(LightEntityStateAttribute.RGB_COLOR), 3
            )
        ) is not None:
            self._attr_rgb_color = rgb_color

        if (
            rgbw_color := _as_int_tuple(
                attributes.get(LightEntityStateAttribute.RGBW_COLOR), 4
            )
        ) is not None:
            self._attr_rgbw_color = rgbw_color

        if (
            rgbww_color := _as_int_tuple(
                attributes.get(LightEntityStateAttribute.RGBWW_COLOR), 5
            )
        ) is not None:
            self._attr_rgbww_color = rgbww_color

        if (
            xy_color := _as_float_tuple(
                attributes.get(LightEntityStateAttribute.XY_COLOR), 2
            )
        ) is not None:
            self._attr_xy_color = xy_color

    @callback
    def _ensure_kelvin_range(self) -> None:
        """Ensure the color temperature range is sane."""
        min_kelvin = self._attr_min_color_temp_kelvin
        max_kelvin = self._attr_max_color_temp_kelvin
        if (
            min_kelvin is None
            or max_kelvin is None
            or min_kelvin <= 0
            or max_kelvin <= 0
            or min_kelvin > max_kelvin
        ):
            self._attr_min_color_temp_kelvin = DEFAULT_MIN_KELVIN
            self._attr_max_color_temp_kelvin = DEFAULT_MAX_KELVIN

    @callback
    def _ensure_valid_color_mode(self) -> None:
        """Ensure color_mode is valid for the supported modes."""
        supported = self._attr_supported_color_modes or {ColorMode.BRIGHTNESS}
        color_mode = self._attr_color_mode

        if color_mode is None or color_mode == ColorMode.UNKNOWN:
            self._attr_color_mode = self._fallback_color_mode(supported)
            return

        if color_mode in supported:
            return

        if (
            self._attr_effect
            and self._attr_effect != EFFECT_OFF
            and color_mode in (ColorMode.ONOFF, ColorMode.BRIGHTNESS)
        ):
            return

        self._attr_color_mode = self._fallback_color_mode(supported)

    def _fallback_color_mode(self, supported: set[ColorMode]) -> ColorMode:
        """Pick a reasonable color mode when the capability light has none."""
        if self._attr_hs_color is not None and ColorMode.HS in supported:
            return ColorMode.HS
        if self._attr_rgb_color is not None and ColorMode.RGB in supported:
            return ColorMode.RGB
        if (
            self._attr_color_temp_kelvin is not None
            and ColorMode.COLOR_TEMP in supported
        ):
            return ColorMode.COLOR_TEMP
        for candidate in (
            ColorMode.COLOR_TEMP,
            ColorMode.HS,
            ColorMode.RGB,
            ColorMode.RGBW,
            ColorMode.RGBWW,
            ColorMode.XY,
            ColorMode.BRIGHTNESS,
            ColorMode.ONOFF,
        ):
            if candidate in supported:
                return candidate
        return next(iter(supported))

    def _power_is_on(self) -> bool:
        """Return whether the power entity currently reports on."""
        state = self.hass.states.get(self._power_entity)
        return state is not None and state.state == STATE_ON

    def _capability_is_available(self) -> bool:
        """Return whether the capability entity is available."""
        state = self.hass.states.get(self._capability_entity)
        return state is not None and state.state not in (
            STATE_UNAVAILABLE,
            STATE_UNKNOWN,
        )

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn the composed light on."""
        payload = {
            key: value
            for key, value in kwargs.items()
            if key in FORWARDED_TURN_ON_ARGUMENTS
        }

        if not payload:
            if not self._power_is_on():
                await self._async_power_on()
            return

        generation = self._command_generation

        async with self._command_lock:
            if generation != self._command_generation:
                return

            powered_at: float | None = None
            if not self._power_is_on():
                await self._async_power_on()
                powered_at = time.monotonic()

                if not await self._async_wait_for_power_on(self._ready_timeout):
                    _LOGGER.warning(
                        "Power entity %s did not report on within %.1fs; "
                        "sending command to %s anyway",
                        self._power_entity,
                        self._ready_timeout,
                        self._capability_entity,
                    )

                if generation != self._command_generation:
                    return

            if not self._capability_is_available():
                if not await self._async_wait_for_capability(self._ready_timeout):
                    _LOGGER.warning(
                        "Capability light %s did not become available within "
                        "%.1fs; sending command anyway",
                        self._capability_entity,
                        self._ready_timeout,
                    )

                if generation != self._command_generation:
                    return

            if powered_at is not None:
                remaining = self._startup_delay - (time.monotonic() - powered_at)
                if remaining > 0:
                    await asyncio.sleep(remaining)

                if generation != self._command_generation:
                    return

            await self.hass.services.async_call(
                "light",
                "turn_on",
                {
                    "entity_id": self._capability_entity,
                    **payload,
                },
                blocking=True,
                context=self._context,
            )

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the composed light off."""
        self._command_generation += 1
        await self._async_power_off()

    async def _async_power_on(self) -> None:
        """Turn the power entity on."""
        await self._async_call_power("turn_on")

    async def _async_power_off(self) -> None:
        """Turn the power entity off."""
        await self._async_call_power("turn_off")

    async def _async_call_power(self, service: str) -> None:
        """Call turn_on or turn_off on the power entity."""
        domain = split_entity_id(self._power_entity)[0]
        if domain not in POWER_ENTITY_DOMAINS:
            domain = "homeassistant"

        await self.hass.services.async_call(
            domain,
            service,
            {"entity_id": self._power_entity},
            blocking=True,
            context=self._context,
        )

    async def _async_wait_for_power_on(self, timeout: float) -> bool:
        """Wait for the power entity to report on."""
        return await self._async_wait_until(
            self._power_entity,
            lambda state: state is not None and state.state == STATE_ON,
            timeout,
        )

    async def _async_wait_for_capability(self, timeout: float) -> bool:
        """Wait for the capability entity to become available."""
        return await self._async_wait_until(
            self._capability_entity,
            lambda state: (
                state is not None
                and state.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN)
            ),
            timeout,
        )

    async def _async_wait_until(
        self,
        entity_id: str,
        predicate: Callable[[State | None], bool],
        timeout: float,
    ) -> bool:
        """Wait for an entity state to match a predicate."""
        if predicate(self.hass.states.get(entity_id)):
            return True
        if timeout <= 0:
            return False

        future: asyncio.Future[bool] = self.hass.loop.create_future()

        @callback
        def _state_changed(event: Event[Any]) -> None:
            if not future.done() and predicate(event.data.get("new_state")):
                future.set_result(True)

        unsub = async_track_state_change_event(self.hass, [entity_id], _state_changed)
        try:
            async with asyncio.timeout(timeout):
                await future
        except TimeoutError:
            return False
        finally:
            unsub()
            if not future.done():
                future.cancel()

        return True


def _as_int(value: Any) -> int | None:
    """Convert a value to int, rejecting booleans and invalid values."""
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except TypeError, ValueError:
        return None


def _as_float_tuple(value: Any, length: int) -> tuple[float, ...] | None:
    """Convert a value to a float tuple of a fixed length."""
    if not isinstance(value, (list, tuple)) or len(value) != length:
        return None
    try:
        return tuple(float(item) for item in value)
    except TypeError, ValueError:
        return None


def _as_int_tuple(value: Any, length: int) -> tuple[int, ...] | None:
    """Convert a value to an int tuple of a fixed length."""
    if not isinstance(value, (list, tuple)) or len(value) != length:
        return None
    try:
        return tuple(int(item) for item in value)
    except TypeError, ValueError:
        return None


def _sanitize_color_modes(values: Any) -> set[ColorMode]:
    """Parse and validate a collection of color modes."""
    if values is None:
        return set()

    if isinstance(values, (str, ColorMode)):
        raw_values = [values]
    else:
        try:
            raw_values = list(values)
        except TypeError:
            return set()

    modes: set[ColorMode] = set()
    for value in raw_values:
        try:
            mode = ColorMode(value)
        except TypeError, ValueError:
            continue
        if mode != ColorMode.UNKNOWN:
            modes.add(mode)

    if not modes:
        return set()

    try:
        return filter_supported_color_modes(modes)
    except HomeAssistantError:
        return set()


def _sanitize_features(value: Any) -> LightEntityFeature:
    """Keep only light features this integration can forward."""
    if value is None or isinstance(value, bool):
        return LightEntityFeature(0)
    try:
        raw_features = int(value)
    except TypeError, ValueError:
        return LightEntityFeature(0)

    forwardable = int(
        LightEntityFeature.EFFECT
        | LightEntityFeature.FLASH
        | LightEntityFeature.TRANSITION
    )
    return LightEntityFeature(raw_features & forwardable)

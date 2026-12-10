"""Logische lampen: één vaste entiteit, vervangbare bron."""

from __future__ import annotations

from typing import Any

from homeassistant.components.light import (
    DEFAULT_MAX_KELVIN,
    DEFAULT_MIN_KELVIN,
    ColorMode,
    LightEntity,
    LightEntityFeature,
)
from homeassistant.config_entries import ConfigSubentry
from homeassistant.const import ATTR_ENTITY_ID, STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import CONF_CAPABILITY_REMOVED, CONF_LOGICAL_TYPE, LOGICAL_TYPES, SUBENTRY_LOGICAL_DEVICE
from .coordinator import SDMConfigEntry
from .entities import LogicalEntityMixin, logical_device_parent_id

# Parameters van light.turn_on die we ongewijzigd doorgeven aan de bron.
_FORWARD_KEYS = (
    "brightness",
    "color_temp_kelvin",
    "hs_color",
    "xy_color",
    "rgb_color",
    "rgbw_color",
    "rgbww_color",
    "white",
    "effect",
    "transition",
    "flash",
)

# Alle functies van een lamp worden overgenomen.
_SUPPORTED_FEATURES = (
    LightEntityFeature.EFFECT
    | LightEntityFeature.TRANSITION
    | LightEntityFeature.FLASH
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SDMConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    for subentry_id, subentry in entry.subentries.items():
        if subentry.subentry_type != SUBENTRY_LOGICAL_DEVICE or subentry.data.get(CONF_CAPABILITY_REMOVED):
            continue
        type_info = LOGICAL_TYPES.get(subentry.data.get(CONF_LOGICAL_TYPE, ""))
        if type_info is None or type_info["platform"] != "light":
            continue
        async_add_entities(
            [SDMLogicalLight(entry, subentry)], config_subentry_id=logical_device_parent_id(subentry)
        )


def _as_tuple(value: Any) -> tuple | None:
    return tuple(value) if isinstance(value, (list, tuple)) else None


class SDMLogicalLight(LogicalEntityMixin, LightEntity):
    """Geeft opdrachten enkel door aan de actieve bron."""

    def __init__(self, entry: SDMConfigEntry, subentry: ConfigSubentry) -> None:
        self._init_logical(entry, subentry)

    def _source_state(self):
        active = self._active_source()
        return self.hass.states.get(active) if active else None

    def _attr_of_source(self, name: str) -> Any:
        state = self._source_state()
        return None if state is None else state.attributes.get(name)

    # ----- toestand overnemen van de bron -----
    @property
    def is_on(self) -> bool | None:
        state = self._source_state()
        return None if state is None else state.state == STATE_ON

    @property
    def supported_color_modes(self) -> set[ColorMode]:
        modes: set[ColorMode] = set()
        for mode in self._attr_of_source("supported_color_modes") or []:
            try:
                modes.add(ColorMode(mode))
            except ValueError:
                continue
        return modes or {ColorMode.ONOFF}

    @property
    def color_mode(self) -> ColorMode | None:
        try:
            return ColorMode(self._attr_of_source("color_mode"))
        except ValueError:
            return None

    @property
    def supported_features(self) -> LightEntityFeature:
        raw = self._attr_of_source("supported_features") or 0
        return LightEntityFeature(raw) & _SUPPORTED_FEATURES

    @property
    def brightness(self) -> int | None:
        return self._attr_of_source("brightness")

    @property
    def color_temp_kelvin(self) -> int | None:
        return self._attr_of_source("color_temp_kelvin")

    @property
    def min_color_temp_kelvin(self) -> int:
        return self._attr_of_source("min_color_temp_kelvin") or DEFAULT_MIN_KELVIN

    @property
    def max_color_temp_kelvin(self) -> int:
        return self._attr_of_source("max_color_temp_kelvin") or DEFAULT_MAX_KELVIN

    @property
    def hs_color(self) -> tuple[float, float] | None:
        return _as_tuple(self._attr_of_source("hs_color"))

    @property
    def xy_color(self) -> tuple[float, float] | None:
        return _as_tuple(self._attr_of_source("xy_color"))

    @property
    def rgb_color(self) -> tuple[int, int, int] | None:
        return _as_tuple(self._attr_of_source("rgb_color"))

    @property
    def rgbw_color(self) -> tuple[int, int, int, int] | None:
        return _as_tuple(self._attr_of_source("rgbw_color"))

    @property
    def rgbww_color(self) -> tuple[int, int, int, int, int] | None:
        return _as_tuple(self._attr_of_source("rgbww_color"))

    @property
    def effect_list(self) -> list[str] | None:
        return self._attr_of_source("effect_list")

    @property
    def effect(self) -> str | None:
        return self._attr_of_source("effect")

    # ----- opdrachten doorgeven -----
    async def _async_call(self, service: str, data: dict[str, Any]) -> None:
        active = self._active_source()
        if active is None:
            raise HomeAssistantError("Geen beschikbare bron voor dit logische apparaat")
        await self.hass.services.async_call(
            "light",
            service,
            {ATTR_ENTITY_ID: active, **data},
            blocking=True,
            context=self._context,
        )

    @staticmethod
    def _forwarded(kwargs: dict[str, Any], keys: tuple[str, ...]) -> dict[str, Any]:
        data: dict[str, Any] = {}
        for key in keys:
            if kwargs.get(key) is None:
                continue
            value = kwargs[key]
            data[key] = list(value) if isinstance(value, tuple) else value
        return data

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._async_call("turn_on", self._forwarded(kwargs, _FORWARD_KEYS))

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._async_call("turn_off", self._forwarded(kwargs, ("transition",)))

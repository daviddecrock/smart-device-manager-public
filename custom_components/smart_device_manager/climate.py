"""Logisch klimaat (thermostaat / airco)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.climate import (
    ClimateEntity,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.config_entries import ConfigSubentry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import CONF_CAPABILITY_REMOVED, CONF_LOGICAL_TYPE, LOGICAL_TYPES, SUBENTRY_LOGICAL_DEVICE
from .coordinator import SDMConfigEntry
from .entities import LogicalEntityMixin, logical_device_parent_id


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SDMConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    for subentry_id, subentry in entry.subentries.items():
        if subentry.subentry_type != SUBENTRY_LOGICAL_DEVICE or subentry.data.get(CONF_CAPABILITY_REMOVED):
            continue
        type_info = LOGICAL_TYPES.get(subentry.data.get(CONF_LOGICAL_TYPE, ""))
        if type_info is None or type_info["platform"] != "climate":
            continue
        async_add_entities(
            [SDMLogicalClimate(entry, subentry)], config_subentry_id=logical_device_parent_id(subentry)
        )


def _modes(values: Any) -> list[HVACMode]:
    result: list[HVACMode] = []
    for value in values or []:
        try:
            result.append(HVACMode(value))
        except ValueError:
            continue
    return result


class SDMLogicalClimate(LogicalEntityMixin, ClimateEntity):
    """Neemt alle klimaatinstellingen over en geeft opdrachten door."""

    def __init__(self, entry: SDMConfigEntry, subentry: ConfigSubentry) -> None:
        self._init_logical(entry, subentry)

    @property
    def temperature_unit(self):
        """Compatibiliteit met oudere HA-climate-API's."""
        return self.hass.config.units.temperature_unit

    @property
    def native_temperature_unit(self) -> str:
        # Toestanden staan al in de eenheden van je Home Assistant.
        return self.hass.config.units.temperature_unit

    @property
    def supported_features(self) -> ClimateEntityFeature:
        return ClimateEntityFeature(self._src_attr("supported_features") or 0)

    @property
    def hvac_mode(self) -> HVACMode | None:
        state = self._src()
        if state is None:
            return None
        try:
            return HVACMode(state.state)
        except ValueError:
            return None

    @property
    def hvac_modes(self) -> list[HVACMode]:
        return _modes(self._src_attr("hvac_modes")) or [HVACMode.OFF]

    @property
    def hvac_action(self) -> HVACAction | None:
        try:
            return HVACAction(self._src_attr("hvac_action"))
        except ValueError:
            return None

    @property
    def current_temperature(self) -> float | None:
        """Compatibiliteit met de legacy climate-attributen van oudere HA-versies."""
        return self._src_attr("current_temperature")

    @property
    def target_temperature(self) -> float | None:
        """Compatibiliteit met de legacy climate-API van oudere HA-versies."""
        return self._src_attr("temperature")

    @property
    def native_current_temperature(self) -> float | None:
        return self._src_attr("current_temperature")

    @property
    def native_target_temperature(self) -> float | None:
        return self._src_attr("temperature")

    @property
    def native_target_temperature_high(self) -> float | None:
        return self._src_attr("target_temp_high")

    @property
    def native_target_temperature_low(self) -> float | None:
        return self._src_attr("target_temp_low")

    @property
    def target_temperature_step(self) -> float | None:
        return self._src_attr("target_temp_step")

    @property
    def min_temp(self) -> float:
        value = self._src_attr("min_temp")
        return value if value is not None else super().min_temp

    @property
    def max_temp(self) -> float:
        value = self._src_attr("max_temp")
        return value if value is not None else super().max_temp

    @property
    def current_humidity(self) -> float | None:
        return self._src_attr("current_humidity")

    @property
    def target_humidity(self) -> float | None:
        return self._src_attr("humidity")

    @property
    def min_humidity(self) -> float:
        value = self._src_attr("min_humidity")
        return value if value is not None else super().min_humidity

    @property
    def max_humidity(self) -> float:
        value = self._src_attr("max_humidity")
        return value if value is not None else super().max_humidity

    @property
    def preset_mode(self) -> str | None:
        return self._src_attr("preset_mode")

    @property
    def preset_modes(self) -> list[str] | None:
        return self._src_attr("preset_modes")

    @property
    def fan_mode(self) -> str | None:
        return self._src_attr("fan_mode")

    @property
    def fan_modes(self) -> list[str] | None:
        return self._src_attr("fan_modes")

    @property
    def swing_mode(self) -> str | None:
        return self._src_attr("swing_mode")

    @property
    def swing_modes(self) -> list[str] | None:
        return self._src_attr("swing_modes")

    @property
    def swing_horizontal_mode(self) -> str | None:
        return self._src_attr("swing_horizontal_mode")

    @property
    def swing_horizontal_modes(self) -> list[str] | None:
        return self._src_attr("swing_horizontal_modes")

    # ----- opdrachten doorgeven -----
    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        await self._async_forward(
            "climate", "set_hvac_mode", {"hvac_mode": str(hvac_mode)}
        )

    async def async_set_temperature(self, **kwargs: Any) -> None:
        data: dict[str, Any] = {}
        for key in ("temperature", "target_temp_high", "target_temp_low"):
            if kwargs.get(key) is not None:
                data[key] = kwargs[key]
        if kwargs.get("hvac_mode") is not None:
            data["hvac_mode"] = str(kwargs["hvac_mode"])
        await self._async_forward("climate", "set_temperature", data)

    async def async_set_humidity(self, humidity: int) -> None:
        await self._async_forward("climate", "set_humidity", {"humidity": humidity})

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        await self._async_forward(
            "climate", "set_preset_mode", {"preset_mode": preset_mode}
        )

    async def async_set_fan_mode(self, fan_mode: str) -> None:
        await self._async_forward("climate", "set_fan_mode", {"fan_mode": fan_mode})

    async def async_set_swing_mode(self, swing_mode: str) -> None:
        await self._async_forward(
            "climate", "set_swing_mode", {"swing_mode": swing_mode}
        )

    async def async_set_swing_horizontal_mode(self, swing_horizontal_mode: str) -> None:
        await self._async_forward(
            "climate",
            "set_swing_horizontal_mode",
            {"swing_horizontal_mode": swing_horizontal_mode},
        )

    async def async_turn_on(self) -> None:
        await self._async_forward("climate", "turn_on")

    async def async_turn_off(self) -> None:
        await self._async_forward("climate", "turn_off")

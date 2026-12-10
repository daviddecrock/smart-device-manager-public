"""Logische ventilator."""

from __future__ import annotations

from typing import Any

from homeassistant.components.fan import FanEntity, FanEntityFeature
from homeassistant.const import STATE_ON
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
        if type_info is None or type_info["platform"] != "fan":
            continue
        async_add_entities(
            [SDMLogicalFan(entry, subentry)], config_subentry_id=logical_device_parent_id(subentry)
        )


class SDMLogicalFan(LogicalEntityMixin, FanEntity):
    """Neemt snelheid, standen, zwenken en richting over van de bron."""

    def __init__(self, entry: SDMConfigEntry, subentry: ConfigSubentry) -> None:
        self._init_logical(entry, subentry)

    @property
    def supported_features(self) -> FanEntityFeature:
        return FanEntityFeature(self._src_attr("supported_features") or 0)

    @property
    def is_on(self) -> bool | None:
        state = self._src()
        return None if state is None else state.state == STATE_ON

    @property
    def percentage(self) -> int | None:
        return self._src_attr("percentage")

    @property
    def percentage_step(self) -> float:
        return self._src_attr("percentage_step") or 1

    @property
    def preset_modes(self) -> list[str] | None:
        return self._src_attr("preset_modes")

    @property
    def preset_mode(self) -> str | None:
        return self._src_attr("preset_mode")

    @property
    def oscillating(self) -> bool | None:
        return self._src_attr("oscillating")

    @property
    def current_direction(self) -> str | None:
        return self._src_attr("direction")

    # ----- opdrachten doorgeven -----
    async def async_turn_on(
        self,
        percentage: int | None = None,
        preset_mode: str | None = None,
        **kwargs: Any,
    ) -> None:
        data: dict[str, Any] = {}
        if percentage is not None:
            data["percentage"] = percentage
        if preset_mode is not None:
            data["preset_mode"] = preset_mode
        await self._async_forward("fan", "turn_on", data)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._async_forward("fan", "turn_off")

    async def async_set_percentage(self, percentage: int) -> None:
        await self._async_forward("fan", "set_percentage", {"percentage": percentage})

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        await self._async_forward(
            "fan", "set_preset_mode", {"preset_mode": preset_mode}
        )

    async def async_oscillate(self, oscillating: bool) -> None:
        await self._async_forward("fan", "oscillate", {"oscillating": oscillating})

    async def async_set_direction(self, direction: str) -> None:
        await self._async_forward("fan", "set_direction", {"direction": direction})

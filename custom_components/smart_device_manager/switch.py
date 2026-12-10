"""Logische schakelaars: één vaste entiteit, vervangbare bron."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigSubentry
from homeassistant.const import ATTR_ENTITY_ID, STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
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
        if type_info is None or type_info["platform"] != "switch":
            continue
        async_add_entities(
            [SDMLogicalSwitch(entry, subentry)], config_subentry_id=logical_device_parent_id(subentry)
        )


class SDMLogicalSwitch(LogicalEntityMixin, SwitchEntity):
    """Stuurt enkel de actieve bron aan, nooit twee bronnen tegelijk."""

    def __init__(self, entry: SDMConfigEntry, subentry: ConfigSubentry) -> None:
        self._init_logical(entry, subentry)

    @property
    def is_on(self) -> bool | None:
        active = self._active_source()
        if active is None:
            return None
        state = self.hass.states.get(active)
        return state is not None and state.state == STATE_ON

    async def _async_call(self, service: str) -> None:
        active = self._active_source()
        if active is None:
            raise HomeAssistantError("Geen beschikbare bron voor dit logische apparaat")
        await self.hass.services.async_call(
            active.split(".", 1)[0],  # 'switch' of 'light'
            service,
            {ATTR_ENTITY_ID: active},
            blocking=True,
            context=self._context,
        )

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._async_call("turn_on")

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._async_call("turn_off")

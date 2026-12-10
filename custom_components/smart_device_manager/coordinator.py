"""Coördinator: houdt de inventaris bij, zonder polling."""

from __future__ import annotations

from dataclasses import dataclass
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .adapters.home_assistant import build_source_summary
from .adapters.zigbee2mqtt import Zigbee2MqttAdapter
from .const import DOMAIN
from .core.discovery import build_inventory
from .core.storage import SDMStorage

_LOGGER = logging.getLogger(__name__)


class SDMCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Berekent de inventaris en ververst enkel bij wijzigingen."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=None,  # geen polling
        )

    async def _async_update_data(self) -> dict[str, Any]:
        inventory = build_inventory(self.hass)
        inventory["sources"] = build_source_summary(self.hass)
        return inventory

    @callback
    def async_start_listening(self) -> None:
        """Ververs wanneer de device- of entity registry verandert."""

        @callback
        def _registry_changed(_event: Any) -> None:
            self.hass.async_create_task(self.async_request_refresh())

        if self.config_entry is None:
            _LOGGER.error("Cannot subscribe to registry updates without a config entry")
            return
        self.config_entry.async_on_unload(
            self.hass.bus.async_listen(
                dr.EVENT_DEVICE_REGISTRY_UPDATED, _registry_changed
            )
        )
        self.config_entry.async_on_unload(
            self.hass.bus.async_listen(
                er.EVENT_ENTITY_REGISTRY_UPDATED, _registry_changed
            )
        )


@dataclass
class SDMRuntimeData:
    """Alles wat een draaiende config entry nodig heeft."""

    coordinator: SDMCoordinator
    storage: SDMStorage
    zigbee: Zigbee2MqttAdapter


type SDMConfigEntry = ConfigEntry[SDMRuntimeData]

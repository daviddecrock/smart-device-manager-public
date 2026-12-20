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
from .const import (
    CONF_SOURCE_FALLBACK,
    CONF_SOURCE_PRIMARY,
    DOMAIN,
    SUBENTRY_LOGICAL_DEVICE,
)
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
        """Ververs bij registrywijzigingen en registreer expliciete entity-ID-hernoemingen."""

        @callback
        def _registry_changed(_event: Any) -> None:
            self.hass.async_create_task(self.async_request_refresh())

        @callback
        def _entity_registry_changed(event: Any) -> None:
            event_data = event.data if isinstance(event.data, dict) else {}
            if event_data.get("action") == "update":
                old_entity_id = event_data.get("old_entity_id")
                new_entity_id = event_data.get("entity_id")
                if (
                    isinstance(old_entity_id, str)
                    and isinstance(new_entity_id, str)
                    and old_entity_id != new_entity_id
                ):
                    self._record_entity_rename(old_entity_id, new_entity_id)
            self.hass.async_create_task(self.async_request_refresh())

        if self.config_entry is None:
            _LOGGER.error("Cannot subscribe to registry updates without a config entry")
            return
        self._reconcile_source_registry_ids()
        self.config_entry.async_on_unload(
            self.hass.bus.async_listen(
                dr.EVENT_DEVICE_REGISTRY_UPDATED, _registry_changed
            )
        )
        self.config_entry.async_on_unload(
            self.hass.bus.async_listen(
                er.EVENT_ENTITY_REGISTRY_UPDATED, _entity_registry_changed
            )
        )

    @callback
    def _record_entity_rename(self, old_entity_id: str, new_entity_id: str) -> None:
        """Persist a rename proposal without changing any configured SDM source."""
        entry = self.config_entry
        if entry is None:
            return

        registry_entry = er.async_get(self.hass).async_get(new_entity_id)
        if registry_entry is None:
            return

        for subentry in entry.subentries.values():
            if subentry.subentry_type != SUBENTRY_LOGICAL_DEVICE:
                continue
            for role, source_key in (
                ("primary", CONF_SOURCE_PRIMARY),
                ("fallback", CONF_SOURCE_FALLBACK),
            ):
                if subentry.data.get(source_key) != old_entity_id:
                    continue
                pending_records = subentry.data.get("_sdm_pending_source_renames")
                pending_records = dict(pending_records) if isinstance(pending_records, dict) else {}
                pending = pending_records.get(role)
                if isinstance(pending, dict):
                    # Never silently replace an unresolved proposal with a newer event.
                    if pending.get("old_entity_id") != old_entity_id:
                        _LOGGER.warning(
                            "SDM source rename proposal already pending for %s",
                            subentry.subentry_id,
                        )
                        continue
                saved_ids = subentry.data.get("_sdm_source_registry_ids")
                saved_ids = dict(saved_ids) if isinstance(saved_ids, dict) else {}
                if saved_ids.get(role) not in (None, registry_entry.id):
                    _LOGGER.warning(
                        "SDM ignored entity rename with a changed registry identity for %s",
                        subentry.subentry_id,
                    )
                    continue
                saved_ids[role] = registry_entry.id
                updated = dict(subentry.data)
                updated["_sdm_source_registry_ids"] = saved_ids
                pending_records[role] = {
                    "old_entity_id": old_entity_id,
                    "new_entity_id": new_entity_id,
                    "registry_entry_id": registry_entry.id,
                    "source_role": role,
                }
                updated["_sdm_pending_source_renames"] = pending_records
                self.hass.config_entries.async_update_subentry(
                    entry, subentry, data=updated
                )
                _LOGGER.warning(
                    "SDM detected a physical source entity_id rename for %s: %s -> %s; awaiting administrator confirmation",
                    subentry.subentry_id,
                    old_entity_id,
                    new_entity_id,
                )


    @callback
    def _reconcile_source_registry_ids(self) -> None:
        """Persist stable registry IDs and recover renames missed while SDM was unloaded."""
        entry = self.config_entry
        if entry is None:
            return

        registry = er.async_get(self.hass)
        entries_by_id = {item.id: item for item in registry.entities.values()}
        for subentry in entry.subentries.values():
            if subentry.subentry_type != SUBENTRY_LOGICAL_DEVICE:
                continue
            updated = dict(subentry.data)
            saved_ids = updated.get("_sdm_source_registry_ids")
            saved_ids = dict(saved_ids) if isinstance(saved_ids, dict) else {}
            pending_records = updated.get("_sdm_pending_source_renames")
            pending_records = dict(pending_records) if isinstance(pending_records, dict) else {}
            changed = False

            for role, source_key in (
                ("primary", CONF_SOURCE_PRIMARY),
                ("fallback", CONF_SOURCE_FALLBACK),
            ):
                source_entity_id = updated.get(source_key)
                if not isinstance(source_entity_id, str):
                    continue
                current = registry.async_get(source_entity_id)
                if current is not None:
                    previous_id = saved_ids.get(role)
                    if previous_id is None:
                        saved_ids[role] = current.id
                        changed = True
                    elif previous_id != current.id:
                        _LOGGER.warning(
                            "SDM source registry identity changed for %s (%s); keeping the original identity baseline",
                            subentry.subentry_id,
                            role,
                        )
                    continue

                previous_registry_id = saved_ids.get(role)
                renamed = entries_by_id.get(previous_registry_id)
                if (
                    isinstance(previous_registry_id, str)
                    and renamed is not None
                    and renamed.entity_id != source_entity_id
                    and role not in pending_records
                ):
                    pending_records[role] = {
                        "old_entity_id": source_entity_id,
                        "new_entity_id": renamed.entity_id,
                        "registry_entry_id": renamed.id,
                        "source_role": role,
                    }
                    changed = True
                    _LOGGER.warning(
                        "SDM recovered an entity_id rename while unloaded for %s: %s -> %s; awaiting administrator confirmation",
                        subentry.subentry_id,
                        source_entity_id,
                        renamed.entity_id,
                    )

            if saved_ids != updated.get("_sdm_source_registry_ids"):
                updated["_sdm_source_registry_ids"] = saved_ids
                changed = True
            if pending_records != updated.get("_sdm_pending_source_renames", {}):
                if pending_records:
                    updated["_sdm_pending_source_renames"] = pending_records
                else:
                    updated.pop("_sdm_pending_source_renames", None)
                changed = True
            if changed:
                self.hass.config_entries.async_update_subentry(
                    entry, subentry, data=updated
                )


@dataclass
class SDMRuntimeData:
    """Alles wat een draaiende config entry nodig heeft."""

    coordinator: SDMCoordinator
    storage: SDMStorage
    zigbee: Zigbee2MqttAdapter


type SDMConfigEntry = ConfigEntry[SDMRuntimeData]

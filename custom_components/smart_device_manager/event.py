"""Logische knoppen: één vaste entiteit, vervangbare Zigbee-knop."""

from __future__ import annotations

from collections.abc import Callable
from functools import partial
import json
import logging
from typing import Any

from homeassistant.components.event import EventEntity
from homeassistant.config_entries import ConfigSubentry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import (
    CONF_CAPABILITY_REMOVED,
    CONF_EVENT_MAP,
    CONF_EVENT_TYPES,
    CONF_LOGICAL_TYPE,
    CONF_SOURCE_FALLBACK,
    CONF_SOURCE_PRIMARY,
    LOGICAL_TYPES,
    SUBENTRY_LOGICAL_DEVICE,
)
from .coordinator import SDMConfigEntry
from .core.events import parse_event_map
from .entities import logical_device_info, logical_device_parent_id
from .adapters.zigbee2mqtt.topics import build_device_topic

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SDMConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    for subentry_id, subentry in entry.subentries.items():
        if subentry.subentry_type != SUBENTRY_LOGICAL_DEVICE or subentry.data.get(CONF_CAPABILITY_REMOVED):
            continue
        type_info = LOGICAL_TYPES.get(subentry.data.get(CONF_LOGICAL_TYPE, ""))
        if type_info is None or type_info["platform"] != "event":
            continue
        async_add_entities(
            [SDMLogicalButton(entry, subentry)], config_subentry_id=logical_device_parent_id(subentry)
        )


class SDMLogicalButton(EventEntity):
    """Geeft de acties van één of twee Zigbee-knoppen door onder een vaste naam.

    Anders dan bij schakelaars en sensoren werken hier beide bronnen: een druk
    op de knop is een losse handeling, geen toestand die kan botsen.
    """

    _attr_should_poll = False
    _attr_has_entity_name = True
    _attr_name = None

    def __init__(self, entry: SDMConfigEntry, subentry: ConfigSubentry) -> None:
        data = subentry.data
        self._zigbee = entry.runtime_data.zigbee
        # Legacy-configuraties kunnen dezelfde fysieke bron tweemaal bevatten.
        # Abonneer dan slechts één keer om dubbele HA-events te voorkomen.
        self._names: list[str] = []
        seen_names: set[str] = set()
        for name in (
            data.get(CONF_SOURCE_PRIMARY),
            data.get(CONF_SOURCE_FALLBACK),
        ):
            if not isinstance(name, str) or not name or name in seen_names:
                continue
            seen_names.add(name)
            try:
                build_device_topic(self._zigbee.base_topic, name)
            except ValueError:
                _LOGGER.warning(
                    "Ongeldige Zigbee2MQTT-apparaatnaam voor een logische knop; "
                    "de bron wordt uitgeschakeld"
                )
                continue
            self._names.append(name)
        self._map, _ = parse_event_map(data.get(CONF_EVENT_MAP))
        raw_event_types = data.get(CONF_EVENT_TYPES, [])
        self._attr_event_types = (
            list(dict.fromkeys(
                value for value in raw_event_types
                if isinstance(value, str) and value
            ))
            if isinstance(raw_event_types, (list, tuple))
            else []
        )
        self._attr_unique_id = subentry.subentry_id
        self._attr_device_info = logical_device_info(entry, subentry)
        self._unsubscribers: list[Callable[[], None]] = []
        self._coordinator = entry.runtime_data.coordinator
        self._removed = False

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if self._removed:
            return

        self._unsubscribers.append(
            self._coordinator.async_add_listener(self._handle_coordinator_update)
        )
        for name in self._names:
            if self._removed:
                return

            unsubscribe = await self._zigbee.async_subscribe_device(
                name, partial(self._handle_message, name)
            )
            if unsubscribe is not None:
                if self._removed:
                    unsubscribe()
                else:
                    self._unsubscribers.append(unsubscribe)

    async def async_will_remove_from_hass(self) -> None:
        self._removed = True
        for unsubscribe in self._unsubscribers:
            unsubscribe()
        self._unsubscribers.clear()

    @callback
    def _handle_coordinator_update(self) -> None:
        """Werk de beschikbaarheid bij wanneer de MQTT-status verandert."""
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        if not self._names:
            return False
        if (
            not self._zigbee.mqtt_available
            or self._zigbee.bridge_state == "offline"
            or self._zigbee.inventory_refresh_required
        ):
            return False
        # Vóór de eerste apparatenlijst is de aanwezigheid nog onbekend.
        # Daarna moet de bron in de actuele lijst staan én niet offline zijn.
        # Zo blijft opstarten veilig, maar worden verdwenen apparaten herkend.
        if not self._zigbee.devices_received:
            return True
        known = {
            device.get("friendly_name")
            for device in self._zigbee.real_devices
        }
        return any(
            name in known and self._zigbee.availability.get(name) != "offline"
            for name in self._names
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"bronnen": self._names}

    @callback
    def _handle_message(self, source: str, msg: Any) -> None:
        if (
            self._removed
            or getattr(msg, "retain", False)
            or not self._zigbee.mqtt_available
            or self._zigbee.bridge_state == "offline"
            or self._zigbee.inventory_refresh_required
        ):
            # Negeer bewaarde berichten en late drukken totdat na een
            # onderbreking een verse bridge/devices-lijst is ontvangen.
            return
        if self._zigbee.devices_received:
            known_sources = {
                device.get("friendly_name")
                for device in self._zigbee.real_devices
            }
            if (
                source not in known_sources
                or self._zigbee.availability.get(source) == "offline"
            ):
                # Een tweede knopbron kan nog actief zijn terwijl de eerste knop
                # verdwenen of offline is; valideer elke bron afzonderlijk.
                return
        try:
            data = json.loads(msg.payload)
        except (TypeError, ValueError):
            return
        action = data.get("action") if isinstance(data, dict) else None
        if not action or not isinstance(action, str):
            return
        event_type = self._map.get(action, action)
        if event_type not in self._attr_event_types:
            _LOGGER.warning(
                "Actie '%s' van %s is niet bekend bij dit logische apparaat", action, source
            )
            return
        self._trigger_event(event_type, {"bron": source, "bron_actie": action})
        self.async_write_ha_state()

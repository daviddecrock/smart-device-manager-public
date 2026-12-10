"""Inventaris van bestaande apparaten en entiteiten in Home Assistant."""

from __future__ import annotations

from collections import Counter
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from ..const import DOMAIN


def build_inventory(hass: HomeAssistant) -> dict[str, Any]:
    """Lees de device- en entity registry (alleen lezen, niets wijzigen)."""
    device_registry = dr.async_get(hass)
    entity_registry = er.async_get(hass)

    devices_per_integration: Counter[str] = Counter()
    device_total = 0
    for device in device_registry.devices:
        domains = {identifier[0] for identifier in device.identifiers}
        if DOMAIN in domains:
            continue  # onze eigen apparaten overslaan
        device_total += 1
        for domain in domains:
            devices_per_integration[domain] += 1

    entities_per_integration: Counter[str] = Counter()
    entities_per_platform: Counter[str] = Counter()
    entity_total = 0
    for entry in entity_registry.entities.values():
        if entry.platform == DOMAIN:
            continue
        entity_total += 1
        entities_per_integration[entry.platform] += 1
        entities_per_platform[entry.domain] += 1

    return {
        "devices": device_total,
        "entities": entity_total,
        "devices_per_integration": dict(devices_per_integration.most_common()),
        "entities_per_integration": dict(entities_per_integration.most_common()),
        "entities_per_platform": dict(entities_per_platform.most_common()),
    }


def entities_of_integration(
    hass: HomeAssistant, integration: str, limit: int = 200
) -> list[dict[str, Any]]:
    """Lijst van entiteiten van één integratie (bv. 'modbus'), alleen lezen."""
    entity_registry = er.async_get(hass)
    result: list[dict[str, Any]] = []
    for entry in entity_registry.entities.values():
        if entry.platform != integration:
            continue
        result.append(
            {
                "entity_id": entry.entity_id,
                "name": entry.name or entry.original_name,
                "device_class": entry.device_class or entry.original_device_class,
                "unit": entry.unit_of_measurement,
                "disabled": entry.disabled,
            }
        )
        if len(result) >= limit:
            break
    return result

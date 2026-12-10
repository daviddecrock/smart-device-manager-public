"""Home Assistant-adapter: classificeert bestaande entiteiten (alleen lezen)."""

from __future__ import annotations

from collections import Counter
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from ...const import DOMAIN
from ...core.capability_manager import classify_entity

# Zigbee2MQTT lezen we via onze eigen adapter; de rest is ruis voor dit overzicht.
EXCLUDED_INTEGRATIONS = frozenset(
    {"mqtt", "mobile_app", "hassio", "hacs", "browser_mod", DOMAIN}
)


def build_source_summary(hass: HomeAssistant) -> dict[str, Any]:
    """Per integratie: welke mogelijkheden bieden de actieve entiteiten aan?"""
    registry = er.async_get(hass)
    entity_counts: Counter[str] = Counter()
    capabilities: dict[str, Counter[str]] = {}

    for entry in registry.entities.values():
        platform = entry.platform
        if platform in EXCLUDED_INTEGRATIONS or platform == entry.domain:
            continue  # uitgesloten integraties en helpers (input_*, automation, ...)
        if entry.disabled_by is not None or entry.entity_category is not None:
            continue  # uitgeschakeld, of instelling/diagnostiek
        capability = classify_entity(
            entry.domain,
            entry.device_class or entry.original_device_class,
            entry.unit_of_measurement,
        )
        if capability is None:
            continue
        entity_counts[platform] += 1
        capabilities.setdefault(platform, Counter())[capability] += 1

    return {
        platform: {
            "entities": entity_counts[platform],
            "capabilities": dict(counter.most_common()),
        }
        for platform, counter in sorted(capabilities.items())
    }

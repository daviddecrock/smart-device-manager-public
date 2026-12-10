"""Capability snapshots for Home Assistant entities and their physical device."""

from __future__ import annotations

from typing import Any

from homeassistant.components.climate import ClimateEntityFeature
from homeassistant.components.cover import CoverEntityFeature
from homeassistant.components.fan import FanEntityFeature
from homeassistant.components.light import ColorMode, LightEntityFeature
from homeassistant.components.lock import LockEntityFeature
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from ...const import DOMAIN
from ...core.capability_manager import classify_entity


def _has_feature(raw: Any, feature: Any) -> bool:
    try:
        return bool(int(raw or 0) & int(feature))
    except (TypeError, ValueError):
        return False


def capabilities_for_entity(
    domain: str,
    device_class: str | None,
    unit: str | None,
    attributes: dict[str, Any] | None = None,
) -> list[str]:
    """Return stable capability names derived from registry metadata and live attributes."""
    attrs = attributes or {}
    capabilities: set[str] = set()
    base = classify_entity(domain, device_class, unit)
    if base:
        capabilities.add(base)

    raw_features = attrs.get("supported_features", 0)
    if domain == "cover":
        if _has_feature(raw_features, CoverEntityFeature.SET_POSITION):
            capabilities.add("cover_position")
        if any(
            _has_feature(raw_features, feature)
            for feature in (
                CoverEntityFeature.OPEN_TILT,
                CoverEntityFeature.CLOSE_TILT,
                CoverEntityFeature.STOP_TILT,
                CoverEntityFeature.SET_TILT_POSITION,
            )
        ):
            capabilities.add("cover_tilt")
        if _has_feature(raw_features, CoverEntityFeature.SPEED):
            capabilities.add("cover_speed")

    elif domain == "light":
        modes = {str(mode) for mode in attrs.get("supported_color_modes", []) or []}
        if modes - {ColorMode.ONOFF.value}:
            capabilities.add("brightness")
        if ColorMode.COLOR_TEMP.value in modes:
            capabilities.add("color_temp")
        if modes.intersection(
            {
                ColorMode.HS.value,
                ColorMode.XY.value,
                ColorMode.RGB.value,
                ColorMode.RGBW.value,
                ColorMode.RGBWW.value,
            }
        ):
            capabilities.add("color")
        if _has_feature(raw_features, LightEntityFeature.EFFECT):
            capabilities.add("light_effect")
        if _has_feature(raw_features, LightEntityFeature.TRANSITION):
            capabilities.add("light_transition")
        if _has_feature(raw_features, LightEntityFeature.FLASH):
            capabilities.add("light_flash")

    elif domain == "climate":
        for flag, capability in (
            (ClimateEntityFeature.TARGET_TEMPERATURE, "climate_target_temperature"),
            (ClimateEntityFeature.TARGET_TEMPERATURE_RANGE, "climate_target_temperature_range"),
            (ClimateEntityFeature.TARGET_HUMIDITY, "climate_target_humidity"),
            (ClimateEntityFeature.FAN_MODE, "climate_fan_mode"),
            (ClimateEntityFeature.PRESET_MODE, "climate_preset_mode"),
            (ClimateEntityFeature.SWING_MODE, "climate_swing_mode"),
            (ClimateEntityFeature.TURN_ON, "climate_turn_on"),
            (ClimateEntityFeature.TURN_OFF, "climate_turn_off"),
            (ClimateEntityFeature.SWING_HORIZONTAL_MODE, "climate_swing_horizontal_mode"),
        ):
            if _has_feature(raw_features, flag):
                capabilities.add(capability)

    elif domain == "fan":
        for flag, capability in (
            (FanEntityFeature.SET_SPEED, "fan_speed"),
            (FanEntityFeature.OSCILLATE, "fan_oscillate"),
            (FanEntityFeature.DIRECTION, "fan_direction"),
            (FanEntityFeature.PRESET_MODE, "fan_preset_mode"),
        ):
            if _has_feature(raw_features, flag):
                capabilities.add(capability)

    elif domain == "lock" and _has_feature(raw_features, LockEntityFeature.OPEN):
        capabilities.add("lock_open")

    return sorted(capabilities)


def build_device_capability_snapshot(
    hass: HomeAssistant,
    source_entity_id: str,
    *,
    entity_registry: Any | None = None,
    device_registry: Any | None = None,
    entities_by_device: dict[str, list[Any]] | None = None,
) -> dict[str, Any]:
    """Read the selected source and its Home Assistant device siblings without mutation."""
    entity_registry = entity_registry or er.async_get(hass)
    source_entry = entity_registry.async_get(source_entity_id)
    if source_entry is None or source_entry.platform == DOMAIN:
        return {
            "status": "source_missing",
            "complete": False,
            "source_entity_id": source_entity_id,
            "device_id": None,
            "capabilities": [],
            "entities": [],
        }

    source_state = hass.states.get(source_entity_id)
    if (
        source_entry.disabled_by is not None
        or source_state is None
        or source_state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN)
    ):
        return {
            "status": "temporarily_unavailable",
            "complete": False,
            "source_entity_id": source_entity_id,
            "device_id": source_entry.device_id,
            "capabilities": [],
            "entities": [],
        }

    device_id = source_entry.device_id
    registry_entries = [source_entry]
    complete = True
    if device_id:
        registry = device_registry if device_registry is not None else dr.async_get(hass)
        device = registry.async_get(device_id)
        if device is None:
            complete = False
        else:
            device_entities = (
                entities_by_device.get(device_id, [])
                if entities_by_device is not None
                else entity_registry.entities.values()
            )
            registry_entries = [
                item
                for item in device_entities
                if item.device_id == device_id
                and item.platform != DOMAIN
                and item.disabled_by is None
            ]
            if source_entry not in registry_entries:
                registry_entries.append(source_entry)

    entities: list[dict[str, Any]] = []
    all_capabilities: set[str] = set()
    for item in registry_entries:
        if item.entity_category is not None:
            continue
        state = hass.states.get(item.entity_id)
        state_available = (
            state is not None
            and state.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN)
        )
        attributes = dict(state.attributes) if state_available else {}
        if item.entity_id != source_entity_id:
            # Sibling entities contribute their stable domain/class/unit
            # capability; feature flags are reconciled on the selected source.
            attributes.pop("supported_features", None)
            attributes.pop("supported_color_modes", None)
        device_class = (
            (state.attributes.get("device_class") if state_available else None)
            or item.device_class
            or getattr(item, "original_device_class", None)
        )
        unit = (
            (state.attributes.get("unit_of_measurement") if state_available else None)
            or item.unit_of_measurement
        )
        if item.entity_id != source_entity_id and not state_available:
            # Only a sibling that SDM can represent can make this inventory
            # incomplete. Unsupported HA domains (for example button entities)
            # must not block reconciliation merely because they have no state.
            if classify_entity(item.domain, device_class, unit) is not None:
                # A missing or unavailable enabled sibling is not evidence
                # that its physical capability disappeared.
                complete = False
            continue
        capabilities = capabilities_for_entity(item.domain, device_class, unit, attributes)
        if not capabilities:
            continue
        all_capabilities.update(capabilities)
        entities.append(
            {
                "entity_id": item.entity_id,
                "name": (state.name if state is not None else None) or getattr(item, "name", None) or getattr(item, "original_name", None) or item.entity_id,
                "domain": item.domain,
                "device_class": device_class,
                "unit": unit,
                "enabled": item.disabled_by is None,
                "available": state_available,
                "capabilities": capabilities,
            }
        )

    entities.sort(key=lambda entity: entity["entity_id"])
    return {
        "status": "available",
        "complete": complete,
        "source_entity_id": source_entity_id,
        "device_id": device_id,
        "capabilities": sorted(all_capabilities),
        "entities": entities,
    }

def build_device_capability_snapshot_for_device(
    hass: HomeAssistant,
    device_id: str,
) -> dict[str, Any]:
    """Discover all supported, enabled entities attached to one HA device."""
    device_registry = dr.async_get(hass)
    device = device_registry.async_get(device_id)
    if device is None:
        return {
            "status": "source_missing",
            "complete": False,
            "source_entity_id": None,
            "device_id": device_id,
            "capabilities": [],
            "entities": [],
        }

    entity_registry = er.async_get(hass)
    device_entities = [
        item
        for item in entity_registry.entities.values()
        if item.device_id == device_id
        and item.platform != DOMAIN
        and item.disabled_by is None
        and item.entity_category is None
        and classify_entity(
            item.domain,
            item.device_class or getattr(item, "original_device_class", None),
            item.unit_of_measurement,
        )
        is not None
    ]
    if not device_entities:
        return {
            "status": "no_supported_entities",
            "complete": True,
            "source_entity_id": None,
            "device_id": device_id,
            "capabilities": [],
            "entities": [],
        }

    available_sources = [
        item
        for item in device_entities
        if (state := hass.states.get(item.entity_id)) is not None
        and state.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN)
    ]
    if not available_sources:
        return {
            "status": "temporarily_unavailable",
            "complete": False,
            "source_entity_id": None,
            "device_id": device_id,
            "capabilities": [],
            "entities": [],
        }

    # The existing snapshot builder uses one available entity as its anchor,
    # then inspects every enabled sibling. An unavailable supported sibling
    # makes the result incomplete, so the creation flow cannot silently omit it.
    source = sorted(available_sources, key=lambda item: item.entity_id)[0]
    return build_device_capability_snapshot(
        hass,
        source.entity_id,
        entity_registry=entity_registry,
        device_registry=device_registry,
        entities_by_device={device_id: device_entities},
    )

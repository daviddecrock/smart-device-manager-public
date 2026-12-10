"""Conservative compatibility checks for rollback to a logical device's current source."""

from __future__ import annotations

from typing import Any


_SERVICE_CAPABILITIES: dict[tuple[str, str], frozenset[str]] = {
    ("cover", "open_cover"): frozenset({"cover"}),
    ("cover", "close_cover"): frozenset({"cover"}),
    ("cover", "stop_cover"): frozenset({"cover"}),
    ("cover", "toggle"): frozenset({"cover"}),
    ("cover", "set_cover_position"): frozenset({"cover", "cover_position"}),
    ("cover", "open_cover_tilt"): frozenset({"cover", "cover_tilt"}),
    ("cover", "close_cover_tilt"): frozenset({"cover", "cover_tilt"}),
    ("cover", "stop_cover_tilt"): frozenset({"cover", "cover_tilt"}),
    ("cover", "set_cover_tilt_position"): frozenset({"cover", "cover_tilt"}),
    ("cover", "set_cover_speed"): frozenset({"cover", "cover_speed"}),
    ("light", "turn_on"): frozenset({"light"}),
    ("light", "turn_off"): frozenset({"light"}),
    ("light", "toggle"): frozenset({"light"}),
    ("switch", "turn_on"): frozenset({"switch"}),
    ("switch", "turn_off"): frozenset({"switch"}),
    ("switch", "toggle"): frozenset({"switch"}),
    ("climate", "set_temperature"): frozenset({"climate", "climate_target_temperature"}),
    ("climate", "set_humidity"): frozenset({"climate", "climate_target_humidity"}),
    ("climate", "set_fan_mode"): frozenset({"climate", "climate_fan_mode"}),
    ("climate", "set_preset_mode"): frozenset({"climate", "climate_preset_mode"}),
    ("climate", "set_swing_mode"): frozenset({"climate", "climate_swing_mode"}),
    ("climate", "set_swing_horizontal_mode"): frozenset({"climate", "climate_swing_horizontal_mode"}),
    ("climate", "turn_on"): frozenset({"climate", "climate_turn_on"}),
    ("climate", "turn_off"): frozenset({"climate", "climate_turn_off"}),
    ("fan", "turn_on"): frozenset({"fan"}),
    ("fan", "turn_off"): frozenset({"fan"}),
    ("fan", "toggle"): frozenset({"fan"}),
    ("fan", "set_percentage"): frozenset({"fan", "fan_speed"}),
    ("fan", "set_preset_mode"): frozenset({"fan", "fan_preset_mode"}),
    ("fan", "oscillate"): frozenset({"fan", "fan_oscillate"}),
    ("fan", "set_direction"): frozenset({"fan", "fan_direction"}),
    ("lock", "lock"): frozenset({"lock"}),
    ("lock", "unlock"): frozenset({"lock"}),
    ("lock", "open"): frozenset({"lock", "lock_open"}),
}


def required_capabilities_for_action(action: Any) -> set[str] | None:
    """Return required capabilities for a statically understood HA service action.

    None means the action is dynamic, generic, or not covered by the explicit
    service map. Callers must treat that as unknown and require manual review.
    """
    if not isinstance(action, dict):
        return None
    service = action.get("action", action.get("service"))
    if not isinstance(service, str) or service.count(".") != 1:
        return None
    domain, service_name = service.split(".", 1)
    required = _SERVICE_CAPABILITIES.get((domain, service_name))
    if required is None:
        return None
    capabilities = set(required)
    data = action.get("data", action.get("service_data", {}))
    if data is None:
        data = {}
    if not isinstance(data, dict):
        return None

    if domain == "light":
        if {"brightness", "brightness_pct", "brightness_step", "brightness_step_pct"} & data.keys():
            capabilities.add("brightness")
        if {"color_temp", "color_temp_kelvin", "kelvin"} & data.keys():
            capabilities.add("color_temp")
        if {"hs_color", "xy_color", "rgb_color", "rgbw_color", "rgbww_color"} & data.keys():
            capabilities.add("color")
        if "effect" in data:
            capabilities.add("light_effect")
        if "transition" in data:
            capabilities.add("light_transition")
        if "flash" in data:
            capabilities.add("light_flash")
    elif domain == "climate" and service_name == "set_temperature":
        if "target_temp_high" in data or "target_temp_low" in data:
            capabilities.discard("climate_target_temperature")
            capabilities.add("climate_target_temperature_range")
    elif domain == "fan":
        if "percentage" in data or "percentage_step" in data:
            capabilities.add("fan_speed")
        if "preset_mode" in data:
            capabilities.add("fan_preset_mode")
        if "oscillating" in data:
            capabilities.add("fan_oscillate")
        if "direction" in data:
            capabilities.add("fan_direction")
    return capabilities


def _source_entity(snapshot: Any) -> dict[str, Any] | None:
    if not isinstance(snapshot, dict):
        return None
    source_id = snapshot.get("source_entity_id")
    entities = snapshot.get("entities")
    if not isinstance(source_id, str) or not isinstance(entities, list):
        return None
    matches = [
        item for item in entities
        if isinstance(item, dict) and item.get("entity_id") == source_id
    ]
    return matches[0] if len(matches) == 1 else None


def source_entity_capabilities(snapshot: Any) -> set[str] | None:
    """Return the exact capability set for the selected source entity."""
    entity = _source_entity(snapshot)
    if entity is None:
        return None
    capabilities = entity.get("capabilities")
    if not isinstance(capabilities, list) or any(
        not isinstance(item, str) or not item for item in capabilities
    ):
        return None
    return set(capabilities)


def assess_current_source_compatibility(
    original_snapshot: Any,
    current_snapshot: Any,
    *,
    required_capabilities: set[str] | None = None,
    reference_kind: str = "entity",
    require_complete: bool = False,
) -> dict[str, Any]:
    """Fail closed unless the current source proves the reference can be retained."""
    if not isinstance(original_snapshot, dict) or not isinstance(current_snapshot, dict):
        return {"status": "unknown", "reason": "rollback_source_signature_missing"}
    if original_snapshot.get("status") != "available":
        return {"status": "unknown", "reason": "rollback_original_source_signature_incomplete"}
    if current_snapshot.get("status") != "available":
        return {"status": "unknown", "reason": "rollback_current_source_unavailable"}
    if require_complete and (
        original_snapshot.get("complete") is not True
        or current_snapshot.get("complete") is not True
    ):
        return {"status": "unknown", "reason": "rollback_source_inventory_incomplete"}

    original = _source_entity(original_snapshot)
    current = _source_entity(current_snapshot)
    if original is None or current is None:
        return {"status": "unknown", "reason": "rollback_source_entity_signature_missing"}
    if (
        original.get("available") is not True
        or original.get("enabled") is not True
        or current.get("available") is not True
        or current.get("enabled") is not True
    ):
        return {"status": "unknown", "reason": "rollback_source_entity_unavailable"}

    for key in ("domain", "device_class", "unit"):
        original_value = original.get(key)
        current_value = current.get(key)
        if original_value != current_value:
            return {
                "status": "incompatible",
                "reason": f"rollback_source_{key}_incompatible",
                "original": original_value,
                "current": current_value,
            }

    if required_capabilities is None:
        if reference_kind == "action":
            return {"status": "unknown", "reason": "rollback_action_capability_unknown"}
        original_capabilities = set(original.get("capabilities", []))
        required_capabilities = {
            capability for capability in original_capabilities
            if capability in {
                "light", "switch", "cover", "climate", "fan", "lock",
                "motion", "contact", "temperature", "humidity", "power",
                "energy", "illuminance", "pressure", "sensor", "binary_sensor",
            }
        }
        if not required_capabilities:
            return {"status": "unknown", "reason": "rollback_reference_capability_unknown"}

    current_capabilities = set(current.get("capabilities", []))
    missing = sorted(set(required_capabilities) - current_capabilities)
    if missing:
        return {
            "status": "incompatible",
            "reason": "rollback_source_missing_capabilities",
            "missing_capabilities": missing,
        }
    return {
        "status": "compatible",
        "reason": None,
        "required_capabilities": sorted(required_capabilities),
    }

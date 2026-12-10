"""Read-only runtime usage classification for SDM overview data.

Lookup callbacks and limits are injectable so the overview facade retains its
existing test hooks and callers without coupling this module to panel state.
"""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.core import HomeAssistant


_LOGGER = logging.getLogger(__name__)

_MAX_DASHBOARD_RUNTIME_LOOKUPS = 500
_MAX_YAML_RUNTIME_LOOKUPS = 500


def _discover_runtime_device_usage(
    hass: HomeAssistant, device_id: str
) -> dict[str, Any]:
    """Find loaded usage in HA automation, script, group, and YAML scene indexes."""
    categories: dict[str, dict[str, Any]] = {}
    for kind, module_name, function_name in (
        ("automations", "homeassistant.components.automation", "automations_with_device"),
        ("scripts", "homeassistant.components.script", "scripts_with_device"),
    ):
        try:
            module = __import__(module_name, fromlist=[function_name])
            finder = getattr(module, function_name)
            entity_ids = sorted(set(finder(hass, device_id)))
        except (ImportError, AttributeError):
            categories[kind] = {"status": "unavailable", "entity_ids": []}
        except Exception:  # Runtime discovery must never break the overview.
            _LOGGER.debug("Runtime %s usage discovery failed for device %s", kind, device_id, exc_info=True)
            categories[kind] = {"status": "lookup_error", "entity_ids": []}
        else:
            categories[kind] = {"status": "available", "entity_ids": entity_ids}

    available = [
        item for item in categories.values() if item["status"] == "available"
    ]
    failed = [
        item for item in categories.values() if item["status"] != "available"
    ]
    matches = any(item["entity_ids"] for item in available)
    if matches:
        status = "matched"
    elif len(available) == len(categories):
        status = "not_found_in_loaded_resources"
    elif available:
        status = "partial"
    elif any(item["status"] == "lookup_error" for item in failed):
        status = "lookup_error"
    else:
        status = "unavailable"

    return {"status": status, **categories}


def _discover_runtime_entity_usage(
    hass: HomeAssistant, entity_id: str
) -> dict[str, Any]:
    """Find loaded automations/scripts using HA's supported runtime indexes."""
    categories: dict[str, dict[str, Any]] = {}
    for kind, module_name, function_name in (
        ("automations", "homeassistant.components.automation", "automations_with_entity"),
        ("scripts", "homeassistant.components.script", "scripts_with_entity"),
        ("groups", "homeassistant.components.group", "groups_with_entity"),
        (
            "homeassistant_yaml_scenes",
            "homeassistant.components.homeassistant.scene",
            "scenes_with_entity",
        ),
    ):
        try:
            module = __import__(module_name, fromlist=[function_name])
            finder = getattr(module, function_name)
            entity_ids = sorted(set(finder(hass, entity_id)))
        except (ImportError, AttributeError):
            categories[kind] = {"status": "unavailable", "entity_ids": []}
        except Exception:  # Runtime discovery must never break the overview.
            _LOGGER.debug("Runtime %s usage discovery failed for entity %s", kind, entity_id, exc_info=True)
            categories[kind] = {"status": "lookup_error", "entity_ids": []}
        else:
            categories[kind] = {"status": "available", "entity_ids": entity_ids}

    available = [
        item for item in categories.values() if item["status"] == "available"
    ]
    failed = [
        item for item in categories.values() if item["status"] != "available"
    ]
    matches = any(item["entity_ids"] for item in available)
    if matches:
        status = "matched"
    elif len(available) == len(categories):
        status = "not_found_in_loaded_resources"
    elif available:
        status = "partial"
    elif any(item["status"] == "lookup_error" for item in failed):
        status = "lookup_error"
    else:
        status = "unavailable"

    return {"status": status, **categories}


def _classify_yaml_entity_runtime_usage(
    hass: HomeAssistant,
    discovery: dict[str, Any],
    *,
    lookup: Any = _discover_runtime_entity_usage,
    max_lookups: int = _MAX_YAML_RUNTIME_LOOKUPS,
) -> None:
    """Enrich static YAML entity references with read-only runtime evidence."""
    references = discovery.get("references", [])
    cache: dict[str, dict[str, Any]] = {}
    counts = {
        "matched": 0,
        "not_found_in_loaded_resources": 0,
        "partial": 0,
        "lookup_error": 0,
        "unavailable": 0,
        "not_checked_limit": 0,
    }

    for reference in references:
        entity_id = reference["entity_id"]
        if entity_id not in cache:
            if len(cache) >= max_lookups:
                reference["runtime_usage"] = {
                    "status": "not_checked_limit",
                    "reason": "unique_entity_lookup_limit",
                }
                counts["not_checked_limit"] += 1
                continue
            cache[entity_id] = lookup(hass, entity_id)
        usage = cache[entity_id]
        reference["runtime_usage"] = usage
        counts[usage["status"]] += 1

    if not references:
        lookup_status = "not_required"
    elif counts["not_checked_limit"] or counts["lookup_error"] or counts["partial"]:
        lookup_status = "partial"
    elif counts["unavailable"]:
        lookup_status = "unavailable"
    else:
        lookup_status = "complete"

    discovery["runtime_entity_usage_lookup_status"] = lookup_status
    discovery["runtime_entity_usage_classification"] = (
        "loaded_automation_script_group_and_homeassistant_yaml_scene_references_not_yaml_source_attribution"
    )
    discovery.setdefault("summary", {}).update(
        {
            "runtime_entity_references_matched": counts["matched"],
            "runtime_entity_references_not_found": counts["not_found_in_loaded_resources"],
            "runtime_entity_reference_lookup_partial": counts["partial"],
            "runtime_entity_reference_lookup_errors": counts["lookup_error"],
            "runtime_entity_reference_lookup_unavailable": counts["unavailable"],
            "runtime_entity_reference_lookup_not_checked_limit": counts["not_checked_limit"],
        }
    )



def _classify_dashboard_entity_runtime_usage(
    hass: HomeAssistant,
    discovery: dict[str, Any],
    *,
    lookup: Any = _discover_runtime_entity_usage,
    max_lookups: int = _MAX_DASHBOARD_RUNTIME_LOOKUPS,
) -> None:
    """Attach read-only runtime evidence to dashboard entity-ID candidates."""
    references = discovery.get("references", [])
    cache: dict[str, dict[str, Any]] = {}
    counts = {
        "matched": 0,
        "not_found_in_loaded_resources": 0,
        "partial": 0,
        "lookup_error": 0,
        "unavailable": 0,
        "not_checked_limit": 0,
        "finder_lookup_errors": 0,
    }

    for reference in references:
        entity_id = reference["entity_id"]
        if entity_id not in cache:
            if len(cache) >= max_lookups:
                reference["runtime_usage"] = {
                    "status": "not_checked_limit",
                    "reason": "unique_entity_lookup_limit",
                }
                counts["not_checked_limit"] += 1
                continue
            cache[entity_id] = lookup(hass, entity_id)
        usage = cache[entity_id]
        reference["runtime_usage"] = usage
        counts[usage["status"]] += 1
        counts["finder_lookup_errors"] += sum(
            1
            for kind in ("automations", "scripts", "groups", "homeassistant_yaml_scenes")
            if usage.get(kind, {}).get("status") == "lookup_error"
        )

    if not references:
        lookup_status = "not_required"
    elif (
        counts["lookup_error"]
        or counts["partial"]
        or counts["finder_lookup_errors"]
        or counts["not_checked_limit"]
    ):
        lookup_status = "partial"
    elif counts["unavailable"]:
        lookup_status = "unavailable"
    else:
        lookup_status = "complete"

    discovery["runtime_usage_lookup_status"] = lookup_status
    discovery["runtime_usage_classification"] = (
        "loaded_automation_script_group_and_homeassistant_yaml_scene_references_not_dashboard_source_attribution"
    )
    discovery.setdefault("summary", {}).update(
        {
            "runtime_references_matched": counts["matched"],
            "runtime_references_not_found": counts["not_found_in_loaded_resources"],
            "runtime_reference_lookup_partial": counts["partial"],
            "runtime_reference_lookup_errors": counts["lookup_error"],
            "runtime_reference_lookup_unavailable": counts["unavailable"],
            "runtime_reference_lookup_not_checked_limit": counts["not_checked_limit"],
            "runtime_reference_finder_lookup_errors": counts["finder_lookup_errors"],
        }
    )


def _classify_yaml_device_runtime_usage(
    hass: HomeAssistant,
    discovery: dict[str, Any],
    *,
    lookup: Any = _discover_runtime_device_usage,
    max_lookups: int = _MAX_YAML_RUNTIME_LOOKUPS,
) -> None:
    """Enrich YAML device references with read-only loaded-resource evidence."""
    references = discovery.get("device_references", [])
    cache: dict[str, dict[str, Any]] = {}
    counts = {
        "matched": 0,
        "not_found_in_loaded_resources": 0,
        "partial": 0,
        "lookup_error": 0,
        "unavailable": 0,
        "not_checked_limit": 0,
    }

    for reference in references:
        device_id = reference["device_id"]
        if device_id not in cache:
            if len(cache) >= max_lookups:
                reference["runtime_usage"] = {
                    "status": "not_checked_limit",
                    "reason": "unique_device_lookup_limit",
                }
                counts["not_checked_limit"] += 1
                continue
            cache[device_id] = lookup(hass, device_id)
        usage = cache[device_id]
        reference["runtime_usage"] = usage
        counts[usage["status"]] += 1

    if not references:
        lookup_status = "not_required"
    elif counts["not_checked_limit"] or counts["lookup_error"] or counts["partial"]:
        lookup_status = "partial"
    elif counts["unavailable"]:
        lookup_status = "unavailable"
    else:
        lookup_status = "complete"

    discovery["runtime_device_usage_lookup_status"] = lookup_status
    discovery["runtime_device_usage_classification"] = (
        "loaded_automation_and_script_device_references_not_yaml_source_attribution"
    )
    discovery.setdefault("summary", {}).update(
        {
            "runtime_device_references_matched": counts["matched"],
            "runtime_device_references_not_found": counts["not_found_in_loaded_resources"],
            "runtime_device_reference_lookup_partial": counts["partial"],
            "runtime_device_reference_lookup_errors": counts["lookup_error"],
            "runtime_device_reference_lookup_unavailable": counts["unavailable"],
            "runtime_device_reference_lookup_not_checked_limit": counts["not_checked_limit"],
        }
    )

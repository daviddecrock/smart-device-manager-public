"""Zigbee2MQTT-knopvervanging met expliciete actiemapping en herstelgeschiedenis."""
from __future__ import annotations

import hashlib
import json
from typing import Any
from uuid import uuid4

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .adapters.zigbee2mqtt.topics import build_device_topic
from .api_replacement import _append_replacement_history, _replacement_lineage_members
from .const import (
    CONF_EVENT_MAP, CONF_EVENT_TYPES, CONF_LOGICAL_TYPE, CONF_SOURCE_FALLBACK,
    CONF_SOURCE_PRIMARY, CONF_SOURCE_SIGNATURE, CONF_SOURCE_SUSPENDED,
)
from .core.events import parse_event_map
from .usage import button_usage


def _build_button_replacement_preview(
    hass: HomeAssistant, entry: Any, parent_id: str,
    members: list[Any] | None = None,
    ignored_device_ids: set[str] | None = None,
) -> dict[str, Any]:
    """Maak een verse preview van vervangbare Zigbee-knoppen op IEEE-identiteit."""
    members = members or _replacement_lineage_members(entry, parent_id)
    if len(members) != 1 or members[0].data.get(CONF_LOGICAL_TYPE) != "button":
        raise ValueError("whole_replacement_mixed_button_not_supported")
    adapter = entry.runtime_data.zigbee
    if not adapter.inventory_current:
        raise ValueError("whole_replacement_button_inventory_stale")
    subentry = members[0]
    source_name = subentry.data.get(CONF_SOURCE_PRIMARY)
    signature = subentry.data.get(CONF_SOURCE_SIGNATURE) or {}
    old_ieee = signature.get("zigbee_ieee_address")
    current_devices = {item.get("friendly_name"): item for item in adapter.real_devices}
    if not isinstance(old_ieee, str) or not old_ieee:
        current = current_devices.get(source_name)
        old_ieee = current.get("ieee_address") if current else None
    if not isinstance(old_ieee, str) or not old_ieee:
        raise ValueError("whole_replacement_button_identity_missing")
    raw_types = subentry.data.get(CONF_EVENT_TYPES, [])
    event_types = list(dict.fromkeys(
        item for item in raw_types if isinstance(item, str) and item
    )) if isinstance(raw_types, list) else []
    if not event_types:
        raise ValueError("whole_replacement_button_event_contract_missing")
    event_map, valid_map = parse_event_map(subentry.data.get(CONF_EVENT_MAP))
    if not valid_map:
        raise ValueError("whole_replacement_button_event_map_invalid")
    old_device = current_devices.get(source_name) or {}
    current_action_map = {
        action: event_map.get(action, action)
        for action in old_device.get("actions", [])
        if event_map.get(action, action) in event_types
    }
    ignored_device_ids = ignored_device_ids or set()
    device_registry = dr.async_get(hass)
    entity_registry = er.async_get(hass)
    used_ieees: set[str] = set()
    used_device_ids: set[str] = set()
    for item in entry.subentries.values():
        if item.subentry_id == subentry.subentry_id:
            continue
        for source_key in (CONF_SOURCE_PRIMARY, CONF_SOURCE_FALLBACK):
            source_entity = item.data.get(source_key)
            if isinstance(source_entity, str):
                registry_entity = entity_registry.async_get(source_entity)
                if registry_entity and registry_entity.device_id:
                    used_device_ids.add(registry_entity.device_id)
        if item.data.get(CONF_LOGICAL_TYPE) != "button":
            continue
        item_signature = item.data.get(CONF_SOURCE_SIGNATURE) or {}
        ieee = item_signature.get("zigbee_ieee_address")
        if isinstance(ieee, str) and ieee:
            used_ieees.add(ieee)
        else:
            known = current_devices.get(item.data.get(CONF_SOURCE_PRIMARY))
            if known and isinstance(known.get("ieee_address"), str):
                used_ieees.add(known["ieee_address"])
    candidates = []
    for device in adapter.real_devices:
        ieee, name, actions = device.get("ieee_address"), device.get("friendly_name"), device.get("actions")
        if (not isinstance(ieee, str) or not ieee or ieee == old_ieee or ieee in used_ieees
            or not isinstance(name, str) or not name or not device.get("supported")
            or adapter.availability.get(name) == "offline"
            or not isinstance(actions, list) or not actions):
            continue
        try:
            build_device_topic(adapter.base_topic, name)
        except ValueError:
            continue
        registry_device = device_registry.async_get_device(
            identifiers={("mqtt", f"zigbee2mqtt_{ieee}")}
        )
        if (
            registry_device is not None
            and (registry_device.id in ignored_device_ids or registry_device.id in used_device_ids)
        ):
            continue
        candidates.append({
            "device_id": ieee, "name": name, "manufacturer": device.get("vendor"),
            "model": device.get("model"),
            "actions": sorted(dict.fromkeys(action for action in actions if isinstance(action, str) and action)),
        })
    candidates.sort(key=lambda item: (item["name"].casefold(), item["device_id"]))
    old_registry_device = device_registry.async_get_device(
        identifiers={("mqtt", f"zigbee2mqtt_{old_ieee}")}
    )
    direct_usage = button_usage(
        hass, adapter, source_name,
        zigbee_device={"ieee_address": old_ieee},
        registry_device=old_registry_device,
        registry_lookup_complete=True,
    )
    token_payload = {
        "parent_id": parent_id, "logical_id": subentry.subentry_id,
        "source_name": source_name, "old_ieee": old_ieee,
        "event_types": event_types, "event_map": event_map, "devices": candidates,
        "direct_references": direct_usage.get("gebruikt_in", {}),
    }
    token = hashlib.sha256(json.dumps(token_payload, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
    return {
        "replacement_kind": "zigbee_button", "preview_token": token,
        "parent_id": parent_id, "old_device_id": old_ieee, "capability_count": 1,
        "capabilities": [{
            "logical_id": subentry.subentry_id, "name": subentry.data.get("name", subentry.title),
            "type": "button", "source_entity": source_name, "event_types": event_types,
        }],
        "current_action_map": current_action_map,
        "direct_physical_references": direct_usage.get("gebruikt_in", {}),
        "direct_reference_scan_available": old_registry_device is not None,
        "devices": candidates,
    }


def _apply_button_replacement(
    hass: HomeAssistant, entry: Any, preview: dict[str, Any],
    candidate_ieee: str, action_mapping: dict[str, str],
    new_event_types: list[str] | None = None,
    ignored_device_ids: set[str] | None = None,
) -> dict[str, Any]:
    """Vervang één fysieke knop en bewaar de volledige eventcontracttransactie."""
    fresh = _build_button_replacement_preview(
        hass, entry, preview["parent_id"], ignored_device_ids=ignored_device_ids
    )
    if fresh["preview_token"] != preview["preview_token"]:
        raise ValueError("whole_replacement_preview_stale")
    candidate = next((item for item in fresh["devices"] if item["device_id"] == candidate_ieee), None)
    if candidate is None:
        raise ValueError("whole_replacement_candidate_device_stale")
    if not isinstance(action_mapping, dict):
        raise ValueError("whole_replacement_button_mapping_invalid")
    available_actions = set(candidate["actions"])
    event_type_list = list(fresh["capabilities"][0]["event_types"])
    event_types = set(event_type_list)
    new_event_types = new_event_types or []
    if not action_mapping and not new_event_types:
        raise ValueError("whole_replacement_button_mapping_required")
    if (
        not isinstance(new_event_types, list)
        or len(set(new_event_types)) != len(new_event_types)
        or any(not isinstance(action, str) or action not in available_actions
               or action in event_types or action in action_mapping
               for action in new_event_types)
    ):
        raise ValueError("whole_replacement_button_new_event_type_invalid")
    for action in new_event_types:
        action_mapping[action] = action
    event_types.update(new_event_types)
    if any(not isinstance(action, str) or action not in available_actions
           or not isinstance(event_type, str) or event_type not in event_types
           for action, event_type in action_mapping.items()):
        raise ValueError("whole_replacement_button_mapping_invalid")
    adapter = entry.runtime_data.zigbee
    device = next(item for item in adapter.real_devices if item.get("ieee_address") == candidate_ieee)
    subentry = entry.subentries[fresh["capabilities"][0]["logical_id"]]
    original = dict(subentry.data)
    old_signature = original.get(CONF_SOURCE_SIGNATURE)
    if not isinstance(old_signature, dict) or not isinstance(old_signature.get("zigbee_ieee_address"), str):
        old_device = next((item for item in adapter.real_devices
                           if item.get("friendly_name") == original.get(CONF_SOURCE_PRIMARY)), {})
        original[CONF_SOURCE_SIGNATURE] = {
            "zigbee_ieee_address": preview["old_device_id"],
            "manufacturer": old_device.get("vendor"), "model": old_device.get("model"),
        }
    updated = dict(original)
    updated[CONF_SOURCE_PRIMARY] = device["friendly_name"]
    updated[CONF_SOURCE_SIGNATURE] = {
        "zigbee_ieee_address": candidate_ieee,
        "manufacturer": device.get("vendor"), "model": device.get("model"),
    }
    updated[CONF_EVENT_MAP] = "\n".join(
        f"{action}={event_type}" for action, event_type in sorted(action_mapping.items())
    )
    updated[CONF_EVENT_TYPES] = event_type_list + new_event_types
    updated.pop(CONF_SOURCE_FALLBACK, None)
    updated.pop(CONF_SOURCE_SUSPENDED, None)
    transaction_id = uuid4().hex
    _append_replacement_history(updated, original, subentry, transaction_id, "primary", 1, True)
    hass.config_entries.async_update_subentry(entry, subentry, data=updated)
    return {
        "success": True, "parent_id": preview["parent_id"],
        "candidate_device_id": candidate_ieee,
        "updated_capabilities": [subentry.subentry_id],
        "suspended_capabilities": [], "transaction_id": transaction_id,
    }

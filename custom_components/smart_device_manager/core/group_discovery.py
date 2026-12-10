"""Read-only discovery of Home Assistant UI-created group helpers.

YAML-defined groups remain handled by the existing YAML discovery pipeline.
This module inventories only config-entry based helpers from the core group
integration; it never changes config entries or entity registry records.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

_GROUP_TYPES = frozenset(
    {
        "binary_sensor", "button", "calendar", "cover", "event", "fan", "light",
        "lock", "media_player", "notify", "sensor", "switch", "valve",
    }
)


def discover_ui_group_helpers(
    hass: HomeAssistant,
    source_entity_ids: set[str] | None = None,
) -> dict[str, Any]:
    """Return a safe inventory of UI-created core group config entries.

    source_entity_ids optionally limits contains_sources while keeping the
    full member list available for diagnostics. Malformed entries are
    reported as blocked inventory items instead of aborting the overview.
    """
    registry = er.async_get(hass)
    groups: list[dict[str, Any]] = []
    issues: list[dict[str, str]] = []

    for entry in hass.config_entries.async_entries("group"):
        options = entry.options
        group_type = options.get("group_type") if isinstance(options, Mapping) else None
        members = options.get("entities") if isinstance(options, Mapping) else None
        registry_entities = er.async_entries_for_config_entry(registry, entry.entry_id)
        entity_ids = sorted(
            item.entity_id for item in registry_entities
            if isinstance(item.entity_id, str) and item.entity_id
        )

        if group_type not in _GROUP_TYPES:
            reason = "unsupported_or_missing_group_type"
        elif not isinstance(members, list) or not all(
            isinstance(member, str) and member for member in members
        ):
            reason = "invalid_group_members"
        elif not entity_ids:
            reason = "group_entity_not_registered"
        else:
            reason = None

        normalized_members = (
            list(dict.fromkeys(members))
            if isinstance(members, list)
            and all(isinstance(member, str) and member for member in members)
            else []
        )
        matched_sources = sorted(
            set(normalized_members).intersection(source_entity_ids or set())
        )
        title = entry.title or (
            options.get("name", "Naamloze groep") if isinstance(options, Mapping)
            else "Naamloze groep"
        )
        groups.append(
            {
                "config_entry_id": entry.entry_id,
                "name": title,
                "group_type": group_type if isinstance(group_type, str) else None,
                "entity_ids": entity_ids,
                "members": normalized_members,
                "member_count": len(normalized_members),
                "contains_sources": matched_sources,
                "status": "inventory_only" if reason is None else "blocked",
                "reason": reason,
                "entry_state": getattr(entry.state, "value", str(entry.state)).lower().split(".")[-1],
            }
        )
        if reason is not None:
            issues.append({"config_entry_id": entry.entry_id, "reason": reason})

    groups.sort(key=lambda item: (item["name"].casefold(), item["config_entry_id"]))
    return {
        "scan_status": "partial" if issues else "complete",
        "total": len(groups),
        "valid": sum(item["status"] == "inventory_only" for item in groups),
        "blocked": len(issues),
        "items": groups,
        "issues": issues,
        "classification": "read_only_inventory_of_core_group_config_entries",
    }

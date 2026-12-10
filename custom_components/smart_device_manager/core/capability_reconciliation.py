"""Pure capability snapshot comparison for logical SDM devices."""

from __future__ import annotations

from typing import Any


def compare_capability_snapshots(
    previous: dict[str, Any] | None, current: dict[str, Any]
) -> dict[str, Any]:
    """Compare two confirmed snapshots without treating outages as removals."""
    status = current.get("status")
    if status != "available" or current.get("complete") is not True:
        return {
            "status": status if status in {"temporarily_unavailable", "source_missing"} else "incomplete",
            "added_capabilities": [],
            "removed_capabilities": [],
            "added_entities": [],
            "removed_entities": [],
            "source_changed": False,
        }

    if previous is None:
        return {
            "status": "baseline",
            "added_capabilities": [],
            "removed_capabilities": [],
            "added_entities": [],
            "removed_entities": [],
            "source_changed": False,
        }

    if previous == current:
        return {
            "status": "unchanged",
            "added_capabilities": [],
            "removed_capabilities": [],
            "added_entities": [],
            "removed_entities": [],
            "source_changed": False,
        }

    previous_capabilities = set(previous.get("capabilities", []))
    current_capabilities = set(current.get("capabilities", []))
    # The configured source is not an auxiliary entity. Exclude both source
    # identities from both snapshots so a source replacement cannot make the
    # old or new source appear as an added/removed sibling entity.
    source_entity_ids = {
        entity_id
        for entity_id in (
            previous.get("source_entity_id"),
            current.get("source_entity_id"),
        )
        if isinstance(entity_id, str)
    }
    previous_entities = {
        item.get("entity_id"): item
        for item in previous.get("entities", [])
        if isinstance(item, dict)
        and isinstance(item.get("entity_id"), str)
        and item.get("entity_id") not in source_entity_ids
    }
    current_entities = {
        item.get("entity_id"): item
        for item in current.get("entities", [])
        if isinstance(item, dict)
        and isinstance(item.get("entity_id"), str)
        and item.get("entity_id") not in source_entity_ids
    }
    added_entities = sorted(set(current_entities) - set(previous_entities))
    removed_entities = sorted(set(previous_entities) - set(current_entities))
    added_capabilities = sorted(current_capabilities - previous_capabilities)
    removed_capabilities = sorted(previous_capabilities - current_capabilities)
    source_changed = (
        previous.get("source_entity_id") != current.get("source_entity_id")
        or previous.get("device_id") != current.get("device_id")
    )

    changed = bool(
        added_capabilities or removed_capabilities or added_entities or removed_entities
    )
    if changed:
        status = "changed"
    elif source_changed:
        status = "source_replaced"
    else:
        status = "unchanged"

    return {
        "status": status,
        "added_capabilities": added_capabilities,
        "removed_capabilities": removed_capabilities,
        "added_entities": added_entities,
        "removed_entities": removed_entities,
        "source_changed": source_changed,
    }

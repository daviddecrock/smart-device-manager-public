"""Read-only compatibility checks for UI-created Home Assistant groups."""
from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

# Mirrors the entity-selector domains in Home Assistant Core's group config flow.
# Sensor groups are the sole group type that accepts multiple entity domains.
_GROUP_MEMBER_DOMAINS: dict[str, frozenset[str]] = {
    "binary_sensor": frozenset({"binary_sensor"}),
    "button": frozenset({"button"}),
    "calendar": frozenset({"calendar"}),
    "cover": frozenset({"cover"}),
    "event": frozenset({"event"}),
    "fan": frozenset({"fan"}),
    "light": frozenset({"light"}),
    "lock": frozenset({"lock"}),
    "media_player": frozenset({"media_player"}),
    "notify": frozenset({"notify"}),
    "sensor": frozenset({"sensor", "number", "input_number"}),
    "switch": frozenset({"switch"}),
    "valve": frozenset({"valve"}),
}


def assess_ui_group_compatibility(
    hass: HomeAssistant, inventory: dict[str, Any]
) -> dict[str, Any]:
    """Annotate discovered groups with conservative, read-only compatibility.

    This checks the same member domains accepted by Home Assistant Core's
    config flow, confirms members still resolve, and requires the group entry
    to be loaded. It does not alter config entries, registries, or entities.
    """
    registry = er.async_get(hass)
    items = inventory.get("items", [])
    compatible = 0
    blocked = 0

    for item in items:
        if item.get("status") == "blocked":
            item["compatibility"] = {
                "status": "blocked",
                "reason": item.get("reason") or "group_inventory_invalid",
                "member_domains": [],
                "incompatible_members": [],
            }
            blocked += 1
            continue

        group_type = item.get("group_type")
        allowed_domains = _GROUP_MEMBER_DOMAINS.get(group_type)
        if allowed_domains is None:
            reason = "unsupported_group_type"
        elif item.get("entry_state") != "loaded":
            reason = "group_config_entry_not_loaded"
        else:
            reason = None

        incompatible: list[dict[str, str]] = []
        member_domains: set[str] = set()
        if reason is None:
            for member in item.get("members", []):
                if not isinstance(member, str) or "." not in member:
                    incompatible.append({
                        "entity_id": str(member),
                        "reason": "invalid_entity_id",
                    })
                    continue
                resolved = er.async_resolve_entity_id(registry, member) or member
                domain = resolved.split(".", 1)[0]
                member_domains.add(domain)
                if domain not in allowed_domains:
                    incompatible.append({
                        "entity_id": member,
                        "reason": "member_domain_not_allowed",
                    })
                elif (
                    registry.async_get(resolved) is None
                    and hass.states.get(resolved) is None
                ):
                    incompatible.append({
                        "entity_id": member,
                        "reason": "member_entity_not_found",
                    })

            if incompatible:
                reason = (
                    "incompatible_member_domain"
                    if any(
                        member["reason"] == "member_domain_not_allowed"
                        for member in incompatible
                    )
                    else "group_member_not_found"
                )

        status = "compatible" if reason is None else "blocked"
        item["compatibility"] = {
            "status": status,
            "reason": reason,
            "member_domains": sorted(member_domains),
            "allowed_member_domains": sorted(allowed_domains or ()),
            "incompatible_members": incompatible,
        }
        if status == "compatible":
            compatible += 1
        else:
            blocked += 1

    result = dict(inventory)
    result["compatible"] = compatible
    result["compatibility_blocked"] = blocked
    result["classification"] = (
        "read_only_compatibility_against_home_assistant_core_group_config_flow"
    )
    return result

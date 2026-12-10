"""Plan safe replacement of physical members in UI-created Home Assistant groups."""

from __future__ import annotations

import copy
import hashlib
from typing import Any

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er


def build_ui_group_migration_plan(
    hass: HomeAssistant,
    inventory: dict[str, Any],
    source_entity_id: str,
    target_entity_id: str,
    excluded_group_ids: set[str] | None = None,
) -> dict[str, Any]:
    """Build a read-only plan; compatible groups are selected by default."""
    if not isinstance(source_entity_id, str) or "." not in source_entity_id:
        raise ValueError("Ongeldige fysieke bron-entiteit")
    if not isinstance(target_entity_id, str) or "." not in target_entity_id:
        raise ValueError("Ongeldige SDM-doelentiteit")

    excluded = excluded_group_ids or set()
    registry = er.async_get(hass)
    target_domain = target_entity_id.split(".", 1)[0]
    items: list[dict[str, Any]] = []
    ready = blocked = excluded_count = 0

    for discovered in inventory.get("items", []):
        if not isinstance(discovered, dict):
            continue
        config_entry_id = discovered.get("config_entry_id")
        members = discovered.get("members", [])
        if not isinstance(config_entry_id, str) or not isinstance(members, list):
            continue
        resolved_members = {
            er.async_resolve_entity_id(registry, member) or member
            for member in members
            if isinstance(member, str)
        }
        if source_entity_id not in resolved_members:
            continue

        base = {
            "config_entry_id": config_entry_id,
            "name": discovered.get("name") or config_entry_id,
            "entity_id": (discovered.get("entity_ids") or [None])[0],
            "group_type": discovered.get("group_type"),
            "source_entity_id": source_entity_id,
            "target_entity_id": target_entity_id,
            "member_count": len(members),
            "compatibility": copy.deepcopy(discovered.get("compatibility", {})),
            "selected_by_default": False,
        }
        if config_entry_id in excluded:
            items.append({**base, "status": "excluded", "reason": "user_excluded"})
            excluded_count += 1
            continue

        compatibility = discovered.get("compatibility", {})
        if not isinstance(compatibility, dict) or compatibility.get("status") != "compatible":
            reason = (
                compatibility.get("reason", "group_not_compatible")
                if isinstance(compatibility, dict)
                else "group_not_compatible"
            )
            items.append({**base, "status": "blocked", "reason": reason})
            blocked += 1
            continue

        allowed_domains = compatibility.get("allowed_member_domains", [])
        if target_domain not in allowed_domains:
            items.append({
                **base,
                "status": "blocked",
                "reason": "sdm_target_domain_not_allowed_for_group_type",
            })
            blocked += 1
            continue

        entry = hass.config_entries.async_get_entry(config_entry_id)
        if entry is None or entry.domain != "group":
            items.append({**base, "status": "blocked", "reason": "group_config_entry_missing"})
            blocked += 1
            continue
        if entry.state is not ConfigEntryState.LOADED:
            items.append({**base, "status": "blocked", "reason": "group_config_entry_not_loaded"})
            blocked += 1
            continue

        original_options = copy.deepcopy(dict(entry.options))
        raw_members = original_options.get("entities")
        if not isinstance(raw_members, list) or any(not isinstance(value, str) for value in raw_members):
            items.append({**base, "status": "blocked", "reason": "group_members_invalid"})
            blocked += 1
            continue

        migrated_members: list[str] = []
        for member in raw_members:
            resolved = er.async_resolve_entity_id(registry, member) or member
            replacement = target_entity_id if resolved == source_entity_id else member
            if replacement not in migrated_members:
                migrated_members.append(replacement)
        if source_entity_id not in {
            er.async_resolve_entity_id(registry, member) or member
            for member in raw_members
        }:
            items.append({**base, "status": "blocked", "reason": "group_members_changed_after_discovery"})
            blocked += 1
            continue

        migrated_options = copy.deepcopy(original_options)
        migrated_options["entities"] = migrated_members
        if migrated_options == original_options:
            items.append({**base, "status": "unchanged", "reason": "target_already_present"})
            continue

        items.append({
            **base,
            "status": "ready",
            "reason": None,
            "selected_by_default": True,
            "original_options": original_options,
            "migrated_options": migrated_options,
        })
        ready += 1

    return {
        "items": items,
        "ready": ready,
        "blocked": blocked,
        "excluded": excluded_count,
        "scan_complete": (
            inventory.get("scan_complete") is True
            or inventory.get("scan_status") == "complete"
        ),
    }


def build_ui_group_migration_plan_for_sources(
    hass: HomeAssistant,
    inventory: dict[str, Any],
    source_targets: dict[str, str],
    excluded_group_ids: set[str] | None = None,
    selected_reference_ids: list[str] | set[str] | tuple[str, ...] | None = None,
) -> dict[str, Any]:
    """Plan exact, independently selectable UI-group member replacements."""
    if not isinstance(source_targets, dict) or not source_targets:
        raise ValueError("source_targets_invalid")
    for source, target in source_targets.items():
        if (
            not isinstance(source, str) or "." not in source
            or not isinstance(target, str) or "." not in target
            or source == target
        ):
            raise ValueError("source_target_mapping_invalid")

    excluded = excluded_group_ids or set()
    requested_reference_ids: set[str] | None = None
    if selected_reference_ids is not None:
        if not isinstance(selected_reference_ids, (list, tuple, set)):
            raise ValueError("group_reference_selection_invalid")
        selected_values = list(selected_reference_ids)
        if any(not isinstance(item_id, str) or not item_id for item_id in selected_values):
            raise ValueError("group_reference_selection_invalid")
        if len(selected_values) != len(set(selected_values)):
            raise ValueError("group_reference_selection_duplicate")
        requested_reference_ids = set(selected_values)

    registry = er.async_get(hass)
    items: list[dict[str, Any]] = []
    ready = blocked = excluded_count = 0
    known_reference_ids: set[str] = set()
    selected_ids: set[str] = set()
    skipped_references: list[dict[str, Any]] = []
    reference_total = 0

    # The explicit scan status is authoritative when both legacy and current
    # fields are present. A partial/error status must never be masked by a
    # stale scan_complete=True flag.
    scan_status = inventory.get("scan_status")
    scan_complete = (
        scan_status == "complete"
        if scan_status is not None
        else inventory.get("scan_complete") is True
    )
    if scan_status == "partial":
        # A partial inventory may still be safe when every discovery issue is
        # attached to a group the administrator explicitly excluded. Those
        # groups are outside this migration's scope; an unidentified issue
        # must continue to block the transaction.
        issues = inventory.get("issues")
        if isinstance(issues, list) and issues:
            issue_group_ids = {
                issue.get("config_entry_id")
                for issue in issues
                if isinstance(issue, dict)
                and isinstance(issue.get("config_entry_id"), str)
            }
            all_issues_identified = all(
                isinstance(issue, dict)
                and isinstance(issue.get("config_entry_id"), str)
                for issue in issues
            )
            if all_issues_identified and issue_group_ids.issubset(excluded):
                scan_complete = True

    def member_references(
        group_id: str,
        members: list[str],
        matched: dict[str, str],
        *,
        status: str,
        reason: str | None,
        selected: bool = False,
    ) -> list[dict[str, Any]]:
        references: list[dict[str, Any]] = []
        for index, member in enumerate(members):
            if not isinstance(member, str):
                continue
            canonical = er.async_resolve_entity_id(registry, member) or member
            target = matched.get(canonical)
            if target is None:
                continue
            identity = "\\0".join((
                group_id, str(index), member, canonical, target
            ))
            item_id = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24]
            references.append({
                "item_id": item_id,
                "config_entry_id": group_id,
                "member_index": index,
                "original_member_entity_id": member,
                "source_entity_id": canonical,
                "target_entity_id": target,
                "status": status,
                "reason": reason,
                "selected": selected,
                "selected_by_default": status == "ready",
            })
        return references

    for discovered in inventory.get("items", []):
        if not isinstance(discovered, dict):
            continue
        group_id = discovered.get("config_entry_id")
        members = discovered.get("members", [])
        if not isinstance(group_id, str) or not isinstance(members, list):
            continue
        resolved = [
            er.async_resolve_entity_id(registry, member) or member
            for member in members if isinstance(member, str)
        ]
        matched = {
            source: target for source, target in source_targets.items()
            if source in resolved
        }
        if not matched:
            continue

        base = {
            "config_entry_id": group_id,
            "name": discovered.get("name") or group_id,
            "entity_id": (discovered.get("entity_ids") or [None])[0],
            "group_type": discovered.get("group_type"),
            "source_entity_ids": sorted(matched),
            "target_entity_ids": sorted(set(matched.values())),
            "member_count": len(members),
            "selected_by_default": False,
        }
        if group_id in excluded:
            references = member_references(
                group_id, [value for value in members if isinstance(value, str)],
                matched, status="excluded", reason="user_excluded",
            )
            known_reference_ids.update(ref["item_id"] for ref in references)
            reference_total += len(references)
            items.append({
                **base, "status": "excluded", "reason": "user_excluded",
                "member_references": references,
            })
            excluded_count += 1
            continue

        compatibility = discovered.get("compatibility", {})
        allowed = (
            compatibility.get("allowed_member_domains", [])
            if isinstance(compatibility, dict) else []
        )
        reason = None
        if not isinstance(compatibility, dict) or compatibility.get("status") != "compatible":
            reason = (
                compatibility.get("reason", "group_not_compatible")
                if isinstance(compatibility, dict) else "group_not_compatible"
            )
        elif any(target.split(".", 1)[0] not in allowed for target in matched.values()):
            reason = "sdm_target_domain_not_allowed_for_group_type"

        entry = hass.config_entries.async_get_entry(group_id)
        if reason is None and (entry is None or entry.domain != "group"):
            reason = "group_config_entry_missing"
        if reason is None and entry.state is not ConfigEntryState.LOADED:
            reason = "group_config_entry_not_loaded"

        original_options: dict[str, Any] | None = None
        raw_members: list[str] | None = None
        if reason is None:
            original_options = copy.deepcopy(dict(entry.options))
            candidate_members = original_options.get("entities")
            if (
                not isinstance(candidate_members, list)
                or any(not isinstance(member, str) or not member for member in candidate_members)
            ):
                reason = "group_members_invalid"
            else:
                raw_members = candidate_members
                base["member_count"] = len(raw_members)
                current_resolved = [
                    er.async_resolve_entity_id(registry, member) or member
                    for member in raw_members
                ]
                if set(current_resolved) != set(resolved):
                    reason = "group_members_changed_after_discovery"

        reference_members = raw_members if raw_members is not None else [
            value for value in members if isinstance(value, str)
        ]
        references = member_references(
            group_id,
            reference_members,
            matched,
            status="blocked" if reason else "ready",
            reason=reason,
        )
        known_reference_ids.update(ref["item_id"] for ref in references)
        reference_total += len(references)

        if reason is None:
            # Repeated occurrences of the same physical member are ambiguous
            # for a one-to-one source replacement. Keep every occurrence
            # visible, but block the group rather than silently collapsing it.
            occurrence_counts: dict[str, int] = {}
            for reference in references:
                source_id = reference["source_entity_id"]
                occurrence_counts[source_id] = occurrence_counts.get(source_id, 0) + 1
            if any(count > 1 for count in occurrence_counts.values()):
                reason = "group_member_reference_ambiguous"
                for reference in references:
                    reference.update(
                        status="blocked",
                        reason=reason,
                        selected_by_default=False,
                    )

        if reason is not None:
            items.append({
                **base, "status": "blocked", "reason": reason,
                "member_references": references,
            })
            blocked += 1
            continue

        selected_references = [
            reference for reference in references
            if requested_reference_ids is None
            or reference["item_id"] in requested_reference_ids
        ]
        for reference in references:
            reference["selected"] = reference in selected_references
            if reference["selected"]:
                selected_ids.add(reference["item_id"])
            else:
                skipped_references.append({**reference, "decision": "skipped"})

        if not selected_references:
            items.append({
                **base,
                "status": "skipped",
                "reason": "all_group_references_skipped",
                "member_references": references,
                "original_options": original_options,
            })
            continue

        selected_by_index = {
            reference["member_index"]: reference
            for reference in selected_references
        }
        migrated_members: list[str] = []
        for index, member in enumerate(raw_members or []):
            reference = selected_by_index.get(index)
            replacement = (
                reference["target_entity_id"] if reference is not None else member
            )
            if replacement not in migrated_members:
                migrated_members.append(replacement)
        migrated_options = copy.deepcopy(original_options)
        migrated_options["entities"] = migrated_members
        if migrated_options == original_options:
            items.append({
                **base,
                "status": "unchanged",
                "reason": "target_already_present",
                "member_references": references,
            })
            continue

        items.append({
            **base,
            "status": "ready",
            "reason": None,
            "selected_by_default": True,
            "member_references": references,
            "original_options": original_options,
            "migrated_options": migrated_options,
        })
        ready += 1

    if requested_reference_ids is not None and requested_reference_ids - known_reference_ids:
        raise ValueError("group_reference_selection_stale")
    if requested_reference_ids is not None and any(
        reference.get("item_id") in requested_reference_ids
        and reference.get("status") != "ready"
        for item in items
        for reference in item.get("member_references", [])
    ):
        raise ValueError("group_reference_selection_not_safe")

    return {
        "items": items,
        "ready": ready,
        "blocked": blocked,
        "excluded": excluded_count,
        "total": reference_total,
        "selected_reference_ids": sorted(selected_ids),
        "selected_reference_count": len(selected_ids),
        "skipped_references": skipped_references,
        "scan_complete": scan_complete,
    }

"""Conservative, read-only planning for static YAML entity migration.

The planner never writes configuration. It only proposes exact scalar
replacements when a physical source maps unambiguously to one SDM entity.
"""
from __future__ import annotations

from collections import defaultdict
import hashlib
from typing import Any


def build_yaml_migration_plan(
    discovery: dict[str, Any],
    logical_devices: list[dict[str, Any]],
    logical_device_id: str | None = None,
    skip_dynamic_reference_ids: set[str] | None = None,
    logical_device_ids: set[str] | None = None,
    logical_device_name: str | None = None,
    physical_device_id: str | None = None,
    ignore_logical_device_ids: set[str] | None = None,
) -> dict[str, Any]:
    """Build a preview of safe static YAML replacements without editing files.

    When ``logical_device_id`` or ``logical_device_ids`` is supplied, only
    source references belonging to the selected logical device or parent group
    are proposed. All logical mappings are considered when checking ambiguity,
    except an explicitly identified origin capability during an isolated
    partial migration.
    """
    mappings: dict[str, list[dict[str, Any]]] = defaultdict(list)
    ignored_sources: set[str] = set()

    ignored_logical_ids = set(ignore_logical_device_ids or ())
    for device in logical_devices:
        if device.get("id") in ignored_logical_ids:
            continue
        target = device.get("entity_id")
        for source in device.get("sources", []):
            if source.get("kind") != "entity":
                continue
            source_id = source.get("id")
            if not isinstance(source_id, str) or not source_id:
                continue
            if source.get("ignored"):
                ignored_sources.add(source_id)
                continue
            candidate = {
                "logical_id": device.get("id"),
                "logical_name": device.get("name"),
                "logical_device_id": device.get("id"),
                "target_entity_id": target,
            }
            if not any(
                existing.get("logical_id") == candidate["logical_id"]
                and existing.get("target_entity_id") == target
                for existing in mappings[source_id]
            ):
                mappings[source_id].append(candidate)

    selected_source_ids: set[str] | None = None
    selected_active_source_ids: set[str] | None = None
    selected_device_name: str | None = None
    if logical_device_ids is not None:
        requested_ids = set(logical_device_ids)
        selected_devices = [
            device for device in logical_devices
            if device.get("id") in requested_ids
        ]
        if not requested_ids or {device.get("id") for device in selected_devices} != requested_ids:
            raise ValueError("logical_device_not_found")
        selected_device_name = (
            logical_device_name
            or selected_devices[0].get("parent_name")
            or selected_devices[0].get("name")
        )
        selected_source_ids = {
            source.get("id")
            for device in selected_devices
            for source in device.get("sources", [])
            if source.get("kind") == "entity"
            and isinstance(source.get("id"), str)
            and source.get("id")
            and (
                physical_device_id is None
                or source.get("device_id") == physical_device_id
            )
        }
        selected_active_source_ids = {
            source.get("id")
            for device in selected_devices
            for source in device.get("sources", [])
            if source.get("kind") == "entity"
            and isinstance(source.get("id"), str)
            and source.get("id")
            and not source.get("ignored")
            and (
                physical_device_id is None
                or source.get("device_id") == physical_device_id
            )
        }
        logical_device_id = logical_device_id or selected_devices[0].get("parent_id") or selected_devices[0].get("id")
    elif logical_device_id is not None:
        selected = next(
            (device for device in logical_devices if device.get("id") == logical_device_id),
            None,
        )
        if selected is None:
            raise ValueError("logical_device_not_found")
        selected_device_name = selected.get("name")
        selected_source_ids = {
            source.get("id")
            for source in selected.get("sources", [])
            if source.get("kind") == "entity"
            and isinstance(source.get("id"), str)
            and source.get("id")
        }
        selected_active_source_ids = {
            source.get("id")
            for source in selected.get("sources", [])
            if source.get("kind") == "entity"
            and isinstance(source.get("id"), str)
            and source.get("id")
            and not source.get("ignored")
        }

    spans = discovery.get("source_spans", [])
    if selected_source_ids is not None:
        spans = [span for span in spans if span.get("entity_id") in selected_source_ids]
    span_counts: dict[tuple[str, int, int], int] = defaultdict(int)
    for span in spans:
        key = (span.get("path"), span.get("start_index"), span.get("end_index"))
        span_counts[key] += 1

    items: list[dict[str, Any]] = []
    skipped_ignored = 0
    skipped_unmapped = 0

    for span in spans:
        source_id = span.get("entity_id")
        candidates = mappings.get(source_id, [])
        # Ignore is a physical-device-level decision. If any mapping marks
        # this entity as belonging to an ignored device, never let another
        # mapping accidentally make the same physical source migratable.
        if source_id in ignored_sources:
            skipped_ignored += 1
            continue
        if not candidates:
            skipped_unmapped += 1
            continue

        item = {
            "entity_id": source_id,
            "path": span.get("path"),
            "line": span.get("line"),
            "field": span.get("field"),
            "start_index": span.get("start_index"),
            "end_index": span.get("end_index"),
            "style": span.get("style"),
            "status": "ready",
            "reason": None,
            "target_entity_id": None,
            "replacement": None,
            "logical_device": None,
        }

        start_index = span.get("start_index")
        end_index = span.get("end_index")
        if (
            not isinstance(span.get("path"), str)
            or not span.get("path")
            or not isinstance(span.get("field"), str)
            or not span.get("field")
            or not isinstance(span.get("line"), int)
            or span.get("line") < 1
            or not isinstance(start_index, int)
            or not isinstance(end_index, int)
            or start_index < 0
            or end_index <= start_index
        ):
            item.update(status="blocked", reason="invalid_source_span")
        elif len(candidates) != 1:
            item.update(status="blocked", reason="ambiguous_logical_target")
        else:
            candidate = candidates[0]
            target = candidate.get("target_entity_id")
            if not isinstance(target, str) or not target:
                item.update(status="blocked", reason="logical_entity_unavailable")
            elif target == source_id:
                item.update(status="blocked", reason="source_equals_target")
            elif span.get("tag") not in (None, "tag:yaml.org,2002:str"):
                item.update(status="blocked", reason="unsupported_yaml_tag")
            elif span_counts[
                (span.get("path"), span.get("start_index"), span.get("end_index"))
            ] != 1:
                item.update(status="blocked", reason="overlapping_or_aliased_scalar")
            else:
                style = span.get("style")
                # PyYAML's SafeLoader reports plain scalars as None,
                # while LibYAML's CSafeLoader reports the same style as "".
                # Both represent an unquoted plain scalar and are safe for an
                # exact source-span replacement.
                if style in (None, ""):
                    replacement = target
                elif style == "'":
                    replacement = f"'{target}'"
                elif style == '"':
                    replacement = f'"{target}"'
                elif style in {"|", ">"}:
                    # Block scalars are only eligible for execution after the
                    # exact source span is parsed and verified there.
                    replacement = target
                else:
                    replacement = None
                if replacement is None:
                    item.update(status="blocked", reason="unsupported_yaml_scalar_style")
                else:
                    item.update(
                        target_entity_id=target,
                        replacement=replacement,
                        logical_device=candidate.get("logical_name"),
                        logical_device_id=candidate.get("logical_device_id"),
                    )

        items.append(item)

    complete = discovery.get("scan_status") == "complete"
    # Dynamic values that explicitly mention a selected physical source remain
    # a hard blocker. Unmatched dynamic fields stay visible as global scan
    # uncertainty; general templates remain a separate global inventory.
    dynamic_reference_items = []
    skipped_dynamic_references = []
    requested_skips = set(skip_dynamic_reference_ids or ())
    matched_skip_ids: set[str] = set()
    all_dynamic_references = [
        dynamic for dynamic in discovery.get("dynamic_fields", [])
        if dynamic.get("kind") in {"entity_reference", "group_member"}
    ]
    if selected_source_ids is None:
        scoped_dynamic_references = all_dynamic_references
        unscoped_dynamic_reference_count = 0
    else:
        selected_source_hashes = {
            hashlib.sha256(source_id.encode("utf-8")).hexdigest()
            for source_id in (selected_active_source_ids or set())
        }
        scoped_dynamic_references = [
            dynamic for dynamic in all_dynamic_references
            if selected_source_hashes.intersection(
                dynamic.get("literal_entity_id_hashes", [])
            )
        ]
        # Unmatched dynamic fields cannot be attributed to this device.
        # Keep them in the global discovery inventory, but do not repeat their
        # count in every per-device migration preview.
        unscoped_dynamic_reference_count = 0
    for dynamic in scoped_dynamic_references:
        identity = "\\0".join(str(dynamic.get(key) or "") for key in (
            "path", "line", "field", "kind", "reason"
        ))
        item_id = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24]
        item = {
            "item_id": item_id,
            "path": dynamic.get("path"),
            "line": dynamic.get("line"),
            "field": dynamic.get("field"),
            "kind": dynamic.get("kind"),
            "reason": dynamic.get("reason"),
            "skipped": item_id in requested_skips,
        }
        dynamic_reference_items.append(item)
        if item["skipped"]:
            matched_skip_ids.add(item_id)
            skipped_dynamic_references.append(dict(item))
    invalid_skip_ids = sorted(requested_skips - matched_skip_ids)
    unresolved_dynamic = sum(not item["skipped"] for item in dynamic_reference_items)
    dynamic_template_locations = {
        (item.get("path"), item.get("line"), item.get("field"))
        for item in discovery.get("dynamic_fields", [])
        if item.get("reason") == "template_not_evaluated"
        and item.get("kind") in {"entity_reference", "group_member"}
    }
    unresolved_templates = sum(
        (item.get("path"), item.get("line"), item.get("field"))
        not in dynamic_template_locations
        for item in discovery.get("template_fields", [])
    )
    # General Jinja fields are a global inventory, not evidence that the
    # selected physical device is referenced by those templates.
    unscoped_template_field_count = unresolved_templates if selected_source_ids is not None else 0
    if selected_source_ids is not None:
        unresolved_templates = 0
    scan_errors = len(discovery.get("errors", []))
    # Keep individually verified references selectable even when discovery
    # could not inspect every file. The aggregate plan remains review_required,
    # and normal device-level apply still rejects any incomplete scan.
    items.sort(
        key=lambda item: (
            str(item.get("path") or ""),
            int(item.get("start_index") or 0),
            str(item.get("entity_id") or ""),
        )
    )
    ready = sum(item["status"] == "ready" for item in items)
    blocked = sum(item["status"] == "blocked" for item in items)
    if (
        complete
        and blocked == 0
        and unresolved_dynamic == 0
        and not invalid_skip_ids
        and scan_errors == 0
    ):
        plan_status = "ready_for_review" if ready else "nothing_to_migrate"
    else:
        plan_status = "review_required"

    for item in items:
        identity = "\0".join(str(item.get(key) or "") for key in (
            "path", "line", "field", "entity_id", "target_entity_id", "start_index", "end_index"
        ))
        item["item_id"] = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24]

    return {
        "status": plan_status,
        "logical_device_id": logical_device_id,
        "logical_device_name": selected_device_name,
        "physical_device_id": physical_device_id,
        "scan_complete": complete,
        "unresolved_dynamic_references": unresolved_dynamic,
        # Locations only: never expose or evaluate template contents. Per-device
        # entries are included only when a literal source-entity fingerprint matches.
        "dynamic_references": dynamic_reference_items,
        "skipped_dynamic_references": skipped_dynamic_references,
        "invalid_skip_dynamic_reference_ids": invalid_skip_ids,
        "unresolved_template_fields": unresolved_templates,
        "unscoped_dynamic_reference_count": unscoped_dynamic_reference_count,
        "unscoped_template_field_count": unscoped_template_field_count,
        "scan_errors": scan_errors,
        "total": len(items),
        "ready": ready,
        "blocked": blocked,
        "skipped_ignored": skipped_ignored,
        "skipped_unmapped": skipped_unmapped,
        "items": items,
        "writes_performed": 0,
        "classification": "preview_only_static_yaml_scalar_replacements_not_applied",
    }



def select_yaml_migration_references(
    plan: dict[str, Any],
    selected_item_ids: list[str] | set[str] | tuple[str, ...] | None = None,
    *,
    allow_incomplete_scan: bool = False,
) -> dict[str, Any]:
    """Return a freshly validated YAML plan containing safe static references.

    All ready references are included by default. An explicit subset remains
    available to internal callers, but migration UI/API flows do not expose
    per-reference selection. Incomplete discovery is tolerated only for an
    isolated source child; unknown references remain on the original device.
    """
    if not isinstance(plan, dict):
        raise ValueError("migration_plan_invalid")

    # Older callers and focused API test doubles may provide an aggregate
    # plan without the detailed YAML item inventory. Preserve that aggregate
    # unchanged when no per-reference selection is requested; a non-empty
    # selection cannot be validated without item identities.
    if "items" not in plan:
        if selected_item_ids not in (None, [], (), set()):
            raise ValueError("migration_reference_selection_stale")
        result = dict(plan)
        result["yaml_selected_reference_ids"] = []
        result["yaml_skipped_references"] = []
        result["yaml_ready"] = 0
        result["yaml_selected"] = 0
        return result

    if not isinstance(plan.get("items"), list):
        raise ValueError("migration_plan_invalid")

    items = plan["items"]
    item_by_id: dict[str, dict[str, Any]] = {}
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("migration_plan_invalid")
        item_id = item.get("item_id")
        if not isinstance(item_id, str) or not item_id or item_id in item_by_id:
            raise ValueError("migration_plan_reference_identity_invalid")
        item_by_id[item_id] = item

    if selected_item_ids is None:
        requested = {
            item_id for item_id, item in item_by_id.items()
            if item.get("status") == "ready"
        }
    else:
        if not isinstance(selected_item_ids, (list, tuple, set)):
            raise ValueError("migration_reference_selection_invalid")
        selected_values = list(selected_item_ids)
        if any(
            not isinstance(item_id, str) or not item_id
            for item_id in selected_values
        ):
            raise ValueError("migration_reference_selection_invalid")
        if len(selected_values) != len(set(selected_values)):
            raise ValueError("migration_reference_selection_duplicate")
        requested = set(selected_values)

    if requested - set(item_by_id):
        raise ValueError("migration_reference_selection_stale")

    if any(
        item_by_id[item_id].get("status") != "ready"
        for item_id in requested
    ):
        raise ValueError("migration_reference_selection_not_safe")

    # An isolated source migration is safe because it creates a separate
    # logical child. Exact safe references are included automatically, while
    # unknown or blocked references remain on the original logical device.
    if allow_incomplete_scan:
        # An isolated source migration creates a separate logical child.
        # All exact safe references are selected automatically; references
        # that could not be proven safe remain attached to the original source.
        if plan.get("invalid_skip_dynamic_reference_ids"):
            raise ValueError("migration_reference_selection_global_blocker")
    elif (
        plan.get("scan_complete") is not True
        or int(plan.get("scan_errors") or 0) != 0
        or int(plan.get("unresolved_dynamic_references") or 0) != 0
        or plan.get("invalid_skip_dynamic_reference_ids")
    ):
        raise ValueError("migration_reference_selection_global_blocker")

    selected_items = [
        item for item in items if item.get("item_id") in requested
    ]
    skipped_items = [
        dict(item) for item in items if item.get("item_id") not in requested
    ]
    result = dict(plan)
    result["items"] = selected_items
    result["yaml_selected_reference_ids"] = sorted(requested)
    result["yaml_skipped_references"] = skipped_items
    result["yaml_ready"] = sum(item.get("status") == "ready" for item in items)
    result["yaml_selected"] = len(selected_items)
    result["ready"] = (
        len(selected_items)
        + int(plan.get("group_ready") or 0)
        + int(plan.get("dashboard_ready") or 0)
    )
    result["total"] = (
        len(items)
        + int(plan.get("group_reference_total") or (
            int(plan.get("group_ready") or 0)
            + int(plan.get("group_blocked") or 0)
        ))
        + int(plan.get("dashboard_total") or (
            int(plan.get("dashboard_ready") or 0)
            + int(plan.get("dashboard_blocked") or 0)
        ))
    )
    if result["blocked"] == 0 and result["ready"] > 0:
        result["status"] = "ready_for_review"
    elif result["blocked"] == 0:
        result["status"] = "nothing_to_migrate"
    else:
        result["status"] = "review_required"
    return result


def add_dashboard_migration_safety(
    plan: dict[str, Any],
    dashboard_inventory: dict[str, Any],
    logical_devices: list[dict[str, Any]],
    logical_device_id: str | None = None,
    logical_device_ids: set[str] | None = None,
) -> dict[str, Any]:
    """Add dashboard blockers to the global preview; device plans validate writers."""
    selected_ids: set[str] | None = None
    if logical_device_ids is not None:
        requested_ids = set(logical_device_ids)
        selected = [device for device in logical_devices if device.get("id") in requested_ids]
        if not requested_ids or {device.get("id") for device in selected} != requested_ids:
            raise ValueError("logical_device_not_found")
        selected_ids = {
            source.get("id")
            for device in selected
            for source in device.get("sources", [])
            if source.get("kind") == "entity"
            and isinstance(source.get("id"), str)
            and source.get("id")
            and not source.get("ignored")
        }
    elif logical_device_id is not None:
        selected = next(
            (device for device in logical_devices if device.get("id") == logical_device_id),
            None,
        )
        if selected is None:
            raise ValueError("logical_device_not_found")
        selected_ids = {
            source.get("id")
            for source in selected.get("sources", [])
            if source.get("kind") == "entity"
            and isinstance(source.get("id"), str)
            and source.get("id")
            and not source.get("ignored")
        }

    source_ids = {
        source.get("id")
        for device in logical_devices
        for source in device.get("sources", [])
        if source.get("kind") == "entity"
        and isinstance(source.get("id"), str)
        and source.get("id")
        and not source.get("ignored")
        and (selected_ids is None or source.get("id") in selected_ids)
    }
    references = [
        {**reference, "reason": "dashboard_migration_not_supported"}
        for reference in dashboard_inventory.get("references", [])
        if reference.get("entity_id") in source_ids
    ]
    scan_status = dashboard_inventory.get("scan_status", "unavailable")
    dynamic_references = [
        {
            **reference,
            "reason": "dashboard_dynamic_reference_not_reviewed",
        }
        for reference in dashboard_inventory.get("dynamic_references", [])
        if selected_ids is None
        or not reference.get("entity_ids")
        or selected_ids.intersection(reference.get("entity_ids", []))
    ]
    blockers = [*references, *dynamic_references]
    scan_issues = [
        {
            **item,
            "scan_reason": item.get("reason"),
            "reason": "dashboard_scan_incomplete",
            "status": "blocked",
        }
        for item in dashboard_inventory.get("skipped", [])
    ] if scan_status != "complete" else []
    if scan_status != "complete" and not scan_issues:
        scan_issues.append(
            {"reason": "dashboard_scan_incomplete", "scan_status": scan_status, "status": "blocked"}
        )
    blockers.extend(scan_issues)

    result = dict(plan)
    result["dashboard_scan_status"] = scan_status
    result["dashboard_scan_issues"] = scan_issues
    result["dashboard_references"] = references
    result["dashboard_dynamic_references"] = dynamic_references
    result["dashboard_dynamic_blocked"] = len(dynamic_references)
    result["dashboard_blocked"] = len(blockers)
    result["dashboard_blockers"] = blockers
    result["blocked"] = int(result.get("blocked", 0)) + len(blockers)
    if blockers:
        result["status"] = "review_required"
    return result

"""Conservative planning for Lovelace dashboard entity replacements.

Only exact entity values in recognized entity-reference fields are eligible.
Text, templates, card code, unknown fields and ambiguous mappings block the
whole logical-device migration.
"""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
import re
from typing import Any

import yaml

from homeassistant.helpers import json as json_helper

from .migration_execution import MigrationFileError, _read_snapshot, _safe_file_path

_SUPPORTED_LOCATION = re.compile(
    r"(?:^|\.)(?:entity|entity_id)(?:\[\d+\])?$"
    r"|\.(?:entities|entity_ids)\[\d+\]$"
)
_ENTITY_SCALAR_KEYS = frozenset({"entity", "entity_id"})
_ENTITY_LIST_KEYS = frozenset({"entity_id", "entities", "entity_ids"})



def _prepare_storage_envelope(store: Any, envelope: dict[str, Any]) -> tuple[str, str | bytes]:
    """Serialize a Home Assistant Store envelope across supported Core versions."""
    prepare = getattr(store, "_prepare_data", None)
    if callable(prepare):
        return prepare(envelope)
    return json_helper.prepare_save_json(
        envelope, encoder=getattr(store, "_encoder", None)
    )


def _prepare_dashboard_file_snapshot(
    config_dir: str, store_path: Path
) -> tuple[str, bytes, int]:
    """Resolve and read a dashboard snapshot outside Home Assistant's event loop."""
    config_root = Path(config_dir).resolve()
    relative_path = store_path.relative_to(config_root).as_posix()
    safe_path = _safe_file_path(config_root, relative_path)
    original_bytes, file_mode = _read_snapshot(safe_path)
    return relative_path, original_bytes, file_mode


def _supported_location(location: Any) -> bool:
    """Accept only explicit entity fields, never arbitrary dashboard text."""
    return isinstance(location, str) and _SUPPORTED_LOCATION.search(location) is not None


def _dashboard_config_path_parts(location: str) -> list[str | int] | None:
    """Parse an exact discovered dashboard path without evaluating expressions."""
    if not isinstance(location, str) or not location:
        return None
    parts: list[str | int] = []
    for match in re.finditer(r"([A-Za-z0-9_-]+)|\[(\d+)\]", location):
        token = match.group(1) if match.group(1) is not None else match.group(2)
        parts.append(int(token) if match.group(2) is not None else token)
    normalized = "".join(
        f"[{part}]" if isinstance(part, int)
        else (("." if index else "") + part)
        for index, part in enumerate(parts)
    )
    return parts if parts and normalized == location else None


def _dashboard_config_value(config: Any, parts: list[str | int]) -> Any:
    value = config
    for part in parts:
        if isinstance(part, int):
            if not isinstance(value, list) or part >= len(value):
                raise ValueError("dashboard_reference_location_missing")
        elif not isinstance(value, dict) or part not in value:
            raise ValueError("dashboard_reference_location_missing")
        value = value[part]
    return value


def _dashboard_config_set(config: Any, parts: list[str | int], value: Any) -> None:
    parent = _dashboard_config_value(config, parts[:-1])
    final = parts[-1]
    if isinstance(final, int):
        if not isinstance(parent, list) or final >= len(parent):
            raise ValueError("dashboard_reference_location_missing")
    elif not isinstance(parent, dict) or final not in parent:
        raise ValueError("dashboard_reference_location_missing")
    parent[final] = value


def build_dashboard_config_migration(
    config: dict[str, Any],
    references: list[dict[str, Any]],
    source_to_target: dict[str, Any],
) -> dict[str, Any]:
    """Build exact, independently selectable dashboard replacements without writing."""
    if not isinstance(config, dict) or not isinstance(references, list):
        return {
            "status": "review_required",
            "ready": 0,
            "blocked": 1,
            "items": [],
            "migrated_config": None,
            "reason": "dashboard_config_invalid",
        }

    items: list[dict[str, Any]] = []
    prepared: list[tuple[list[str | int], str, str]] = []
    seen_locations: set[tuple[str | int, ...]] = set()
    blocked = 0
    for reference in references:
        entity_id = reference.get("entity_id")
        raw_target = source_to_target.get(entity_id)
        target = raw_target if isinstance(raw_target, str) else None
        location = reference.get("location")
        parts = _dashboard_config_path_parts(location)
        reason = None
        if not isinstance(entity_id, str) or not entity_id:
            reason = "dashboard_entity_id_invalid"
        elif target is None or not target:
            reason = "ambiguous_or_missing_logical_target"
        elif reference.get("in_code") is not False:
            reason = "dashboard_embedded_or_dynamic_reference"
        elif not _supported_location(location):
            reason = "dashboard_field_not_supported"
        elif parts is None:
            reason = "dashboard_reference_location_invalid"
        else:
            location_key = tuple(parts)
            if location_key in seen_locations:
                reason = "dashboard_reference_location_ambiguous"
            else:
                seen_locations.add(location_key)
                try:
                    current_value = _dashboard_config_value(config, parts)
                except ValueError:
                    reason = "dashboard_reference_location_missing"
                else:
                    if current_value != entity_id:
                        reason = "dashboard_reference_value_changed"
                    else:
                        prepared.append((parts, entity_id, target))

        item = {
            "entity_id": entity_id,
            "target_entity_id": target,
            "dashboard": reference.get("dashboard"),
            "dashboard_title": reference.get("dashboard_title"),
            "view_index": reference.get("view_index"),
            "view_title": reference.get("view_title"),
            "location": location,
            "card_type": reference.get("card_type"),
            "card_name": reference.get("card_name"),
            "edit": reference.get("edit"),
            "status": "blocked" if reason else "ready",
            "reason": reason,
        }
        if reason:
            blocked += 1
        items.append(item)

    if blocked:
        return {
            "status": "review_required",
            "ready": 0,
            "blocked": blocked,
            "items": items,
            "migrated_config": None,
        }

    migrated = deepcopy(config)
    for parts, _source, target in prepared:
        _dashboard_config_set(migrated, parts, target)

    return {
        "status": "ready_for_review" if prepared else "nothing_to_migrate",
        "ready": len(prepared),
        "blocked": 0,
        "items": items,
        "migrated_config": migrated if prepared else None,
    }


def _prepare_yaml_dashboard_text(
    source_text: str,
    references: list[dict[str, Any]],
    source_to_target: dict[str, Any],
) -> str:
    """Replace exact Lovelace YAML entity scalars while preserving all other text."""
    try:
        document = yaml.compose(source_text, Loader=yaml.SafeLoader)
    except (yaml.YAMLError, RecursionError) as err:
        raise ValueError("dashboard_yaml_parse_failed") from err
    if not isinstance(document, yaml.nodes.MappingNode):
        raise ValueError("dashboard_yaml_structure_invalid")

    views_node = next(
        (
            value
            for key, value in document.value
            if isinstance(key, yaml.nodes.ScalarNode) and key.value == "views"
        ),
        None,
    )
    if not isinstance(views_node, yaml.nodes.SequenceNode):
        raise ValueError("dashboard_yaml_views_unavailable")

    # Traverse the YAML node graph once. Re-walking an entire view for each
    # reference would become quadratic on dashboards with many entity cards.
    nodes_by_location: dict[tuple[int, str], list[yaml.nodes.ScalarNode]] = {}
    visits = 0
    for view_index, root_view in enumerate(views_node.value):
        pending: list[tuple[Any, str, int, frozenset[int]]] = [
            (root_view, "", 0, frozenset())
        ]
        while pending:
            node, path, depth, ancestors = pending.pop()
            node_id = id(node)
            if node_id in ancestors:
                continue
            visits += 1
            if visits > 250_000 or depth > 128:
                raise ValueError("dashboard_yaml_structure_limit_exceeded")
            next_ancestors = ancestors | {node_id}
            if isinstance(node, yaml.nodes.MappingNode):
                for key_node, value_node in reversed(node.value):
                    if not isinstance(key_node, yaml.nodes.ScalarNode):
                        continue
                    key = key_node.value
                    child_path = f"{path}.{key}" if path else key
                    pending.append(
                        (value_node, child_path, depth + 1, next_ancestors)
                    )
            elif isinstance(node, yaml.nodes.SequenceNode):
                for index in range(len(node.value) - 1, -1, -1):
                    pending.append(
                        (
                            node.value[index],
                            f"{path}[{index}]",
                            depth + 1,
                            next_ancestors,
                        )
                    )
            elif isinstance(node, yaml.nodes.ScalarNode):
                nodes_by_location.setdefault((view_index, path), []).append(node)

    replacements: list[tuple[int, int, str]] = []
    seen_spans: set[tuple[int, int]] = set()
    for reference in references:
        view_index = reference.get("view_index")
        location = reference.get("location")
        entity_id = reference.get("entity_id")
        target = source_to_target.get(entity_id)
        if (
            not isinstance(view_index, int)
            or isinstance(view_index, bool)
            or view_index < 0
            or view_index >= len(views_node.value)
            or not isinstance(location, str)
            or not isinstance(entity_id, str)
            or not isinstance(target, str)
            or not target
        ):
            raise ValueError("dashboard_yaml_reference_invalid")

        view_prefix = f"views[{view_index}]."
        relative_location = (
            location[len(view_prefix):]
            if location.startswith(view_prefix)
            else location
        )
        matches = nodes_by_location.get((view_index, relative_location), [])
        if len(matches) != 1:
            raise ValueError("dashboard_yaml_reference_location_ambiguous")
        node = matches[0]
        if (
            node.tag != "tag:yaml.org,2002:str"
            or node.value != entity_id
            or node.style not in (None, "'", '"')
        ):
            raise ValueError("dashboard_yaml_reference_not_static_scalar")
        start = node.start_mark.index
        end = node.end_mark.index
        original_scalar = source_text[start:end]
        if original_scalar not in {
            entity_id,
            f"'{entity_id}'",
            f'"{entity_id}"',
        }:
            raise ValueError("dashboard_yaml_source_span_mismatch")
        if (start, end) in seen_spans:
            raise ValueError("dashboard_yaml_duplicate_source_span")
        seen_spans.add((start, end))
        replacement = (
            target
            if node.style is None
            else f"'{target}'"
            if node.style == "'"
            else f'"{target}"'
        )
        replacements.append((start, end, replacement))

    if len(replacements) != len(references):
        raise ValueError("dashboard_yaml_reference_count_mismatch")

    migrated = source_text
    previous_start = len(source_text) + 1
    for start, end, replacement in sorted(replacements, reverse=True):
        if end > previous_start:
            raise ValueError("dashboard_yaml_overlapping_source_spans")
        migrated = migrated[:start] + replacement + migrated[end:]
        previous_start = start

    try:
        yaml.compose(migrated, Loader=yaml.SafeLoader)
    except (yaml.YAMLError, RecursionError) as err:
        raise ValueError("dashboard_yaml_migrated_config_invalid") from err
    return migrated


def _build_dashboard_source_mappings(
    logical_devices: list[dict[str, Any]],
    *,
    ignore_logical_device_ids: set[str] | None = None,
) -> dict[str, list[str]]:
    """Build source targets, optionally excluding the original partial parent."""
    mappings: dict[str, list[str]] = {}
    ignored_logical_ids = set(ignore_logical_device_ids or ())
    for device in logical_devices:
        if device.get("id") in ignored_logical_ids:
            continue
        for source in device.get("sources", []):
            if (
                source.get("kind") != "entity"
                or source.get("ignored")
                or not isinstance(source.get("id"), str)
                or not source.get("id")
            ):
                continue
            target = device.get("entity_id")
            if isinstance(target, str) and target:
                mappings.setdefault(source["id"], []).append(target)
    return mappings


async def async_prepare_dashboard_storage_changes(
    hass: Any,
    dashboard_inventory: dict[str, Any],
    logical_devices: list[dict[str, Any]],
    logical_device_id: str | None = None,
    *,
    logical_device_ids: set[str] | None = None,
    physical_device_id: str | None = None,
    selected_reference_ids: list[str] | set[str] | tuple[str, ...] | None = None,
    ignore_logical_device_ids: set[str] | None = None,
    inventory_is_fresh: bool = False,
) -> dict[str, Any]:
    """Prepare selected exact dashboard references without changing Home Assistant."""
    import hashlib
    import json
    from homeassistant.components.lovelace.const import LOVELACE_DATA

    from ..dashboards import async_discover_dashboard_entity_references

    data = hass.data.get(LOVELACE_DATA)
    scan_status = dashboard_inventory.get("scan_status", "unavailable")
    result: dict[str, Any] = {
        "status": "ready_for_review",
        "scan_status": scan_status,
        "ready": 0,
        "blocked": 0,
        "items": [],
        "changes": [],
    }
    requested_reference_ids: set[str] | None = None
    if selected_reference_ids is not None:
        if not isinstance(selected_reference_ids, (list, tuple, set)):
            raise ValueError("dashboard_reference_selection_invalid")
        selected_values = list(selected_reference_ids)
        if any(not isinstance(item_id, str) or not item_id for item_id in selected_values):
            raise ValueError("dashboard_reference_selection_invalid")
        if len(selected_values) != len(set(selected_values)):
            raise ValueError("dashboard_reference_selection_duplicate")
        requested_reference_ids = set(selected_values)
    if data is None:
        result.update(
            status="review_required",
            scan_status="unavailable",
            blocked=1,
            items=[{"status": "blocked", "reason": "dashboard_scan_incomplete"}],
        )
        return result

    # Migration callers may pass the request-local inventory built by
    # async_build_overview after forcing YAML dashboards to reload. Reuse that
    # exact inventory instead of loading and traversing every dashboard again.
    reload_issues: list[dict[str, Any]] = []
    if not inventory_is_fresh:
        for url_path, loaded_dashboard in data.dashboards.items():
            if getattr(loaded_dashboard, "mode", None) != "yaml":
                continue
            try:
                await loaded_dashboard.async_load(True)
            except Exception as err:  # noqa: BLE001 - unreadable dashboards block migration
                meta = getattr(loaded_dashboard, "config", None) or {}
                reload_issues.append({
                    "url_path": url_path,
                    "title": meta.get("title") or ("Overzicht" if url_path is None else str(url_path)),
                    "mode": "yaml",
                    "reason": "reload_error",
                    "error_type": type(err).__name__,
                })
        dashboard_inventory = await async_discover_dashboard_entity_references(hass)
    scan_status = dashboard_inventory.get("scan_status", "unavailable")
    scan_issues = [
        {
            **item,
            "scan_reason": item.get("reason"),
            "status": "blocked",
        }
        for item in dashboard_inventory.get("skipped", [])
    ]
    scan_issues.extend(reload_issues)
    if reload_issues and scan_status == "complete":
        scan_status = "partial"
    if scan_status == "unavailable" and not scan_issues:
        scan_issues.append({
            "title": "Lovelace",
            "reason": "dashboard_scan_incomplete",
            "scan_reason": "lovelace_runtime_api_unavailable",
            "status": "blocked",
        })
    result["scan_status"] = scan_status
    result["scan_issues"] = scan_issues
    # Keep exact references from dashboards that were successfully scanned.
    # Skipped dashboards remain visible in scan_issues and keep the aggregate
    # status incomplete; partial migration may select only verified references.
    if logical_device_ids is not None:
        selected_logical_device_ids = set(logical_device_ids)
        selected_devices = [
            device for device in logical_devices
            if device.get("id") in selected_logical_device_ids
        ]
        if not selected_logical_device_ids or {device.get("id") for device in selected_devices} != selected_logical_device_ids:
            raise ValueError("logical_device_not_found")
    elif logical_device_id is not None:
        selected = next(
            (device for device in logical_devices if device.get("id") == logical_device_id),
            None,
        )
        if selected is None:
            raise ValueError("logical_device_not_found")
        selected_devices = [selected]
    else:
        raise ValueError("logical_device_not_found")

    selected_source_ids = {
        source.get("id")
        for device in selected_devices
        for source in device.get("sources", [])
        if source.get("kind") == "entity"
        and not source.get("ignored")
        and isinstance(source.get("id"), str)
        and source.get("id")
        and (
            physical_device_id is None
            or source.get("device_id") == physical_device_id
        )
    }

    # A dynamic dashboard field with an explicit entity ID blocks only the
    # logical device that owns that source. Truly opaque dynamic code remains
    # a global blocker because SDM cannot prove which device it may reference.
    dynamic_references = dashboard_inventory.get("dynamic_references", [])
    relevant_dynamic_references = [
        reference
        for reference in dynamic_references
        if not reference.get("entity_ids")
        or selected_source_ids.intersection(reference.get("entity_ids", []))
    ]
    if relevant_dynamic_references:
        result.update(
            status="review_required",
            blocked=len(relevant_dynamic_references),
            items=[
                {
                    **reference,
                    "status": "blocked",
                    "reason": "dashboard_dynamic_reference_not_reviewed",
                }
                for reference in relevant_dynamic_references
            ],
        )
        return result

    mappings = _build_dashboard_source_mappings(
        logical_devices, ignore_logical_device_ids=ignore_logical_device_ids
    )

    references = [
        reference
        for reference in dashboard_inventory.get("references", [])
        if reference.get("entity_id") in selected_source_ids
    ]
    if not references:
        if requested_reference_ids:
            raise ValueError("dashboard_reference_selection_stale")
        result["status"] = (
            "review_required" if scan_status != "complete" else "nothing_to_migrate"
        )
        if scan_status != "complete":
            result["blocked"] = max(1, len(scan_issues))
        result["selected_reference_ids"] = []
        result["skipped_references"] = []
        return result

    grouped: dict[str | None, list[dict[str, Any]]] = {}
    for reference in references:
        grouped.setdefault(reference.get("dashboard"), []).append(reference)

    prepared: list[dict[str, Any]] = []
    all_items: list[dict[str, Any]] = []
    blocked = 0
    known_ids: set[str] = set()
    selected_ids: set[str] = set()
    skipped_items: list[dict[str, Any]] = []

    for url_path, dashboard_references in grouped.items():
        dashboard = data.dashboards.get(url_path)
        if dashboard is None:
            blocked += len(dashboard_references)
            all_items.extend(
                {**reference, "status": "blocked", "reason": "dashboard_not_loaded"}
                for reference in dashboard_references
            )
            continue
        mode = getattr(dashboard, "mode", None)
        if mode not in {"storage", "yaml"}:
            blocked += len(dashboard_references)
            all_items.extend(
                {**reference, "status": "blocked", "reason": "dashboard_mode_not_supported"}
                for reference in dashboard_references
            )
            continue
        try:
            config = await dashboard.async_load(mode == "yaml" and not inventory_is_fresh)
        except Exception:  # noqa: BLE001 - unavailable dashboard blocks the whole plan
            blocked += len(dashboard_references)
            all_items.extend(
                {**reference, "status": "blocked", "reason": "dashboard_config_unavailable"}
                for reference in dashboard_references
            )
            continue

        source_mapping = {
            source_id: targets[0] if len(targets) == 1 else targets
            for source_id, targets in mappings.items()
        }
        config_references = [
            {
                **reference,
                "location": (
                    reference["location"]
                    if str(reference.get("location", "")).startswith("views[")
                    else f"views[{reference.get('view_index')}].{reference.get('location')}"
                ),
            }
            for reference in dashboard_references
        ]
        plan = build_dashboard_config_migration(
            config, config_references, source_mapping
        )
        for item in plan["items"]:
            identity = "\\0".join(str(item.get(key) or "") for key in (
                "dashboard", "view_index", "location", "entity_id", "target_entity_id"
            ))
            item["item_id"] = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24]
            known_ids.add(item["item_id"])
        if plan["blocked"]:
            blocked += plan["blocked"]
            all_items.extend(
                {**item, "selected": False, "selected_by_default": False}
                for item in plan["items"]
            )
            continue

        selected_dashboard_items = [
            item for item in plan["items"]
            if requested_reference_ids is None or item["item_id"] in requested_reference_ids
        ]
        selected_dashboard_references = [
            {**reference, "item_id": item["item_id"]}
            for reference, item in zip(
                dashboard_references, plan["items"], strict=True
            )
            if item in selected_dashboard_items
        ]
        selected_dashboard_config_references = [
            {**reference, "item_id": item["item_id"]}
            for reference, item in zip(
                config_references, plan["items"], strict=True
            )
            if item in selected_dashboard_items
        ]
        selected_ids.update(item["item_id"] for item in selected_dashboard_items)
        skipped_items.extend(
            {**item, "selected": False, "selected_by_default": True}
            for item in plan["items"] if item["item_id"] not in selected_ids
        )
        all_items.extend(
            {
                **item,
                "selected": item["item_id"] in selected_ids,
                "selected_by_default": True,
            }
            for item in plan["items"]
        )
        if not selected_dashboard_items:
            continue
        selected_plan = build_dashboard_config_migration(
            config, selected_dashboard_config_references, source_mapping
        )
        for selected_item, selected_reference in zip(
            selected_plan["items"], selected_dashboard_config_references, strict=True
        ):
            selected_item["item_id"] = selected_reference["item_id"]
        if selected_plan["blocked"]:
            blocked += selected_plan["blocked"]
            all_items = [
                {
                    **item,
                    "status": "blocked",
                    "reason": "dashboard_selected_reference_preflight_failed",
                    "selected": item["item_id"] in selected_ids,
                }
                if item["item_id"] in selected_ids else item
                for item in all_items
            ]
            continue

        if mode == "storage":
            store = getattr(dashboard, "_store", None)
            store_path_value = getattr(store, "path", None)
            if not isinstance(store_path_value, str):
                blocked += len(dashboard_references)
                failed_ids = {item["item_id"] for item in plan["items"]}
                all_items = [
                    {
                        **item,
                        "status": "blocked",
                        "reason": "dashboard_storage_path_unavailable",
                        "selected": False,
                    }
                    if item.get("item_id") in failed_ids else item
                    for item in all_items
                ]
                continue
            store_path = Path(store_path_value)
        else:
            yaml_path_value = getattr(dashboard, "path", None)
            if not isinstance(yaml_path_value, str):
                blocked += len(dashboard_references)
                failed_ids = {item["item_id"] for item in plan["items"]}
                all_items = [
                    {
                        **item,
                        "status": "blocked",
                        "reason": "dashboard_yaml_path_unavailable",
                        "selected": False,
                    }
                    if item.get("item_id") in failed_ids else item
                    for item in all_items
                ]
                continue
            store_path = Path(yaml_path_value)

        try:
            (
                relative_path,
                original_bytes,
                file_mode,
            ) = await hass.async_add_executor_job(
                _prepare_dashboard_file_snapshot,
                hass.config.config_dir,
                store_path,
            )
            original_text = original_bytes.decode("utf-8")
            if mode == "storage":
                original_envelope = json.loads(original_text)
                if original_envelope.get("data", {}).get("config") != config:
                    raise MigrationFileError("dashboard_storage_snapshot_mismatch")
                envelope = {
                    "version": dashboard._store.version,
                    "minor_version": dashboard._store.minor_version,
                    "key": dashboard._store.key,
                    "data": {"config": selected_plan["migrated_config"]},
                }
                _save_mode, serialized = _prepare_storage_envelope(store, envelope)
                migrated_bytes = (
                    serialized.encode("utf-8")
                    if isinstance(serialized, str)
                    else bytes(serialized)
                )
                migrated_text = migrated_bytes.decode("utf-8")
                item_kind = "dashboard_storage"
            else:
                source_mapping = {
                    source_id: targets[0] if len(targets) == 1 else targets
                    for source_id, targets in mappings.items()
                }
                migrated_text = _prepare_yaml_dashboard_text(
                    original_text, selected_dashboard_references, source_mapping
                )
                migrated_bytes = migrated_text.encode("utf-8")
                item_kind = "yaml_dashboard"
        except (OSError, UnicodeError, ValueError, AttributeError, MigrationFileError) as err:
            blocked += len(dashboard_references)
            failed_ids = {item["item_id"] for item in plan["items"]}
            all_items = [
                {
                    **item,
                    "status": "blocked",
                    "reason": str(err) or "dashboard_preflight_failed",
                    "selected": False,
                }
                if item.get("item_id") in failed_ids else item
                for item in all_items
            ]
            continue

        prepared.append(
            {
                "kind": item_kind,
                "url_path": url_path,
                "path": relative_path,
                "original_text": original_text,
                "migrated_text": migrated_text,
                "original_sha256": hashlib.sha256(original_bytes).hexdigest(),
                "migrated_sha256": hashlib.sha256(migrated_bytes).hexdigest(),
                "mode": file_mode,
                "migrated_config": selected_plan["migrated_config"],
                "references": [
                    {
                        **prepared_reference,
                        "location": (
                            selected_reference["location"]
                            if mode == "yaml"
                            else prepared_reference["location"]
                        ),
                    }
                    for prepared_reference, selected_reference in zip(
                        selected_plan["items"], selected_dashboard_references, strict=True
                    )
                ],
            }
        )

    if requested_reference_ids is not None and requested_reference_ids - known_ids:
        raise ValueError("dashboard_reference_selection_stale")
    if requested_reference_ids is not None and any(
        item.get("item_id") in requested_reference_ids and item.get("status") != "ready"
        for item in all_items
    ):
        raise ValueError("dashboard_reference_selection_not_safe")

    if blocked:
        result.update(
            status="review_required",
            blocked=blocked,
            items=[
                {**item, "status": "blocked", "reason": item.get("reason") or "dashboard_transaction_blocked"}
                for item in all_items
            ],
            total=len(all_items),
            selected_reference_ids=sorted(selected_ids),
            skipped_references=skipped_items,
        )
        return result

    result.update(
        status="ready_for_review",
        # Count actual reference occurrences, not unique selection keys. A
        # duplicated key must never under-report how many references are in
        # the prepared dashboard transaction.
        ready=sum(
            item.get("status") == "ready" and item.get("selected") is True
            for item in all_items
        ),
        total=len(all_items),
        items=all_items,
        changes=prepared,
        selected_reference_ids=sorted(selected_ids),
        skipped_references=skipped_items,
    )
    return result

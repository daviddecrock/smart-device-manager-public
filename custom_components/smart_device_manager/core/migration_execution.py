"""Backup-first execution and rollback for static YAML migrations.

Complete apply and rollback transactions are serialized per SDM storage instance
so concurrent dashboard requests cannot interleave file replacements.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import time
from pathlib import PurePosixPath
from typing import Any

import yaml
from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import entity_registry as er

from ..adapters.home_assistant.capabilities import build_device_capability_snapshot
from .rollback_current_source import (
    assess_current_source_compatibility,
    source_entity_capabilities,
)
from ..const import CONF_SOURCE_PRIMARY, DOMAIN, SUBENTRY_LOGICAL_DEVICE

from .migration_errors import MigrationFileError
from .storage_recovery import _is_fully_verified_rollback, _is_terminal_rollback
from .async_utils import async_add_executor_job_and_wait, async_wait_for_completion
from .migration_files import (
    _invalidate_dashboard_store_cache,
    _read_safe_snapshot,
    _read_safe_snapshot_with_path,
    _read_snapshot,  # noqa: F401 - retained for internal compatibility imports
    _resolved_paths_equal,
    _safe_file_path,
    _sha256,
    apply_prepared_yaml_changes,
    prepare_yaml_file_changes,
    restore_yaml_backups,
    _prepare_current_source_reference,
    _reference_action_capabilities,
    _yaml_reference_root_item_exists,
)
from .migration_rollback import (
    _dashboard_storage_config_sha256,
    _merge_dashboard_storage_config,
    _merge_yaml_rollback_text,
    _merge_yaml_rollback_text_by_reference_paths,
    _revert_added_sdm_references,
    _dashboard_path_parts,
    _dashboard_set_path as _dashboard_set_path,
    _dashboard_value_at_path as _dashboard_value_at_path,
    _merge_group_members_rollback as _merge_group_members_rollback,
    _merge_group_rollback_options,
    _merge_group_members_current_source,
)


__all__ = [
    "MigrationFileError",
    "_dashboard_storage_config_sha256",
    "_merge_dashboard_storage_config",
    "_merge_yaml_rollback_text",
    "_revert_added_sdm_references",
    "apply_prepared_yaml_changes",
    "async_apply_yaml_migration",
    "prepare_yaml_file_changes",
    "restore_yaml_backups",
]

_LOGGER = logging.getLogger(__name__)


def _yaml_reference_path(original_text: str, reference: dict[str, Any]) -> str:
    """Resolve a migration's exact YAML scalar path from its verified source span."""
    source = reference.get("entity_id")
    start = reference.get("start_index")
    end = reference.get("end_index")
    if (
        not isinstance(source, str)
        or not isinstance(start, int)
        or isinstance(start, bool)
        or not isinstance(end, int)
        or isinstance(end, bool)
        or start < 0
        or end <= start
        or end > len(original_text)
    ):
        raise MigrationFileError("rollback_reference_path_unresolved")
    try:
        root = yaml.compose(original_text, Loader=yaml.SafeLoader)
    except (yaml.YAMLError, RecursionError) as err:
        raise MigrationFileError("rollback_reference_path_unresolved") from err
    if root is None:
        raise MigrationFileError("rollback_reference_path_unresolved")

    matches: list[str] = []

    def visit(node: yaml.nodes.Node, path: str) -> None:
        if (
            isinstance(node, yaml.nodes.ScalarNode)
            and node.tag == "tag:yaml.org,2002:str"
            and node.value == source
            and node.start_mark.index <= start
            and end <= node.end_mark.index
        ):
            matches.append(path)
            return
        if isinstance(node, yaml.nodes.MappingNode):
            for key_node, value_node in node.value:
                if not isinstance(key_node, yaml.nodes.ScalarNode):
                    continue
                key = key_node.value
                if not isinstance(key, str) or not key:
                    continue
                child_path = f"{path}.{key}" if path else key
                visit(value_node, child_path)
        elif isinstance(node, yaml.nodes.SequenceNode):
            for index, value_node in enumerate(node.value):
                visit(value_node, f"{path}[{index}]")

    visit(root, "")
    if len(matches) != 1:
        raise MigrationFileError(
            "rollback_reference_path_ambiguous"
            if matches
            else "rollback_reference_path_unresolved"
        )
    return matches[0]



def _yaml_reference_root_item_id(
    original_text: str, reference: dict[str, Any]
) -> str | None:
    """Return a unique root-list item ID for a recorded YAML reference."""
    try:
        path = _yaml_reference_path(original_text, reference)
        if not path.startswith("[") or "]" not in path:
            return None
        index = int(path[1:path.index("]")])
        root = yaml.compose(original_text, Loader=yaml.SafeLoader)
    except (MigrationFileError, ValueError, yaml.YAMLError, RecursionError):
        return None
    if not isinstance(root, yaml.nodes.SequenceNode) or index >= len(root.value):
        return None

    identifiers: list[str] = []
    selected_id: str | None = None
    for item_index, item in enumerate(root.value):
        if not isinstance(item, yaml.nodes.MappingNode):
            continue
        id_nodes = [
            value_node
            for key_node, value_node in item.value
            if isinstance(key_node, yaml.nodes.ScalarNode)
            and key_node.value == "id"
        ]
        if (
            len(id_nodes) == 1
            and isinstance(id_nodes[0], yaml.nodes.ScalarNode)
            and id_nodes[0].tag == "tag:yaml.org,2002:str"
            and id_nodes[0].value
        ):
            item_id = id_nodes[0].value
            identifiers.append(item_id)
            if item_index == index:
                selected_id = item_id
    if selected_id is None or identifiers.count(selected_id) != 1:
        return None
    return selected_id


def _yaml_has_stable_root_item_ids(original_text: str) -> bool:
    """Whether a YAML sequence can be merged safely by stable root item ID."""
    try:
        document = yaml.safe_load(original_text)
    except (yaml.YAMLError, RecursionError):
        return False
    if not isinstance(document, list) or not document:
        return False
    identifiers = [
        item.get("id") for item in document
        if isinstance(item, dict)
    ]
    return (
        len(identifiers) == len(document)
        and all(isinstance(value, str) and value for value in identifiers)
        and len(identifiers) == len(set(identifiers))
    )


def _preexisting_sdm_reference_manifest(
    original_text: str,
    references: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Record SDM references that already existed before this migration.

    Only explicit entity_id/device_id/entity_registry_id scalar targets that
    coincide with a selected migration target are captured. Stable YAML paths
    and automation IDs make the optional rollback independent of file hashes.
    """
    targets: dict[tuple[str, str], dict[str, Any]] = {}
    ambiguous: set[tuple[str, str]] = set()
    for reference in references:
        if (
            not isinstance(reference, dict)
            or reference.get("status", "ready") != "ready"
        ):
            continue
        reference_type = reference.get("reference_type", "entity_id")
        source = reference.get("entity_id")
        target = reference.get("target_entity_id")
        if (
            reference_type not in {"entity_id", "device_id", "entity_registry_id"}
            or not isinstance(source, str) or not source
            or not isinstance(target, str) or not target
        ):
            continue
        key = (reference_type, target)
        target_record = {
            "restore_entity_id": source,
            "source_entity_name": reference.get("source_entity_name"),
            "target_entity_name": reference.get("target_entity_name"),
        }
        if key in targets and targets[key] != target_record:
            ambiguous.add(key)
        else:
            targets[key] = target_record
    for key in ambiguous:
        targets.pop(key, None)
    if not targets:
        return []

    try:
        root = yaml.compose(original_text, Loader=yaml.SafeLoader)
    except (yaml.YAMLError, RecursionError) as err:
        raise MigrationFileError("preexisting_sdm_reference_scan_failed") from err
    if root is None:
        return []

    # Home Assistant device actions store an entity-registry UUID under the
    # YAML key `entity_id`. It must be distinguished from an ordinary entity
    # ID by matching the exact migration target type, not by the YAML key alone.
    key_types = {
        "entity_id": ("entity_id", "entity_registry_id"),
        "device_id": ("device_id",),
    }
    found: list[dict[str, Any]] = []

    def root_item_id(index: int | None) -> str | None:
        if (
            index is None
            or not isinstance(root, yaml.nodes.SequenceNode)
            or index >= len(root.value)
        ):
            return None
        item = root.value[index]
        if not isinstance(item, yaml.nodes.MappingNode):
            return None
        matches = [
            value for key, value in item.value
            if isinstance(key, yaml.nodes.ScalarNode) and key.value == "id"
        ]
        if (
            len(matches) == 1
            and isinstance(matches[0], yaml.nodes.ScalarNode)
            and matches[0].tag == "tag:yaml.org,2002:str"
            and matches[0].value
        ):
            return matches[0].value
        return None

    def render_path(parts: list[str | int]) -> str:
        value = ""
        for part in parts:
            value += f"[{part}]" if isinstance(part, int) else (
                f".{part}" if value else part
            )
        return value

    def walk(
        node: yaml.nodes.Node,
        parts: list[str | int],
        parent_key: str | None = None,
    ) -> None:
        if isinstance(node, yaml.nodes.ScalarNode):
            candidate_types = key_types.get(parent_key or "", ())
            matching_types = [
                reference_type
                for reference_type in candidate_types
                if (reference_type, node.value) in targets
            ]
            if (
                node.tag != "tag:yaml.org,2002:str"
                or len(matching_types) != 1
            ):
                return
            reference_type = matching_types[0]
            path = render_path(parts)
            if not path:
                return
            target_record = targets[(reference_type, node.value)]
            source = target_record["restore_entity_id"]
            root_index = parts[0] if parts and isinstance(parts[0], int) else None
            identity = "\\0".join((path, reference_type, node.value, source))
            found.append({
                "item_id": hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24],
                "path": path,
                "field": path,
                "root_item_id": root_item_id(root_index),
                # The snapshot and migrated value are both the pre-existing
                # SDM reference; restore_entity_id is the optional physical target.
                "entity_id": node.value,
                "target_entity_id": node.value,
                "restore_entity_id": source,
                "source_entity_name": target_record.get("source_entity_name"),
                "target_entity_name": target_record.get("target_entity_name"),
                "reference_type": reference_type,
                "preexisting": True,
            })
            return
        if isinstance(node, yaml.nodes.MappingNode):
            for key_node, value_node in node.value:
                if isinstance(key_node, yaml.nodes.ScalarNode):
                    walk(value_node, [*parts, key_node.value], key_node.value)
        elif isinstance(node, yaml.nodes.SequenceNode):
            for index, value_node in enumerate(node.value):
                walk(value_node, [*parts, index], parent_key)

    walk(root, [])
    found.sort(key=lambda item: (item["path"], item["item_id"]))
    return found


def _yaml_rollback_paths_available(
    original_text: str, references: list[dict[str, Any]]
) -> bool:
    """Use scalar-path rollback only when every path can be proven exactly."""
    try:
        return bool(references) and all(
            _yaml_reference_path(original_text, reference)
            for reference in references
        )
    except MigrationFileError:
        return False


def _prepare_preexisting_sdm_reference_snapshots(
    config_dir: str,
    references: list[dict[str, Any]],
    excluded_paths: set[str],
) -> list[dict[str, Any]]:
    """Capture unchanged YAML files that contain only pre-existing SDM targets.

    These files need a recovery backup and rollback manifest, but must never be
    included in the file-write set because their contents are not migrated.
    """
    snapshots: list[dict[str, Any]] = []
    paths = sorted({
        reference.get("path")
        for reference in references
        if isinstance(reference, dict)
        and isinstance(reference.get("path"), str)
        and reference.get("path")
        and reference.get("path") not in excluded_paths
    })
    for relative_path in paths:
        raw, mode = _read_safe_snapshot(config_dir, relative_path)
        try:
            original = raw.decode("utf-8")
            yaml.compose(original, Loader=yaml.SafeLoader)
        except UnicodeDecodeError as err:
            raise MigrationFileError("file_not_utf8") from err
        except (yaml.YAMLError, RecursionError) as err:
            raise MigrationFileError("preexisting_sdm_reference_scan_failed") from err
        digest = _sha256(raw)
        snapshots.append({
            "path": relative_path,
            "original_text": original,
            "migrated_text": original,
            "original_sha256": digest,
            "migrated_sha256": digest,
            "mode": mode,
            "kind": "yaml_file",
            "recovery_only": True,
        })
    return snapshots


def _logical_device_snapshot_item(plan: dict[str, Any]) -> dict[str, Any]:
    """Build a checksummed, metadata-only recovery artifact for a zero-reference migration."""
    logical_device_id = plan.get("logical_device_id")
    capabilities = plan.get("logical_device_capabilities")
    if (
        not isinstance(logical_device_id, str)
        or not logical_device_id
        or not isinstance(capabilities, list)
        or not capabilities
    ):
        raise MigrationFileError("logical_device_snapshot_missing")

    normalized_capabilities: list[dict[str, Any]] = []
    source_mappings: set[tuple[str, str]] = set()
    for capability in capabilities:
        if not isinstance(capability, dict):
            raise MigrationFileError("logical_device_snapshot_invalid")
        capability_id = capability.get("id")
        logical_entity_id = capability.get("entity_id")
        if (
            not isinstance(capability_id, str)
            or not capability_id
            or not isinstance(logical_entity_id, str)
            or "." not in logical_entity_id
        ):
            raise MigrationFileError("logical_device_snapshot_invalid")
        sources = capability.get("sources", [])
        if not isinstance(sources, list):
            raise MigrationFileError("logical_device_snapshot_invalid")
        normalized_sources: list[dict[str, Any]] = []
        for source in sources:
            if not isinstance(source, dict):
                continue
            source_id = source.get("id")
            source_kind = source.get("kind")
            source_role = source.get("role")
            ignored = source.get("ignored") is True
            normalized_sources.append({
                "source_id": source_id if isinstance(source_id, str) else None,
                "entity_id": source_id
                if source_kind == "entity" and isinstance(source_id, str) else None,
                "kind": source_kind if isinstance(source_kind, str) else None,
                "role": source_role if isinstance(source_role, str) else None,
                "device_id": source.get("device_id")
                if isinstance(source.get("device_id"), str) else None,
                "ignored": ignored,
            })
            # Rollback lineage always points from the SDM entity to its
            # configured primary source. A physical-device-scoped scan may
            # select a fallback source, but that is not the active source SDM
            # would restore or compare during current-source rollback.
            if (
                source_kind == "entity"
                and source_role == "primary"
                and not ignored
                and isinstance(source_id, str)
                and "." in source_id
            ):
                source_mappings.add((source_id, logical_entity_id))
        normalized_capabilities.append({
            "logical_id": capability_id,
            "name": capability.get("name"),
            "entity_id": logical_entity_id,
            "sources": normalized_sources,
        })

    snapshot = {
        "schema_version": 1,
        "logical_device_id": logical_device_id,
        "logical_device_name": plan.get("logical_device_name"),
        "physical_device_id": plan.get("physical_device_id"),
        "capabilities": normalized_capabilities,
        "preexisting_sdm_dashboard_references": plan.get(
            "dashboard_preexisting_sdm_references", []
        ),
        "preexisting_sdm_device_references": plan.get(
            "preexisting_sdm_device_references", []
        ),
        "source_mappings": [
            {"original_entity_id": source, "sdm_entity_id": target}
            for source, target in sorted(source_mappings)
        ],
    }
    snapshot_text = json.dumps(
        snapshot,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )
    digest = _sha256(snapshot_text.encode("utf-8"))
    return {
        "path": f"@sdm-logical-device:{logical_device_id}",
        "original_text": snapshot_text,
        "migrated_text": snapshot_text,
        "original_sha256": digest,
        "migrated_sha256": digest,
        "mode": 0,
        "kind": "logical_device_snapshot",
        "logical_device_name": plan.get("logical_device_name"),
        "source_mappings": [
            {"original_entity_id": source, "sdm_entity_id": target}
            for source, target in sorted(source_mappings)
        ],
    }


def _verify_preexisting_sdm_reference_snapshots(
    config_dir: str, snapshots: list[dict[str, Any]]
) -> None:
    """Revalidate unchanged SDM-reference files after backup and before writes."""
    for item in snapshots:
        raw, _mode = _read_safe_snapshot(config_dir, item["path"])
        if _sha256(raw) != item.get("original_sha256"):
            raise MigrationFileError(
                "preexisting_sdm_reference_file_changed_after_backup"
            )


def _yaml_reference_item_id(reference: dict[str, Any]) -> str:
    """Return a stable identity for rollback, including legacy plan items."""
    item_id = reference.get("item_id")
    if isinstance(item_id, str) and item_id:
        return item_id
    identity = "\\0".join(
        str(reference.get(key) or "")
        for key in (
            "path", "line", "field", "entity_id", "target_entity_id",
            "start_index", "end_index",
        )
    )
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24]

try:
    from homeassistant.components.lovelace.const import LOVELACE_DATA
except ImportError:  # pragma: no cover - older or minimal HA test environment
    LOVELACE_DATA = None


async def _async_timed_step(step_name: str, awaitable: Any, **context: Any) -> Any:
    """Log the start and terminal outcome of one potentially blocking migration step."""
    started = time.perf_counter()
    _LOGGER.info("SDM migration step started: %s context=%s", step_name, context or {})
    try:
        result = await awaitable
    except asyncio.CancelledError:
        _LOGGER.info(
            "SDM migration step cancelled: %s duration_ms=%.1f",
            step_name, (time.perf_counter() - started) * 1000,
        )
        raise
    except Exception as err:
        _LOGGER.warning(
            "SDM migration step failed: %s duration_ms=%.1f error=%s",
            step_name, (time.perf_counter() - started) * 1000, type(err).__name__,
        )
        raise
    _LOGGER.info(
        "SDM migration step completed: %s duration_ms=%.1f",
        step_name, (time.perf_counter() - started) * 1000,
    )
    return result


async def _async_reload_automations_if_needed(
    hass: Any, required: bool
) -> bool:
    """Reload YAML automations after an automation reference was migrated/restored."""
    if not required:
        return False
    await _async_timed_step(
        "automation.reload",
        hass.services.async_call("automation", "reload", {}, blocking=True),
    )
    return True


async def async_apply_yaml_migration(
    hass: Any,
    storage: Any,
    plan: dict[str, Any],
    *,
    include_dashboards: bool = False,
    dashboard_changes: list[dict[str, Any]] | None = None,
    group_changes: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Run one complete YAML/dashboard/group migration under the shared lock."""
    lock_started = time.perf_counter()
    lock_acquired = False
    _LOGGER.info("SDM migration step started: migration_lock_wait")
    try:
        async with storage.migration_lock:
            lock_acquired = True
            _LOGGER.info(
                "SDM migration step completed: migration_lock_wait duration_ms=%.1f",
                (time.perf_counter() - lock_started) * 1000,
            )
            return await _async_apply_yaml_migration_locked(
                hass,
                storage,
                plan,
                include_dashboards=include_dashboards,
                dashboard_changes=dashboard_changes,
                group_changes=group_changes,
            )
    except asyncio.CancelledError:
        if not lock_acquired:
            _LOGGER.info(
                "SDM migration step cancelled: migration_lock_wait duration_ms=%.1f",
                (time.perf_counter() - lock_started) * 1000,
            )
        raise


async def _async_apply_yaml_migration_locked(
    hass: Any,
    storage: Any,
    plan: dict[str, Any],
    *,
    include_dashboards: bool = False,
    dashboard_changes: list[dict[str, Any]] | None = None,
    group_changes: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Apply under a caller-held migration lock (internal helper)."""
    total_started = time.perf_counter()
    phase_timings: dict[str, float] = {}
    dashboard_changes = dashboard_changes or []
    group_changes = group_changes or []
    if dashboard_changes and not include_dashboards:
        raise MigrationFileError("dashboard_transaction_flag_missing")
    zero_reference_migration = False
    if plan.get("partial_migration") is True:
        # This transaction is isolated to one logical child/source. Aggregate
        # scan blockers may describe other capabilities or references that
        # intentionally remain attached to the original logical device. The
        # selected exact references are validated below; the normal full-device
        # path retains the strict all-scans-complete gate.
        if (
            not all(
                isinstance(plan.get(key), str) and plan.get(key)
                for key in (
                    "partial_origin_parent_id",
                    "partial_child_logical_id",
                    "source_logical_id",
                    "partial_source_entity_id",
                )
            )
            or plan.get("ready", 0) < 1
            or plan.get("logical_device_id") != plan.get("source_logical_id")
            or plan.get("partial_child_logical_id") != plan.get("source_logical_id")
            or not isinstance(plan.get("logical_device_ids"), (list, tuple, set))
            or set(plan.get("logical_device_ids", [])) != {plan.get("source_logical_id")}
            or not (
                plan.get("yaml_selected_reference_ids")
                or group_changes
                or dashboard_changes
            )
            or plan.get("invalid_skip_dynamic_reference_ids")
            or plan.get("legacy_device_references_pending", 0) > 0
            or plan.get("writes_performed") != 0
        ):
            raise MigrationFileError("migration_partial_plan_not_safe")
    else:
        preexisting_only_migration = (
            plan.get("status") == "nothing_to_migrate"
            and plan.get("ready") == 0
            and plan.get("total") == 0
            and bool(plan.get("preexisting_sdm_device_references"))
        )
        zero_reference_migration = (
            plan.get("status") == "nothing_to_migrate"
            and plan.get("ready") == 0
            and plan.get("total") == 0
            and bool(plan.get("logical_device_capabilities"))
        )
        if (
            (
                plan.get("status") != "ready_for_review"
                and not preexisting_only_migration
                and not zero_reference_migration
            )
            or plan.get("scan_complete") is not True
            or plan.get("blocked") != 0
            or plan.get("unresolved_dynamic_references") != 0
            or plan.get("scan_errors") != 0
            or (
                plan.get("ready", 0) < 1
                and not group_changes
                and not dashboard_changes
                and not preexisting_only_migration
                and not zero_reference_migration
            )
            or plan.get("writes_performed") != 0
        ):
            raise MigrationFileError("migration_plan_not_fully_safe")
    config_dir = hass.config.config_dir
    yaml_items = plan.get("items", [])
    selected_yaml_ids = set(plan.get("yaml_selected_reference_ids", []))
    selected_dashboard_ids = set(plan.get("dashboard_selected_reference_ids", []))
    selected_group_ids = set(plan.get("group_selected_reference_ids", []))
    phase_started = time.perf_counter()
    prepared_yaml = (
        await _async_timed_step(
            "yaml_prepare_and_revalidate",
            async_add_executor_job_and_wait(
                hass, prepare_yaml_file_changes, config_dir, yaml_items
            ),
            file_count=len(yaml_items),
        )
        if yaml_items
        else []
    )
    phase_timings["prepare_and_revalidate_yaml_files_ms"] = round(
        (time.perf_counter() - phase_started) * 1000, 1
    )
    prepared = [*prepared_yaml, *dashboard_changes]
    preexisting_sdm_device_references = [
        item for item in plan.get("preexisting_sdm_device_references", [])
        if isinstance(item, dict)
    ]
    prepared_paths = {
        item.get("path") for item in prepared_yaml
        if isinstance(item.get("path"), str)
    }
    recovery_only_yaml = await _async_timed_step(
        "preexisting_sdm_reference_snapshot",
        async_add_executor_job_and_wait(
            hass,
            _prepare_preexisting_sdm_reference_snapshots,
            config_dir,
            preexisting_sdm_device_references,
            prepared_paths,
        ),
        reference_count=len(preexisting_sdm_device_references),
    ) if preexisting_sdm_device_references else []
    recovery_yaml = [*prepared_yaml, *recovery_only_yaml]
    group_manifest: list[dict[str, Any]] = []
    for group in group_changes:
        if not isinstance(group, dict) or group.get("status") != "ready":
            raise MigrationFileError("group_plan_contains_non_ready_item")
        group_id = group.get("config_entry_id")
        group_entry = hass.config_entries.async_get_entry(group_id) if isinstance(group_id, str) else None
        if group_entry is None or group_entry.domain != "group":
            raise MigrationFileError("group_config_entry_missing")
        if group_entry.state is not ConfigEntryState.LOADED:
            raise MigrationFileError("group_config_entry_not_loaded")
        original_options = group.get("original_options")
        migrated_options = group.get("migrated_options")
        if not isinstance(original_options, dict) or not isinstance(migrated_options, dict):
            raise MigrationFileError("group_options_snapshot_invalid")
        original_text = json.dumps(original_options, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        migrated_text = json.dumps(migrated_options, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        current_text = json.dumps(dict(group_entry.options), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        if current_text != original_text:
            raise MigrationFileError("group_changed_after_preflight")
        group_manifest.append({
            "path": "@group:" + group_id,
            "config_entry_id": group_id,
            "original_text": original_text,
            "migrated_text": migrated_text,
            "original_sha256": _sha256(original_text.encode("utf-8")),
            "migrated_sha256": _sha256(migrated_text.encode("utf-8")),
            "mode": 0,
            "kind": "group_config_entry",
            "member_references": group.get("member_references", []),
        })
    logical_device_snapshot = (
        _logical_device_snapshot_item(plan)
        if zero_reference_migration else None
    )
    metadata_only_migration = bool(
        logical_device_snapshot
        and not prepared
        and not group_manifest
        and not dashboard_changes
    )
    snapshot_only_migration = bool(
        metadata_only_migration and not recovery_only_yaml
    )
    if (
        not prepared
        and not recovery_only_yaml
        and not group_manifest
        and logical_device_snapshot is None
    ):
        raise MigrationFileError("empty_migration")
    recovery_items = [*prepared, *recovery_only_yaml, *group_manifest]
    if logical_device_snapshot is not None:
        recovery_items.append(logical_device_snapshot)
    paths = [item["path"] for item in recovery_items]
    if len(paths) != len(set(paths)):
        raise MigrationFileError("duplicate_transaction_path")

    phase_started = time.perf_counter()
    mappings_set = {
        (item["entity_id"], item["target_entity_id"])
        for item in yaml_items
        if item.get("status") == "ready"
        and item.get("reference_type") not in {"device_id", "entity_registry_id"}
    }
    for dashboard in dashboard_changes:
        for reference in dashboard.get("references", []):
            if (
                isinstance(reference.get("entity_id"), str)
                and isinstance(reference.get("target_entity_id"), str)
            ):
                mappings_set.add(
                    (reference["entity_id"], reference["target_entity_id"])
                )
    for group in group_changes:
        for reference in group.get("member_references", []):
            if (
                reference.get("selected") is True
                and isinstance(reference.get("source_entity_id"), str)
                and isinstance(reference.get("target_entity_id"), str)
            ):
                mappings_set.add(
                    (reference["source_entity_id"], reference["target_entity_id"])
                )
    if logical_device_snapshot is not None:
        for mapping in logical_device_snapshot["source_mappings"]:
            mappings_set.add((
                mapping["original_entity_id"],
                mapping["sdm_entity_id"],
            ))
    mappings = sorted(mappings_set)

    # Persist exact, typed reference identities separately from entity mappings.
    # Device-ID and entity-registry-ID references participate in rollback-order
    # dependencies, but must not be added to "mappings": rollback uses that
    # collection for entity-ID restoration and source capability comparisons.
    rollback_reference_keys_set: set[tuple[str, str, str]] = set()

    def _add_rollback_reference(
        reference_type: Any, source_id: Any, target_id: Any
    ) -> None:
        if (
            isinstance(reference_type, str) and reference_type
            and isinstance(source_id, str) and source_id
            and isinstance(target_id, str) and target_id
        ):
            rollback_reference_keys_set.add(
                (reference_type, source_id, target_id)
            )

    for item in yaml_items:
        if item.get("status") == "ready":
            _add_rollback_reference(
                item.get("reference_type", "entity_id"),
                item.get("entity_id"),
                item.get("target_entity_id"),
            )
    for dashboard in dashboard_changes:
        for reference in dashboard.get("references", []):
            _add_rollback_reference(
                reference.get("reference_type", "entity_id"),
                reference.get("entity_id"),
                reference.get("target_entity_id"),
            )
    for group in group_changes:
        for reference in group.get("member_references", []):
            if reference.get("selected") is True:
                _add_rollback_reference(
                    reference.get("reference_type", "entity_id"),
                    reference.get("source_entity_id"),
                    reference.get("target_entity_id"),
                )
    for reference in preexisting_sdm_device_references:
        _add_rollback_reference(
            "device_id",
            reference.get("restore_device_id"),
            reference.get("device_id"),
        )
    for mapping in (
        logical_device_snapshot.get("source_mappings", [])
        if logical_device_snapshot is not None
        else []
    ):
        _add_rollback_reference(
            "entity_id",
            mapping.get("original_entity_id"),
            mapping.get("sdm_entity_id"),
        )
    rollback_reference_keys = [
        {
            "reference_type": reference_type,
            "source_id": source_id,
            "target_id": target_id,
        }
        for reference_type, source_id, target_id
        in sorted(rollback_reference_keys_set)
    ]

    # Capture the physical source signatures while the migration is applied.
    # A later current-source rollback must compare against this immutable
    # baseline; the original entity may already have been removed by then.
    source_snapshot_ids = {
        source for source, _target in mappings
        if isinstance(source, str) and source
    }
    source_snapshot_ids.update(
        item.get("source_entity_name")
        for item in yaml_items
        if isinstance(item, dict)
        and isinstance(item.get("source_entity_name"), str)
        and item.get("source_entity_name")
    )
    source_snapshot_ids.update(
        item.get("source_entity_name")
        for item in plan.get("preexisting_sdm_device_references", [])
        if isinstance(item, dict)
        and isinstance(item.get("source_entity_name"), str)
        and item.get("source_entity_name")
    )
    source_snapshot_ids.update(
        reference.get("source_entity_id")
        or reference.get("original_member_entity_id")
        for item in group_changes
        if isinstance(item, dict)
        for reference in item.get("member_references", [])
        if isinstance(reference, dict)
        and isinstance(
            reference.get("source_entity_id")
            or reference.get("original_member_entity_id"),
            str,
        )
        and (
            reference.get("source_entity_id")
            or reference.get("original_member_entity_id")
        )
    )
    source_capability_snapshots = {
        source_id: build_device_capability_snapshot(hass, source_id)
        for source_id in sorted(source_snapshot_ids)
    }
    if logical_device_snapshot is not None:
        snapshot = json.loads(logical_device_snapshot["original_text"])
        snapshot["source_capability_snapshots"] = source_capability_snapshots
        snapshot_text = json.dumps(
            snapshot,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
        snapshot_digest = _sha256(snapshot_text.encode("utf-8"))
        logical_device_snapshot.update({
            "original_text": snapshot_text,
            "migrated_text": snapshot_text,
            "original_sha256": snapshot_digest,
            "migrated_sha256": snapshot_digest,
        })
    preexisting_sdm_references_by_path: dict[str, list[dict[str, Any]]] = {}
    for item in recovery_yaml:
        references = [
            reference for reference in yaml_items
            if reference.get("path") == item.get("path")
            and reference.get("status") == "ready"
        ]
        # These targets were already pointing at an SDM device before this
        # migration. They are intentionally excluded from yaml_items (and
        # therefore from the migration count), but must still be persisted in
        # the recovery manifest so rollback can ask whether to restore them.
        planned_preexisting_references = [
            reference for reference in preexisting_sdm_device_references
            if reference.get("path") == item.get("path")
        ]
        for reference in planned_preexisting_references:
            restore_device_id = reference.get("restore_device_id")
            target_device_id = reference.get("device_id")
            if (
                not isinstance(restore_device_id, str) or not restore_device_id
                or not isinstance(target_device_id, str) or not target_device_id
            ):
                raise MigrationFileError(
                    "preexisting_sdm_device_reference_restore_target_ambiguous"
                )
            references.append({
                **reference,
                "entity_id": restore_device_id,
                "target_entity_id": target_device_id,
                "reference_type": "device_id",
                "status": "ready",
            })
        captured = _preexisting_sdm_reference_manifest(
            item["original_text"], references
        )
        if len(captured) < len(planned_preexisting_references):
            raise MigrationFileError("preexisting_sdm_reference_manifest_incomplete")
        if captured:
            preexisting_sdm_references_by_path[item["path"]] = captured
    reload_automations = any(
        PurePosixPath(str(item.get("path", ""))).name == "automations.yaml"
        or str(item.get("field", "")).startswith("automation")
        for item in [*yaml_items, *preexisting_sdm_device_references]
    )

    phase_timings["manifest_preparation_ms"] = round(
        (time.perf_counter() - phase_started) * 1000, 1
    )
    transaction = await _async_timed_step(
        "recovery_transaction_create",
        storage.async_create_recovery_transaction(
        scope=paths,
        include_dashboards=bool(dashboard_changes),
        mappings=[
            {"original_entity_id": source, "sdm_entity_id": target}
            for source, target in mappings
        ],
        metadata={
            "kind": "yaml_dashboard_and_group_entity_migration",
            "group_count": len(group_manifest),
            "group_config_entry_ids": [item["config_entry_id"] for item in group_manifest],
            "logical_device_id": plan.get("logical_device_id"),
            "logical_device_name": plan.get("logical_device_name"),
            "physical_device_id": plan.get("physical_device_id"),
            "source_capability_snapshots": source_capability_snapshots,
            "rollback_reference_keys": rollback_reference_keys,
            "partial_migration": plan.get("partial_migration") is True,
            "partial_origin_parent_id": plan.get("partial_origin_parent_id"),
            "partial_origin_source_id": plan.get("partial_origin_source_id"),
            "partial_child_logical_id": plan.get("partial_child_logical_id"),
            "source_logical_id": plan.get("source_logical_id"),
            "partial_source_entity_id": plan.get("partial_source_entity_id"),
            "logical_device_snapshot_only": snapshot_only_migration,
            "logical_device_and_preexisting_reference_snapshots_only": (
                metadata_only_migration and bool(recovery_only_yaml)
            ),
            "logical_device_snapshot_schema_version": (
                1 if logical_device_snapshot is not None else None
            ),
            "rollback_scope": "source" if plan.get("partial_migration") is True else "device",
            "dashboard_count": len(dashboard_changes),
            "reload_automations": reload_automations,
            "preexisting_sdm_reference_count": sum(
                len(value) for value in preexisting_sdm_references_by_path.values()
            ),
            "preexisting_sdm_dashboard_reference_count": len(
                plan.get("dashboard_preexisting_sdm_references", [])
            ),
            "preexisting_sdm_dashboard_references": plan.get(
                "dashboard_preexisting_sdm_references", []
            ),
            "skipped_dynamic_references": [
                {
                    "path": item.get("path"),
                    "line": item.get("line"),
                    "field": item.get("field"),
                    "kind": item.get("kind"),
                    "reason": item.get("reason"),
                }
                for item in plan.get("skipped_dynamic_references", [])
            ],
            "group_reference_decisions": [
                {
                    "item_id": reference.get("item_id"),
                    "config_entry_id": item.get("config_entry_id"),
                    "group_name": item.get("name"),
                    "member_index": reference.get("member_index"),
                    "original_member_entity_id": reference.get("original_member_entity_id"),
                    "source_entity_id": reference.get("source_entity_id"),
                    "target_entity_id": reference.get("target_entity_id"),
                    "decision": (
                        "selected"
                        if reference.get("item_id") in selected_group_ids
                        else (
                            "skipped"
                            if reference.get("status") == "ready"
                            else reference.get("status", "blocked")
                        )
                    ),
                    "status": reference.get("status"),
                    "reason": reference.get("reason"),
                }
                for item in plan.get("group_migration", {}).get("items", [])
                for reference in item.get("member_references", [])
            ],
            "dashboard_reference_decisions": [
                {
                    "item_id": item.get("item_id"),
                    "dashboard": item.get("dashboard"),
                    "dashboard_title": item.get("dashboard_title"),
                    "view_index": item.get("view_index"),
                    "view_title": item.get("view_title"),
                    "location": item.get("location"),
                    "field": item.get("location"),
                    "entity_id": item.get("entity_id"),
                    "target_entity_id": item.get("target_entity_id"),
                    "decision": (
                        "selected"
                        if item.get("item_id") in selected_dashboard_ids
                        else "skipped"
                    ),
                    "status": item.get("status"),
                    "reason": item.get("reason"),
                }
                for item in plan.get("dashboard_references", [])
            ],
            "yaml_reference_decisions": [
                {
                    "item_id": _yaml_reference_item_id(item),
                    "path": item.get("path"),
                    "line": item.get("line"),
                    "field": item.get("field"),
                    "start_index": item.get("start_index"),
                    "end_index": item.get("end_index"),
                    "entity_id": item.get("entity_id"),
                    "target_entity_id": item.get("target_entity_id"),
                    "decision": (
                        "selected"
                        if item.get("item_id") in selected_yaml_ids
                        else "skipped"
                    ),
                    "status": item.get("status"),
                    "reason": item.get("reason"),
                }
                for item in [
                    *yaml_items,
                    *plan.get("yaml_skipped_references", []),
                ]
            ],
        },
        ),
        scope_count=len(paths),
    )
    transaction_id = transaction["id"]
    backup_ids: dict[str, str] = {}
    try:
        phase_started = time.perf_counter()
        for item in recovery_items:
            item_kind = item.get("kind", "yaml_file")
            backup = await _async_timed_step(
                "recovery_backup_create",
                storage.async_create_recovery_backup(
                transaction_id,
                backup_type=item_kind,
                payload={
                    "text": item["original_text"],
                    **(
                        {"migrated_text": item["migrated_text"]}
                        if item_kind == "group_config_entry"
                        else {}
                    ),
                },
                description=(
                    f"UI-groep vóór SDM-migratie: {item['config_entry_id']}"
                    if item_kind == "group_config_entry"
                    else (
                        f"SDM-apparaatidentiteit en fysieke bron: {item.get('logical_device_name') or plan.get('logical_device_name')}"
                        if item_kind == "logical_device_snapshot"
                        else (
                            f"Dashboard vóór SDM-migratie: {item.get('url_path') or 'Overzicht'}"
                            if item_kind in {"dashboard_storage", "yaml_dashboard"}
                            else f"YAML vóór SDM-migratie: {item['path']}"
                        )
                    )
                ),
                metadata={
                    "path": item["path"],
                    "mode": item["mode"],
                    "original_sha256": item["original_sha256"],
                    "kind": item_kind,
                    "url_path": item.get("url_path"),
                    "config_entry_id": item.get("config_entry_id"),
                    "logical_device_name": item.get("logical_device_name"),
                },
                ),
                path=item["path"],
                kind=item_kind,
            )
            backup_ids[item["path"]] = backup["id"]

        phase_timings["backup_creation_ms"] = round(
            (time.perf_counter() - phase_started) * 1000, 1
        )
        transaction_items = [
            {
                "path": item["path"],
                "backup_id": backup_ids[item["path"]],
                "original_sha256": item["original_sha256"],
                "migrated_sha256": item["migrated_sha256"],
                **(
                    {"migrated_text": item["migrated_text"]}
                    if item.get("kind", "yaml_file") in {"yaml_file", "yaml_dashboard", "group_config_entry"}
                    else {}
                ),
                **(
                    {
                        "rollback_references": [
                            {
                                "item_id": _yaml_reference_item_id(reference),
                                "field": reference.get("field"),
                                "path": _yaml_reference_path(item["original_text"], reference),
                                "root_item_id": _yaml_reference_root_item_id(
                                    item["original_text"], reference
                                ),
                                "entity_id": reference.get("entity_id"),
                                "target_entity_id": reference.get("target_entity_id"),
                                "reference_type": reference.get("reference_type", "entity_id"),
                                "source_entity_name": reference.get("source_entity_name"),
                                "target_entity_name": reference.get("target_entity_name"),
                                "line": reference.get("line"),
                            }
                            for reference in yaml_items
                            if reference.get("path") == item.get("path")
                        ]
                    }
                    if (
                        item.get("kind", "yaml_file") == "yaml_file"
                        and any(reference.get("path") == item.get("path") for reference in yaml_items)
                        and _yaml_rollback_paths_available(
                            item["original_text"],
                            [reference for reference in yaml_items if reference.get("path") == item.get("path")],
                        )
                    )
                    else {}
                ),
                **(
                    {
                        "rollback_references": [
                            {
                                "item_id": reference.get("item_id"),
                                "field": (
                                    reference.get("location")
                                    if str(reference.get("location", "")).startswith("views[")
                                    else f"views[{reference.get('view_index')}].{reference.get('location')}"
                                ),
                                "entity_id": reference.get("entity_id"),
                                "target_entity_id": reference.get("target_entity_id"),
                                "line": reference.get("line"),
                            }
                            for reference in item.get("references", [])
                        ]
                    }
                    if item.get("kind") == "yaml_dashboard" and item.get("references")
                    else {}
                ),
                **(
                    {
                        "rollback_references": [
                            {
                                "location": reference.get("location"),
                                "entity_id": reference.get("entity_id"),
                                "target_entity_id": reference.get("target_entity_id"),
                            }
                            for reference in item.get("references", [])
                        ]
                    }
                    if item.get("kind") == "dashboard_storage"
                    else {}
                ),
                **(
                    {
                        "rollback_references": [
                            {
                                "member_index": reference.get("member_index"),
                                "original_entity_id": reference.get("original_member_entity_id"),
                                "source_entity_id": reference.get("source_entity_id"),
                                "target_entity_id": reference.get("target_entity_id"),
                            }
                            for reference in item.get("member_references", [])
                            if reference.get("selected") is True
                        ]
                    }
                    if (
                        item.get("kind") == "group_config_entry"
                        and any(reference.get("selected") is True for reference in item.get("member_references", []))
                    )
                    else {}
                ),
                **(
                    {"migrated_config_sha256": _dashboard_storage_config_sha256(item["migrated_text"])}
                    if item.get("kind") == "dashboard_storage"
                    else {}
                ),
                **(
                    {
                        "preexisting_sdm_references":
                            preexisting_sdm_references_by_path[item["path"]]
                    }
                    if item.get("kind", "yaml_file") == "yaml_file"
                    and preexisting_sdm_references_by_path.get(item["path"])
                    else {}
                ),
                "mode": item["mode"],
                "kind": item.get("kind", "yaml_file"),
                **(
                    {"url_path": item.get("url_path")}
                    if item.get("kind") in {"dashboard_storage", "yaml_dashboard"}
                    else {}
                ),
            }
            for item in recovery_items
        ]
        for manifest_item, transaction_item in zip(group_manifest, transaction_items[-len(group_manifest):] if group_manifest else [], strict=True):
            transaction_item["kind"] = "group_config_entry"
            transaction_item["config_entry_id"] = manifest_item["config_entry_id"]
        await _async_timed_step(
            "recovery_persist_backed_up",
            storage.async_update_recovery_transaction(
                transaction_id, status="backed_up", items=transaction_items
            ),
        )
        await _async_timed_step(
            "recovery_persist_applying",
            storage.async_update_recovery_transaction(
                transaction_id, status="applying"
            ),
        )

        phase_started = time.perf_counter()
        dashboard_data = hass.data.get(LOVELACE_DATA) if LOVELACE_DATA is not None else None
        if dashboard_changes and dashboard_data is None:
            raise MigrationFileError("lovelace_runtime_unavailable")

        # All dashboard files and runtime objects are checked before the first
        # write, so a stale dashboard cannot leave a partial device migration.
        for item in dashboard_changes:
            path, current, _ = await _async_timed_step(
                "dashboard_preflight_file_read",
                async_add_executor_job_and_wait(
                    hass, _read_safe_snapshot_with_path, config_dir, item["path"]
                ),
                path=item["path"],
            )
            if _sha256(current) != item["original_sha256"]:
                raise MigrationFileError("dashboard_changed_after_preflight")
            dashboard = dashboard_data.dashboards.get(item.get("url_path")) if dashboard_data else None
            expected_mode = "storage" if item.get("kind") == "dashboard_storage" else "yaml"
            if dashboard is None or getattr(dashboard, "mode", None) != expected_mode:
                raise MigrationFileError("dashboard_runtime_unavailable")
            runtime_path = (
                getattr(getattr(dashboard, "_store", None), "path", None)
                if expected_mode == "storage"
                else getattr(dashboard, "path", None)
            )
            if (
                not isinstance(runtime_path, str)
                or not await async_add_executor_job_and_wait(hass, 
                    _resolved_paths_equal, runtime_path, path
                )
            ):
                raise MigrationFileError("dashboard_storage_identity_changed")
            if item.get("kind") == "dashboard_storage":
                try:
                    original_config = json.loads(item["original_text"]).get("data", {}).get("config")
                except (TypeError, ValueError) as err:
                    raise MigrationFileError("dashboard_storage_snapshot_invalid") from err
                loaded_config = await _async_timed_step(
                    "dashboard_storage_preflight_load",
                    dashboard.async_load(False),
                    dashboard=item.get("url_path"),
                )
                if loaded_config != original_config:
                    raise MigrationFileError("dashboard_storage_runtime_changed")
            else:
                # Force the YAML dashboard cache to match the exact file snapshot
                # that was just checked, rather than migrating a stale runtime view.
                await _async_timed_step(
                    "dashboard_yaml_preflight_load",
                    dashboard.async_load(True),
                    dashboard=item.get("url_path"),
                )

        if recovery_only_yaml:
            await _async_timed_step(
                "preexisting_sdm_reference_snapshot_revalidate",
                async_add_executor_job_and_wait(
                    hass,
                    _verify_preexisting_sdm_reference_snapshots,
                    config_dir,
                    recovery_only_yaml,
                ),
                file_count=len(recovery_only_yaml),
            )

        if prepared:
            yaml_result = await _async_timed_step(
                "yaml_write",
                async_add_executor_job_and_wait(
                    hass, apply_prepared_yaml_changes, config_dir, prepared
                ),
                file_count=len(prepared),
            )
            written_files = list(yaml_result["written_files"])
        else:
            written_files = []

        for item in dashboard_changes:
            persisted, _ = await _async_timed_step(
                "dashboard_runtime_file_verification_read",
                async_add_executor_job_and_wait(
                    hass, _read_safe_snapshot, config_dir, item["path"]
                ),
                path=item["path"],
            )
            if _sha256(persisted) != item["migrated_sha256"]:
                raise MigrationFileError("dashboard_write_verification_failed")
            dashboard = dashboard_data.dashboards[item["url_path"]]
            if item.get("kind") == "dashboard_storage":
                _invalidate_dashboard_store_cache(dashboard._store)
                dashboard._data = {"config": item["migrated_config"]}
                dashboard._json_config = None
                dashboard._config_updated()
            else:
                reloaded_config = await _async_timed_step(
                    "dashboard_yaml_runtime_reload",
                    dashboard.async_load(True),
                    dashboard=item.get("url_path"),
                )
                if reloaded_config != item["migrated_config"]:
                    raise MigrationFileError("dashboard_yaml_runtime_verification_failed")
            if item["path"] not in written_files:
                written_files.append(item["path"])

        for item in group_manifest:
            group_entry = hass.config_entries.async_get_entry(item["config_entry_id"])
            if group_entry is None or group_entry.domain != "group":
                raise MigrationFileError("group_config_entry_disappeared_during_apply")
            current_text = json.dumps(dict(group_entry.options), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
            if _sha256(current_text.encode("utf-8")) != item["original_sha256"]:
                raise MigrationFileError("group_changed_before_apply")
            hass.config_entries.async_update_entry(
                group_entry, options=json.loads(item["migrated_text"])
            )
            verified_text = json.dumps(dict(group_entry.options), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
            if _sha256(verified_text.encode("utf-8")) != item["migrated_sha256"]:
                raise MigrationFileError("group_write_verification_failed")
            # Reload only the affected config entry. async_block_till_done()
            # waits for every pending Home Assistant task, including unrelated
            # integrations, and can therefore hold this migration indefinitely.
            reloaded = await _async_timed_step(
                "group_runtime_reload",
                hass.config_entries.async_reload(group_entry.entry_id),
                config_entry_id=group_entry.entry_id,
            )
            if (
                not reloaded
                or group_entry.state is not ConfigEntryState.LOADED
            ):
                raise MigrationFileError("group_reload_verification_failed")

        automations_reloaded = await _async_reload_automations_if_needed(
            hass, reload_automations
        )
        await _async_timed_step(
            "recovery_persist_verified",
            storage.async_update_recovery_transaction(
                transaction_id,
            status="verified",
            verification={
                "success": True,
                "verification_scope": (
                    "logical_device_identity_snapshot_only"
                    if snapshot_only_migration
                    else (
                        "logical_device_and_preexisting_reference_snapshots_only"
                        if metadata_only_migration and recovery_only_yaml
                        else (
                        "yaml_dashboard_group_and_automation_runtime"
                        if automations_reloaded and group_manifest
                        else (
                            "yaml_dashboard_and_automation_runtime"
                            if automations_reloaded and dashboard_changes
                            else (
                                "yaml_automation_runtime"
                                if automations_reloaded
                                else (
                                    "yaml_dashboard_and_group_configuration"
                                    if group_manifest
                                    else (
                                        "yaml_and_dashboard_files_sha256"
                                        if dashboard_changes
                                        else "yaml_file_sha256_only"
                                    )
                                )
                            )
                        )
                    )
                    )
                ),
                "group_count": len(group_manifest),
                "runtime_reloaded": automations_reloaded,
                "automations_reloaded": automations_reloaded,
                "written_files": written_files,
                "dashboard_count": len(dashboard_changes),
            },
            ),
        )
        if metadata_only_migration:
            await storage.async_add_log_event(
                event_type="migration",
                severity="info",
                title="Apparaat klaar voor SDM",
                message=(
                    "De volledige YAML-, dashboard- en UI-groepcontrole is "
                    "afgerond. Er zijn geen fysieke bronverwijzingen gevonden "
                    "die nog moesten worden aangepast. Eventuele bestaande "
                    "SDM-verwijzingen zijn behouden. SDM heeft de logische "
                    "apparaatidentiteit en fysieke bron in een hersteltransactie "
                    "vastgelegd. Er zijn geen configuratiebestanden gewijzigd."
                ),
                logical_device_name=plan.get("logical_device_name"),
                reference=transaction_id,
            )
        phase_timings["apply_runtime_reload_and_verification_ms"] = round(
            (time.perf_counter() - phase_started) * 1000, 1
        )
        phase_timings["total_ms"] = round(
            (time.perf_counter() - total_started) * 1000, 1
        )
        _LOGGER.info(
            "SDM migration execution phase timings: %s",
            phase_timings,
        )
        return storage.get_recovery_transaction(transaction_id)
    except BaseException as err:
        phase_timings["failed_total_ms"] = round(
            (time.perf_counter() - total_started) * 1000, 1
        )
        _LOGGER.warning(
            "SDM migration execution failed; phase timings: %s",
            phase_timings,
        )
        current = storage.get_recovery_transaction(transaction_id)
        if current and current["status"] in {"backed_up", "applying"}:
            await _async_timed_step(
                "recovery_persist_rollback_pending",
                storage.async_update_recovery_transaction(
                    transaction_id,
                    status="rollback_pending",
                    error={"reason": str(err)},
                ),
            )
            # If the process stops here, rollback_pending survives restart.
            active_rollbacks = _mark_rollback_in_progress(storage, transaction_id)
            try:
                await async_wait_for_completion(
                    _async_rollback_yaml_migration_locked(
                        hass, storage, transaction_id
                    )
                )
            except BaseException:
                _LOGGER.exception(
                    "Automatic rollback failed for transaction %s; recovery remains pending",
                    transaction_id,
                )
            finally:
                _unmark_rollback_in_progress(active_rollbacks, transaction_id)
        elif current and current["status"] == "preparing":
            await _async_timed_step(
                "recovery_persist_failed",
                storage.async_update_recovery_transaction(
                    transaction_id,
                    status="failed",
                    error={"reason": str(err)},
                ),
            )
        raise


def _validated_yaml_recovery_items(transaction: dict[str, Any]) -> list[dict[str, Any]]:
    """Reject malformed persisted manifests before any rollback state or file change."""
    items = transaction.get("items")
    backup_ids = transaction.get("backup_ids")
    scope = transaction.get("scope")
    if (
        not isinstance(items, list)
        or not items
        or not isinstance(backup_ids, list)
        or len(items) != len(backup_ids)
        or not isinstance(scope, list)
        or len(scope) != len(items)
        or any(not isinstance(value, str) or not value for value in scope)
        or len(set(scope)) != len(scope)
        or any(not isinstance(value, str) or not value for value in backup_ids)
        or len(set(backup_ids)) != len(backup_ids)
    ):
        raise MigrationFileError("transaction_manifest_invalid")

    raw_mappings = transaction.get("mappings", [])
    if not isinstance(raw_mappings, list):
        raise MigrationFileError("transaction_manifest_invalid")
    transaction_mappings = {
        (mapping.get("original_entity_id"), mapping.get("sdm_entity_id"))
        for mapping in raw_mappings
        if isinstance(mapping, dict)
        and isinstance(mapping.get("original_entity_id"), str)
        and isinstance(mapping.get("sdm_entity_id"), str)
    }
    paths: set[str] = set()
    seen_backups: set[str] = set()
    validated: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            raise MigrationFileError("transaction_manifest_invalid")
        path = item.get("path")
        backup_id = item.get("backup_id")
        original_hash = item.get("original_sha256")
        migrated_hash = item.get("migrated_sha256")
        migrated_text = item.get("migrated_text")
        mode = item.get("mode")
        kind = item.get("kind", "yaml_file")
        url_path = item.get("url_path")
        if (
            kind not in {
                "yaml_file", "dashboard_storage", "yaml_dashboard",
                "group_config_entry", "logical_device_snapshot",
            }
            or (
                kind == "logical_device_snapshot"
                and (
                    not isinstance(path, str)
                    or not path.startswith("@sdm-logical-device:")
                    or "rollback_references" in item
                    or "preexisting_sdm_references" in item
                )
            )
            or (
                kind == "dashboard_storage"
                and "migrated_config_sha256" in item
                and (
                    not isinstance(item.get("migrated_config_sha256"), str)
                    or len(item["migrated_config_sha256"]) != 64
                )
            )
            or (kind == "group_config_entry" and not isinstance(item.get("config_entry_id"), str))
            or (kind == "dashboard_storage" and url_path is not None and not isinstance(url_path, str))
            or (kind == "yaml_dashboard" and not isinstance(url_path, str))
            or (
                kind == "dashboard_storage"
                and "rollback_references" in item
                and (
                    not isinstance(item.get("rollback_references"), list)
                    or not item["rollback_references"]
                    or any(
                        not isinstance(reference, dict)
                        or _dashboard_path_parts(reference.get("location")) is None
                        or not isinstance(reference.get("entity_id"), str)
                        or not isinstance(reference.get("target_entity_id"), str)
                        or reference.get("reference_type", "entity_id")
                        not in {"entity_id", "device_id", "entity_registry_id"}
                        or (
                            reference.get("reference_type", "entity_id") == "entity_id"
                            and (
                                reference.get("entity_id"),
                                reference.get("target_entity_id"),
                            ) not in transaction_mappings
                        )
                        for reference in item["rollback_references"]
                    )
                )
            )
            or (
                kind in {"yaml_file", "yaml_dashboard"}
                and "rollback_references" in item
                and (
                    not isinstance(item.get("rollback_references"), list)
                    or not item["rollback_references"]
                    or any(
                        not isinstance(reference, dict)
                        or not isinstance(reference.get("item_id"), str)
                        or not isinstance(reference.get("field"), str)
                        or not isinstance(reference.get("entity_id"), str)
                        or not isinstance(reference.get("target_entity_id"), str)
                        or reference.get("reference_type", "entity_id")
                        not in {"entity_id", "device_id", "entity_registry_id"}
                        or (
                            reference.get("reference_type", "entity_id") == "entity_id"
                            and (
                                reference.get("entity_id"),
                                reference.get("target_entity_id"),
                            ) not in transaction_mappings
                        )
                        for reference in item["rollback_references"]
                    )
                )
            )
            or (
                "preexisting_sdm_references" in item
                and (
                    kind != "yaml_file"
                    or not isinstance(item.get("preexisting_sdm_references"), list)
                    or not item["preexisting_sdm_references"]
                    or any(
                        not isinstance(reference, dict)
                        or not isinstance(reference.get("item_id"), str)
                        or not reference.get("item_id")
                        or not isinstance(reference.get("path"), str)
                        or not reference.get("path")
                        or reference.get("field") != reference.get("path")
                        or not isinstance(reference.get("entity_id"), str)
                        or not isinstance(reference.get("target_entity_id"), str)
                        or (
                            reference.get("entity_id")
                            != reference.get("target_entity_id")
                        )
                        or not isinstance(reference.get("restore_entity_id"), str)
                        or not reference.get("restore_entity_id")
                        or reference.get("reference_type") not in {
                            "entity_id", "device_id", "entity_registry_id"
                        }
                        or reference.get("preexisting") is not True
                        or (
                            reference.get("root_item_id") is not None
                            and not isinstance(reference.get("root_item_id"), str)
                        )
                        for reference in item["preexisting_sdm_references"]
                    )
                    or len({
                        reference.get("item_id")
                        for reference in item["preexisting_sdm_references"]
                        if isinstance(reference, dict)
                    }) != len(item["preexisting_sdm_references"])
                )
            )
            or (
                kind == "group_config_entry"
                and "rollback_references" in item
                and (
                    not isinstance(item.get("rollback_references"), list)
                    or not item["rollback_references"]
                    or any(
                        not isinstance(reference, dict)
                        or not isinstance(reference.get("member_index"), int)
                        or isinstance(reference.get("member_index"), bool)
                        or reference.get("member_index") < 0
                        or not isinstance(reference.get("original_entity_id"), str)
                        or not isinstance(reference.get("source_entity_id"), str)
                        or not isinstance(reference.get("target_entity_id"), str)
                        or (
                            reference.get("source_entity_id"),
                            reference.get("target_entity_id"),
                        ) not in transaction_mappings
                        for reference in item["rollback_references"]
                    )
                )
            )
            or not isinstance(path, str)
            or not path
            or path in paths
            or not isinstance(backup_id, str)
            or backup_id not in backup_ids
            or backup_id in seen_backups
            or not isinstance(original_hash, str)
            or len(original_hash) != 64
            or not isinstance(migrated_hash, str)
            or len(migrated_hash) != 64
            or (migrated_text is not None and (not isinstance(migrated_text, str) or _sha256(migrated_text.encode("utf-8")) != migrated_hash))
            or (kind in {"yaml_file", "yaml_dashboard", "dashboard_storage"} and migrated_text is not None and not isinstance(migrated_text, str))
            or not isinstance(mode, int)
            or isinstance(mode, bool)
            or mode < 0
            or mode > 0o777
        ):
            raise MigrationFileError("transaction_manifest_invalid")
        try:
            int(original_hash, 16)
            int(migrated_hash, 16)
        except ValueError as err:
            raise MigrationFileError("transaction_manifest_invalid") from err
        paths.add(path)
        seen_backups.add(backup_id)
        validated.append(item)

    if seen_backups != set(backup_ids) or set(scope) != paths:
        raise MigrationFileError("transaction_manifest_invalid")
    return validated


def _mark_rollback_in_progress(storage: Any, transaction_id: str) -> dict[str, int]:
    """Mark active rollback work, including work queued behind the migration lock."""
    active = getattr(storage, "rollback_in_progress", None)
    if not isinstance(active, dict):
        active = {}
        storage.rollback_in_progress = active
    active[transaction_id] = active.get(transaction_id, 0) + 1
    return active


def _unmark_rollback_in_progress(
    active: dict[str, int], transaction_id: str
) -> None:
    """Remove one active rollback marker without hiding another queued attempt."""
    remaining = active.get(transaction_id, 1) - 1
    if remaining > 0:
        active[transaction_id] = remaining
    else:
        active.pop(transaction_id, None)


async def async_preview_missing_rollback_groups(
    hass: Any, storage: Any, transaction_id: str
) -> dict[str, Any]:
    """List deleted UI groups that cannot be restored by this rollback."""
    async with storage.migration_lock:
        transaction = storage.get_recovery_transaction(transaction_id)
        if transaction is None:
            raise MigrationFileError("transaction_not_found")
        items = _validated_yaml_recovery_items(transaction)
        missing: list[dict[str, str]] = []
        for item in items:
            backup = storage.get_recovery_backup(item["backup_id"])
            if not backup or backup.get("integrity_valid") is not True:
                raise MigrationFileError("backup_integrity_check_failed")
            # The transaction manifest is authoritative for component
            # identity; backup kind/config-entry ID live in its metadata.
            if item.get("kind") != "group_config_entry":
                continue
            group_id = item.get("config_entry_id")
            group_entry = (
                hass.config_entries.async_get_entry(group_id)
                if isinstance(group_id, str) else None
            )
            if group_entry is None or group_entry.domain != "group":
                missing.append({
                    "component": "group",
                    "config_entry_id": str(group_id or ""),
                    "name": str(
                        backup.get("description")
                        or (backup.get("metadata") or {}).get("description")
                        or group_id
                        or "Onbekende groep"
                    ),
                    "reason": "group_runtime_restore_unavailable",
                    "url": "/config/integrations",
                })
        return {
            "success": True,
            "missing_components": missing,
            "can_skip": bool(missing),
        }


async def async_preview_preexisting_rollback_choice(
    hass: Any, storage: Any, transaction_id: str
) -> dict[str, int]:
    """Count pre-existing SDM references that still safely exist before asking the user."""
    async with storage.migration_lock:
        transaction = storage.get_recovery_transaction(transaction_id)
        if transaction is None:
            raise MigrationFileError("transaction_not_found")
        items = _validated_yaml_recovery_items(transaction)
        mappings = transaction.get("mappings", [])
        restorable_count = 0
        total_count = 0

        for item in items:
            references = item.get("preexisting_sdm_references")
            if not isinstance(references, list) or not references:
                continue
            total_count += len(references)
            backup = storage.get_recovery_backup(item["backup_id"])
            if not backup or backup.get("integrity_valid") is not True:
                raise MigrationFileError("backup_integrity_check_failed")
            payload = backup.get("payload")
            if not isinstance(payload, dict) or not isinstance(payload.get("text"), str):
                raise MigrationFileError("backup_payload_invalid")
            original_text = payload["text"]
            original_bytes = original_text.encode("utf-8")
            if _sha256(original_bytes) != item["original_sha256"]:
                raise MigrationFileError("backup_checksum_mismatch")

            migrated_text = payload.get("migrated_text")
            if not isinstance(migrated_text, str):
                migrated_text = item.get("migrated_text")
            if not isinstance(migrated_text, str):
                candidate = original_text
                if isinstance(mappings, list):
                    for mapping in mappings:
                        if not isinstance(mapping, dict):
                            continue
                        source = mapping.get("original_entity_id")
                        target = mapping.get("sdm_entity_id")
                        if isinstance(source, str) and source and isinstance(target, str) and target:
                            candidate = candidate.replace(source, target)
                if _sha256(candidate.encode("utf-8")) != item["migrated_sha256"]:
                    raise MigrationFileError("rollback_snapshot_missing")
                migrated_text = candidate

            try:
                current_bytes, _mode = await async_add_executor_job_and_wait(
                    hass, _read_safe_snapshot, hass.config.config_dir, item["path"]
                )
            except FileNotFoundError:
                # A deleted YAML file cannot contain a surviving reference.
                continue
            try:
                current_text = current_bytes.decode("utf-8")
            except UnicodeDecodeError as err:
                raise MigrationFileError("rollback_conflict_file_changed") from err

            # Pre-existing references are already SDM-valued in both the
            # original and migrated snapshots. The normal migration merge
            # helper is designed for changed source -> SDM values and is not
            # an authoritative existence check for these references. Resolve
            # each recorded path against the exact stable automation ID.
            try:
                original_document = yaml.safe_load(original_text)
                current_document = yaml.safe_load(current_text)
            except (yaml.YAMLError, RecursionError) as err:
                raise MigrationFileError("rollback_yaml_merge_invalid") from err

            def _path_parts(path_value: str) -> list[str | int] | None:
                matches = list(re.finditer(r"([A-Za-z0-9_-]+)|\[(\d+)\]", path_value))
                if not matches:
                    return None
                parts: list[str | int] = []
                for match in matches:
                    parts.append(
                        match.group(1)
                        if match.group(1) is not None
                        else int(match.group(2))
                    )
                rendered = ""
                for part in parts:
                    rendered += f"[{part}]" if isinstance(part, int) else (
                        f".{part}" if rendered else part
                    )
                return parts if rendered == path_value else None

            def _value_at(document: Any, parts: list[str | int]) -> Any:
                value = document
                for part in parts:
                    if isinstance(part, int):
                        if not isinstance(value, list) or part >= len(value):
                            return None
                        value = value[part]
                    else:
                        if not isinstance(value, dict) or part not in value:
                            return None
                        value = value[part]
                return value

            for reference in references:
                if not isinstance(reference, dict):
                    continue
                parts = _path_parts(reference.get("path", reference.get("field", "")))
                if not parts:
                    continue
                target = reference.get("target_entity_id")
                if not isinstance(target, str) or not target:
                    continue

                original_parts = list(parts)
                current_parts = list(parts)
                root_item_id = reference.get("root_item_id")
                if parts and isinstance(parts[0], int):
                    original_root = original_document
                    current_root = current_document
                    if not isinstance(original_root, list) or parts[0] >= len(original_root):
                        continue
                    original_item = original_root[parts[0]]
                    if not isinstance(original_item, dict):
                        continue
                    if not isinstance(root_item_id, str) or not root_item_id:
                        root_item_id = original_item.get("id")
                    if not isinstance(root_item_id, str) or not root_item_id:
                        continue
                    if original_item.get("id") != root_item_id:
                        continue
                    if not isinstance(current_root, list):
                        continue
                    matching = [
                        index for index, candidate in enumerate(current_root)
                        if isinstance(candidate, dict) and candidate.get("id") == root_item_id
                    ]
                    if len(matching) != 1:
                        continue
                    current_parts[0] = matching[0]

                # Count only when the exact original path and the matching
                # surviving current automation both still contain this SDM ID.
                if (
                    _value_at(original_document, original_parts) == target
                    and _value_at(current_document, current_parts) == target
                ):
                    restorable_count += 1

        return {
            "preexisting_reference_count": restorable_count,
            "preexisting_reference_total": total_count,
        }


async def async_preview_current_source_rollback(
    hass: Any,
    storage: Any,
    transaction_id: str,
    current_source_provider: Any,
    *,
    restore_preexisting_sdm_references: bool = False,
) -> dict[str, Any]:
    """Preview source compatibility and exact reference paths without writing."""
    if not callable(current_source_provider):
        raise MigrationFileError("rollback_current_source_inventory_unavailable")
    async with storage.migration_lock:
        transaction = storage.get_recovery_transaction(transaction_id)
        if transaction is None:
            raise MigrationFileError("transaction_not_found")
        items = _validated_yaml_recovery_items(transaction)
        metadata = transaction.get("metadata", {})
        if not isinstance(metadata, dict):
            metadata = {}
        snapshots = metadata.get("source_capability_snapshots", {})
        if not isinstance(snapshots, dict):
            snapshots = {}
        inventory = await current_source_provider()
        if not isinstance(inventory, dict):
            raise MigrationFileError("rollback_current_source_inventory_invalid")

        previous_rollback = transaction.get("rollback_verification")
        previous_file_results = (
            previous_rollback.get("file_results", [])
            if isinstance(previous_rollback, dict)
            and isinstance(previous_rollback.get("file_results"), list)
            else []
        )
        compatible: list[dict[str, Any]] = []
        manual_review: list[dict[str, Any]] = []
        for item in items:
            item_kind = item.get("kind", "yaml_file")
            current_text = ""
            current_text_available = False
            if item_kind in {"yaml_file", "yaml_dashboard", "dashboard_storage"}:
                try:
                    current_path = _safe_file_path(
                        hass.config.config_dir, item["path"]
                    )
                    current_bytes, _current_stat = _read_snapshot(current_path)
                    current_text = current_bytes.decode("utf-8")
                    current_text_available = True
                except (OSError, UnicodeDecodeError, MigrationFileError):
                    current_text = ""

            references = list(item.get("rollback_references", []))
            if restore_preexisting_sdm_references:
                preexisting = item.get("preexisting_sdm_references", [])
                if isinstance(preexisting, list):
                    references.extend(preexisting)
            if not isinstance(references, list):
                continue

            compatible_yaml_references: list[dict[str, Any]] = []
            reports_by_id: dict[str, dict[str, Any]] = {}
            dashboard_storage_references: list[dict[str, Any]] = []
            dashboard_storage_reports: dict[str, dict[str, Any]] = {}
            group_references: list[dict[str, Any]] = []
            group_reports: dict[int, dict[str, Any]] = {}
            for reference in references:
                if not isinstance(reference, dict):
                    continue
                candidate = dict(reference)
                if item_kind in {"yaml_file", "yaml_dashboard"}:
                    # Recovery manifests may already contain path as the
                    # filename. The path-aware YAML merger needs the scalar field.
                    candidate["path"] = candidate.get("field")
                else:
                    candidate.setdefault("path", item.get("path"))
                if current_text_available and item_kind in {"yaml_file", "yaml_dashboard"}:
                    if _yaml_reference_root_item_exists(current_text, candidate) is False:
                        continue
                    required, reference_kind = _reference_action_capabilities(
                        current_text, candidate.get("field")
                    )
                    candidate["required_capabilities"] = (
                        sorted(required) if required is not None else None
                    )
                    candidate["reference_kind"] = reference_kind
                elif item_kind in {"yaml_file", "yaml_dashboard"}:
                    candidate["reference_kind"] = "action"
                if item_kind == "group_config_entry":
                    member_index = reference.get("member_index")
                    candidate.update({
                        "entity_id": reference.get("source_entity_id"),
                        "source_entity_name": reference.get("source_entity_id"),
                        "target_entity_name": reference.get("target_entity_id"),
                        "reference_type": "entity_id",
                        "field": f"entities[{member_index}]",
                    })
                manual = _prepare_current_source_reference(
                    candidate, inventory, snapshots
                )
                report = {
                    "path": item.get("path"),
                    "field": candidate.get("field") or candidate.get("location"),
                    "entity_id": candidate.get("entity_id"),
                    "target_entity_id": candidate.get("target_entity_id"),
                    "current_source_entity_id": candidate.get("current_source_entity_id"),
                    "restore_entity_id": candidate.get("restore_entity_id"),
                }
                if item_kind == "dashboard_storage":
                    location = candidate.get("location")
                    if isinstance(location, str) and location:
                        dashboard_storage_references.append(candidate)
                        dashboard_storage_reports[location] = report
                    else:
                        manual_review.append({
                            **report,
                            "status": "failed",
                            "reason": "transaction_manifest_invalid",
                            "manual_review": True,
                        })
                elif item_kind == "group_config_entry":
                    member_index = candidate.get("member_index")
                    if isinstance(member_index, int) and not isinstance(member_index, bool):
                        group_references.append(candidate)
                        group_reports[member_index] = {
                            **report,
                            "field": f"entities[{member_index}]",
                        }
                    else:
                        manual_review.append({
                            **report,
                            "status": "failed",
                            "reason": "transaction_manifest_invalid",
                            "manual_review": True,
                        })
                elif manual is not None:
                    manual_review.append({**report, **manual})
                elif item_kind in {"yaml_file", "yaml_dashboard"}:
                    item_id = candidate.get("item_id")
                    if not isinstance(item_id, str) or not item_id:
                        manual_review.append({
                            **report,
                            "status": "failed",
                            "reason": "transaction_manifest_invalid",
                            "manual_review": True,
                        })
                    else:
                        compatible_yaml_references.append(candidate)
                        reports_by_id[item_id] = report
                else:
                    compatible.append(report)

            # Recovery manifests intentionally store only backup IDs, not
            # duplicate original YAML contents. Load and verify the immutable
            # backup before using the shared merge oracle for preview.
            if compatible_yaml_references:
                backup = storage.get_recovery_backup(item["backup_id"])
                if not backup or backup.get("integrity_valid") is not True:
                    raise MigrationFileError("backup_integrity_check_failed")
                payload = backup.get("payload")
                if not isinstance(payload, dict) or not isinstance(payload.get("text"), str):
                    raise MigrationFileError("backup_payload_invalid")
                original_text = payload["text"]
                if _sha256(original_text.encode("utf-8")) != item["original_sha256"]:
                    raise MigrationFileError("backup_checksum_mismatch")
                migrated_text = payload.get("migrated_text")
                if not isinstance(migrated_text, str):
                    migrated_text = item.get("migrated_text")
                if not isinstance(migrated_text, str):
                    raise MigrationFileError("backup_payload_invalid")
                previous_file = next(
                    (
                        result for result in previous_file_results
                        if isinstance(result, dict)
                        and result.get("path") == item.get("path")
                    ),
                    {},
                )
                previous_reference_results = (
                    previous_file.get("reference_results", [])
                    if isinstance(previous_file, dict)
                    and isinstance(previous_file.get("reference_results"), list)
                    else []
                )
                try:
                    _preview_text, reference_results = (
                        _merge_yaml_rollback_text_by_reference_paths(
                            original_text,
                            migrated_text,
                            current_text,
                            compatible_yaml_references,
                            previous_reference_results,
                        )
                    )
                except MigrationFileError as err:
                    for candidate in compatible_yaml_references:
                        report = reports_by_id.get(candidate.get("item_id"), {})
                        manual_review.append({
                            **report,
                            "status": "failed",
                            "reason": str(err),
                            "manual_review": True,
                        })
                else:
                    for reference_result in reference_results:
                        item_id = reference_result.get("item_id")
                        report = reports_by_id.get(item_id, {})
                        status = reference_result.get("status")
                        if status in {"restored", "already_restored"}:
                            compatible.append(report)
                        elif status == "skipped_deleted":
                            # A deleted automation is intentionally not recreated.
                            continue
                        else:
                            manual_review.append({
                                **report,
                                "status": status or "failed",
                                "reason": reference_result.get(
                                    "reason",
                                    "rollback_current_source_manual_review_required",
                                ),
                                "manual_review": True,
                            })

            if dashboard_storage_references:
                try:
                    if not current_text_available:
                        raise MigrationFileError("dashboard_rollback_current_file_unavailable")
                    # Like YAML recovery, dashboard storage snapshots live in the
                    # integrity-checked recovery backup, not in the transaction manifest.
                    backup = storage.get_recovery_backup(item["backup_id"])
                    if not backup or backup.get("integrity_valid") is not True:
                        raise MigrationFileError("backup_integrity_check_failed")
                    payload = backup.get("payload")
                    if not isinstance(payload, dict) or not isinstance(payload.get("text"), str):
                        raise MigrationFileError("backup_payload_invalid")
                    original_text = payload["text"]
                    if _sha256(original_text.encode("utf-8")) != item["original_sha256"]:
                        raise MigrationFileError("backup_checksum_mismatch")
                    original_envelope = json.loads(original_text)
                    current_envelope = json.loads(current_text)
                    original_config = original_envelope["data"]["config"]
                    current_config = current_envelope["data"]["config"]
                    if not isinstance(original_config, dict) or not isinstance(current_config, dict):
                        raise MigrationFileError("dashboard_rollback_snapshot_invalid")
                    dashboard_manual_results: list[dict[str, Any]] = []
                    _merge_dashboard_storage_config(
                        original_config,
                        current_config,
                        dashboard_storage_references,
                        item.get("migrated_config_sha256", ""),
                        dashboard_manual_results,
                    )
                except (MigrationFileError, ValueError, TypeError, KeyError) as err:
                    for candidate in dashboard_storage_references:
                        report = dashboard_storage_reports.get(candidate.get("item_id"), {})
                        manual_review.append({
                            **report,
                            "status": "failed",
                            "reason": str(err) or "dashboard_rollback_snapshot_invalid",
                            "manual_review": True,
                        })
                else:
                    manual_by_location = {
                        result.get("field"): result
                        for result in dashboard_manual_results
                        if isinstance(result, dict)
                    }
                    for candidate in dashboard_storage_references:
                        location = candidate.get("location")
                        report = dashboard_storage_reports.get(location, {})
                        manual_result = manual_by_location.get(location)
                        if manual_result is not None:
                            manual_review.append({**report, **manual_result})
                        else:
                            compatible.append(report)

            if group_references:
                group_entry_id = item.get("config_entry_id")
                group_entry = (
                    hass.config_entries.async_get_entry(group_entry_id)
                    if isinstance(group_entry_id, str) else None
                )
                if group_entry is None:
                    for candidate in group_references:
                        member_index = candidate.get("member_index")
                        manual_review.append({
                            **group_reports.get(member_index, {}),
                            "status": "failed",
                            "reason": "group_runtime_restore_unavailable",
                            "manual_review": True,
                        })
                else:
                    try:
                        _group_options, group_manual_results = (
                            _merge_group_members_current_source(
                                dict(group_entry.options),
                                group_references,
                                f"group:{group_entry_id}",
                            )
                        )
                    except MigrationFileError as err:
                        for candidate in group_references:
                            member_index = candidate.get("member_index")
                            manual_review.append({
                                **group_reports.get(member_index, {}),
                                "status": "failed",
                                "reason": str(err),
                                "manual_review": True,
                            })
                    else:
                        manual_by_index = {}
                        for result in group_manual_results:
                            field = result.get("field")
                            match = re.fullmatch(r"entities\[(\d+)\]", field or "")
                            if match:
                                manual_by_index[int(match.group(1))] = result
                        for candidate in group_references:
                            member_index = candidate.get("member_index")
                            report = group_reports.get(member_index, {})
                            manual_result = manual_by_index.get(member_index)
                            if manual_result is not None:
                                manual_review.append({**report, **manual_result})
                            else:
                                compatible.append(report)

        return {
            "success": True,
            "transaction_id": transaction_id,
            "compatible_count": len(compatible),
            "manual_review_count": len(manual_review),
            "manual_review_items": manual_review,
            "compatible_items": compatible,
        }


async def async_rollback_yaml_migration(
    hass: Any,
    storage: Any,
    transaction_id: str,
    *,
    revert_added_sdm_references: bool = False,
    skip_missing_groups: bool = False,
    restore_preexisting_sdm_references: bool = False,
    keep_recovery_files: bool = True,
    keep_current_source: bool = False,
    current_source_provider: Any | None = None,
) -> dict[str, Any]:
    """Run rollback without interleaving another migration transaction."""

    # A retry is an auditable action in its own right, even when the durable
    # transaction remains rollback_pending and therefore has no status change.
    transaction = storage.get_recovery_transaction(transaction_id)
    metadata = transaction.get("metadata", {}) if isinstance(transaction, dict) else {}
    logical_device_name = (
        metadata.get("logical_device_name")
        if isinstance(metadata, dict) else None
    )
    # Set this synchronously before the first await. Besides exposing queued
    # recovery in the UI, this preserves FIFO lock ordering against migrations.
    active = _mark_rollback_in_progress(storage, transaction_id)
    try:
        async with storage.migration_lock:
            # Re-read under the migration lock. A completed rollback is
            # immutable, so a stale UI retry must not try to change its
            # retention choice before the lower-level idempotency guard runs.
            current = storage.get_recovery_transaction(transaction_id)
            verification_is_complete = (
                isinstance(current, dict)
                and _is_fully_verified_rollback(
                    current.get("rollback_verification")
                )
            )
            # A crash can occur after the final successful verification was
            # journaled but before the terminal status write. Reconcile that
            # durable, complete result instead of presenting it as retryable
            # and then rejecting the retry at the immutable retention guard.
            if (
                isinstance(current, dict)
                and verification_is_complete
                and current.get("status") in {
                    "backed_up", "applying", "verified", "rollback_pending", "failed"
                }
            ):
                # A fully verified rollback is authoritative even if an older
                # or interrupted transaction still carries a pre-terminal
                # status. Normalize through rollback_pending because the
                # storage state machine intentionally requires that transition
                # before rolled_back for every recoverable active state.
                if current.get("status") != "rollback_pending":
                    current = await storage.async_update_recovery_transaction(
                        transaction_id,
                        status="rollback_pending",
                        rollback_verification=current["rollback_verification"],
                        error=None,
                    )
                current = await storage.async_update_recovery_transaction(
                    transaction_id,
                    status="rolled_back",
                    rollback_verification=current["rollback_verification"],
                    error=None,
                )
            already_fully_rolled_back = (
                isinstance(current, dict)
                and _is_terminal_rollback(current)
            )
            current_metadata = (
                current.get("metadata", {})
                if isinstance(current, dict)
                and isinstance(current.get("metadata"), dict)
                else {}
            )
            if already_fully_rolled_back:
                # Honor the persisted choice, not a possibly stale choice from
                # the retrying caller. In particular, never upgrade or
                # overwrite a completed transaction's retention decision.
                effective_keep_recovery_files = (
                    current_metadata.get("keep_recovery_files") is not False
                )
                result = current
                await storage.async_add_log_event(
                    event_type="recovery",
                    severity="info",
                    title="Terugmigratie al volledig bevestigd",
                    message=(
                        f"Transactie {transaction_id} was al volledig teruggedraaid "
                        "en geverifieerd; de nieuwe aanvraag heeft geen rollback uitgevoerd."
                    ),
                    logical_device_name=logical_device_name,
                    reference=transaction_id,
                )
            else:
                # A retry must honor an already persisted "keep" decision even
                # if a stale UI submits "delete". Retention may be upgraded from
                # delete to keep while rollback is incomplete, but must never be
                # downgraded: preserving recovery data is the safe outcome.
                persisted_keep_choice = current_metadata.get("keep_recovery_files")
                requested_keep_choice = (
                    True
                    if persisted_keep_choice is True or skip_missing_groups
                    else keep_recovery_files
                )
                await storage.async_set_recovery_artifact_retention_choice(
                    transaction_id, requested_keep_choice
                )
                effective_keep_recovery_files = requested_keep_choice
                # Log after acquiring the shared lock: awaiting the logger before
                # queueing here would let a later migration overtake this rollback.
                await storage.async_add_log_event(
                    event_type="recovery",
                    severity="info",
                    title="Terugmigratiepoging gestart",
                    message=f"Een herstelpoging is gestart voor transactie {transaction_id}.",
                    logical_device_name=logical_device_name,
                    reference=transaction_id,
                )
                current_source_inventory = None
                if keep_current_source:
                    if not callable(current_source_provider):
                        raise MigrationFileError(
                            "rollback_current_source_inventory_unavailable"
                        )
                    current_source_inventory = await current_source_provider()
                    if not isinstance(current_source_inventory, dict):
                        raise MigrationFileError(
                            "rollback_current_source_inventory_invalid"
                        )
                result = await _async_rollback_yaml_migration_locked(
                    hass, storage, transaction_id,
                    revert_added_sdm_references=revert_added_sdm_references,
                    restore_preexisting_sdm_references=restore_preexisting_sdm_references,
                    keep_current_source=keep_current_source,
                    current_source_inventory=current_source_inventory,
                    skip_missing_groups=skip_missing_groups,
                )
            if (
                result.get("status") == "rolled_back"
                and not effective_keep_recovery_files
            ):
                try:
                    removed = await storage.async_discard_recovery_backups_after_rollback(
                        transaction_id
                    )
                    await storage.async_add_log_event(
                        event_type="recovery",
                        severity="info",
                        title="Herstelbestanden verwijderd",
                        message=f"Na volledige rollback zijn {removed} herstelbestand(en) verwijderd; de rollbackregistratie blijft bewaard.",
                        logical_device_name=logical_device_name,
                        reference=transaction_id,
                    )
                except Exception:
                    _LOGGER.exception(
                        "Rollback succeeded but recovery artifact cleanup failed (transaction_id=%s)",
                        transaction_id,
                    )
                    try:
                        await storage.async_add_log_event(
                            event_type="recovery",
                            severity="warning",
                            title="Opruimen herstelbestanden mislukt",
                            message="De rollback is geslaagd, maar herstelbestanden konden niet worden verwijderd. De herstelregistratie is behouden.",
                            logical_device_name=logical_device_name,
                            reference=transaction_id,
                        )
                    except Exception:
                        _LOGGER.exception("Could not record recovery artifact cleanup failure")
        verification = result.get("rollback_verification", {})
        partial = isinstance(verification, dict) and verification.get("partial") is True
        await storage.async_add_log_event(
            event_type="recovery",
            severity="warning" if partial or result.get("status") == "rollback_pending" else "info",
            title="Terugmigratiepoging gedeeltelijk" if partial or result.get("status") == "rollback_pending" else "Terugmigratiepoging afgerond",
            message=(
                f"Herstelpoging voor transactie {transaction_id} eindigde met status "
                f"{result.get('status', 'onbekend')}. "
                f"De details per bestand en verwijzing staan bij de hersteltransactie."
            ),
            logical_device_name=logical_device_name,
            reference=transaction_id,
        )
        return result
    except Exception as err:
        await storage.async_add_log_event(
            event_type="recovery",
            severity="error",
            title="Terugmigratiepoging geblokkeerd",
            message=(
                f"Herstelpoging voor transactie {transaction_id} kon niet volledig "
                f"worden uitgevoerd: {type(err).__name__}: {err}"
            ),
            logical_device_name=logical_device_name,
            reference=transaction_id,
        )
        raise
    finally:
        _unmark_rollback_in_progress(active, transaction_id)


def _rollback_reference_values(items: Any) -> set[str]:
    """Collect original and migrated scalar IDs for transaction ordering checks."""
    values: set[str] = set()
    if not isinstance(items, list):
        return values
    for item in items:
        if not isinstance(item, dict):
            continue
        reference_groups = (
            item.get("rollback_references", []),
            item.get("preexisting_sdm_references", []),
        )
        for references in reference_groups:
            if not isinstance(references, list):
                continue
            for reference in references:
                if not isinstance(reference, dict):
                    continue
                for key in ("entity_id", "target_entity_id", "restore_entity_id"):
                    value = reference.get(key)
                    if isinstance(value, str) and value:
                        values.add(value)
    return values


def _rollback_component_results(
    backups: list[dict[str, Any]], result: dict[str, Any]
) -> list[dict[str, Any]]:
    """Expose a durable, normalized outcome for every rollback component."""
    file_results = {
        item.get("path"): item
        for item in result.get("file_results", [])
        if isinstance(item, dict) and isinstance(item.get("path"), str)
    }
    group_results = {
        item.get("path"): item
        for item in result.get("group_results", [])
        if isinstance(item, dict) and isinstance(item.get("path"), str)
    }
    runtime_results = {
        item.get("path"): item
        for item in result.get("dashboard_runtime_results", [])
        if isinstance(item, dict) and isinstance(item.get("path"), str)
    }

    def normalized_status(record: dict[str, Any] | None) -> str:
        if not isinstance(record, dict):
            return "not_run"
        status = record.get("status")
        if status in {"restored", "already_restored", "already_original", "merged"}:
            return "restored"
        if status == "skipped":
            return "skipped"
        if status == "failed" or status == "partial":
            return "failed"
        return "not_run"

    components: list[dict[str, Any]] = []
    for backup in backups:
        path = str(backup.get("path", ""))
        kind = backup.get("kind", "yaml_file")
        if kind == "logical_device_snapshot":
            components.append({
                "component": "logical_device_snapshot",
                "path": "SDM-apparaatidentiteit",
                "status": "unchanged",
                "raw_status": "no_configuration_changes",
                "reason": None,
            })
            continue
        if kind == "group_config_entry":
            label = f"group:{backup.get('config_entry_id') or '<unknown>'}"
            record = group_results.get(label)
            components.append({
                "component": "group",
                "path": label,
                "status": normalized_status(record),
                "raw_status": record.get("status") if record else "not_run",
                "reason": record.get("reason") if record else None,
            })
            continue

        record = file_results.get(path)
        components.append({
            "component": "file",
            "path": path,
            "status": normalized_status(record),
            "raw_status": record.get("status") if record else "not_run",
            "reason": record.get("reason") if record else None,
            "reference_results": (
                record.get("reference_results", [])
                if isinstance(record, dict)
                and isinstance(record.get("reference_results"), list)
                else []
            ),
        })
        if kind in {"dashboard_storage", "yaml_dashboard"}:
            runtime = runtime_results.get(path)
            components.append({
                "component": "dashboard_runtime",
                "path": path,
                "status": normalized_status(runtime),
                "raw_status": runtime.get("status") if runtime else "not_run",
                "reason": runtime.get("reason") if runtime else None,
            })
    for runtime in result.get("automation_runtime_results", []):
        if isinstance(runtime, dict):
            components.append({
                "component": "automation_runtime",
                "path": "automation:reload",
                "status": normalized_status(runtime),
                "raw_status": runtime.get("status", "not_run"),
                "reason": runtime.get("reason"),
            })
    return components


async def _async_rollback_yaml_migration_locked(
    hass: Any,
    storage: Any,
    transaction_id: str,
    *,
    revert_added_sdm_references: bool = False,
    restore_preexisting_sdm_references: bool = False,
    keep_current_source: bool = False,
    skip_missing_groups: bool = False,
    current_source_inventory: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Restore one transaction after validating every backup and current file."""
    transaction = storage.get_recovery_transaction(transaction_id)
    if transaction is None:
        raise MigrationFileError("transaction_not_found")
    status = transaction.get("status")
    # A fully verified rollback is immutable. Legacy records that were marked
    # rolled_back despite partial/incomplete component results remain retryable.
    if status == "rolled_back" and _is_terminal_rollback(transaction):
        return transaction
    if status not in {
        "backed_up",
        "applying",
        "verified",
        "rollback_pending",
        "failed",
        "rolled_back",
    }:
        raise MigrationFileError("transaction_not_rollbackable")
    # Validate persisted data before inspecting transaction scopes. Corrupt
    # manifests must fail closed without allowing malformed values into sets.
    items = _validated_yaml_recovery_items(transaction)

    metadata = transaction.get("metadata", {})
    if not isinstance(metadata, dict):
        metadata = {}
    preexisting_count = metadata.get("preexisting_sdm_reference_count", 0)
    if (
        isinstance(preexisting_count, int)
        and not isinstance(preexisting_count, bool)
        and preexisting_count > 0
    ):
        recorded_choice = metadata.get("restore_preexisting_sdm_references")
        if isinstance(recorded_choice, bool):
            if recorded_choice != restore_preexisting_sdm_references:
                raise MigrationFileError("rollback_preexisting_choice_locked")
        else:
            try:
                transaction = await storage.async_set_preexisting_rollback_choice(
                    transaction_id, restore_preexisting_sdm_references
                )
            except ValueError as err:
                raise MigrationFileError(
                    "rollback_preexisting_choice_locked"
                ) from err
            metadata = transaction.get("metadata", metadata)
    if metadata.get("partial_migration") is True and not keep_current_source:
        source_logical_id = (
            metadata.get("source_logical_id")
            or metadata.get("partial_child_logical_id")
            or metadata.get("logical_device_id")
        )
        expected_source = metadata.get("partial_source_entity_id")
        if not expected_source:
            legacy_sources = {
                mapping.get("original_entity_id")
                for mapping in transaction.get("mappings", [])
                if isinstance(mapping, dict)
                and isinstance(mapping.get("original_entity_id"), str)
                and mapping.get("original_entity_id")
            }
            if len(legacy_sources) == 1:
                expected_source = next(iter(legacy_sources))
        if not isinstance(source_logical_id, str) or not source_logical_id:
            raise MigrationFileError("rollback_partial_source_metadata_missing")
        if not isinstance(expected_source, str) or not expected_source:
            raise MigrationFileError("rollback_partial_source_metadata_missing")
        source_subentry = next(
            (
                entry.subentries.get(source_logical_id)
                for entry in hass.config_entries.async_entries(DOMAIN)
                if entry.state == ConfigEntryState.LOADED
                and source_logical_id in entry.subentries
            ),
            None,
        )
        if (
            source_subentry is None
            or source_subentry.subentry_type != SUBENTRY_LOGICAL_DEVICE
        ):
            raise MigrationFileError("rollback_partial_source_missing")
        current_source = source_subentry.data.get(CONF_SOURCE_PRIMARY)
        if current_source != expected_source:
            raise MigrationFileError(
                "rollback_partial_source_changed: "
                f"expected={expected_source}, current={current_source or 'missing'}"
            )
        entity_registry = er.async_get(hass)
        resolved_source = (
            er.async_resolve_entity_id(entity_registry, expected_source)
            or expected_source
        )
        if entity_registry.async_get(resolved_source) is None:
            raise MigrationFileError(
                f"rollback_partial_source_entity_missing: {expected_source}"
            )

    # Transactions that touch the same file may still be independently
    # reversible when they migrate different entity IDs. The YAML/dashboard/
    # group merge routines below validate and undo only this transaction's
    # references, preserving other active migrations and unrelated edits.
    # Keep the conservative ordering guard only when entity-level overlap
    # exists, or when legacy transactions lack mapping metadata.
    transactions = storage.list_recovery_transactions()
    current_index = next(
        (index for index, item in enumerate(transactions) if item.get("id") == transaction_id),
        None,
    )
    if current_index is None:
        raise MigrationFileError("transaction_not_found")
    current_scope = set(transaction.get("scope", []))
    current_mappings = {
        entity_id
        for mapping in transaction.get("mappings", [])
        if isinstance(mapping, dict)
        for entity_id in (
            mapping.get("original_entity_id"),
            mapping.get("sdm_entity_id"),
        )
        if isinstance(entity_id, str) and entity_id
    }
    current_mappings.update(_rollback_reference_values(items))
    for newer in transactions[:current_index]:
        if newer.get("status") not in {
            "backed_up", "applying", "verified", "rollback_pending"
        } and not (
            newer.get("status") == "rolled_back"
            and not _is_terminal_rollback(newer)
        ):
            continue
        newer_scope = newer.get("scope", [])
        shared_scope = (
            current_scope.intersection(
                value for value in newer_scope if isinstance(value, str)
            )
            if isinstance(newer_scope, list)
            else set()
        )
        if not shared_scope:
            continue
        newer_mappings = newer.get("mappings")
        if not isinstance(newer_mappings, list):
            raise MigrationFileError("rollback_order_conflict")
        newer_entity_ids = {
            entity_id
            for mapping in newer_mappings
            if isinstance(mapping, dict)
            for entity_id in (
                mapping.get("original_entity_id"),
                mapping.get("sdm_entity_id"),
            )
            if isinstance(entity_id, str) and entity_id
        }
        newer_entity_ids.update(_rollback_reference_values(newer.get("items")))
        if (
            not newer_entity_ids
            or not current_mappings
            or current_mappings.intersection(newer_entity_ids)
        ):
            raise MigrationFileError("rollback_order_conflict")

    if status != "rollback_pending":
        transaction = await storage.async_update_recovery_transaction(
            transaction_id, status="rollback_pending"
        )

    try:
        backups: list[dict[str, Any]] = []
        for item in items:
            backup = storage.get_recovery_backup(item["backup_id"])
            if not backup or backup.get("integrity_valid") is not True:
                raise MigrationFileError("backup_integrity_check_failed")
            payload = backup.get("payload")
            if not isinstance(payload, dict) or not isinstance(payload.get("text"), str):
                raise MigrationFileError("backup_payload_invalid")
            if item.get("kind") == "logical_device_snapshot":
                snapshot_text = payload["text"]
                if (
                    _sha256(snapshot_text.encode("utf-8")) != item["original_sha256"]
                    or item["original_sha256"] != item["migrated_sha256"]
                ):
                    raise MigrationFileError("backup_checksum_mismatch")
                try:
                    snapshot = json.loads(snapshot_text)
                except (TypeError, ValueError) as err:
                    raise MigrationFileError("logical_device_snapshot_invalid") from err
                snapshot_metadata = (
                    transaction.get("metadata")
                    if isinstance(transaction.get("metadata"), dict) else {}
                )
                snapshot_mappings = snapshot.get("source_mappings") if isinstance(snapshot, dict) else None
                source_snapshots = snapshot.get("source_capability_snapshots") if isinstance(snapshot, dict) else None
                transaction_mappings = {
                    (mapping.get("original_entity_id"), mapping.get("sdm_entity_id"))
                    for mapping in transaction.get("mappings", [])
                    if isinstance(mapping, dict)
                    and isinstance(mapping.get("original_entity_id"), str)
                    and isinstance(mapping.get("sdm_entity_id"), str)
                }
                if (
                    not isinstance(snapshot, dict)
                    or snapshot.get("schema_version") != 1
                    or snapshot.get("logical_device_id") != snapshot_metadata.get("logical_device_id")
                    or not isinstance(snapshot.get("capabilities"), list)
                    or not snapshot["capabilities"]
                    or not isinstance(snapshot_mappings, list)
                    or not isinstance(source_snapshots, dict)
                    or any(
                        not isinstance(mapping, dict)
                        or not isinstance(mapping.get("original_entity_id"), str)
                        or not isinstance(mapping.get("sdm_entity_id"), str)
                        or (
                            mapping["original_entity_id"],
                            mapping["sdm_entity_id"],
                        ) not in transaction_mappings
                        or mapping["original_entity_id"] not in source_snapshots
                        for mapping in snapshot_mappings
                    )
                ):
                    raise MigrationFileError("logical_device_snapshot_invalid")
            backups.append(
                {
                    "path": item["path"],
                    "original_text": payload["text"],
                    **(
                        {
                            "migrated_text": (
                                payload["migrated_text"]
                                if isinstance(payload.get("migrated_text"), str)
                                else item["migrated_text"]
                            )
                        }
                        if isinstance(payload.get("migrated_text"), str)
                        or (
                            item.get("kind", "yaml_file") != "group_config_entry"
                            and isinstance(item.get("migrated_text"), str)
                        )
                        else {}
                    ),
                    "original_sha256": item["original_sha256"],
                    "migrated_sha256": item["migrated_sha256"],
                    **({"rollback_references": item["rollback_references"]} if isinstance(item.get("rollback_references"), list) else {}),
                    **(
                        {"preexisting_sdm_references": item["preexisting_sdm_references"]}
                        if isinstance(item.get("preexisting_sdm_references"), list)
                        else {}
                    ),
                    **(
                        {"migrated_config_sha256": item["migrated_config_sha256"]}
                        if isinstance(item.get("migrated_config_sha256"), str)
                        else {}
                    ),
                    # The validated transaction manifest is authoritative.
                    # Backup metadata is descriptive and is not checksummed.
                    "mode": item["mode"],
                    "kind": item.get("kind", "yaml_file"),
                    "url_path": item.get("url_path"),
                    "config_entry_id": item.get("config_entry_id"),
                }
            )

        if not backups:
            raise MigrationFileError("transaction_has_no_file_backups")
        # Resolve and validate every active dashboard object before restoring
        # any file. A missing dashboard must never be reported as a successful
        # rollback while its in-memory configuration remains migrated.
        group_backups = [
            backup for backup in backups
            if backup.get("kind") == "group_config_entry"
        ]
        file_backups = [
            backup for backup in backups
            if backup.get("kind") in {
                "yaml_file", "dashboard_storage", "yaml_dashboard"
            }
        ]
        previous_rollback = transaction.get("rollback_verification")
        selected_rollback_mode = (
            "keep_current_source" if keep_current_source else "full"
        )
        recorded_rollback_mode = (
            previous_rollback.get("mode")
            if isinstance(previous_rollback, dict)
            else None
        )
        if (
            isinstance(recorded_rollback_mode, str)
            and recorded_rollback_mode != selected_rollback_mode
        ):
            raise MigrationFileError("rollback_mode_locked")
        previous_file_results = (
            previous_rollback.get("file_results", [])
            if isinstance(previous_rollback, dict)
            and isinstance(previous_rollback.get("file_results"), list)
            else []
        )
        result: dict[str, Any] = {
            "mode": selected_rollback_mode,
            "success": False,
            "partial": False,
            "restored_files": [],
            "already_original": [],
            "already_restored": [],
            "merged_files": [],
            "failed_files": [],
            "file_results": [],
            "group_results": [],
        }
        runtime_groups: list[
            tuple[
                dict[str, Any], Any, dict[str, Any], dict[str, Any], str,
                list[dict[str, Any]],
            ]
        ] = []
        group_failures: list[dict[str, str]] = []
        skipped_missing_groups: list[dict[str, str]] = []
        for backup in group_backups:
            group_id = backup.get("config_entry_id")
            group_label = f"group:{group_id}" if isinstance(group_id, str) else "group:<unknown>"
            try:
                group_entry = (
                    hass.config_entries.async_get_entry(group_id)
                    if isinstance(group_id, str)
                    else None
                )
                if group_entry is None or group_entry.domain != "group":
                    if skip_missing_groups:
                        skipped_missing_groups.append({
                            "path": group_label,
                            "status": "skipped",
                            "reason": "group_runtime_restore_unavailable",
                            "config_entry_id": str(group_id or ""),
                        })
                        continue
                    raise MigrationFileError("group_runtime_restore_unavailable")

                if keep_current_source:
                    from copy import deepcopy

                    current_options = deepcopy(dict(group_entry.options))
                    group_references = backup.get("rollback_references", [])
                    prepared_references: list[dict[str, Any]] = []
                    if isinstance(group_references, list):
                        for reference in group_references:
                            if not isinstance(reference, dict):
                                continue
                            reference_for_review = {
                                **reference,
                                "entity_id": reference.get("source_entity_id"),
                                "source_entity_name": reference.get("source_entity_id"),
                                "target_entity_name": reference.get("target_entity_id"),
                                "reference_type": "entity_id",
                                "path": group_label,
                                "field": f"entities[{reference.get('member_index')}]",
                            }
                            manual_item = _prepare_current_source_reference(
                                reference_for_review,
                                current_source_inventory or {},
                                metadata.get("source_capability_snapshots", {}),
                            )
                            if manual_item is not None:
                                reference_for_review.update({
                                    "rollback_action": "skip",
                                    "rollback_skip_reason": manual_item.get("reason"),
                                    "rollback_missing_capabilities": manual_item.get(
                                        "missing_capabilities", []
                                    ),
                                    "current_source_entity_id": manual_item.get(
                                        "current_source_entity_id"
                                    ),
                                    "manual_review": True,
                                    "manual_review_item": manual_item,
                                })
                            prepared_references.append(reference_for_review)
                    merged_options, group_manual_items = (
                        _merge_group_members_current_source(
                            current_options, prepared_references, group_label
                        )
                    )
                    current_text = json.dumps(
                        dict(group_entry.options),
                        sort_keys=True,
                        separators=(",", ":"),
                        ensure_ascii=False,
                    )
                    runtime_groups.append((
                        backup,
                        group_entry,
                        current_options,
                        merged_options,
                        _sha256(current_text.encode("utf-8")),
                        group_manual_items,
                    ))
                    continue

                try:
                    original_options = json.loads(backup["original_text"])
                except (TypeError, ValueError) as err:
                    raise MigrationFileError("group_backup_invalid") from err
                if not isinstance(original_options, dict):
                    raise MigrationFileError("group_backup_invalid")
                if isinstance(backup.get("migrated_text"), str):
                    try:
                        migrated_options = json.loads(backup["migrated_text"])
                    except (TypeError, ValueError) as err:
                        raise MigrationFileError("group_rollback_snapshot_invalid") from err
                else:
                    # Legacy group backups may not contain the migrated snapshot,
                    # and group-only migrations were not included in transaction
                    # entity mappings. Prefer the live options only when their
                    # checksum exactly matches the recorded migrated snapshot.
                    from copy import deepcopy

                    current_options = dict(group_entry.options)
                    current_text = json.dumps(
                        current_options,
                        sort_keys=True,
                        separators=(",", ":"),
                        ensure_ascii=False,
                    )
                    if _sha256(current_text.encode("utf-8")) == backup.get("migrated_sha256"):
                        migrated_options = deepcopy(current_options)
                    else:
                        migrated_options = deepcopy(original_options)
                        members = original_options.get("entities")
                        if not isinstance(members, list) or any(
                            not isinstance(value, str) for value in members
                        ):
                            raise MigrationFileError("group_rollback_snapshot_invalid")
                        mapping = {
                            entry.get("original_entity_id"): entry.get("sdm_entity_id")
                            for entry in transaction.get("mappings", [])
                            if isinstance(entry, dict)
                            and isinstance(entry.get("original_entity_id"), str)
                            and isinstance(entry.get("sdm_entity_id"), str)
                        }
                        migrated_members: list[str] = []
                        for member in members:
                            replacement = mapping.get(member, member)
                            if replacement not in migrated_members:
                                migrated_members.append(replacement)
                        migrated_options["entities"] = migrated_members
                        reconstructed_text = json.dumps(
                            migrated_options,
                            sort_keys=True,
                            separators=(",", ":"),
                            ensure_ascii=False,
                        )
                        if _sha256(reconstructed_text.encode("utf-8")) != backup["migrated_sha256"]:
                            # A legacy backup has no migrated options snapshot.
                            # If the live group also differs from the recorded
                            # migrated digest and no exact reconstruction is
                            # possible, the current membership is ambiguous;
                            # report a conflict rather than implying corruption.
                            raise MigrationFileError("group_rollback_conflict_changed")
                if not isinstance(migrated_options, dict):
                    raise MigrationFileError("group_rollback_snapshot_invalid")
                current_options = dict(group_entry.options)
                current_text = json.dumps(
                    current_options,
                    sort_keys=True,
                    separators=(",", ":"),
                    ensure_ascii=False,
                )
                merged_options = _merge_group_rollback_options(
                    original_options, migrated_options, current_options
                )
                runtime_groups.append((
                    backup,
                    group_entry,
                    original_options,
                    merged_options,
                    _sha256(current_text.encode("utf-8")),
                    [],
                ))
            except MigrationFileError as err:
                group_failures.append({"path": group_label, "reason": str(err)})

        # A group-only rollback has no independent file component to restore.
        # Preserve the established fail-closed exception contract when every
        # group failed preflight; mixed transactions can still restore files.
        if group_failures and not file_backups and not runtime_groups and not skipped_missing_groups:
            result["group_results"] = [
                {**failure, "status": "failed"} for failure in group_failures
            ]
            result["failed_files"] = list(group_failures)
            result["component_results"] = _rollback_component_results(
                backups, result
            )
            result["reason"] = group_failures[0]["reason"]
            await storage.async_update_recovery_transaction(
                transaction_id,
                rollback_verification=result,
                error=group_failures[0]["reason"],
            )
            raise MigrationFileError(group_failures[0]["reason"])

        dashboard_backups = [
            backup for backup in file_backups
            if backup.get("kind") in {"dashboard_storage", "yaml_dashboard"}
        ]
        dashboard_data = hass.data.get(LOVELACE_DATA) if LOVELACE_DATA is not None else None

        # A dashboard that cannot be safely synchronized with its in-memory
        # Lovelace object must not block independent files such as
        # automations.yaml. Leave that dashboard file untouched, report it as
        # failed, and keep the transaction retryable.
        runtime_dashboards: list[tuple[dict[str, Any], Any]] = []
        unavailable_dashboard_results: list[dict[str, str]] = []
        persisted_missing_dashboard_paths = {
            item.get("path")
            for item in previous_file_results
            if isinstance(item, dict)
            and item.get("status") == "skipped"
            and item.get("reason")
            == "dashboard_storage_file_missing_manual_backup_required"
            and isinstance(item.get("path"), str)
        }
        for backup in dashboard_backups:
            if backup["path"] in persisted_missing_dashboard_paths:
                result["file_results"].append({
                    "path": str(backup["path"]),
                    "status": "skipped",
                    "reason": "dashboard_storage_file_missing_manual_backup_required",
                })
                continue
            expected_mode = (
                "storage" if backup["kind"] == "dashboard_storage" else "yaml"
            )
            dashboard = (
                dashboard_data.dashboards.get(backup.get("url_path"))
                if dashboard_data is not None
                and isinstance(getattr(dashboard_data, "dashboards", None), dict)
                else None
            )
            reason: str | None = None
            if expected_mode == "storage":
                try:
                    await async_add_executor_job_and_wait(
                        hass, _safe_file_path, hass.config.config_dir, backup["path"]
                    )
                except MigrationFileError as err:
                    if str(err) == "file_unavailable":
                        # Let the file restore routine persist an intentional,
                        # non-retryable skip. Do not attempt runtime sync for a
                        # dashboard whose storage file no longer exists.
                        continue
            if dashboard is None or getattr(dashboard, "mode", None) != expected_mode:
                reason = "dashboard_runtime_restore_unavailable"
            else:
                runtime_path = (
                    getattr(getattr(dashboard, "_store", None), "path", None)
                    if expected_mode == "storage"
                    else getattr(dashboard, "path", None)
                )
                try:
                    expected_path = await async_add_executor_job_and_wait(
                        hass, _safe_file_path, hass.config.config_dir, backup["path"]
                    )
                    path_matches = (
                        isinstance(runtime_path, str)
                        and await async_add_executor_job_and_wait(
                            hass, _resolved_paths_equal, runtime_path, expected_path
                        )
                    )
                except MigrationFileError as err:
                    path_matches = False
                    reason = str(err)
                if not path_matches and reason is None:
                    reason = "dashboard_runtime_identity_changed"
                elif expected_mode == "storage" and (
                    not hasattr(dashboard, "_data")
                    or not hasattr(dashboard, "_store")
                    or not callable(getattr(dashboard, "_config_updated", None))
                ):
                    reason = "dashboard_runtime_restore_unavailable"
                elif not callable(getattr(dashboard, "async_load", None)):
                    reason = "dashboard_runtime_restore_unavailable"
            if reason is not None:
                unavailable_dashboard_results.append({
                    "path": str(backup["path"]),
                    "reason": reason,
                })
                continue
            runtime_dashboards.append((backup, dashboard))

        unavailable_dashboard_paths = {
            item["path"] for item in unavailable_dashboard_results
        }
        restorable_file_backups = [
            backup for backup in file_backups
            if backup["path"] not in unavailable_dashboard_paths
            and backup["path"] not in persisted_missing_dashboard_paths
        ]

        # Older transactions did not persist migrated YAML text. Reconstruct it
        # from the transaction's entity mappings only when the exact migrated
        # SHA-256 proves the reconstruction is byte-for-byte identical.
        mappings = transaction.get("mappings", [])
        rollback_mappings = mappings
        manual_source_mappings: list[dict[str, Any]] = []
        if keep_current_source:
            rollback_mappings = []
            source_snapshots = metadata.get("source_capability_snapshots", {})
            if not isinstance(source_snapshots, dict):
                source_snapshots = {}
            for mapping in mappings if isinstance(mappings, list) else []:
                if not isinstance(mapping, dict):
                    continue
                original_entity_id = mapping.get("original_entity_id")
                sdm_entity_id = mapping.get("sdm_entity_id")
                current_source = (
                    current_source_inventory.get(sdm_entity_id)
                    if isinstance(sdm_entity_id, str)
                    and isinstance(current_source_inventory, dict)
                    else None
                )
                original_snapshot = (
                    source_snapshots.get(original_entity_id)
                    if isinstance(original_entity_id, str)
                    else None
                )
                current_snapshot = (
                    current_source.get("snapshot")
                    if isinstance(current_source, dict)
                    else None
                )
                required = source_entity_capabilities(original_snapshot)
                compatibility = assess_current_source_compatibility(
                    original_snapshot,
                    current_snapshot,
                    required_capabilities=required,
                )
                current_entity_id = (
                    current_source.get("entity_id")
                    if isinstance(current_source, dict)
                    else None
                )
                if (
                    compatibility.get("status") == "compatible"
                    and isinstance(current_entity_id, str)
                    and current_entity_id
                ):
                    rollback_mappings.append({
                        "original_entity_id": original_entity_id,
                        "sdm_entity_id": sdm_entity_id,
                        "restore_entity_id": current_entity_id,
                    })
                else:
                    manual_source_mappings.append({
                        "original_entity_id": original_entity_id,
                        "sdm_entity_id": sdm_entity_id,
                        "current_source_entity_id": current_entity_id,
                        "reason": compatibility.get(
                            "reason",
                            "rollback_current_source_manual_review_required",
                        ),
                        "missing_capabilities": compatibility.get(
                            "missing_capabilities", []
                        ),
                    })
        for backup in file_backups:
            if backup.get("kind", "yaml_file") != "yaml_file" or isinstance(backup.get("migrated_text"), str):
                continue
            candidate = backup["original_text"]
            if isinstance(mappings, list):
                for mapping in mappings:
                    if not isinstance(mapping, dict):
                        continue
                    source = mapping.get("original_entity_id")
                    target = mapping.get("sdm_entity_id")
                    if isinstance(source, str) and source and isinstance(target, str) and target:
                        candidate = candidate.replace(source, target)
            if _sha256(candidate.encode("utf-8")) == backup["migrated_sha256"]:
                backup["migrated_text"] = candidate

        async def _persist_rollback_progress(phase: str) -> None:
            """Durably record verified component outcomes before moving on."""
            result["success"] = False
            result["phase"] = phase
            result["reason"] = "rollback_in_progress"
            result["partial"] = bool(
                result.get("restored_files")
                or result.get("already_original")
                or result.get("already_restored")
                or result.get("groups_restored")
                or result.get("dashboard_runtime_restored")
            )
            result["component_results"] = _rollback_component_results(
                backups, result
            )
            nonlocal transaction
            transaction = await storage.async_update_recovery_transaction(
                transaction_id,
                rollback_verification=result,
                error={"reason": "rollback_in_progress", "phase": phase},
            )

        # A previous attempt may already have restored independent files. If a
        # group still fails preflight, report that remaining conflict instead
        # of returning the same partial result indefinitely.
        if group_failures and any(
            isinstance(item, dict)
            and item.get("status") in {"restored", "already_original", "already_restored"}
            for item in previous_file_results
        ):
            # Preserve the last durable file outcomes when a remaining group
            # conflict prevents retry from reaching the normal file loop.
            for item in previous_file_results:
                if not isinstance(item, dict):
                    continue
                result["file_results"].append(item)
                path = item.get("path")
                status = item.get("status")
                if isinstance(path, str):
                    if status == "restored":
                        result["restored_files"].append(path)
                    elif status == "already_original":
                        result["already_original"].append(path)
                    elif status == "already_restored":
                        result["already_restored"].append(path)
                    elif status == "failed":
                        result["failed_files"].append({
                            "path": path,
                            "reason": item.get("reason", "rollback_failed"),
                        })
            if isinstance(previous_rollback, dict):
                result["group_results"] = list(
                    previous_rollback.get("group_results", [])
                )
                result["dashboard_runtime_results"] = list(
                    previous_rollback.get("dashboard_runtime_results", [])
                )
                result["groups_restored"] = previous_rollback.get(
                    "groups_restored", 0
                )
                result["dashboard_runtime_restored"] = previous_rollback.get(
                    "dashboard_runtime_restored", 0
                )
            raise MigrationFileError(group_failures[0]["reason"])

        if unavailable_dashboard_results:
            result["failed_files"].extend(
                {"path": item["path"], "reason": item["reason"]}
                for item in unavailable_dashboard_results
            )
            result["file_results"].extend(
                {
                    "path": item["path"],
                    # The file was deliberately left untouched because SDM
                    # could not prove that the matching Lovelace runtime was
                    # safe to synchronize. This is a runtime preflight failure,
                    # not a failed physical-file restore.
                    "status": "not_run",
                    "reason": item["reason"],
                }
                for item in unavailable_dashboard_results
            )
            result["dashboard_runtime_results"] = [
                {
                    "path": item["path"],
                    "status": "failed",
                    "reason": item["reason"],
                }
                for item in unavailable_dashboard_results
            ]
            await _persist_rollback_progress("dashboard_preflight")

        # Treat each file write and its durable journal update as one
        # cancellation-shielded unit. HA may cancel integration tasks during
        # final process shutdown; do not let cancellation land between an
        # atomic .storage/YAML restore and recording its verified outcome.
        for backup in restorable_file_backups:
            async def _restore_and_journal_file(
                current_backup: dict[str, Any] = backup,
            ) -> None:
                single_result = await async_add_executor_job_and_wait(
                    hass,
                    restore_yaml_backups,
                    hass.config.config_dir,
                    [current_backup],
                    revert_added_sdm_references,
                    rollback_mappings if isinstance(rollback_mappings, list) else [],
                    [*previous_file_results, *result["file_results"]],
                    restore_preexisting_sdm_references,
                    keep_current_source,
                    current_source_inventory or {},
                    metadata.get("source_capability_snapshots", {}),
                    manual_source_mappings,
                )
                for key in (
                    "restored_files",
                    "already_original",
                    "already_restored",
                    "merged_files",
                    "failed_files",
                    "file_results",
                ):
                    result[key].extend(single_result.get(key, []))
                await _persist_rollback_progress("files")

            await async_wait_for_completion(_restore_and_journal_file())

        result["group_results"].extend(skipped_missing_groups)
        for failure in group_failures:
            result["group_results"].append({**failure, "status": "failed"})
            result["failed_files"].append(failure)
        if group_failures:
            await _persist_rollback_progress("groups_preflight")

        transaction_metadata = transaction.get("metadata")
        reload_automations = (
            isinstance(transaction_metadata, dict)
            and transaction_metadata.get("reload_automations") is True
        ) or any(
            PurePosixPath(backup["path"]).name == "automations.yaml"
            for backup in file_backups
        )
        groups_restored = 0
        for (
            backup,
            group_entry,
            _original_options,
            merged_options,
            expected_current_hash,
            group_manual_items,
        ) in runtime_groups:
            async def _restore_and_journal_group(
                current_entry: Any = group_entry,
                current_options: dict[str, Any] = merged_options,
                expected_hash: str = expected_current_hash,
                manual_items: list[dict[str, Any]] = group_manual_items,
            ) -> None:
                nonlocal groups_restored
                group_label = f"group:{current_entry.entry_id}"
                try:
                    current_text = json.dumps(
                        dict(current_entry.options), sort_keys=True,
                        separators=(",", ":"), ensure_ascii=False,
                    )
                    if _sha256(current_text.encode("utf-8")) != expected_hash:
                        raise MigrationFileError("group_changed_during_rollback")
                    target_text = json.dumps(
                        current_options, sort_keys=True,
                        separators=(",", ":"), ensure_ascii=False,
                    )
                    if current_text != target_text:
                        hass.config_entries.async_update_entry(
                            current_entry, options=current_options
                        )
                    verified_text = json.dumps(
                        dict(current_entry.options), sort_keys=True,
                        separators=(",", ":"), ensure_ascii=False,
                    )
                    if verified_text != target_text:
                        raise MigrationFileError("group_rollback_verification_failed")

                    # Keep the options update, scoped reload, verification and
                    # journal write together if HA cancels tasks during shutdown.
                    reloaded = await _async_timed_step(
                        "group_runtime_rollback_reload",
                        hass.config_entries.async_reload(current_entry.entry_id),
                        config_entry_id=current_entry.entry_id,
                    )
                    if (
                        not reloaded
                        or current_entry.state is not ConfigEntryState.LOADED
                    ):
                        raise MigrationFileError(
                            "group_reload_rollback_verification_failed"
                        )
                    result["group_results"].append({
                        "path": group_label,
                        "status": "partial" if manual_items else "restored",
                        **(
                            {
                                "reason": "rollback_manual_review_required",
                                "reference_results": manual_items,
                            }
                            if manual_items else {}
                        ),
                    })
                    if manual_items:
                        result["failed_files"].append({
                            "path": group_label,
                            "reason": "rollback_manual_review_required",
                            "details": {"manual_review_items": manual_items},
                        })
                    groups_restored += 1
                    result["groups_restored"] = groups_restored
                    await _persist_rollback_progress("groups")
                except MigrationFileError as err:
                    # A concurrent edit after preflight is a transaction race,
                    # not an ordinary independent component failure.
                    if str(err) == "group_changed_during_rollback":
                        raise
                    reason = str(err)
                    result["group_results"].append({
                        "path": group_label,
                        "status": "failed",
                        "reason": reason,
                    })
                    result["failed_files"].append({
                        "path": group_label,
                        "reason": reason,
                    })
                    await _persist_rollback_progress("groups")

            await async_wait_for_completion(_restore_and_journal_group())

        result["groups_restored"] = groups_restored

        if result.get("failed_files"):
            result["success"] = False
            result["partial"] = bool(
                result.get("restored_files")
                or result.get("already_original")
                or result.get("already_restored")
                or groups_restored
            )

        # Keep the in-memory Lovelace object aligned with the restored storage
        # file. A Home Assistant restart is not triggered by SDM.
        runtime_restored = 0
        runtime_restore_failures: list[dict[str, str]] = []
        for backup, dashboard in runtime_dashboards:
            async def _restore_and_journal_dashboard_runtime(
                current_backup: dict[str, Any] = backup,
                current_dashboard: Any = dashboard,
            ) -> None:
                nonlocal runtime_restored
                try:
                    if current_backup["kind"] == "dashboard_storage":
                        restored_raw, _ = await async_add_executor_job_and_wait(
                            hass,
                            _read_safe_snapshot,
                            hass.config.config_dir,
                            current_backup["path"],
                        )
                        envelope = json.loads(restored_raw.decode("utf-8"))
                        restored_config = envelope.get("data", {}).get("config")
                        _invalidate_dashboard_store_cache(current_dashboard._store)
                        current_dashboard._data = {"config": restored_config}
                        current_dashboard._json_config = None
                        current_dashboard._config_updated()
                        if await current_dashboard.async_load(False) != restored_config:
                            raise MigrationFileError(
                                "dashboard_storage_runtime_restore_failed"
                            )
                    else:
                        await current_dashboard.async_load(True)
                    runtime_restored += 1
                    result.setdefault("dashboard_runtime_results", []).append({
                        "path": str(current_backup["path"]),
                        "status": "restored",
                    })
                except Exception as err:
                    failure = {
                        "path": str(current_backup["path"]),
                        "reason": (
                            str(err)
                            if isinstance(err, MigrationFileError)
                            else "dashboard_runtime_restore_failed"
                        ),
                    }
                    runtime_restore_failures.append(failure)
                    result.setdefault("dashboard_runtime_results", []).append({
                        **failure,
                        "status": "failed",
                    })
                result["dashboard_runtime_restored"] = runtime_restored
                await _persist_rollback_progress("dashboard_runtime")

            await async_wait_for_completion(
                _restore_and_journal_dashboard_runtime()
            )

        result["dashboard_runtime_restored"] = runtime_restored
        if runtime_restore_failures:
            result.setdefault("failed_files", []).extend(
                {
                    "path": item["path"],
                    "reason": item["reason"],
                }
                for item in runtime_restore_failures
            )
            # Keep runtime synchronization outcomes separate from on-disk
            # file outcomes; retries use file_results to validate file hashes.
            result["success"] = False
            result["partial"] = bool(
                result.get("restored_files")
                or result.get("already_original")
                or result.get("already_restored")
                or runtime_restored
            )

        # Reload automations only after every file, group and dashboard runtime
        # object has been restored and verified. This keeps rollback ordering
        # aligned with the apply transaction and avoids exposing a mixed state.
        if reload_automations and result.get("failed_files"):
            # Never reload a mixed automation state while any independent
            # rollback component is still unresolved. A retry will reload only
            # after every file, group and dashboard runtime has been verified.
            automations_reloaded = False
            result["automation_runtime_results"] = [{
                "component": "automation_runtime",
                "status": "not_run",
                "reason": "rollback_components_pending",
            }]
        else:
            try:
                automations_reloaded = await _async_reload_automations_if_needed(
                    hass, reload_automations
                )
            except Exception as err:
                if reload_automations:
                    result["automation_runtime_results"] = [{
                        "component": "automation_runtime",
                        "status": "failed",
                        "reason": (
                            str(err)
                            if isinstance(err, MigrationFileError)
                            else "automation_runtime_reload_failed"
                        ),
                    }]
                raise
            if reload_automations:
                result["automation_runtime_results"] = [{
                    "component": "automation_runtime",
                    "status": "restored" if automations_reloaded else "not_run",
                    "reason": None,
                }]
        result["automations_reloaded"] = automations_reloaded
        result["success"] = not bool(result.get("failed_files"))
        # Progress journaling marks partial=True while some components have
        # been restored but others are still pending. Once every component
        # succeeds, clear that progress marker before the terminal status is
        # persisted; otherwise a successful rollback remains misclassified.
        result["partial"] = bool(
            skipped_missing_groups
            or (
                not result["success"]
                and (
                    result.get("restored_files")
                    or result.get("already_original")
                    or result.get("already_restored")
                    or result.get("groups_restored")
                    or result.get("dashboard_runtime_restored")
                )
            )
        )
        result["component_results"] = _rollback_component_results(
            backups, result
        )

        # A partial restore is useful recovery progress, but it is never a
        # completed rollback. Keep its last phase and the per-component
        # outcomes visible so the UI can identify exactly what still failed.
        if result.get("success") is not True:
            result["reason"] = "rollback_partial_restore"
            await storage.async_update_recovery_transaction(
                transaction_id,
                rollback_verification=result,
                error="rollback_partial_restore",
            )
            return storage.get_recovery_transaction(transaction_id) or transaction

        result.pop("phase", None)
        result.pop("reason", None)
        return await storage.async_update_recovery_transaction(
            transaction_id,
            status="rolled_back",
            rollback_verification=result,
            error=None,
        )
    except BaseException as err:
        error_record = {"reason": str(err)}
        if isinstance(err, MigrationFileError) and err.details:
            error_record["details"] = err.details
        # Preserve component-level progress when a later runtime verification
        # detects a concurrent edit. Replacing the verification record with
        # only the exception would lose proof that independent files were
        # already restored, making the next retry unable to distinguish
        # completed work from work that still needs to run.
        rollback_verification = (
            dict(result)
            if isinstance(locals().get("result"), dict)
            else {}
        )
        rollback_verification.update({
            "success": False,
            "reason": str(err),
        })
        if isinstance(locals().get("backups"), list):
            rollback_verification["component_results"] = _rollback_component_results(
                backups, rollback_verification
            )
        if isinstance(err, MigrationFileError) and err.details:
            rollback_verification["conflict"] = err.details
        # Persist interruption state even when HA sends repeated shutdown
        # cancellations; otherwise an unrecorded component may look complete.
        await async_wait_for_completion(
            storage.async_update_recovery_transaction(
                transaction_id,
                error=error_record,
                rollback_verification=rollback_verification,
            )
        )
        raise

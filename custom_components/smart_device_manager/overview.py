"""Gegevens voor het beheerpaneel (alleen lezen)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
import hashlib
import logging
import time
from typing import Any

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .const import (
    CONF_EVENT_MAP,
    CONF_EVENT_TYPES,
    CONF_LOGICAL_TYPE,
    CONF_LOGICAL_DEVICE_PARENT_ID,
    CONF_LOGICAL_DEVICE_ORIGIN_ID,
    CONF_LOGICAL_DEVICE_ORIGIN_SOURCE_ID,
    CONF_PARTIAL_MIGRATION_DEVICE,
    CONF_SOURCE_ENTITY_HIDDEN_ID,
    CONF_SOURCE_FALLBACK,
    CONF_SOURCE_PRIMARY,
    CONF_SOURCE_REPLACEMENT_HISTORY,
    CONF_SOURCE_SUSPENDED,
    CONF_CAPABILITY_REMOVED,
    DOMAIN,
    LOGICAL_TYPES,
    SUBENTRY_LOGICAL_DEVICE,
    VERSION,
    WS_API_CONTRACT_VERSION,
)
from .coordinator import SDMConfigEntry
from .adapters.home_assistant.capabilities import build_device_capability_snapshot
from .dashboards import async_inventory_dashboards
from .usage import TextIndex, async_create_text_index, button_usage, entity_usage
from .core.replacement_detection import find_replacement_candidates
from .core.storage_recovery import _is_terminal_rollback

from .core.runtime_usage import (
    _MAX_DASHBOARD_RUNTIME_LOOKUPS,
    _MAX_YAML_RUNTIME_LOOKUPS,
    _classify_dashboard_entity_runtime_usage as _core_classify_dashboard_entity_runtime_usage,
    _classify_yaml_device_runtime_usage as _core_classify_yaml_device_runtime_usage,
    _classify_yaml_entity_runtime_usage as _core_classify_yaml_entity_runtime_usage,
    _discover_runtime_device_usage,
    _discover_runtime_entity_usage,
)
from .core.startup import (
    startup_grace_remaining_seconds,
    startup_sources_initializing,
)
from .core.config_discovery import async_discover_yaml_files
from .core.group_discovery import discover_ui_group_helpers
from .core.group_compatibility import assess_ui_group_compatibility
from .core.migration import build_yaml_migration_plan, add_dashboard_migration_safety
from .core.yaml_include_discovery import async_discover_yaml_include_graph
from .core.yaml_reference_discovery import (
    async_discover_blueprint_references,
    async_discover_yaml_entity_references,
)


_LOGGER = logging.getLogger(__name__)


async def _timed_overview_call(awaitable: Any) -> tuple[Any, float]:
    """Meet één onafhankelijke overview-voorbereidingsstap."""
    started = time.perf_counter()
    result = await awaitable
    return result, round((time.perf_counter() - started) * 1000, 1)


async def _load_yaml_discovery(
    hass: HomeAssistant,
    yaml_include_graph: dict[str, Any],
    yaml_directory_scan: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any], dict[str, float]]:
    """Voer gedeelde YAML/blueprint-analyse sequentieel uit met één parse-cache."""
    started = time.perf_counter()
    yaml_entity_references = await async_discover_yaml_entity_references(
        hass, yaml_include_graph
    )
    yaml_reference_analysis_ms = round((time.perf_counter() - started) * 1000, 1)

    started = time.perf_counter()
    blueprint_references = await async_discover_blueprint_references(
        hass, yaml_directory_scan, yaml_include_graph
    )
    blueprint_analysis_ms = round((time.perf_counter() - started) * 1000, 1)

    # De AST-cache is request-lokaal en mag nooit naar de frontend lekken.
    for internal_key in (
        "_parsed_documents",
        "_parsed_document_sizes",
        "_document_errors",
    ):
        yaml_include_graph.pop(internal_key, None)

    return (
        yaml_entity_references,
        blueprint_references,
        {
            "yaml_reference_analysis_ms": yaml_reference_analysis_ms,
            "blueprint_analysis_ms": blueprint_analysis_ms,
        },
    )


async def _load_discovery_and_dashboards(
    hass: HomeAssistant,
    yaml_include_graph: dict[str, Any],
    yaml_directory_scan: dict[str, Any],
    wanted_entity_ids: set[str],
    *,
    refresh_dashboard_yaml: bool = False,
) -> tuple[
    tuple[dict[str, Any], dict[str, Any], dict[str, float]],
    tuple[tuple[dict[str, list[dict[str, Any]]], dict[str, Any], dict[str, Any]], float],
]:
    """Laad onafhankelijke dashboard- en YAML-inventarisaties gelijktijdig."""
    yaml_result, dashboard_result = await asyncio.gather(
        _timed_overview_call(
            _load_yaml_discovery(hass, yaml_include_graph, yaml_directory_scan)
        ),
        _timed_overview_call(
            async_inventory_dashboards(
                hass, wanted_entity_ids, refresh_yaml=True
            )
            if refresh_dashboard_yaml
            else async_inventory_dashboards(hass, wanted_entity_ids)
        ),
    )
    return yaml_result[0], dashboard_result


async def _load_overview_inputs(
    hass: HomeAssistant, *, include_discovery: bool
) -> tuple[TextIndex, dict[str, Any], dict[str, Any], dict[str, float]]:
    """Laad onafhankelijke configuratiebronnen parallel voor één request."""
    if include_discovery:
        (
            (text_index, text_index_ms),
            (yaml_include_graph, yaml_include_graph_ms),
            (yaml_directory_scan, yaml_directory_scan_ms),
        ) = await asyncio.gather(
            _timed_overview_call(async_create_text_index(hass)),
            _timed_overview_call(async_discover_yaml_include_graph(hass)),
            _timed_overview_call(async_discover_yaml_files(hass)),
        )
        return (
            text_index,
            yaml_include_graph,
            yaml_directory_scan,
            {
                "text_index_ms": text_index_ms,
                "yaml_include_graph_ms": yaml_include_graph_ms,
                "yaml_directory_scan_ms": yaml_directory_scan_ms,
            },
        )

    text_index, text_index_ms = await _timed_overview_call(
        async_create_text_index(hass)
    )
    return (
        text_index,
        {"scan_status": "not_loaded", "reachable_files": []},
        {"scan_status": "not_loaded", "files": []},
        {"text_index_ms": text_index_ms},
    )


def _classify_yaml_device_runtime_usage(
    hass: HomeAssistant, discovery: dict[str, Any]
) -> None:
    """Preserve overview-level test hooks while delegating classification."""
    _core_classify_yaml_device_runtime_usage(
        hass,
        discovery,
        lookup=_discover_runtime_device_usage,
        max_lookups=_MAX_YAML_RUNTIME_LOOKUPS,
    )


def _classify_yaml_entity_runtime_usage(
    hass: HomeAssistant, discovery: dict[str, Any]
) -> None:
    """Preserve overview-level test hooks while delegating classification."""
    _core_classify_yaml_entity_runtime_usage(
        hass,
        discovery,
        lookup=_discover_runtime_entity_usage,
        max_lookups=_MAX_YAML_RUNTIME_LOOKUPS,
    )


def _classify_dashboard_entity_runtime_usage(
    hass: HomeAssistant, discovery: dict[str, Any]
) -> None:
    """Preserve overview-level test hooks while delegating classification."""
    _core_classify_dashboard_entity_runtime_usage(
        hass,
        discovery,
        lookup=_discover_runtime_entity_usage,
        max_lookups=_MAX_DASHBOARD_RUNTIME_LOOKUPS,
    )


def _norm_usage(raw: dict[str, Any]) -> dict[str, Any]:
    """Zet het Nederlandse resultaat van usage.py om naar een neutraal formaat."""
    return {
        "total": raw["totaal"],
        "items": {
            kind: [
                {
                    "entity_id": i["entity_id"],
                    "name": i["name"],
                    "edit": i.get("openen"),
                    "in_template": i.get("in_template", False),
                }
                for i in items
            ]
            for kind, items in raw["gebruikt_in"].items()
        },
    }




def _recovery_transactions_for_overview(storage: Any, limit: int = 20) -> list[dict[str, Any]]:
    """Keep recovery work visible and explain rollback dependencies efficiently."""
    transactions = storage.list_recovery_transactions()
    active_statuses = {"backed_up", "applying", "verified", "rollback_pending"}

    # Index newer active transactions by affected path. The previous nested
    # scan compared every transaction with every newer transaction (O(n²)),
    # which made opening the logbook slower as recovery history accumulated.
    newer_by_scope: dict[str, list[int]] = {}
    mapping_ids: list[set[str]] = []
    rollback_reference_ids: list[set[tuple[str, str]] | None] = []
    scope_values: list[set[str]] = []
    for transaction in transactions:
        mappings = transaction.get("mappings", [])
        mapping_ids.append({
            entity_id
            for mapping in mappings
            if isinstance(mapping, dict)
            for entity_id in (
                mapping.get("original_entity_id"),
                mapping.get("sdm_entity_id"),
            )
            if isinstance(entity_id, str) and entity_id
        } if isinstance(mappings, list) else set())
        metadata = transaction.get("metadata", {})
        raw_reference_ids = (
            metadata.get("rollback_reference_keys")
            if isinstance(metadata, dict)
            else None
        )
        reference_ids: set[tuple[str, str]] | None = None
        if (
            isinstance(raw_reference_ids, list)
            and all(
                isinstance(item, dict)
                and isinstance(item.get("reference_type"), str)
                and bool(item.get("reference_type"))
                and isinstance(item.get("source_id"), str)
                and bool(item.get("source_id"))
                and isinstance(item.get("target_id"), str)
                and bool(item.get("target_id"))
                for item in raw_reference_ids
            )
        ):
            reference_ids = {
                (item["reference_type"], entity_id)
                for item in raw_reference_ids
                for entity_id in (item["source_id"], item["target_id"])
            }
        elif not isinstance(raw_reference_ids, list):
            # Older transactions already persist per-reference rollback
            # manifests on their backup items. Reuse those immutable records
            # to avoid keeping unrelated automations blocked by a shared file.
            items = transaction.get("items")
            if isinstance(items, list) and items:
                recovered_ids: set[tuple[str, str]] = set()
                manifest_complete = True
                for item in items:
                    if not isinstance(item, dict):
                        manifest_complete = False
                        break
                    kind = item.get("kind", "yaml_file")
                    if kind == "logical_device_snapshot":
                        continue
                    references = item.get("rollback_references")
                    preexisting = item.get("preexisting_sdm_references", [])
                    if not isinstance(references, list) or not isinstance(preexisting, list):
                        manifest_complete = False
                        break
                    for reference in references:
                        if not isinstance(reference, dict):
                            manifest_complete = False
                            break
                        reference_type = reference.get(
                            "reference_type",
                            "entity_id",
                        )
                        source_id = (
                            reference.get("source_entity_id")
                            or reference.get("original_entity_id")
                            or reference.get("entity_id")
                        )
                        target_id = reference.get("target_entity_id")
                        if not all(
                            isinstance(value, str) and value
                            for value in (reference_type, source_id, target_id)
                        ):
                            manifest_complete = False
                            break
                        recovered_ids.add((reference_type, source_id))
                        recovered_ids.add((reference_type, target_id))
                    if not manifest_complete:
                        break
                    for reference in preexisting:
                        if not isinstance(reference, dict):
                            manifest_complete = False
                            break
                        reference_type = reference.get("reference_type")
                        source_id = reference.get("restore_entity_id")
                        target_id = (
                            reference.get("target_entity_id")
                            or reference.get("entity_id")
                        )
                        if not all(
                            isinstance(value, str) and value
                            for value in (reference_type, source_id, target_id)
                        ):
                            manifest_complete = False
                            break
                        recovered_ids.add((reference_type, source_id))
                        recovered_ids.add((reference_type, target_id))
                    if not manifest_complete:
                        break
                if manifest_complete:
                    # Entity mappings remain useful for legacy logical-device
                    # snapshots and are already part of the immutable record.
                    for mapping in mappings if isinstance(mappings, list) else []:
                        if not isinstance(mapping, dict):
                            continue
                        source_id = mapping.get("original_entity_id")
                        target_id = mapping.get("sdm_entity_id")
                        if (
                            isinstance(source_id, str) and source_id
                            and isinstance(target_id, str) and target_id
                        ):
                            recovered_ids.add(("entity_id", source_id))
                            recovered_ids.add(("entity_id", target_id))
                    reference_ids = recovered_ids
        rollback_reference_ids.append(reference_ids)
        scope = transaction.get("scope", [])
        scope_values.append({
            value for value in scope if isinstance(value, str)
        } if isinstance(scope, list) else set())

    for index, transaction in enumerate(transactions):
        candidate_indexes = {
            newer_index
            for path in scope_values[index]
            for newer_index in newer_by_scope.get(path, [])
        }
        blockers = []
        current_mappings = mapping_ids[index]
        for newer_index in sorted(candidate_indexes):
            newer = transactions[newer_index]
            if newer.get("status") not in active_statuses and (
                newer.get("status") != "rolled_back"
                or _is_terminal_rollback(newer)
            ):
                continue
            newer_mappings = mapping_ids[newer_index]
            current_references = rollback_reference_ids[index]
            newer_references = rollback_reference_ids[newer_index]
            # New transactions persist typed source/target identities for every
            # changed reference, including device_id and entity_registry_id.
            # A shared source or target ID of the same reference type is a real
            # dependency; an unrelated reference in the same file is not.
            # Legacy records retain the conservative fallback.
            if current_references is not None and newer_references is not None:
                if not current_references.intersection(newer_references):
                    continue
            elif (
                current_mappings
                and newer_mappings
                and not current_mappings.intersection(newer_mappings)
            ):
                continue
            metadata = newer.get("metadata", {})
            blockers.append(
                metadata.get("logical_device_name")
                if isinstance(metadata, dict) and metadata.get("logical_device_name")
                else "nieuwere migratie"
            )
        transaction["rollback_blocked_by_later"] = bool(blockers)
        transaction["rollback_blocked_by"] = blockers

        rollback_verification = transaction.get("rollback_verification")
        has_explicit_incomplete_rollback = (
            transaction.get("status") == "rolled_back"
            and isinstance(rollback_verification, dict)
            and not _is_terminal_rollback(transaction)
        )
        is_active = (
            transaction.get("status") in active_statuses
            or has_explicit_incomplete_rollback
        )
        if is_active:
            for path in scope_values[index]:
                newer_by_scope.setdefault(path, []).append(index)

    recent = transactions[:limit]
    recent_ids = {item.get("id") for item in recent if isinstance(item, dict)}
    recovery_required = [
        item for item in transactions
        if isinstance(item, dict)
        and (
            item.get("status") in active_statuses
            or (
                item.get("status") == "rolled_back"
                and isinstance(item.get("rollback_verification"), dict)
                and not _is_terminal_rollback(item)
            )
        )
        and item.get("id") not in recent_ids
    ]
    return recent + recovery_required



def migration_recovery_for_panel(storage: Any) -> list[dict[str, Any]]:
    """Return safe transaction metadata with current rollback-order blockers."""
    transactions = _recovery_transactions_for_overview(storage)
    return [
        {
            "id": item["id"],
            "status": item.get("status"),
            # The backend is the single authority for terminal rollback state.
            # The frontend uses this explicit value in both device cards and
            # the recovery center instead of independently reinterpreting it.
            "rollback_terminal": _is_terminal_rollback(item),
            "rollback_blocked_by_later": item.get("rollback_blocked_by_later") is True,
            "rollback_in_progress": (
                getattr(storage, "rollback_in_progress", {}).get(item["id"], 0) > 0
                if isinstance(getattr(storage, "rollback_in_progress", {}), dict)
                else item["id"] in getattr(storage, "rollback_in_progress", set())
            ),
            "logical_device_id": (
                item.get("metadata", {}).get("logical_device_id")
                if isinstance(item.get("metadata"), dict)
                else None
            ),
            "logical_device_name": (
                item.get("metadata", {}).get("logical_device_name")
                if isinstance(item.get("metadata"), dict)
                else None
            ),
            "metadata": {
                key: item.get("metadata", {}).get(key)
                for key in (
                    "preexisting_sdm_reference_count",
                    "restore_preexisting_sdm_references",
                )
                if isinstance(item.get("metadata"), dict)
                and key in item.get("metadata", {})
            },
            "created_at": item.get("created_at"),
            "scope": [
                path for path in item.get("scope", [])
                if isinstance(path, str)
            ] if isinstance(item.get("scope"), list) else [],
            "mappings": [
                {
                    "original_entity_id": mapping["original_entity_id"],
                    "sdm_entity_id": mapping["sdm_entity_id"],
                }
                for mapping in (
                    item.get("mappings", [])
                    if isinstance(item.get("mappings"), list)
                    else []
                )
                if isinstance(mapping, dict)
                and isinstance(mapping.get("original_entity_id"), str)
                and isinstance(mapping.get("sdm_entity_id"), str)
            ],
            "backup_count": (
                len(item.get("backup_ids", []))
                if isinstance(item.get("backup_ids"), list)
                else 0
            ),
            "recovery_artifacts_deleted": (
                isinstance(item.get("metadata"), dict)
                and item["metadata"].get("recovery_artifacts_deleted") is True
            ),
            "error": (
                item.get("error")
                if isinstance(item.get("error"), str)
                else item["error"].get("reason")
                if isinstance(item.get("error"), dict)
                else None
            ),
            "rollback_verification": (
                {
                    "success": item["rollback_verification"].get("success") is True,
                    "partial": item["rollback_verification"].get("partial") is True,
                    **(
                        {"reason": item["rollback_verification"]["reason"]}
                        if isinstance(item["rollback_verification"].get("reason"), str)
                        else {}
                    ),
                    **(
                        {"conflict": {
                            key: value
                            for key, value in item["rollback_verification"]["conflict"].items()
                            if key in {
                                "path", "original_sha256",
                                "expected_migrated_sha256", "current_sha256",
                                "current_matches_original",
                            }
                            and isinstance(value, (str, bool))
                        }}
                        if isinstance(item["rollback_verification"].get("conflict"), dict)
                        else {}
                    ),
                    "failed_files": [
                        {
                            "path": failure["path"],
                            "reason": failure.get("reason"),
                            **(
                                {"details": {
                                    "failed_references": failure["details"].get("failed_references", []),
                                    "restored_reference_ids": failure["details"].get("restored_reference_ids", []),
                                }}
                                if isinstance(failure.get("details"), dict)
                                else {}
                            ),
                        }
                        for failure in item["rollback_verification"].get("failed_files", [])
                        if isinstance(failure, dict)
                        and isinstance(failure.get("path"), str)
                    ],
                    "component_results": [
                        {
                            key: result[key]
                            for key in ("component", "path", "status", "raw_status", "reason")
                            if key in result
                            and (
                                isinstance(result[key], (str, bool))
                                or result[key] is None
                            )
                        }
                        for result in item["rollback_verification"].get("component_results", [])
                        if isinstance(result, dict)
                    ],
                    **{
                        collection_name: [
                            {
                                key: result[key]
                                for key in ("component", "path", "status", "raw_status", "reason")
                                if key in result
                                and (
                                    isinstance(result[key], (str, bool))
                                    or result[key] is None
                                )
                            }
                            for result in item["rollback_verification"].get(collection_name, [])
                            if isinstance(result, dict)
                        ]
                        for collection_name in (
                            "group_results",
                            "dashboard_runtime_results",
                            "automation_runtime_results",
                        )
                    },
                    "file_results": [
                        {
                            "path": result["path"],
                            "status": result.get("status"),
                            **(
                                {"reason": result["reason"]}
                                if isinstance(result.get("reason"), str)
                                else {}
                            ),
                            **(
                                {"details": {
                                    "failed_references": result["details"].get("failed_references", []),
                                    "restored_reference_ids": result["details"].get("restored_reference_ids", []),
                                }}
                                if isinstance(result.get("details"), dict)
                                else {}
                            ),
                            "reference_results": [
                                {
                                    key: reference[key]
                                    for key in (
                                        "item_id",
                                        "automation_id",
                                        "automation_name",
                                        "field",
                                        "entity_id",
                                        "target_entity_id",
                                        "restore_entity_id",
                                        "preexisting",
                                        "reference_type",
                                        "status",
                                        "reason",
                                    )
                                    if key in reference
                                    and (
                                        isinstance(reference[key], (str, bool))
                                        or reference[key] is None
                                    )
                                }
                                for reference in result.get("reference_results", [])
                                if isinstance(reference, dict)
                            ],
                        }
                        for result in item["rollback_verification"].get("file_results", [])
                        if isinstance(result, dict)
                        and isinstance(result.get("path"), str)
                    ],
                }
                if isinstance(item.get("rollback_verification"), dict)
                else None
            ),
            "error_details": (
                {
                    key: item["error"]["details"][key]
                    for key in (
                        "path",
                        "original_sha256",
                        "expected_migrated_sha256",
                        "current_sha256",
                        "current_matches_original",
                    )
                    if key in item["error"]["details"]
                }
                if isinstance(item.get("error"), dict)
                and isinstance(item["error"].get("details"), dict)
                else None
            ),
        }
        for item in transactions
    ]


def _classify_yaml_device_references(
    hass: HomeAssistant,
    discovery: dict[str, Any],
    device_registry: Any | None = None,
) -> None:
    """Add registry-membership evidence without exposing device metadata."""
    references = discovery.get("device_references", [])
    statuses = {
        "registered": 0,
        "not_in_registry": 0,
        "lookup_error": 0,
        "lookup_unavailable": 0,
        "not_checked_limit": 0,
    }

    discovery["device_references_classification"] = (
        "current_device_registry_membership_not_runtime_usage_confirmation"
    )

    # Avoid touching the registry when YAML contains no device references.
    if not references:
        discovery["device_registry_lookup_status"] = "not_required"
    else:
        try:
            registry = device_registry if device_registry is not None else dr.async_get(hass)
        except Exception:  # Registry setup/access must never break the overview.
            _LOGGER.warning("Device registry unavailable during YAML reference overview", exc_info=True)
            for reference in references:
                reference["registry_status"] = "lookup_unavailable"
                statuses["lookup_unavailable"] += 1
            discovery["device_registry_lookup_status"] = "unavailable"
        else:
            # YAML often repeats the same device_id across many automations.
            # Resolve each unique ID once while preserving per-reference counts.
            lookup_cache: dict[str, str] = {}
            lookup_attempts = 0
            for reference in references:
                device_id = reference.get("device_id")
                if not isinstance(device_id, str) or not device_id:
                    reference["registry_status"] = "lookup_error"
                    statuses["lookup_error"] += 1
                    continue

                status = lookup_cache.get(device_id)
                if status is None:
                    if lookup_attempts >= _MAX_YAML_RUNTIME_LOOKUPS:
                        reference["registry_status"] = "not_checked_limit"
                        statuses["not_checked_limit"] += 1
                        continue
                    lookup_attempts += 1
                    try:
                        device = registry.async_get(device_id)
                    except Exception:  # A single failed lookup must not stop the scan.
                        _LOGGER.debug("Device registry lookup failed for %s", device_id, exc_info=True)
                        status = "lookup_error"
                    else:
                        status = "registered" if device is not None else "not_in_registry"
                    lookup_cache[device_id] = status

                reference["registry_status"] = status
                statuses[status] += 1

            discovery["device_registry_lookup_status"] = (
                "partial"
                if statuses["lookup_error"] or statuses["not_checked_limit"]
                else "complete"
            )

    discovery.setdefault("summary", {}).update(
        {
            "registered_device_references": statuses["registered"],
            "not_in_registry_device_references": statuses["not_in_registry"],
            "device_registry_lookup_errors": statuses["lookup_error"],
            "device_registry_lookup_unavailable": statuses["lookup_unavailable"],
            "device_registry_lookup_not_checked_limit": statuses["not_checked_limit"],
        }
    )


def _classify_yaml_device_sdm_links(
    discovery: dict[str, Any],
    logical_devices: list[dict[str, Any]],
    zigbee_devices: list[dict[str, Any]],
    entity_registry: Any | None = None,
) -> None:
    """Distinguish physical SDM sources from already-existing SDM device targets."""
    zigbee_by_device_id = {
        item.get("device_id"): item
        for item in zigbee_devices
        if isinstance(item.get("device_id"), str) and item.get("device_id")
    }
    sources_by_device_id: dict[str, list[dict[str, Any]]] = {}
    targets_by_device_id: dict[str, list[dict[str, Any]]] = {}
    registry_entities = getattr(entity_registry, "entities", {})
    for logical in logical_devices:
        for source in logical.get("sources", []):
            device_id = source.get("device_id")
            if not isinstance(device_id, str) or not device_id:
                continue
            sources_by_device_id.setdefault(device_id, []).append(
                {
                    "logical_device_id": logical.get("id"),
                    "logical_name": logical.get("name"),
                    "logical_entity_id": logical.get("entity_id"),
                    "source_entity_id": source.get("id"),
                    "source_kind": source.get("kind"),
                    "source_role": source.get("role"),
                    "source_ignored": source.get("ignored") is True,
                }
            )

        # A logical SDM entity may already be used as a device target in an
        # automation. That target belongs to SDM's own HA device, not to the
        # physical source device ID above, so classify it separately.
        logical_entity_id = logical.get("entity_id")
        entity_entry = (
            registry_entities.get(logical_entity_id)
            if isinstance(logical_entity_id, str) else None
        )
        sdm_device_id = getattr(entity_entry, "device_id", None)
        if (
            entity_entry is not None
            and getattr(entity_entry, "platform", None) == DOMAIN
            and isinstance(sdm_device_id, str)
            and sdm_device_id
        ):
            targets_by_device_id.setdefault(sdm_device_id, []).append({
                "logical_device_id": logical.get("id"),
                "logical_name": logical.get("name"),
                "logical_entity_id": logical_entity_id,
                "target_device_id": sdm_device_id,
            })

    for reference in discovery.get("device_references", []):
        device_id = reference.get("device_id")
        matches = sources_by_device_id.get(device_id, [])
        target_matches = targets_by_device_id.get(device_id, [])
        zigbee_device = zigbee_by_device_id.get(device_id)
        reference["sdm_matches"] = matches
        reference["sdm_target_matches"] = target_matches
        reference["zigbee_device_name"] = (
            zigbee_device.get("name") if zigbee_device else None
        )
        if matches:
            reference["sdm_link_status"] = "linked_to_sdm_source"
        elif target_matches:
            reference["sdm_link_status"] = "linked_to_sdm_target"
        elif zigbee_device:
            reference["sdm_link_status"] = "zigbee_device_not_linked"
        else:
            reference["sdm_link_status"] = "not_identified_as_sdm_zigbee"


def _classify_yaml_entity_registry_sdm_links(
    discovery: dict[str, Any],
    logical_devices: list[dict[str, Any]],
    entity_registry: Any,
) -> None:
    """Classify both source and already-existing SDM entity registry targets."""
    entity_ids_by_registry_id = {
        item.id: item.entity_id
        for item in entity_registry.entities.values()
        if isinstance(getattr(item, "id", None), str)
        and isinstance(getattr(item, "entity_id", None), str)
    }
    sources_by_entity_id: dict[str, list[dict[str, Any]]] = {}
    targets_by_registry_id: dict[str, list[dict[str, Any]]] = {}
    for logical in logical_devices:
        for source in logical.get("sources", []):
            source_entity_id = source.get("id")
            if (
                source.get("kind") != "entity"
                or not isinstance(source_entity_id, str)
                or not source_entity_id
            ):
                continue
            sources_by_entity_id.setdefault(source_entity_id, []).append({
                "logical_device_id": logical.get("id"),
                "logical_name": logical.get("name"),
                "logical_entity_id": logical.get("entity_id"),
                "source_entity_id": source_entity_id,
                "source_device_id": source.get("device_id"),
                "source_ignored": source.get("ignored") is True,
            })

        logical_entity_id = logical.get("entity_id")
        logical_entry = (
            entity_registry.entities.get(logical_entity_id)
            if isinstance(logical_entity_id, str) else None
        )
        registry_id = getattr(logical_entry, "id", None)
        if (
            logical_entry is not None
            and getattr(logical_entry, "platform", None) == DOMAIN
            and isinstance(registry_id, str)
            and registry_id
        ):
            targets_by_registry_id.setdefault(registry_id, []).append({
                "logical_device_id": logical.get("id"),
                "logical_name": logical.get("name"),
                "logical_entity_id": logical_entity_id,
                "target_entity_registry_id": registry_id,
            })

    for reference in discovery.get("entity_registry_references", []):
        registry_id = reference.get("entity_registry_id")
        source_entity_id = entity_ids_by_registry_id.get(registry_id)
        matches = sources_by_entity_id.get(source_entity_id, [])
        target_matches = targets_by_registry_id.get(registry_id, [])
        reference["source_entity_id"] = source_entity_id
        reference["sdm_matches"] = matches
        reference["sdm_target_matches"] = target_matches
        reference["sdm_link_status"] = (
            "linked_to_sdm_source" if matches
            else "linked_to_sdm_target" if target_matches
            else "not_identified_as_sdm_source"
        )


def _classify_yaml_zigbee_entity_references(
    hass: HomeAssistant,
    discovery: dict[str, Any],
    logical_devices: list[dict[str, Any]],
    zigbee_devices: list[dict[str, Any]],
    entity_registry: Any | None = None,
) -> None:
    """Find YAML entity references belonging to known Zigbee devices."""
    zigbee_by_device_id = {
        item.get("device_id"): item
        for item in zigbee_devices
        if isinstance(item.get("device_id"), str) and item.get("device_id")
    }
    logical_by_source_entity: dict[str, list[dict[str, Any]]] = {}
    for logical in logical_devices:
        for source in logical.get("sources", []):
            source_entity_id = source.get("id")
            if source.get("kind") != "entity" or not isinstance(source_entity_id, str):
                continue
            logical_by_source_entity.setdefault(source_entity_id, []).append(
                {
                    "logical_device_id": logical.get("id"),
                    "logical_name": logical.get("name"),
                    "logical_entity_id": logical.get("entity_id"),
                }
            )

    try:
        registry = entity_registry if entity_registry is not None else er.async_get(hass)
    except Exception:
        _LOGGER.warning("Entity registry unavailable during Zigbee reference overview", exc_info=True)
        discovery["zigbee_entity_references"] = []
        discovery["zigbee_entity_reference_lookup_status"] = "unavailable"
        return

    # A YAML entity can be referenced in many files. Cache both successful
    # and empty lookups so duplicate references do not repeatedly hit the registry.
    lookup_cache: dict[str, str | None] = {}
    lookup_errors: set[str] = set()
    matches: list[dict[str, Any]] = []
    for reference in discovery.get("references", []):
        entity_id = reference.get("entity_id")
        if not isinstance(entity_id, str):
            continue
        if entity_id not in lookup_cache and entity_id not in lookup_errors:
            try:
                entity_entry = (
                    registry.entities.get(entity_id)
                    if hasattr(registry, "entities")
                    else registry.async_get(entity_id)
                )
            except Exception:
                _LOGGER.debug("Entity registry lookup failed for %s", entity_id, exc_info=True)
                lookup_errors.add(entity_id)
                continue
            lookup_cache[entity_id] = (
                entity_entry.device_id if entity_entry else None
            )
        if entity_id in lookup_errors:
            continue

        device_id = lookup_cache[entity_id]
        zigbee_device = zigbee_by_device_id.get(device_id)
        if zigbee_device is None:
            continue
        logical_matches = logical_by_source_entity.get(entity_id, [])
        matches.append(
            {
                **reference,
                "zigbee_device_name": zigbee_device.get("name"),
                "sdm_matches": logical_matches,
                "sdm_link_status": (
                    "linked_to_sdm_source" if logical_matches else "zigbee_device_not_linked"
                ),
            }
        )
    discovery["zigbee_entity_references"] = matches
    discovery["zigbee_entity_reference_lookup_status"] = (
        "partial" if lookup_errors else "complete"
    )


def manual_yaml_reference_id(kind: str, reference: dict[str, Any]) -> str:
    """Return a stable opaque identity for one manually reviewed YAML location."""
    identity = "\\0".join(
        str(reference.get(key) or "")
        for key in ("device_id", "entity_id", "path", "line", "field")
    )
    return hashlib.sha256(f"{kind}\\0{identity}".encode("utf-8")).hexdigest()


def _apply_manual_reference_ignores(
    discovery: dict[str, Any],
    ignored_records: dict[str, dict[str, Any]],
) -> None:
    """Annotate manual-review references with persistent, reversible skip state."""
    for reference in discovery.get("device_references", []):
        if not reference.get("sdm_matches"):
            continue
        reference_id = manual_yaml_reference_id("legacy_device", reference)
        reference["reference_id"] = reference_id
        reference["ignored"] = reference_id in ignored_records

    for reference in discovery.get("zigbee_entity_references", []):
        if reference.get("sdm_link_status") != "zigbee_device_not_linked":
            continue
        reference_id = manual_yaml_reference_id(
            "unlinked_zigbee_entity", reference
        )
        reference["reference_id"] = reference_id
        reference["ignored"] = reference_id in ignored_records


def _zigbee_registry_devices_by_ieee(device_registry: Any) -> dict[str, list[Any]]:
    """Index Zigbee2MQTT registry devices once instead of querying per IEEE."""
    devices_by_ieee: dict[str, list[Any]] = {}
    prefix = "zigbee2mqtt_"
    for device in device_registry.devices:
        for domain, identifier in device.identifiers:
            if (
                domain == "mqtt"
                and isinstance(identifier, str)
                and identifier.startswith(prefix)
            ):
                ieee_address = identifier[len(prefix):]
                if ieee_address:
                    devices_by_ieee.setdefault(ieee_address, []).append(device)
    return devices_by_ieee


def _zigbee_devices_by_friendly_name(
    zigbee: Any,
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """Index all Zigbee devices and real devices in one inventory pass."""
    devices_by_name: dict[str, dict[str, Any]] = {}
    real_devices_by_name: dict[str, dict[str, Any]] = {}
    devices = getattr(zigbee, "devices", None) or {}

    if devices:
        for item in devices.values():
            name = item.get("friendly_name")
            if not isinstance(name, str) or not name:
                continue
            # Preserve the first-match behavior used by button source lookup.
            devices_by_name.setdefault(name, item)
            # Preserve the last-match behavior of the former real_devices
            # dictionary comprehension, while avoiding a second full scan.
            if item.get("type") != "Coordinator":
                real_devices_by_name[name] = item
    else:
        # Keep compatibility with partial adapter fixtures that expose only
        # the derived real_devices collection.
        for item in getattr(zigbee, "real_devices", None) or ():
            name = item.get("friendly_name")
            if isinstance(name, str) and name:
                real_devices_by_name[name] = item

    return devices_by_name, real_devices_by_name


def _get_zigbee_registry_device(
    hass: HomeAssistant,
    ieee_address: str,
    device_registry: Any | None = None,
    devices_by_ieee: dict[str, list[Any]] | None = None,
):
    """Find an unambiguous Zigbee2MQTT device by its MQTT device identifier."""
    if devices_by_ieee is not None:
        matches = devices_by_ieee.get(ieee_address, [])
    else:
        registry = device_registry if device_registry is not None else dr.async_get(hass)
        matches = registry.async_get_devices(
            identifiers={("mqtt", f"zigbee2mqtt_{ieee_address}")}
        )
    # Identifiers are unique per config entry. If more than one MQTT config
    # entry exposes the same identifier, do not guess which device is intended.
    return matches[0] if len(matches) == 1 else None


def _registry_get_cached(
    registry: Any, key: str, cache: dict[str, Any] | None
) -> Any:
    """Reuse registry lookups within one overview build, including misses."""
    if cache is None:
        return registry.async_get(key)
    if key not in cache:
        cache[key] = registry.async_get(key)
    return cache[key]


def _entity_source(
    hass: HomeAssistant,
    role: str,
    entity_id: str,
    index: TextIndex,
    ignored_device_ids: set[str] | None = None,
    entity_registry: Any | None = None,
    device_registry: Any | None = None,
    entity_entries_cache: dict[str, Any] | None = None,
    device_entries_cache: dict[str, Any] | None = None,
) -> dict[str, Any]:
    state = hass.states.get(entity_id)
    entities = entity_registry if entity_registry is not None else er.async_get(hass)
    devices = device_registry if device_registry is not None else dr.async_get(hass)
    registered = _registry_get_cached(entities, entity_id, entity_entries_cache)
    device_id = registered.device_id if registered else None
    physical_device = (
        _registry_get_cached(devices, device_id, device_entries_cache)
        if device_id else None
    )
    zigbee_prefix = "zigbee2mqtt_"
    device_ieee = next(
        (
            identifier
            for domain, identifier in (physical_device.identifiers if physical_device else set())
            if domain == "mqtt"
            and isinstance(identifier, str)
            and identifier.startswith(zigbee_prefix)
        ),
        None,
    )
    ieee_address = device_ieee[len(zigbee_prefix):] if device_ieee else None
    return {
        "role": role,
        "kind": "entity",
        "id": entity_id,
        "name": state.name if state else entity_id,
        "state": state.state if state else None,
        "exists": state is not None,
        "available": state is not None
        and state.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN),
        "device_id": device_id,
        "device_name": (
            (getattr(physical_device, "name_by_user", None) or physical_device.name)
            if physical_device else None
        ),
        "device_ieee": ieee_address,
        "ignored": bool(device_id and ignored_device_ids and device_id in ignored_device_ids),
        "usage": _norm_usage(entity_usage(hass, entity_id, index)),
    }


def _button_source(
    hass: HomeAssistant,
    zigbee: Any,
    role: str,
    name: str,
    ignored_device_ids: set[str] | None = None,
    device_registry: Any | None = None,
    devices_by_ieee: dict[str, list[Any]] | None = None,
    devices_by_friendly_name: dict[str, dict[str, Any]] | None = None,
    button_usage_cache: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    if devices_by_friendly_name is None:
        devices_by_friendly_name, _ = _zigbee_devices_by_friendly_name(zigbee)
    zigbee_device = devices_by_friendly_name.get(name)
    ieee_address = (
        zigbee_device.get("ieee_address") if zigbee_device is not None else None
    )
    registry_device = (
        _get_zigbee_registry_device(
            hass, ieee_address, device_registry, devices_by_ieee
        )
        if ieee_address
        else None
    )
    device_id = registry_device.id if registry_device else None
    refresh_required = getattr(zigbee, "inventory_refresh_required", False)
    inventory_received = (
        getattr(zigbee, "devices_received", True) and not refresh_required
    )
    known = (name in devices_by_friendly_name) if inventory_received else None
    return {
        "role": role,
        "kind": "zigbee",
        "id": name,
        "name": name,
        "device_id": device_id,
        "device_name": (
            (getattr(registry_device, "name_by_user", None) or registry_device.name)
            if registry_device else None
        ),
        "device_ieee": ieee_address,
        "ignored": bool(device_id and ignored_device_ids and device_id in ignored_device_ids),
        "state": zigbee.availability.get(name),
        "exists": known,
        "available": (
            zigbee.mqtt_available
            and getattr(zigbee, "bridge_state", None) != "offline"
            and not refresh_required
            and (
                not inventory_received
                or (
                    known is True
                    and zigbee.availability.get(name) != "offline"
                )
            )
        ),
        "usage": _norm_usage(
            button_usage(
                hass,
                zigbee,
                name,
                zigbee_device=zigbee_device,
                registry_device=registry_device,
                registry_lookup_complete=devices_by_ieee is not None,
                usage_cache=button_usage_cache,
            )
        ),
    }


def _fallback_shares_device(
    hass: HomeAssistant,
    type_key: str,
    data: dict[str, Any],
    zigbee: Any,
    entity_registry: Any | None = None,
    real_devices_by_friendly_name: dict[str, dict[str, Any]] | None = None,
    entity_entries_cache: dict[str, Any] | None = None,
) -> bool:
    """Detect legacy primary/fallback pairs that belong to one physical device."""
    primary = data.get(CONF_SOURCE_PRIMARY)
    fallback = data.get(CONF_SOURCE_FALLBACK)
    if not primary or not fallback:
        return False

    if type_key == "button":
        if real_devices_by_friendly_name is None:
            _, real_devices_by_friendly_name = _zigbee_devices_by_friendly_name(zigbee)
        primary_device = real_devices_by_friendly_name.get(primary, {}).get(
            "ieee_address"
        )
        fallback_device = real_devices_by_friendly_name.get(fallback, {}).get(
            "ieee_address"
        )
        return bool(
            primary_device
            and fallback_device
            and primary_device == fallback_device
        )

    registry = entity_registry if entity_registry is not None else er.async_get(hass)
    primary_entry = _registry_get_cached(registry, primary, entity_entries_cache)
    fallback_entry = _registry_get_cached(registry, fallback, entity_entries_cache)
    return bool(
        primary_entry
        and fallback_entry
        and primary_entry.device_id
        and primary_entry.device_id == fallback_entry.device_id
    )


def _logical_device_count(logical_devices: list[dict[str, Any]]) -> int:
    """Count logical parent devices, not their individual capabilities."""
    return len({
        device.get("parent_id") or device.get("id")
        for device in logical_devices
        if isinstance(device.get("parent_id") or device.get("id"), str)
    })


def _logical_devices(
    hass: HomeAssistant,
    entry: SDMConfigEntry,
    index: TextIndex,
    ignored_device_ids: set[str] | None = None,
    *,
    entity_registry: Any | None = None,
    device_registry: Any | None = None,
    devices_by_ieee: dict[str, list[Any]] | None = None,
) -> list[dict[str, Any]]:
    registry = entity_registry if entity_registry is not None else er.async_get(hass)
    device_registry = device_registry if device_registry is not None else dr.async_get(hass)
    zigbee = entry.runtime_data.zigbee
    zigbee_devices_by_name, real_zigbee_devices_by_name = (
        _zigbee_devices_by_friendly_name(zigbee)
    )
    result: list[dict[str, Any]] = []
    button_usage_cache: dict[str, dict[str, Any]] = {}
    entity_entries_cache: dict[str, Any] = {}
    device_entries_cache: dict[str, Any] = {}
    for subentry_id, subentry in entry.subentries.items():
        if subentry.subentry_type != SUBENTRY_LOGICAL_DEVICE or subentry.data.get(CONF_CAPABILITY_REMOVED):
            continue
        data = subentry.data
        type_key = data.get(CONF_LOGICAL_TYPE, "")
        info = LOGICAL_TYPES.get(type_key)
        if info is None:
            continue
        entity_id = registry.async_get_entity_id(info["platform"], DOMAIN, subentry_id)
        is_button = info["platform"] == "event"
        sources = []
        source_fields = (
            (("primary", CONF_SOURCE_PRIMARY), ("fallback", CONF_SOURCE_FALLBACK))
            if is_button
            else (("primary", CONF_SOURCE_PRIMARY),)
        )
        for role, key in source_fields:
            if not data.get(key):
                continue
            if is_button:
                sources.append(
                    _button_source(
                        hass, zigbee, role, data[key], ignored_device_ids,
                        device_registry, devices_by_ieee,
                        zigbee_devices_by_name,
                        button_usage_cache,
                    )
                )
            else:
                source_info = _entity_source(
                    hass, role, data[key], index, ignored_device_ids,
                    registry, device_registry,
                    entity_entries_cache, device_entries_cache,
                )
                source_registry_entry = registry.async_get(data[key])
                source_hidden_by_sdm = (
                    data.get(CONF_SOURCE_ENTITY_HIDDEN_ID) == data[key]
                    and source_registry_entry is not None
                    and source_registry_entry.hidden_by == er.RegistryEntryHider.INTEGRATION
                )
                source_info["entity_hidden"] = bool(
                    source_registry_entry is not None and source_registry_entry.hidden_by is not None
                )
                source_info["hidden_by_sdm"] = source_hidden_by_sdm
                source_info["can_toggle_visibility"] = bool(
                    source_registry_entry is not None
                    and (source_registry_entry.hidden_by is None or source_hidden_by_sdm)
                )
                if role == "primary" and data.get(CONF_SOURCE_SUSPENDED):
                    source_info["suspended"] = True
                    source_info["available"] = False
                sources.append(source_info)
        state = hass.states.get(entity_id) if entity_id else None
        parent_id = data.get(CONF_LOGICAL_DEVICE_PARENT_ID) or subentry_id
        parent_subentry = entry.subentries.get(parent_id)
        parent_name = (
            parent_subentry.data.get("name", parent_subentry.title)
            if parent_subentry is not None
            else data.get("name", subentry.title)
        )
        result.append(
            {
                "id": subentry_id,
                "parent_id": parent_id,
                "parent_name": parent_name,
                "partial_migration": data.get(CONF_PARTIAL_MIGRATION_DEVICE) is True,
                "origin_parent_id": data.get(CONF_LOGICAL_DEVICE_ORIGIN_ID),
                "origin_source_id": data.get(CONF_LOGICAL_DEVICE_ORIGIN_SOURCE_ID),
                "origin_parent_name": (
                    entry.subentries.get(data.get(CONF_LOGICAL_DEVICE_ORIGIN_ID)).data.get("name")
                    if entry.subentries.get(data.get(CONF_LOGICAL_DEVICE_ORIGIN_ID)) is not None
                    else None
                ),
                "name": data.get("name", subentry.title),
                "type": type_key,
                "type_label": info["label"],
                "platform": info["platform"],
                "entity_id": entity_id,
                "entity_state": state.state if state else None,
                "sources": sources,
                "replacement_history": data.get(CONF_SOURCE_REPLACEMENT_HISTORY, []),
                "fallback_same_device": (
                    _fallback_shares_device(
                        hass, type_key, data, zigbee, registry,
                        real_zigbee_devices_by_name,
                        entity_entries_cache,
                    )
                    if is_button else False
                ),
                "usage": _norm_usage(entity_usage(hass, entity_id, index))
                if entity_id
                else {"total": 0, "items": {}},
                "event_types": list(data.get(CONF_EVENT_TYPES, [])),
                "event_map": data.get(CONF_EVENT_MAP, ""),
            }
        )
    return sorted(result, key=lambda d: d["name"].lower())


def _issues(
    logical: list[dict[str, Any]],
    zigbee_summary: dict[str, Any],
    *,
    sources_initializing: bool = False,
) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    initializing_devices: set[str] = set()
    if not zigbee_summary["mqtt_available"]:
        issues.append({"level": "warning", "code": "mqtt_unavailable"})
    elif zigbee_summary["bridge_state"] not in (None, "online"):
        issues.append({"level": "error", "code": "z2m_offline"})
    if zigbee_summary["unsupported"]:
        issues.append(
            {
                "level": "info",
                "code": "unsupported_devices",
                "count": len(zigbee_summary["unsupported"]),
            }
        )
    for device in logical:
        sources = device["sources"]
        is_button = device["platform"] == "event"
        if device.get("fallback_same_device"):
            issues.append(
                {
                    "level": "warning",
                    "code": "fallback_same_device",
                    "device": device["name"],
                }
            )
        if device["entity_id"] is None:
            issues.append({"level": "error", "code": "entity_missing", "device": device["name"]})
            continue
        for source in sources:
            if source.get("suspended"):
                continue
            if not source["exists"]:
                if sources_initializing:
                    initializing_devices.add(device["name"])
                else:
                    issues.append(
                        {
                            "level": "error",
                            "code": "source_missing",
                            "device": device["name"],
                            "source": source["id"],
                        }
                    )
        if is_button or any(source.get("suspended") for source in sources):
            continue
        available = [s for s in sources if s["available"]]
        if not available:
            if sources_initializing:
                initializing_devices.add(device["name"])
            else:
                issues.append({"level": "error", "code": "no_source", "device": device["name"]})
    if initializing_devices:
        issues.append(
            {
                "level": "info",
                "code": "sources_initializing",
                "count": len(initializing_devices),
            }
        )
    return issues


async def async_build_overview(
    hass: HomeAssistant,
    entry: SDMConfigEntry,
    *,
    include_discovery: bool = True,
    include_logical_details: bool = False,
    include_logbook: bool = True,
    refresh_dashboard_yaml: bool = False,
) -> dict[str, Any]:
    """Build the panel overview; expensive configuration discovery is optional."""
    total_started = time.perf_counter()
    performance: dict[str, Any] = {}
    runtime = entry.runtime_data
    zigbee = runtime.zigbee
    summary = zigbee.summary()
    ignored_records = runtime.storage.list_ignored_devices()
    ignored_device_ids = set(ignored_records)
    (
        text_index,
        yaml_include_graph,
        yaml_directory_scan,
        initial_load_timings,
    ) = await _load_overview_inputs(hass, include_discovery=include_discovery)
    performance.update(initial_load_timings)
    phase_started = time.perf_counter()
    entity_registry = er.async_get(hass)
    device_registry = dr.async_get(hass)
    zigbee_registry_by_ieee = _zigbee_registry_devices_by_ieee(device_registry)
    logical = _logical_devices(
        hass,
        entry,
        text_index,
        ignored_device_ids,
        entity_registry=entity_registry,
        device_registry=device_registry,
        devices_by_ieee=zigbee_registry_by_ieee,
    )
    performance["logical_devices_ms"] = round(
        (time.perf_counter() - phase_started) * 1000, 1
    )
    phase_started = time.perf_counter()

    # Capability reconciliation is read-only with respect to Home Assistant.
    # Only confirmed, available source snapshots can update SDM's own baseline.
    configured_sources = {
        source["id"]
        for device in logical
        for source in device["sources"]
        if source.get("kind") == "entity"
    }
    capability_snapshot_cache: dict[str, dict[str, Any]] = {}
    capability_snapshots_by_logical_id: dict[str, dict[str, Any]] = {}
    capability_primary_sources: dict[str, str] = {}
    capability_entity_registry = entity_registry
    capability_entities_by_device: dict[str, list[Any]] = {}
    capability_index_started = time.perf_counter()
    for registry_entity in capability_entity_registry.entities.values():
        if registry_entity.device_id:
            capability_entities_by_device.setdefault(
                registry_entity.device_id, []
            ).append(registry_entity)
    performance["capability_entity_index_ms"] = round(
        (time.perf_counter() - capability_index_started) * 1000, 1
    )
    capability_snapshot_started = time.perf_counter()
    for device in logical:
        if device["platform"] == "event":
            continue
        source = next(
            (item for item in device["sources"] if item.get("role") == "primary"),
            None,
        )
        if source is None or source.get("ignored"):
            continue
        source_id = source["id"]
        snapshot = capability_snapshot_cache.get(source_id)
        if snapshot is None:
            snapshot = build_device_capability_snapshot(
                hass,
                source_id,
                entity_registry=capability_entity_registry,
                device_registry=device_registry,
                entities_by_device=capability_entities_by_device,
            )
            capability_snapshot_cache[source_id] = snapshot
        capability_snapshots_by_logical_id[device["id"]] = snapshot
        capability_primary_sources[device["id"]] = source_id

    performance["capability_snapshot_build_ms"] = round(
        (time.perf_counter() - capability_snapshot_started) * 1000, 1
    )
    capability_storage_started = time.perf_counter()
    reconciliations = await runtime.storage.async_reconcile_capability_snapshots(
        capability_snapshots_by_logical_id,
        include_snapshot=False,
    )
    performance["capability_storage_reconcile_ms"] = round(
        (time.perf_counter() - capability_storage_started) * 1000, 1
    )
    capability_projection_started = time.perf_counter()
    for device in logical:
        reconciliation = reconciliations.get(device["id"])
        if reconciliation is None:
            continue
        pending = reconciliation.get("pending")
        pending_data = pending if isinstance(pending, dict) else None
        suggestions = []
        if pending_data:
            current_snapshot = pending_data.get("current_snapshot", {})
            current_entities = {
                item.get("entity_id"): item
                for item in current_snapshot.get("entities", [])
                if isinstance(item, dict)
            }
            suggestions = [
                current_entities[entity_id]
                for entity_id in pending_data.get("added_entities", [])
                if entity_id in current_entities
                and entity_id not in configured_sources
                and entity_id != capability_primary_sources[device["id"]]
                and current_entities[entity_id].get("enabled")
            ]
        device["capability_reconciliation"] = {
            "status": reconciliation.get("status"),
            "added_capabilities": (
                pending_data.get("added_capabilities", []) if pending_data else []
            ),
            "removed_capabilities": (
                pending_data.get("removed_capabilities", []) if pending_data else []
            ),
            "suggested_entities": suggestions,
            "review_token": pending_data.get("review_token") if pending_data else None,
            "pending": pending_data is not None,
        }

    performance["capability_result_projection_ms"] = round(
        (time.perf_counter() - capability_projection_started) * 1000, 1
    )
    performance["capability_reconciliation_ms"] = round(
        (time.perf_counter() - phase_started) * 1000, 1
    )
    phase_started = time.perf_counter()

    wanted: set[str] = set()
    if include_discovery or include_logical_details:
        for device in logical:
            if device["entity_id"]:
                wanted.add(device["entity_id"])
            for source in device["sources"]:
                if source["kind"] == "entity":
                    wanted.add(source["id"])

    dashboard_inventory_result = None
    if include_discovery:
        # Dashboardinventarisatie gebruikt geen YAML-parse-cache en kan veilig
        # parallel lopen. YAML-entiteit- en blueprintanalyse blijven onderling
        # sequentieel omdat ze dezelfde request-lokale AST-cache delen.
        (yaml_entity_references, blueprint_references, yaml_timings), dashboard_result = (
            await _load_discovery_and_dashboards(
                hass,
                yaml_include_graph,
                yaml_directory_scan,
                wanted,
                refresh_dashboard_yaml=refresh_dashboard_yaml,
            )
        )
        dashboard_inventory_result, dashboard_inventory_ms = dashboard_result
        performance.update(yaml_timings)
        performance["dashboard_inventory_ms"] = dashboard_inventory_ms
        _classify_yaml_device_references(hass, yaml_entity_references, device_registry)
        _classify_yaml_device_runtime_usage(hass, yaml_entity_references)
        _classify_yaml_entity_runtime_usage(hass, yaml_entity_references)
    else:
        yaml_include_graph = {"scan_status": "not_loaded", "reachable_files": []}
        yaml_directory_scan = {"scan_status": "not_loaded", "files": []}
        yaml_entity_references = {"scan_status": "not_loaded", "references": [], "device_references": []}
        blueprint_references = {"scan_status": "not_loaded", "files": [], "references": [], "dynamic_fields": []}

    if include_discovery or include_logical_details:
        # Both detailed tabs need matching dashboard hits on logical devices.
        # Only the migration tab needs the full dashboard-reference inventory.
        if dashboard_inventory_result is None:
            phase_started = time.perf_counter()
            dashboard_inventory_result = await async_inventory_dashboards(hass, wanted)
            performance["dashboard_inventory_ms"] = round(
                (time.perf_counter() - phase_started) * 1000, 1
            )
        dashboard_hits, scanned_dashboard_info, dashboard_discovery = (
            dashboard_inventory_result
        )
        performance["dashboard_inventory_details"] = dashboard_discovery.get(
            "performance", {}
        )
        phase_started = time.perf_counter()
        if include_discovery:
            dashboard_info = scanned_dashboard_info
            dashboard_entity_references = dashboard_discovery
            _classify_dashboard_entity_runtime_usage(hass, dashboard_entity_references)
            performance["dashboard_runtime_usage_ms"] = round(
                (time.perf_counter() - phase_started) * 1000, 1
            )
            phase_started = time.perf_counter()
        else:
            # The logical-device cards use per-entity hits, not the complete
            # candidate inventory (which can contain thousands of unrelated refs).
            dashboard_info = {
                "scan_status": "not_loaded",
                "scanned": [],
                "skipped": [],
            }
            dashboard_entity_references = {
                "scan_status": "not_loaded",
                "references": [],
            }
        for device in logical:
            device["dashboards"] = dashboard_hits.get(device["entity_id"], [])
            for source in device["sources"]:
                source["dashboards"] = (
                    dashboard_hits.get(source["id"], [])
                    if source["kind"] == "entity"
                    else []
                )
    else:
        dashboard_hits = {}
        dashboard_info = {"scan_status": "not_loaded", "scanned": [], "issues": []}
        dashboard_entity_references = {"scan_status": "not_loaded", "references": []}
        for device in logical:
            device["dashboards"] = []
            for source in device["sources"]:
                source["dashboards"] = []

    linked: dict[str, list[str]] = {}
    for device in logical:
        for source in device["sources"]:
            if source["kind"] == "zigbee":
                linked.setdefault(source["id"], []).append(device["name"])

    zigbee_devices = []
    for item in zigbee.devices_overview():
        zigbee_device = _get_zigbee_registry_device(
            hass, item["ieee_address"], device_registry, zigbee_registry_by_ieee
        )
        zigbee_device_id = zigbee_device.id if zigbee_device else None
        zigbee_devices.append(
            {
                "name": item["friendly_name"],
                "ieee": item["ieee_address"],
                "device_id": zigbee_device_id,
                "ignored": bool(zigbee_device_id and zigbee_device_id in ignored_device_ids),
                "vendor": item["vendor"],
                "model": item["model"],
                "type": item["type"],
                "kind": item["kind"],
                "power_source": item["power_source"],
                "supported": item["supported"],
                "capabilities": item["capabilities"],
                "actions": item.get("actions", []),
                "availability": item["availability"],
                "logical": linked.get(item["friendly_name"], []),
            }
        )

    if include_discovery:
        _classify_yaml_device_sdm_links(
            yaml_entity_references, logical, zigbee_devices, entity_registry
        )
        _classify_yaml_entity_registry_sdm_links(
            yaml_entity_references, logical, entity_registry
        )
        _classify_yaml_zigbee_entity_references(
            hass, yaml_entity_references, logical, zigbee_devices, entity_registry
        )
        _apply_manual_reference_ignores(
            yaml_entity_references,
            runtime.storage.list_manual_reference_ignores(),
        )
        group_source_entity_ids = {
            source["id"]
            for device in logical
            for source in device["sources"]
            if source.get("kind") == "entity"
        }
        ui_group_helpers = assess_ui_group_compatibility(
            hass, discover_ui_group_helpers(hass, group_source_entity_ids)
        )
        excluded_group_records = runtime.storage.list_excluded_groups()
        active_group_ids = {
            item.get("config_entry_id")
            for item in ui_group_helpers.get("items", [])
        }
        for group in ui_group_helpers.get("items", []):
            exclusion = excluded_group_records.get(group.get("config_entry_id"))
            group["excluded"] = exclusion is not None
            group["exclusion_reason"] = (
                exclusion.get("reason") if isinstance(exclusion, dict) else None
            )
            group["excluded_at"] = (
                exclusion.get("excluded_at") if isinstance(exclusion, dict) else None
            )
        ui_group_helpers["excluded_items"] = [
            {
                **record,
                "excluded": True,
                "stale": group_id not in active_group_ids,
            }
            for group_id, record in sorted(
                excluded_group_records.items(),
                key=lambda pair: (
                    str(pair[1].get("name", "")).casefold(),
                    pair[0],
                ),
            )
        ]
        ui_group_helpers["excluded_count"] = len(excluded_group_records)
        ui_group_helpers["excluded_config_entry_ids"] = sorted(excluded_group_records)
        performance["group_analysis_ms"] = round(
            (time.perf_counter() - phase_started) * 1000, 1
        )
        phase_started = time.perf_counter()
    
    else:
        excluded_group_records = runtime.storage.list_excluded_groups()
        ui_group_helpers = {
            "scan_status": "not_loaded",
            "items": [],
            "excluded_items": [],
            "excluded_count": len(excluded_group_records),
            "excluded_config_entry_ids": sorted(excluded_group_records),
        }

    if include_discovery:
        yaml_migration_plan = add_dashboard_migration_safety(
            build_yaml_migration_plan(yaml_entity_references, logical),
            dashboard_entity_references,
            logical,
        )
        await runtime.storage.async_sync_yaml_proposal(yaml_migration_plan)
    
    else:
        yaml_migration_plan = {"status": "not_loaded", "ready": 0, "blocked": 0, "total": 0}

    issues = _issues(
        logical,
        summary,
        sources_initializing=startup_sources_initializing(hass),
    )
    await runtime.storage.async_sync_system_issues(issues)
    performance["migration_and_storage_sync_ms"] = round(
        (time.perf_counter() - phase_started) * 1000, 1
    )
    phase_started = time.perf_counter()
    replacement_suggestions = find_replacement_candidates(
        hass,
        entry,
        ignored_device_ids,
        zigbee_registry_devices_by_ieee=zigbee_registry_by_ieee,
    )
    source_rename_suggestions = []
    for subentry in entry.subentries.values():
        pending_records = subentry.data.get("_sdm_pending_source_renames")
        if not isinstance(pending_records, dict):
            continue
        for role, pending in pending_records.items():
            if not isinstance(pending, dict):
                continue
            source_rename_suggestions.append(
                {
                    "logical_id": subentry.subentry_id,
                    "logical_name": subentry.data.get("name", subentry.title),
                    "source_role": role,
                    "old_entity_id": pending.get("old_entity_id"),
                    "new_entity_id": pending.get("new_entity_id"),
                    "registry_entry_id": pending.get("registry_entry_id"),
                }
            )
    performance["replacement_detection_ms"] = round(
        (time.perf_counter() - phase_started) * 1000, 1
    )
    performance["total_ms"] = round((time.perf_counter() - total_started) * 1000, 1)
    performance["counts"] = {
        "logical_devices": _logical_device_count(logical),
        "capability_snapshots": len(capability_snapshots_by_logical_id),
        "capability_entities": sum(
            len(snapshot.get("entities", []))
            for snapshot in capability_snapshots_by_logical_id.values()
        ),
        "capabilities": sum(
            len(snapshot.get("capabilities", []))
            for snapshot in capability_snapshots_by_logical_id.values()
        ),
        "dashboards_scanned": len(dashboard_info.get("scanned", [])),
        "dashboard_references": len(
            dashboard_entity_references.get("references", [])
        ),
        "yaml_reachable_files": len(yaml_include_graph.get("reachable_files", [])),
        "yaml_discovered_files": len(yaml_directory_scan.get("files", [])),
        "yaml_entity_references": len(yaml_entity_references.get("references", [])),
        "blueprint_files": len(blueprint_references.get("files", [])),
    }
    _LOGGER.info("SDM overview phase timings: %s", performance)

    data = runtime.coordinator.data or {}
    return {
        "performance": performance,
        "discovery_loaded": include_discovery,
        "logical_details_loaded": include_logical_details or include_discovery,
        "logbook_loaded": include_logbook,
        "version": VERSION,
        "api_contract_version": WS_API_CONTRACT_VERSION,
        "entry_id": entry.entry_id,
        "generated": datetime.now(UTC).isoformat(),
        "startup_grace_remaining": startup_grace_remaining_seconds(hass),
        "ha": {
            "devices": data.get("devices", 0),
            "entities": data.get("entities", 0),
        },
        "zigbee": summary,
        "logical_devices": logical,
        "zigbee_devices": zigbee_devices,
        "dashboards": dashboard_info,
        "dashboard_entity_references": dashboard_entity_references,
        "configuration_discovery": {
            "yaml_include_graph": yaml_include_graph,
            "yaml_entity_references": yaml_entity_references,
            "blueprint_references": blueprint_references,
            "yaml_directory_scan": yaml_directory_scan,
            "classification": {
                "yaml_include_graph": "reachable_from_configuration_root_not_runtime_confirmed",
                "yaml_directory_scan": "discovered_not_runtime_confirmed",
            },
        },
        "yaml_migration_plan": yaml_migration_plan,
        "ui_group_helpers": ui_group_helpers,
        # Expose transaction metadata only; never send backup payloads to the frontend.
        "sdm_log_events": runtime.storage.list_log_events(500) if include_logbook else [],
        "migration_recovery": (
            migration_recovery_for_panel(runtime.storage)
            if include_discovery or include_logical_details or include_logbook
            else []
        ),
        "issues": issues,
        "replacement_suggestions": replacement_suggestions,
        "source_rename_suggestions": source_rename_suggestions,
    }

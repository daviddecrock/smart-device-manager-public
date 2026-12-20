"""Whole logical-device replacement and deletion WebSocket workflows.

These operations are deliberately separate from the existing per-source
replacement commands. Physical HA devices and source entities are never
removed or modified by this module.
"""
from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Mapping
from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity import EntityCategory

from .const import (
    CONF_CAPABILITY_REMOVED,
    CONF_LOGICAL_DEVICE_PARENT_ID,
    CONF_LOGICAL_TYPE,
    CONF_SOURCE_PRIMARY,
    CONF_SOURCE_SIGNATURE,
    CONF_SOURCE_SUSPENDED,
    DOMAIN,
    LOGICAL_TYPES,
    SUBENTRY_LOGICAL_DEVICE,
)
from .core.replacement_detection import _compatible, _source_signature
from .core.dashboard_scope import entity_ids_in_attribute_value, integration_scope_entity_ids
from .core.storage_recovery import _is_terminal_rollback
from .overview import async_build_overview, migration_recovery_for_panel
from .usage import _finders, async_create_text_index
from .websocket_errors import async_send_translated_error
from .api_replacement import (
    _apply_subentry_source_updates,
    _replacement_lineage_id,
    _replacement_lineage_members,
)
from .api_button_replacement import (
    _apply_button_replacement,
    _build_button_replacement_preview,
)

_LOGGER = logging.getLogger(__name__)


def _manual_replacement_compatible(
    source: dict[str, Any], candidate: dict[str, Any], allowed_domains: list[str]
) -> bool:
    """Allow an explicit user choice when domain and known semantics agree.

    Automatic matching additionally requires strong hardware/class evidence.
    Manual matching may use a different model, but must never cross domains or
    contradict known device classes or measurement units.
    """
    if candidate.get("domain") not in allowed_domains:
        return False
    source_class = source.get("device_class")
    candidate_class = candidate.get("device_class")
    if source_class is not None and candidate_class is not None and source_class != candidate_class:
        return False
    source_unit = source.get("unit")
    candidate_unit = candidate.get("unit")
    if source_unit is not None and candidate_unit is not None and source_unit != candidate_unit:
        return False
    # Missing metadata is not itself a contradiction for an explicit choice;
    # only conflicting values that are known on both sides are rejected.
    return True


def _parent_members(entry: Any, parent_id: str) -> list[Any]:
    """Return all active logical capabilities belonging to one parent."""
    return [
        subentry
        for subentry_id, subentry in entry.subentries.items()
        if subentry.subentry_type == SUBENTRY_LOGICAL_DEVICE
        and (subentry.data.get(CONF_LOGICAL_DEVICE_PARENT_ID) or subentry_id) == parent_id
        and not subentry.data.get(CONF_CAPABILITY_REMOVED)
    ]



def _logical_delete_migration_summary(
    storage: Any,
    parent_id: str,
    members: list[Any],
    entity_ids: set[str] | list[str],
    migration_state: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Describe linked migration records and fail closed until every rollback is verified."""
    state = migration_state or storage.snapshot_logical_device_migration_state(
        {parent_id} | {item.subentry_id for item in members},
        set(entity_ids),
    )
    transactions = state.get("transactions", {}) if isinstance(state, dict) else {}
    if not isinstance(transactions, dict):
        raise ValueError("logical_delete_migration_state_invalid")
    panel_records = {
        item.get("id"): item
        for item in migration_recovery_for_panel(storage)
        if isinstance(item, dict) and isinstance(item.get("id"), str)
    }
    rollback_statuses = {"backed_up", "applying", "verified", "rollback_pending", "failed", "rolled_back"}
    records: list[dict[str, Any]] = []
    for transaction_id, transaction in transactions.items():
        if not isinstance(transaction_id, str) or not isinstance(transaction, dict):
            raise ValueError("logical_delete_migration_state_invalid")
        status = transaction.get("status")
        verification = transaction.get("rollback_verification")
        panel = panel_records.get(transaction_id, {})
        panel_verification = panel.get("rollback_verification")
        # The persisted transaction is authoritative. The panel record is a
        # presentation projection and may be stale or omit newer verification
        # fields; it must never make a completed rollback appear retryable.
        verified = _is_terminal_rollback(transaction)
        backup_ids = transaction.get("backup_ids", [])
        backup_count = len(backup_ids) if isinstance(backup_ids, list) else 0
        metadata = transaction.get("metadata")
        recovery_artifacts_deleted = (
            isinstance(metadata, dict)
            and metadata.get("recovery_artifacts_deleted") is True
        )
        rollback_in_progress = panel.get("rollback_in_progress") is True
        blocked_by_later = panel.get("rollback_blocked_by_later") is True
        rollback_verification = panel_verification or verification
        rollback_failures = []
        if isinstance(rollback_verification, dict):
            for result in rollback_verification.get("file_results", []):
                if (
                    isinstance(result, dict)
                    and result.get("status") in {"failed", "partial"}
                ):
                    rollback_failures.append({
                        "path": result.get("path"),
                        "reason": result.get("reason") or "rollback_component_failed",
                    })
            for failure in rollback_verification.get("failed_files", []):
                if isinstance(failure, dict):
                    rollback_failures.append({
                        "path": failure.get("path"),
                        "reason": failure.get("reason") or "rollback_component_failed",
                    })
            stored_verification = verification if isinstance(verification, dict) else {}
            for collection_name in (
                "component_results",
                "group_results",
                "dashboard_runtime_results",
                "automation_runtime_results",
            ):
                for component in stored_verification.get(collection_name, []):
                    if isinstance(component, dict) and component.get("status") in {
                        "failed", "partial", "pending", "not_run"
                    }:
                        rollback_failures.append({
                            "path": component.get("path") or component.get("component") or "onderdeel",
                            "reason": component.get("reason") or "rollback_component_failed",
                        })
        records.append({
            "id": transaction_id,
            "status": status if isinstance(status, str) else "unknown",
            "created_at": transaction.get("created_at") if isinstance(transaction.get("created_at"), str) else None,
            "logical_device_name": (
                transaction.get("metadata", {}).get("logical_device_name")
                if isinstance(transaction.get("metadata"), dict) else None
            ),
            "scope": [
                item for item in transaction.get("scope", [])
                if isinstance(item, str)
            ] if isinstance(transaction.get("scope"), list) else [],
            "backup_count": backup_count,
            "recovery_artifacts_deleted": recovery_artifacts_deleted,
            "rollback_verified": verified,
            "rollback_in_progress": rollback_in_progress,
            "rollback_blocked_by_later": blocked_by_later,
            "rollback_available": (
                not verified
                and status in rollback_statuses
                and backup_count > 0
                and not rollback_in_progress
                and not blocked_by_later
            ),
            "rollback_partial": (
                (verification.get("partial") is True if isinstance(verification, dict) else False)
                or (panel_verification.get("partial") is True if isinstance(panel_verification, dict) else False)
            ),
            "rollback_failures": rollback_failures,
            "error": (
                transaction.get("error")
                if isinstance(transaction.get("error"), str) else None
            ),
        })
    records.sort(key=lambda item: (item.get("created_at") or "", item["id"]), reverse=True)
    unverified = [item for item in records if not item["rollback_verified"]]
    verified_history = [item for item in records if item["rollback_verified"]]
    return {
        "migration_transaction_count": len(records),
        "migration_pending_count": len(unverified),
        "migration_history_count": len(verified_history),
        "migration_blocked": bool(unverified),
        "migration_transactions": records,
    }


def _source_device_identity(hass: HomeAssistant, members: list[Any]) -> str:
    """Require every capability to identify the same previous physical device.

    The live Entity Registry is authoritative. Stored signatures are only a
    fallback for suspended/missing sources; include the observed associations
    in the error so a blocked preview can be diagnosed without guessing.
    """
    registry = er.async_get(hass)
    device_ids: set[str] = set()
    observed: list[str] = []
    for subentry in members:
        source_id = subentry.data.get(CONF_SOURCE_PRIMARY)
        if not isinstance(source_id, str) or not source_id:
            raise ValueError("whole_replacement_source_missing")
        source = registry.async_get(source_id)
        device_id = source.device_id if source is not None else None
        origin = "registry"
        if not device_id:
            signature = subentry.data.get(CONF_SOURCE_SIGNATURE) or {}
            device_id = signature.get("device_id")
            origin = "signature"
        if device_id:
            device_ids.add(device_id)
            observed.append(f"{source_id}={device_id} ({origin})")
        elif not subentry.data.get(CONF_SOURCE_SUSPENDED):
            raise ValueError(
                f"whole_replacement_old_device_unknown: {source_id} heeft geen apparaatkoppeling"
            )
        else:
            observed.append(f"{source_id}=onbekend (opgeschort)")
    if len(device_ids) != 1:
        detail = "; ".join(observed) or "geen bronkoppelingen gevonden"
        raise ValueError(f"whole_replacement_source_device_mismatch: {detail}")
    return next(iter(device_ids))


def _build_whole_replacement_preview(
    hass: HomeAssistant,
    entry: Any,
    parent_id: str,
    ignored_device_ids: set[str] | None = None,
) -> dict[str, Any]:
    """Build a device-first candidate inventory without changing SDM state."""
    members = _replacement_lineage_members(entry, parent_id)
    if not members:
        raise ValueError("logical_device_not_found")
    if any(item.data.get(CONF_LOGICAL_TYPE) == "button" for item in members):
        return _build_button_replacement_preview(
            hass, entry, parent_id, members, ignored_device_ids
        )
    old_device_id = _source_device_identity(hass, members)
    entity_registry = er.async_get(hass)
    device_registry = dr.async_get(hass)
    ignored_device_ids = ignored_device_ids or set()

    configured_sources = {
        value
        for subentry in entry.subentries.values()
        if subentry.subentry_type == SUBENTRY_LOGICAL_DEVICE
        for value in (
            subentry.data.get(CONF_SOURCE_PRIMARY),
            subentry.data.get("source_fallback"),
        )
        if isinstance(value, str)
    }
    entity_cache: dict[str, Any] = {}
    device_cache: dict[str, Any] = {}
    candidate_signature_cache: dict[str, dict[str, Any]] = {}
    signatures: dict[str, dict[str, Any]] = {}
    for subentry in members:
        source_id = subentry.data[CONF_SOURCE_PRIMARY]
        if subentry.data.get(CONF_SOURCE_SUSPENDED):
            signature = dict(subentry.data.get(CONF_SOURCE_SIGNATURE) or {})
            if isinstance(signature.get("device"), list):
                signature["device"] = tuple(signature["device"])
        else:
            signature = _source_signature(
                hass,
                source_id,
                hass.states.get(source_id),
                device_cache,
                entity_registry=entity_registry,
                device_registry=device_registry,
                entity_cache=entity_cache,
            )
        type_info = LOGICAL_TYPES.get(subentry.data.get(CONF_LOGICAL_TYPE), {})
        if type_info.get("device_class"):
            signature["device_class"] = type_info["device_class"]
        if type_info.get("default_unit"):
            signature["unit"] = type_info["default_unit"]
        if not signature:
            raise ValueError("whole_replacement_source_signature_missing")
        signatures[subentry.subentry_id] = signature

    devices: dict[str, dict[str, Any]] = {}
    extra_entities_by_device: dict[str, list[dict[str, Any]]] = {}
    for candidate in entity_registry.entities.values():
        candidate_id = candidate.entity_id
        candidate_device_id = candidate.device_id
        if (
            candidate_device_id is None
            or candidate_device_id == old_device_id
            or candidate_device_id in ignored_device_ids
            or candidate_id in configured_sources
            or candidate.platform == DOMAIN
            or candidate.disabled_by is not None
        ):
            continue
        if candidate_device_id not in device_cache:
            device_cache[candidate_device_id] = device_registry.async_get(candidate_device_id)
        device = device_cache[candidate_device_id]
        if device is None:
            continue
        state = hass.states.get(candidate_id)
        if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            continue

        matching: list[dict[str, Any]] = []
        for subentry in members:
            type_info = LOGICAL_TYPES.get(subentry.data.get(CONF_LOGICAL_TYPE), {})
            allowed_domains = type_info.get("domains", [])
            if candidate_id.split(".", 1)[0] not in allowed_domains:
                continue
            if candidate_id not in candidate_signature_cache:
                candidate_signature_cache[candidate_id] = _source_signature(
                    hass,
                    candidate_id,
                    state,
                    device_cache,
                    entity_registry=entity_registry,
                    device_registry=device_registry,
                    entity_cache=entity_cache,
                )
            candidate_signature = candidate_signature_cache[candidate_id]
            compatible, reason = _compatible(
                signatures[subentry.subentry_id], candidate_signature, allowed_domains
            )
            manual_only = not compatible and _manual_replacement_compatible(
                signatures[subentry.subentry_id], candidate_signature, allowed_domains
            )
            if compatible or manual_only:
                matching.append({
                    "logical_id": subentry.subentry_id,
                    "name": subentry.data.get("name", subentry.title),
                    "type": subentry.data.get(CONF_LOGICAL_TYPE),
                    "source_entity": subentry.data.get(CONF_SOURCE_PRIMARY),
                    "candidates": [{
                        "entity_id": candidate_id,
                        "name": state.name,
                        "state": state.state,
                        "reason": reason or ("Handmatig gekozen: domein en bekende eigenschappen komen overeen" if manual_only else None),
                        "manual_only": manual_only,
                    }],
                })
        if not matching:
            extra_entities_by_device.setdefault(candidate_device_id, []).append({
                "entity_id": candidate_id,
                "name": state.name,
                "domain": candidate_id.split(".", 1)[0],
                "state": state.state,
            })
            continue
        record = devices.setdefault(candidate_device_id, {
            "device_id": candidate_device_id,
            "name": device.name_by_user or device.name or candidate_device_id,
            "manufacturer": device.manufacturer,
            "model": device.model,
            "capabilities": {},
            "extra_entities": [],
        })
        for item in matching:
            capability = record["capabilities"].setdefault(item["logical_id"], {
                "logical_id": item["logical_id"],
                "name": item["name"],
                "type": item["type"],
                "source_entity": item["source_entity"],
                "candidates": [],
            })
            capability["candidates"].extend(item["candidates"])

    device_options = []
    for device in devices.values():
        matched_entity_ids = {
            candidate["entity_id"]
            for capability in device["capabilities"].values()
            for candidate in capability["candidates"]
        }
        device["extra_entities"] = sorted(
            [
                item
                for item in extra_entities_by_device.get(device["device_id"], [])
                if item["entity_id"] not in matched_entity_ids
            ],
            key=lambda item: (item["name"].casefold(), item["entity_id"]),
        )
        capabilities = list(device["capabilities"].values())
        for capability in capabilities:
            capability["candidates"].sort(key=lambda item: item["entity_id"])
        device_options.append({
            **{key: value for key, value in device.items() if key != "capabilities"},
            "capabilities": sorted(capabilities, key=lambda item: item["name"].casefold()),
        })
    device_options.sort(key=lambda item: (item["name"].casefold(), item["device_id"]))
    # The token binds apply to the exact source inventory and candidate set
    # shown in the preview. It prevents an old dialog from applying after a
    # source, device association, or candidate availability changed.
    token_payload = {
        "parent_id": parent_id,
        "old_device_id": old_device_id,
        "capabilities": [
            {
                "logical_id": item.subentry_id,
                "source_entity": item.data.get(CONF_SOURCE_PRIMARY),
                "suspended": bool(item.data.get(CONF_SOURCE_SUSPENDED)),
                "signature": item.data.get(CONF_SOURCE_SIGNATURE) or {},
                "source_fallback": item.data.get("source_fallback"),
                "logical_type": item.data.get(CONF_LOGICAL_TYPE),
            }
            for item in sorted(members, key=lambda member: member.subentry_id)
        ],
        "devices": [
            {
                "device_id": device["device_id"],
                "manufacturer": device.get("manufacturer"),
                "model": device.get("model"),
                "capabilities": [
                    {
                        "logical_id": capability["logical_id"],
                        "candidates": sorted(
                            candidate["entity_id"]
                            for candidate in capability["candidates"]
                        ),
                    }
                    for capability in device["capabilities"]
                ],
                "extra_entities": sorted(
                    item["entity_id"] for item in device.get("extra_entities", [])
                ),
            }
            for device in device_options
        ],
        "current_source_signatures": signatures,
        "candidate_signatures": candidate_signature_cache,
    }
    preview_token = hashlib.sha256(
        json.dumps(token_payload, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
    ).hexdigest()
    return {
        "preview_token": preview_token,
        "parent_id": parent_id,
        "old_device_id": old_device_id,
        "capability_count": len(members),
        "capabilities": [
            {
                "logical_id": item.subentry_id,
                "name": item.data.get("name", item.title),
                "type": item.data.get(CONF_LOGICAL_TYPE),
                "source_entity": item.data.get(CONF_SOURCE_PRIMARY),
            }
            for item in members
        ],
        "devices": device_options,
    }


def _device_reference_finders() -> dict[str, Any]:
    """Return Home Assistant runtime finders for device-based references."""
    finders: dict[str, Any] = {}
    try:
        from homeassistant.components.automation import automations_with_device

        finders["automation_device"] = automations_with_device
    except ImportError:  # pragma: no cover - version-dependent HA API
        pass
    try:
        from homeassistant.components.script import scripts_with_device

        finders["script_device"] = scripts_with_device
    except ImportError:  # pragma: no cover - version-dependent HA API
        pass
    return finders


def _entity_ids_in_attribute_value(value: Any) -> set[str]:
    """Compatibility wrapper for the shared dashboard-scope resolver."""
    return entity_ids_in_attribute_value(value)


def _integration_scope_entity_ids(hass: HomeAssistant, integration_domain: str) -> set[str]:
    """Compatibility wrapper for the shared dashboard-scope resolver."""
    entity_ids, _complete = integration_scope_entity_ids(hass, integration_domain)
    return entity_ids


async def _scan_parent_usage(
    hass: HomeAssistant, entry: Any, parent_id: str
) -> dict[str, Any]:
    """Scan runtime references, reachable YAML and dashboards; report gaps."""
    members = _parent_members(entry, parent_id)
    if not members:
        raise ValueError("logical_device_not_found")
    registry = er.async_get(hass)
    member_ids = {member.subentry_id for member in members}
    entity_ids = sorted({
        item.entity_id
        for item in registry.entities.values()
        if item.config_entry_id == entry.entry_id
        and item.platform == DOMAIN
        and (
            item.unique_id in member_ids
            or item.config_subentry_id == parent_id
        )
    })
    references: list[dict[str, Any]] = []
    possible_references: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []

    # Runtime finders include automations, scripts, scenes and groups. A missing
    # finder or a finder exception is a coverage gap, never evidence of no use.
    finders = _finders()
    for expected in ("automations", "scripts", "scenes", "groups"):
        if expected not in finders:
            errors.append({"source": expected, "reason": "finder_unavailable"})
    try:
        text_index = await async_create_text_index(hass)
    except Exception as err:  # noqa: BLE001
        text_index = None
        errors.append({"source": "runtime_text_index", "reason": type(err).__name__})

    for entity_id in entity_ids:
        for kind, finder in finders.items():
            try:
                found = set(finder(hass, entity_id))
            except Exception as err:  # noqa: BLE001
                errors.append({"source": kind, "entity_id": entity_id, "reason": type(err).__name__})
                continue
            for config_entity in sorted(found):
                references.append({
                    "source": kind,
                    "entity_id": entity_id,
                    "location": config_entity,
                    "name": (hass.states.get(config_entity).name if hass.states.get(config_entity) else config_entity),
                })
            if text_index is not None and kind in ("automations", "scripts"):
                for config_entity in sorted(text_index.find(kind, entity_id) - found):
                    possible_references.append({
                        "source": kind,
                        "entity_id": entity_id,
                        "location": config_entity,
                        "name": (hass.states.get(config_entity).name if hass.states.get(config_entity) else config_entity),
                        "reason": "entity_id_found_in_loaded_config_text_not_confirmed_by_runtime_finder",
                    })

    yaml_scan: dict[str, Any] = {}
    blueprint_scan: dict[str, Any] = {}
    dashboard_scan: dict[str, Any] = {}
    try:
        overview = await async_build_overview(
            hass, entry, include_discovery=True, include_logical_details=True
        )
        discovery = overview.get("configuration_discovery", {})
        yaml_scan = discovery.get("yaml_entity_references", {})
        for item in yaml_scan.get("references", []):
            if item.get("entity_id") in entity_ids:
                references.append({
                    "source": "yaml",
                    "entity_id": item.get("entity_id"),
                    "path": item.get("path"),
                    "line": item.get("line"),
                    "location": item.get("field"),
                })
        blueprint_scan = discovery.get("blueprint_references", {})
        for item in blueprint_scan.get("references", []):
            if item.get("entity_id") in entity_ids:
                references.append({
                    "source": "blueprint",
                    "entity_id": item.get("entity_id"),
                    "path": item.get("path"),
                    "line": item.get("line"),
                    "location": item.get("field"),
                })
        logical_device = dr.async_get(hass).async_get_device_by_identifier(
            (DOMAIN, parent_id), entry.entry_id
        )
        logical_device_id = logical_device.id if logical_device is not None else None
        device_finders = _device_reference_finders()
        if logical_device_id:
            for expected in ("automation_device", "script_device"):
                if expected not in device_finders:
                    errors.append({"source": expected, "reason": "finder_unavailable"})
            for source, finder in device_finders.items():
                try:
                    for config_entity in sorted(set(finder(hass, logical_device_id))):
                        state = hass.states.get(config_entity)
                        references.append({
                            "source": source,
                            "device_id": logical_device_id,
                            "location": config_entity,
                            "name": state.name if state is not None else config_entity,
                        })
                except Exception as err:  # noqa: BLE001
                    errors.append({
                        "source": source,
                        "device_id": logical_device_id,
                        "reason": type(err).__name__,
                    })
            for source, scan in (
                ("yaml_device_id", yaml_scan),
                ("blueprint_device_id", blueprint_scan),
            ):
                for item in scan.get("device_references", []):
                    if item.get("device_id") == logical_device_id:
                        references.append({
                            "source": source,
                            "device_id": logical_device_id,
                            "path": item.get("path"),
                            "line": item.get("line"),
                            "location": item.get("field"),
                        })
        dashboard_scan = overview.get("dashboard_entity_references", {})
        for item in dashboard_scan.get("references", []):
            if item.get("entity_id") in entity_ids:
                possible_references.append({
                    "source": "dashboard",
                    "entity_id": item.get("entity_id"),
                    "dashboard": item.get("dashboard_title") or item.get("dashboard"),
                    "view": item.get("view_title"),
                    "location": item.get("location"),
                    "reason": "dashboard_text_candidate_not_proof_of_executable_usage",
                })
    except Exception as err:  # noqa: BLE001
        errors.append({"source": "configuration_discovery", "reason": type(err).__name__})

    # Dynamic fields with a literal fingerprint matching one of this device's
    # logical entity IDs are possible references, not proven references. Fields
    # without attributable IDs remain explicit coverage gaps.
    for source, scan in (("yaml", yaml_scan), ("blueprints", blueprint_scan)):
        allowed_statuses = ("complete", "not_present") if source == "blueprints" else ("complete",)
        if scan.get("scan_status") not in allowed_statuses:
            errors.append({"source": source, "reason": "scan_incomplete"})
        selected_hashes = {
            hashlib.sha256(entity_id.encode("utf-8")).hexdigest()
            for entity_id in entity_ids
        }
        for item in scan.get("dynamic_fields", []):
            hashes = set(item.get("literal_entity_id_hashes", []))
            if hashes.intersection(selected_hashes):
                possible_references.append({
                    "source": f"{source}_dynamic",
                    "path": item.get("path"),
                    "line": item.get("line"),
                    "location": item.get("field"),
                    "reason": item.get("reason") or "dynamic_reference_not_evaluated",
                })
            # Dynamic fields without a matching entity fingerprint cannot
            # be assigned to this logical device. They remain in the global
            # discovery inventory and must not become a per-device scan error.
        # template_fields is a broad inventory of every Jinja scalar in the
        # scanned YAML, including unrelated templates such as sensor states,
        # labels and notifications. Only dynamic_fields are constrained to
        # entity/device/group reference fields. Treating every other template
        # scalar as a deletion coverage error made unrelated templates block
        # every logical-device deletion, often producing hundreds of false
        # uncertainty messages. Relevant dynamic reference fields are already
        # classified above (possible when attributable, otherwise left in the
        # global discovery inventory by policy).
        for item in scan.get("errors", []):
            errors.append({
                "source": source,
                "path": item.get("path"),
                "line": item.get("line"),
                "reason": item.get("reason") or "scan_error",
            })

    if dashboard_scan.get("scan_status") != "complete":
        errors.append({"source": "dashboards", "reason": "scan_incomplete"})
    integration_scope_cache: dict[str, tuple[set[str], bool]] = {}
    for item in dashboard_scan.get("dynamic_references", []):
        matching_ids = sorted(set(item.get("entity_ids", [])).intersection(entity_ids))
        scope_incomplete = False
        for integration_domain in item.get("bounded_integration_domains", []):
            if integration_domain not in integration_scope_cache:
                integration_scope_cache[integration_domain] = integration_scope_entity_ids(
                    hass, integration_domain
                )
            scoped_ids, complete = integration_scope_cache[integration_domain]
            if not complete:
                scope_incomplete = True
            matching_ids.extend(sorted(set(entity_ids).intersection(scoped_ids)))
        matching_ids = sorted(set(matching_ids))
        if matching_ids:
            possible_references.append({
                "source": "dashboard_dynamic",
                "entity_id": matching_ids[0],
                "dashboard": item.get("dashboard_title") or item.get("dashboard"),
                "view": item.get("view_title"),
                "location": item.get("location"),
                "reason": item.get("reason") or "dashboard_dynamic_reference_not_evaluated",
            })
        elif (
            scope_incomplete
            or item.get("unbounded")
            or item.get("opaque_lookup")
            or (
                not item.get("entity_ids")
                and not item.get("bounded_integration_domains")
            )
        ):
            # Missing integration roots or a traversal-limit hit cannot prove
            # that the selected entity is absent from a bounded live scope.
            errors.append({
                "source": "dashboards",
                "dashboard": item.get("dashboard_title") or item.get("dashboard"),
                "location": item.get("location"),
                "reason": (
                    "dynamic_reference_scope_incomplete"
                    if scope_incomplete else "dynamic_reference_cannot_be_attributed"
                ),
            })
    # Auto-generated/strategy dashboards derive their cards from the current
    # entity registry. They adapt when an entity is removed and contain no
    # persisted reference that can be left dangling, so they are informational
    # rather than a per-device deletion coverage gap.
    for item in dashboard_scan.get("skipped", []):
        errors.append({
            "source": "dashboards",
            "dashboard": item.get("title") or item.get("url_path"),
            "reason": item.get("reason") or "dashboard_not_inspected",
        })

    # De-duplicate without losing the source/location distinction.
    unique: dict[tuple[Any, ...], dict[str, Any]] = {}
    for item in references:
        key = (
            item.get("source"), item.get("entity_id"), item.get("device_id"),
            item.get("path"), item.get("line"), item.get("dashboard"), item.get("location"),
        )
        unique[key] = item
    references = sorted(
        unique.values(),
        key=lambda item: (
            str(item.get("source")), str(item.get("entity_id") or item.get("device_id")),
            str(item.get("path") or item.get("dashboard") or item.get("location") or ""),
            int(item.get("line") or 0),
        ),
    )
    possible_unique: dict[tuple[Any, ...], dict[str, Any]] = {}
    for item in possible_references:
        key = (
            item.get("source"), item.get("entity_id"), item.get("path"),
            item.get("line"), item.get("dashboard"), item.get("location"),
        )
        possible_unique[key] = item
    possible_references = sorted(
        possible_unique.values(),
        key=lambda item: (
            str(item.get("source")), str(item.get("entity_id") or ""),
            str(item.get("path") or item.get("dashboard") or item.get("location") or ""),
            int(item.get("line") or 0),
        ),
    )
    scan_status = "partial" if errors else "complete"
    migration_summary = _logical_delete_migration_summary(
        entry.runtime_data.storage, parent_id, members, set(entity_ids)
    )
    # Bind confirmation to the exact reference and migration inventory.
    # If a new reference appears (or scan coverage changes) after preview,
    # apply must stop and require the user to review the updated result.
    token_payload = {
        "parent_id": parent_id,
        "entity_ids": entity_ids,
        "references": references,
        "reference_count": len(references),
        "possible_references": possible_references,
        "possible_reference_count": len(possible_references),
        "scan_status": scan_status,
        "scan_errors": errors,
        "capability_count": len(members),
        **migration_summary,
    }
    preview_token = hashlib.sha256(
        json.dumps(token_payload, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
    ).hexdigest()
    return {
        **token_payload,
        "preview_token": preview_token,
        "reversible": False,
        "deletion_mode": "irreversible",
    }


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/whole_replacement_preview",
    vol.Required("parent_id"): str,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_whole_replacement_preview(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Preview a full physical-device replacement from a logical parent."""
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.state is not ConfigEntryState.LOADED:
            continue
        storage = entry.runtime_data.storage
        async with storage.migration_lock:
            try:
                result = _build_whole_replacement_preview(
                    hass, entry, msg["parent_id"], set(storage.list_ignored_devices())
                )
            except ValueError as err:
                # Preserve the specific reason and diagnostic context for the
                # frontend instead of collapsing every preview failure into
                # the same generic WebSocket error.
                error_code = str(err).split(":", 1)[0]
                await async_send_translated_error(
                    hass, connection, msg["id"], error_code, str(err)
                )
                return
        connection.send_result(msg["id"], result)
        return
    await async_send_translated_error(hass, connection, msg["id"], "not_loaded", "Smart Device Manager is niet geladen")


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/whole_replacement_apply",
    vol.Required("parent_id"): str,
    vol.Required("candidate_device_id"): str,
    vol.Required("preview_token"): str,
    vol.Required("candidate_entities"): {str: str},
    vol.Required("missing_capability_ids"): [str],
    vol.Optional("missing_action"): vol.In(["keep"]),
    vol.Optional("button_action_mapping", default={}): {str: str},
    vol.Optional("button_new_event_types", default=[]): [str],
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_whole_replacement_apply(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Revalidate and atomically update all selected capabilities."""
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.state is not ConfigEntryState.LOADED:
            continue
        storage = entry.runtime_data.storage
        async with storage.migration_lock:
            try:
                preview = _build_whole_replacement_preview(
                    hass, entry, msg["parent_id"], set(storage.list_ignored_devices())
                )
                if msg["preview_token"] != preview["preview_token"]:
                    raise ValueError("whole_replacement_preview_stale")
                if preview.get("replacement_kind") == "zigbee_button":
                    if msg["candidate_entities"] or msg["missing_capability_ids"]:
                        raise ValueError("whole_replacement_button_payload_invalid")
                    result = _apply_button_replacement(
                        hass, entry, preview, msg["candidate_device_id"],
                        msg.get("button_action_mapping", {}),
                        msg.get("button_new_event_types", []),
                        set(storage.list_ignored_devices()),
                    )
                    hass.bus.async_fire("sdm_config_updated")
                    connection.send_result(msg["id"], result)
                    return
                device = next(
                    (item for item in preview["devices"] if item["device_id"] == msg["candidate_device_id"]),
                    None,
                )
                if device is None:
                    raise ValueError("whole_replacement_candidate_device_stale")
                members = {
                    item.subentry_id: item
                    for item in _replacement_lineage_members(entry, msg["parent_id"])
                }
                submitted = msg["candidate_entities"]
                if set(submitted) - set(members):
                    raise ValueError("whole_replacement_unknown_capability")
                available = {
                    capability["logical_id"]: {
                        item["entity_id"] for item in capability["candidates"]
                    }
                    for capability in device["capabilities"]
                }
                candidate_lineages: dict[str, str] = {}
                for logical_id, candidate_id in submitted.items():
                    lineage_id = _replacement_lineage_id(members[logical_id], entry)
                    previous_lineage = candidate_lineages.get(candidate_id)
                    if previous_lineage is not None and previous_lineage != lineage_id:
                        raise ValueError("whole_replacement_candidate_entity_reused")
                    candidate_lineages[candidate_id] = lineage_id
                mappings = []
                for logical_id, candidate_id in submitted.items():
                    if candidate_id not in available.get(logical_id, set()):
                        raise ValueError("whole_replacement_mapping_stale")
                    subentry = members[logical_id]
                    mappings.append({
                        "subentry": subentry,
                        "source_entity": subentry.data.get(CONF_SOURCE_PRIMARY),
                        "candidate_entity": candidate_id,
                        "source_role": "primary",
                    })
                missing_ids = sorted(set(members) - set(submitted))
                if sorted(msg["missing_capability_ids"]) != missing_ids:
                    raise ValueError("whole_replacement_missing_set_changed")
                if missing_ids and msg.get("missing_action") != "keep":
                    raise ValueError("whole_replacement_missing_choice_required")
                missing = [
                    {
                        "logical_id": logical_id,
                        "name": members[logical_id].data.get("name", members[logical_id].title),
                        "entity_id": _logical_entity_id_for_subentry(hass, entry, members[logical_id]),
                    }
                    for logical_id in missing_ids
                ]
                if not mappings:
                    raise ValueError("whole_replacement_no_mappings")
                _apply_subentry_source_updates(
                    hass, entry, mappings, missing, "keep" if missing else None
                )
            except ValueError as err:
                # Keep the originating validation/update code. The frontend
                # needs it to explain the failure instead of silently restarting
                # the device-selection flow with a generic message.
                detail = str(err)
                specific_code = detail.split(":", 1)[0]
                error_code = (
                    "whole_replacement_preview_stale"
                    if detail == "whole_replacement_preview_stale"
                    else specific_code
                    if specific_code.startswith(("whole_replacement_", "parent_replacement_"))
                    else "whole_replacement_blocked"
                )
                _LOGGER.warning(
                    "Whole-device replacement blocked (%s): %s",
                    error_code,
                    detail,
                )
                await async_send_translated_error(
                    hass, connection, msg["id"], error_code, detail
                )
                return
            except Exception as err:  # noqa: BLE001
                _LOGGER.exception("Unexpected whole-device replacement failure")
                await async_send_translated_error(hass, connection, msg["id"], "whole_replacement_failed", type(err).__name__)
                return
        hass.bus.async_fire("sdm_config_updated")
        connection.send_result(msg["id"], {
            "success": True,
            "parent_id": msg["parent_id"],
            "candidate_device_id": msg["candidate_device_id"],
            "updated_capabilities": sorted(submitted),
            "suspended_capabilities": missing_ids,
        })
        return
    await async_send_translated_error(hass, connection, msg["id"], "not_loaded", "Smart Device Manager is niet geladen")


def _json_safe(value: Any) -> Any:
    """Convert registry and config-entry metadata to strict JSON primitives."""
    if isinstance(value, Mapping):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(item) for item in value]
    if hasattr(value, "value") and isinstance(value.value, (str, int, float, bool)):
        return value.value
    if hasattr(value, "isoformat") and callable(value.isoformat):
        return value.isoformat()
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def _logical_delete_snapshot(
    entry: Any,
    members: list[Any],
    registry_entities: list[Any],
    logical_device: Any | None,
    storage: Any,
    parent_id: str,
) -> dict[str, Any]:
    """Capture SDM-only state and registry metadata for manual recovery."""
    subentries = [
        {
            "subentry_id": item.subentry_id,
            "subentry_type": item.subentry_type,
            "title": item.title,
            "unique_id": item.unique_id,
            "data": _json_safe(item.data),
        }
        for item in members
    ]
    entity_fields = (
        "entity_id", "unique_id", "platform", "domain", "config_entry_id",
        "config_subentry_id", "device_id", "area_id", "disabled_by",
        "entity_category", "hidden_by", "icon", "id", "labels", "name",
        "object_id_base", "options", "original_device_class", "original_icon",
        "original_name", "suggested_object_id", "supported_features",
        "translation_key", "unit_of_measurement", "aliases", "categories",
        "capabilities", "has_entity_name", "created_at", "modified_at",
    )
    entities = [
        {field: _json_safe(getattr(item, field, None)) for field in entity_fields}
        for item in registry_entities
    ]
    device_fields = (
        "id", "identifiers", "connections", "config_entries",
        "config_entries_subentries", "area_id", "manufacturer", "model",
        "name", "name_by_user", "sw_version", "hw_version", "via_device_id",
        "labels", "disabled_by", "entry_type", "serial_number", "created_at",
        "modified_at", "configuration_url",
    )
    device_snapshot = (
        {field: _json_safe(getattr(logical_device, field, None)) for field in device_fields}
        if logical_device is not None else None
    )
    return {
        "config_entry_id": entry.entry_id,
        "parent_id": (
            members[0].data.get(CONF_LOGICAL_DEVICE_PARENT_ID)
            or members[0].subentry_id
        ) if members else None,
        "subentries": subentries,
        "entity_registry": entities,
        "device_registry": device_snapshot,
        "physical_sources_preserved": True,
        "restore_supported": False,
        "migration_state": storage.snapshot_logical_device_migration_state(
            {parent_id} | {item.subentry_id for item in members},
            {item.entity_id for item in registry_entities},
        ),
    }


def _async_update_entry_without_listeners(
    hass: HomeAssistant, entry: Any, **kwargs: Any
) -> None:
    """Persist a transactional subentry update without starting a reload mid-transaction.

    ConfigEntryManager normally fires update listeners immediately. For deletion,
    that can reload SDM while its recovery journal is still being rolled back.
    The caller schedules the listeners only after the transaction commits.
    """
    listeners = list(entry.update_listeners)
    entry.update_listeners.clear()
    try:
        hass.config_entries._async_update_entry(entry, **kwargs)
    finally:
        entry.update_listeners.extend(listeners)


def _schedule_config_entry_update_listeners(
    hass: HomeAssistant, entry: Any
) -> None:
    """Run the Config Entry update listeners after a committed transaction."""
    for listener in tuple(entry.update_listeners):
        hass.async_create_task(
            listener(hass, entry),
            "config entry update listener"
            f" {entry.title} {entry.domain} {entry.domain}",
        )


def _restore_logical_delete_state(
    hass: HomeAssistant,
    entry: Any,
    parent_id: str,
    original_subentries: dict[str, Any],
    snapshot: dict[str, Any],
) -> None:
    """Restore the exact SDM registry/subentry state after a failed deletion."""
    # Restore the parent/child subentry graph first. This is synchronous and
    # schedules at most one integration reload; no event-loop yield occurs
    # before the registry entries below have been restored.
    if set(entry.subentries) != set(original_subentries):
        _async_update_entry_without_listeners(
            hass, entry, subentries=original_subentries
        )

    device_snapshot = snapshot.get("device_registry")
    device_registry = dr.async_get(hass)
    logical_device = device_registry.async_get_device_by_identifier(
        (DOMAIN, parent_id), entry.entry_id
    )
    if logical_device is None and isinstance(device_snapshot, dict):
        identifiers = {
            tuple(value) for value in device_snapshot.get("identifiers", [])
        }
        connections = {
            tuple(value) for value in device_snapshot.get("connections", [])
        }
        entry_type = device_snapshot.get("entry_type")
        if entry_type:
            entry_type = dr.DeviceEntryType(entry_type)
        logical_device = device_registry.async_get_or_create(
            config_entry_id=entry.entry_id,
            config_subentry_id=parent_id,
            identifiers=identifiers,
            connections=connections,
            configuration_url=device_snapshot.get("configuration_url"),
            entry_type=entry_type,
            hw_version=device_snapshot.get("hw_version"),
            manufacturer=device_snapshot.get("manufacturer"),
            model=device_snapshot.get("model"),
            name=device_snapshot.get("name"),
            serial_number=device_snapshot.get("serial_number"),
            sw_version=device_snapshot.get("sw_version"),
            via_device_id=device_snapshot.get("via_device_id"),
        )
    if (
        isinstance(device_snapshot, dict)
        and logical_device is not None
        and logical_device.id != device_snapshot.get("id")
    ):
        raise RuntimeError("SDM-logisch apparaat kon niet met hetzelfde registry-ID worden hersteld")

    entity_registry = er.async_get(hass)
    for item in snapshot.get("entity_registry", []):
        entity_id = item.get("entity_id")
        if not isinstance(entity_id, str) or entity_registry.async_get(entity_id):
            continue
        # EntityRegistry.async_remove retains a DeletedRegistryEntry. Recreating
        # the same (domain, platform, unique_id) restores its original entity_id,
        # registry UUID, aliases, options, labels and user metadata.
        hass.states.async_remove(entity_id)
        category = item.get("entity_category")
        kwargs: dict[str, Any] = {
            "config_entry": entry,
            "config_subentry_id": item.get("config_subentry_id"),
            "device_id": item.get("device_id"),
            "entity_category": EntityCategory(category) if category else None,
            "original_device_class": item.get("original_device_class"),
            "original_icon": item.get("original_icon"),
            "original_name": item.get("original_name"),
            "supported_features": item.get("supported_features"),
            "translation_key": item.get("translation_key"),
            "unit_of_measurement": item.get("unit_of_measurement"),
            "capabilities": item.get("capabilities"),
        }
        if item.get("has_entity_name") is not None:
            kwargs["has_entity_name"] = bool(item["has_entity_name"])
        restored = entity_registry.async_get_or_create(
            item["domain"], item["platform"], item["unique_id"], **kwargs
        )
        if restored.entity_id != entity_id:
            if entity_registry.async_get(entity_id) is not None:
                raise RuntimeError(
                    f"Entity-ID {entity_id} is intussen door een andere entiteit bezet"
                )
            restored = entity_registry.async_update_entity(
                restored.entity_id, new_entity_id=entity_id
            )
        if restored.entity_id != entity_id or restored.id != item.get("id"):
            raise RuntimeError(
                f"Entity Registry kon {entity_id} niet exact herstellen"
            )


async def _rollback_logical_delete(
    hass: HomeAssistant,
    entry: Any,
    storage: Any,
    parent_id: str,
    original_subentries: dict[str, Any],
    snapshot: dict[str, Any],
    logical_device_name: str | None,
    recovery_id: str,
    cause: Exception,
) -> bool:
    """Restore every SDM structure if a deletion transaction cannot finish."""
    try:
        # Restore synchronously before the first await: a queued Config Entry
        # reload must not observe a partially deleted registry/subentry graph.
        _restore_logical_delete_state(
            hass, entry, parent_id, original_subentries, snapshot
        )
        migration_state = snapshot.get("migration_state")
        if isinstance(migration_state, dict):
            await storage.async_restore_logical_device_migration_state(migration_state)
    except Exception as rollback_error:  # noqa: BLE001
        _LOGGER.critical(
            "Logical-device deletion rollback failed; recovery snapshot %s requires manual recovery",
            recovery_id,
            exc_info=True,
        )
        try:
            await storage.async_update_logical_delete_recovery(
                recovery_id,
                status="partial_failure",
                error=f"{type(cause).__name__}; rollback: {type(rollback_error).__name__}",
            )
        except Exception:  # noqa: BLE001
            _LOGGER.critical(
                "Could not persist failed logical deletion rollback status",
                exc_info=True,
            )
        await _log_logical_delete_event(
            storage,
            severity="error",
            title="Herstel van verwijdering mislukt",
            message=(
                f"Verwijdering kon niet worden afgerond en automatisch herstel is "
                f"niet volledig gelukt. Herstelmomentopname {recovery_id}; handmatig "
                "herstel is vereist."
            ),
            logical_device_name=logical_device_name,
            recovery_id=recovery_id,
        )
        return False

    try:
        await storage.async_update_logical_delete_recovery(
            recovery_id, status="rolled_back", error=str(cause)
        )
        # A Config Entry reload may have replaced runtime_data while the
        # original Store was saving. Bring the active Store's in-memory journal
        # up to date as well, so the panel immediately sees the terminal state.
        current_storage = getattr(
            getattr(entry, "runtime_data", None), "storage", None
        )
        if (
            current_storage is not None
            and current_storage is not storage
            and recovery_id in current_storage.data.get("logical_delete_recovery", {})
            and current_storage.data["logical_delete_recovery"][recovery_id].get("status")
            in {"applying", "completed"}
        ):
            await current_storage.async_update_logical_delete_recovery(
                recovery_id, status="rolled_back", error=str(cause)
            )
    except Exception:  # noqa: BLE001
        _LOGGER.critical(
            "Logical-device deletion was rolled back but its journal status could not be updated",
            exc_info=True,
        )
    await _log_logical_delete_event(
        storage,
        severity="warning",
        title="Verwijdering afgebroken en teruggedraaid",
        message=(
            "De verwijdering is niet uitgevoerd. Alle SDM-subentries, "
            "Entity Registry-vermeldingen en het logische SDM-apparaat zijn hersteld."
        ),
        logical_device_name=logical_device_name,
        recovery_id=recovery_id,
    )
    return True


async def _log_logical_delete_event(
    storage: Any,
    *,
    severity: str,
    title: str,
    message: str,
    logical_device_name: str | None,
    recovery_id: str | None,
) -> None:
    """Persist an operator-visible audit event without exposing snapshot data."""
    try:
        await storage.async_add_log_event(
            event_type="recovery",
            severity=severity,
            title=title,
            message=message,
            logical_device_name=logical_device_name,
            reference=recovery_id,
        )
    except Exception:  # noqa: BLE001
        _LOGGER.exception("Could not persist logical-device deletion audit event")


def _logical_entity_id_for_subentry(hass: HomeAssistant, entry: Any, subentry: Any) -> str | None:
    """Return the SDM entity registry ID belonging to one logical subentry."""
    for item in er.async_get(hass).entities.values():
        if item.config_entry_id == entry.entry_id and item.platform == DOMAIN and item.unique_id == subentry.subentry_id:
            return item.entity_id
    return None


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/logical_delete_preview",
    vol.Required("parent_id"): str,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_logical_delete_preview(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Preview all known references before deleting an entire logical parent."""
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.state is not ConfigEntryState.LOADED:
            continue
        storage = entry.runtime_data.storage
        async with storage.migration_lock:
            try:
                result = await _scan_parent_usage(hass, entry, msg["parent_id"])
            except ValueError as err:
                await async_send_translated_error(hass, connection, msg["id"], "logical_delete_blocked", str(err))
                return
        connection.send_result(msg["id"], result)
        return
    await async_send_translated_error(hass, connection, msg["id"], "not_loaded", "Smart Device Manager is niet geladen")


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/logical_delete_apply",
    vol.Required("parent_id"): str,
    vol.Required("force"): bool,
    vol.Required("confirm_irreversible"): bool,
    vol.Required("preview_token"): str,
    vol.Optional("migration_retention"): vol.In(["keep", "delete"]),
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_logical_delete_apply(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Delete only SDM subentries and SDM entity-registry rows, never sources."""
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.state is not ConfigEntryState.LOADED:
            continue
        storage = entry.runtime_data.storage
        async with storage.migration_lock:
            recovery_id: str | None = None
            logical_device_name: str | None = None
            original_subentries: dict[str, Any] = {}
            snapshot: dict[str, Any] | None = None
            mutation_started = False
            try:
                scan = await _scan_parent_usage(hass, entry, msg["parent_id"])
                if msg["preview_token"] != scan["preview_token"]:
                    raise ValueError("logical_delete_preview_stale")
                if not msg["confirm_irreversible"]:
                    raise ValueError("logical_delete_confirmation_required")
                if (
                    scan["reference_count"]
                    or scan.get("possible_reference_count", 0)
                    or scan["scan_status"] != "complete"
                ) and not msg["force"]:
                    raise ValueError(
                        "logical_delete_references_found"
                        if (
                            scan["reference_count"]
                            or scan.get("possible_reference_count", 0)
                        )
                        else "logical_delete_scan_incomplete"
                    )
                members = _parent_members(entry, msg["parent_id"])
                if not members:
                    raise ValueError("logical_device_not_found")
                logical_device_name = members[0].data.get("name", members[0].title)
                original_subentries = dict(entry.subentries)
                member_ids = {item.subentry_id for item in members}
                entity_registry = er.async_get(hass)
                device_registry = dr.async_get(hass)
                logical_device = device_registry.async_get_device_by_identifier(
                    (DOMAIN, msg["parent_id"]), entry.entry_id
                )
                entity_rows = [
                    item
                    for item in entity_registry.entities.values()
                    if item.config_entry_id == entry.entry_id
                    and item.platform == DOMAIN
                    and (
                        item.unique_id in member_ids
                        or item.config_subentry_id == msg["parent_id"]
                        or (
                            logical_device is not None
                            and item.device_id == logical_device.id
                        )
                    )
                ]
                migration_state = storage.snapshot_logical_device_migration_state(
                    member_ids | {msg["parent_id"]},
                    {item.entity_id for item in entity_rows},
                )
                migration_summary = _logical_delete_migration_summary(
                    storage,
                    msg["parent_id"],
                    members,
                    {item.entity_id for item in entity_rows},
                    migration_state,
                )
                migration_retention = msg.get("migration_retention")
                if not msg["force"] and migration_summary["migration_blocked"]:
                    raise ValueError("logical_delete_migration_rollback_required")
                if (
                    not msg["force"]
                    and migration_summary["migration_transaction_count"] > 0
                    and migration_retention not in {"keep", "delete"}
                ):
                    raise ValueError("logical_delete_migration_retention_required")
                if msg["force"]:
                    migration_retention = "delete"
                snapshot = _logical_delete_snapshot(
                    entry, members, entity_rows, logical_device, storage, msg["parent_id"]
                )
                # The exact SDM-only snapshot is durably stored and verified
                # before the first irreversible mutation.
                recovery_id = await storage.async_create_logical_delete_recovery(
                    msg["parent_id"], snapshot
                )
                await storage.async_update_logical_delete_recovery(
                    recovery_id, status="applying"
                )
                mutation_started = True
                # Remove SDM entity-registry rows and the SDM-owned logical
                # device first. Physical source entities/devices are untouched.
                for entity in entity_rows:
                    entity_registry.async_remove(entity.entity_id)
                    hass.states.async_remove(entity.entity_id)
                remaining_device_entities = (
                    [
                        item.entity_id
                        for item in entity_registry.entities.values()
                        if logical_device is not None
                        and item.device_id == logical_device.id
                    ]
                    if logical_device is not None else []
                )
                deleted_device_registry_entry = False
                if logical_device is not None and not remaining_device_entities:
                    device_registry.async_remove_device(logical_device.id)
                    deleted_device_registry_entry = True
                # Keep or remove migration history only after every linked
                # rollback has been verified. Capability snapshots are always
                # removed because their logical device no longer exists.
                migration_state_to_remove = snapshot["migration_state"]
                if migration_retention == "keep":
                    migration_state_to_remove = {
                        "logical_ids": migration_state_to_remove.get("logical_ids", []),
                        "transactions": {},
                        "backups": {},
                        "capability_snapshots": migration_state_to_remove.get("capability_snapshots", {}),
                        "capability_pending": migration_state_to_remove.get("capability_pending", {}),
                        "logbook_events": {},
                    }
                migration_cleanup = await storage.async_remove_logical_device_migration_state(
                    migration_state_to_remove
                )
                remaining_subentries = {
                    subentry_id: subentry
                    for subentry_id, subentry in entry.subentries.items()
                    if subentry_id not in member_ids
                }
                # One grouped update avoids a transient parent/child mismatch.
                _async_update_entry_without_listeners(
                    hass, entry, subentries=remaining_subentries
                )
                # Update listeners are still held. Finalize only after the
                # config-entry graph and migration cleanup have both committed.
                await storage.async_update_logical_delete_recovery(
                    recovery_id, status="completed"
                )
            except ValueError as err:
                if mutation_started and recovery_id and snapshot is not None:
                    rolled_back = await _rollback_logical_delete(
                        hass, entry, storage, msg["parent_id"], original_subentries,
                        snapshot, logical_device_name, recovery_id, err,
                    )
                    if rolled_back:
                        await async_send_translated_error(
                            hass, connection, msg["id"], "logical_delete_rolled_back",
                            "Verwijdering is afgebroken. Alle SDM-subentries en "
                            "Entity Registry-vermeldingen zijn teruggezet; er is niets verwijderd.",
                        )
                    else:
                        await async_send_translated_error(
                            hass, connection, msg["id"], "logical_delete_partial_failure",
                            "Verwijdering kon niet volledig worden teruggedraaid. "
                            f"Herstelmomentopname {recovery_id} is bewaard; handmatig herstel is vereist.",
                        )
                    return
                error_code = (
                    "logical_delete_preview_stale"
                    if str(err) == "logical_delete_preview_stale"
                    else "logical_delete_blocked"
                )
                await async_send_translated_error(
                    hass, connection, msg["id"], error_code, str(err)
                )
                return
            except Exception as err:  # noqa: BLE001
                if not mutation_started or not recovery_id or snapshot is None:
                    await async_send_translated_error(
                        hass, connection, msg["id"], "logical_delete_blocked",
                        "De verwijderingsvoorbereiding kon niet veilig worden vastgelegd. Er is niets verwijderd.",
                    )
                    return
                rolled_back = await _rollback_logical_delete(
                    hass, entry, storage, msg["parent_id"], original_subentries,
                    snapshot, logical_device_name, recovery_id, err,
                )
                if rolled_back:
                    await async_send_translated_error(
                        hass, connection, msg["id"], "logical_delete_rolled_back",
                        "Verwijdering is afgebroken. Alle SDM-subentries en "
                        "Entity Registry-vermeldingen zijn teruggezet; er is niets verwijderd.",
                    )
                else:
                    await async_send_translated_error(
                        hass, connection, msg["id"], "logical_delete_partial_failure",
                        "Verwijdering kon niet volledig worden teruggedraaid. "
                        f"Herstelmomentopname {recovery_id} is bewaard; handmatig herstel is vereist.",
                    )
                return

            recovery_status = "completed"
            # The config-entry write is durable, but listeners were held until
            # the deletion journal reached its terminal state. A reload is now
            # safe and cannot race a rollback journal update.
            _schedule_config_entry_update_listeners(hass, entry)

        hass.bus.async_fire("sdm_config_updated")
        connection.send_result(msg["id"], {
            "success": True,
            "parent_id": msg["parent_id"],
            "deleted_subentries": len(member_ids),
            "deleted_registry_entities": len(entity_rows),
            "deleted_device_registry_entry": deleted_device_registry_entry,
            "remaining_device_entities": remaining_device_entities,
            "physical_sources_preserved": True,
            "reversible": False,
            "recovery_snapshot_id": recovery_id,
            "recovery_snapshot_status": recovery_status,
            "deleted_migration_transactions": migration_cleanup["transactions"],
            "deleted_migration_backups": migration_cleanup["backups"],
            "deleted_capability_snapshots": migration_cleanup["capability_snapshots"],
            "deleted_capability_pending": migration_cleanup["capability_pending"],
            "deleted_migration_log_events": migration_cleanup["logbook_events"],
            "migration_history_retained": migration_retention == "keep",
        })
        return
    await async_send_translated_error(hass, connection, msg["id"], "not_loaded", "Smart Device Manager is niet geladen")

"""WebSocket-opdrachten voor YAML-migratie van logische apparaten."""

from __future__ import annotations

import hashlib
import logging
import time

from types import MappingProxyType
from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntryState, ConfigSubentry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .adapters.home_assistant.capabilities import build_device_capability_snapshot
from .websocket_errors import async_send_translated_error

from .const import (
    CONF_LOGICAL_DEVICE_ORIGIN_ID,
    CONF_LOGICAL_DEVICE_ORIGIN_SOURCE_ID,
    CONF_LOGICAL_DEVICE_PARENT_ID,
    CONF_LOGICAL_TYPE,
    CONF_PARTIAL_MIGRATION_DEVICE,
    CONF_SOURCE_FALLBACK,
    CONF_SOURCE_PRIMARY,
    CONF_SOURCE_SUSPENDED,
    CONF_SOURCE_REPLACEMENT_HISTORY,
    DOMAIN,
    SUBENTRY_LOGICAL_DEVICE,
)
from .core.migration import (
    build_yaml_migration_plan,
    select_yaml_migration_references,
)
from .core.dashboard_migration import async_prepare_dashboard_storage_changes
from .core.group_migration import build_ui_group_migration_plan_for_sources
from .core.async_utils import async_add_executor_job_and_wait
from .core.migration_files import _read_safe_snapshot
from .core.migration_execution import (
    MigrationFileError,
    _async_apply_yaml_migration_locked,
    _preexisting_sdm_reference_manifest,
    async_rollback_yaml_migration,
    async_preview_preexisting_rollback_choice,
    async_preview_current_source_rollback,
)
from .overview import async_build_overview

_LOGGER = logging.getLogger(__name__)



async def _build_rollback_current_source_inventory(
    hass: HomeAssistant, entry: Any
) -> dict[str, dict[str, Any]]:
    """Read the current physical source without running overview reconciliation."""
    registry = er.async_get(hass)
    logical_entities = {
        entity_entry.unique_id: entity_entry
        for entity_entry in registry.entities.values()
        if entity_entry.platform == DOMAIN
        and entity_entry.config_entry_id == entry.entry_id
    }
    inventory: dict[str, dict[str, Any]] = {}
    for subentry_id, subentry in entry.subentries.items():
        if subentry.subentry_type != SUBENTRY_LOGICAL_DEVICE:
            continue
        logical_entity = logical_entities.get(subentry_id)
        if logical_entity is None:
            continue
        data = subentry.data
        source_entity_id = data.get(CONF_SOURCE_PRIMARY)
        if data.get(CONF_SOURCE_SUSPENDED) is True or not isinstance(
            source_entity_id, str
        ):
            inventory[logical_entity.entity_id] = {
                "status": "source_unavailable",
                "reason": "rollback_current_source_unavailable",
            }
            continue
        source_entry = registry.async_get(source_entity_id)
        if (
            source_entry is None
            or source_entry.platform == DOMAIN
            or not isinstance(source_entry.entity_id, str)
        ):
            inventory[logical_entity.entity_id] = {
                "status": "source_unknown",
                "reason": "rollback_current_source_identity_unknown",
            }
            continue
        inventory[logical_entity.entity_id] = {
            "status": "available",
            "entity_id": source_entry.entity_id,
            "device_id": source_entry.device_id,
            "entity_registry_id": source_entry.id,
            "snapshot": build_device_capability_snapshot(
                hass, source_entry.entity_id
            ),
        }
    return inventory


def _rollback_source_change_status(
    mappings: Any, inventory: dict[str, dict[str, Any]]
) -> str:
    """Return unchanged only when every mapped SDM entity resolves to its original source."""
    if not isinstance(mappings, list) or not mappings:
        return "unknown"
    checked = 0
    for mapping in mappings:
        if not isinstance(mapping, dict):
            return "unknown"
        logical_entity_id = mapping.get("sdm_entity_id")
        original_entity_id = mapping.get("original_entity_id")
        if not isinstance(logical_entity_id, str) or not logical_entity_id:
            return "unknown"
        if not isinstance(original_entity_id, str) or not original_entity_id:
            return "unknown"
        current = inventory.get(logical_entity_id)
        if not isinstance(current, dict) or current.get("status") != "available":
            return "unknown"
        current_entity_id = current.get("entity_id")
        if not isinstance(current_entity_id, str) or not current_entity_id:
            return "unknown"
        checked += 1
        if current_entity_id != original_entity_id:
            return "changed"
    return "unchanged" if checked == len(mappings) else "unknown"


@websocket_api.websocket_command(
    {
        "type": f"{DOMAIN}/yaml_migration_rollback_source_status",
        vol.Required("transaction_id"): str,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_yaml_migration_rollback_source_status(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Determine whether a rollback transaction's physical source actually changed."""
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.state is not ConfigEntryState.LOADED:
            continue
        transaction = entry.runtime_data.storage.get_recovery_transaction(
            msg["transaction_id"]
        )
        if transaction is None:
            await async_send_translated_error(
                hass, connection, msg["id"], "migration_rollback_failed",
                "transaction_not_found",
            )
            return
        inventory = await _build_rollback_current_source_inventory(hass, entry)
        # A logical device can expose several SDM entities (for example light
        # and switch). They share the same logical device and physical source;
        # make the primary-source inventory addressable by every SDM entity ID.
        registry = er.async_get(hass)
        primary_devices = {
            primary_entry.device_id: source
            for source in inventory
            if (primary_entry := registry.async_get(source)) is not None
            and primary_entry.device_id
        }
        for entity_entry in registry.entities.values():
            if (
                entity_entry.platform == DOMAIN
                and entity_entry.config_entry_id == entry.entry_id
                and entity_entry.entity_id not in inventory
                and entity_entry.device_id in primary_devices
            ):
                inventory[entity_entry.entity_id] = inventory[
                    primary_devices[entity_entry.device_id]
                ]
        status = _rollback_source_change_status(
            transaction.get("mappings"), inventory
        )
        connection.send_result(
            msg["id"],
            {
                "success": True,
                "transaction_id": msg["transaction_id"],
                "source_change_status": status,
            },
        )
        return

    await async_send_translated_error(
        hass, connection, msg["id"], "not_loaded", "Smart Device Manager is niet geladen"
    )


@websocket_api.websocket_command(
    {
        "type": f"{DOMAIN}/yaml_migration_create_partial_device",
        vol.Required("logical_id"): str,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_yaml_migration_create_partial_device(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Create or reuse an isolated child device for one physical capability."""
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.state is not ConfigEntryState.LOADED:
            continue
        storage = entry.runtime_data.storage
        try:
            async with storage.migration_lock:
                source = entry.subentries.get(msg["logical_id"])
                if (
                    source is None
                    or source.subentry_type != SUBENTRY_LOGICAL_DEVICE
                ):
                    raise ValueError("partial_migration_source_invalid")
                source_entity = source.data.get(CONF_SOURCE_PRIMARY)
                logical_type = source.data.get(CONF_LOGICAL_TYPE)
                if (
                    not isinstance(source_entity, str)
                    or "." not in source_entity
                    or not isinstance(logical_type, str)
                    or logical_type == "button"
                    or source.data.get(CONF_SOURCE_SUSPENDED) is True
                ):
                    raise ValueError("partial_migration_source_unsupported")

                source_parent_id = (
                    source.data.get(CONF_LOGICAL_DEVICE_PARENT_ID) or source.subentry_id
                )
                source_parent = entry.subentries.get(source_parent_id)
                if (
                    source.data.get(CONF_PARTIAL_MIGRATION_DEVICE) is True
                    and source_parent_id != source.subentry_id
                    and (
                        source_parent is None
                        or source_parent.data.get(CONF_PARTIAL_MIGRATION_DEVICE) is not True
                    )
                ):
                    raise ValueError("partial_migration_child_root_missing")
                if (
                    source.data.get(CONF_PARTIAL_MIGRATION_DEVICE) is True
                    or (
                        source_parent is not None
                        and source_parent.data.get(CONF_PARTIAL_MIGRATION_DEVICE) is True
                    )
                ):
                    root = (
                        source_parent
                        if source_parent is not None
                        and source_parent.data.get(CONF_PARTIAL_MIGRATION_DEVICE) is True
                        else source
                    )
                    origin_parent_id = (
                        source.data.get(CONF_LOGICAL_DEVICE_ORIGIN_ID)
                        or root.data.get(CONF_LOGICAL_DEVICE_ORIGIN_ID)
                    )
                    if not isinstance(origin_parent_id, str) or not origin_parent_id:
                        raise ValueError("partial_migration_origin_missing")
                    if source.data.get(CONF_PARTIAL_MIGRATION_DEVICE) is not True:
                        data = dict(source.data)
                        data.pop(CONF_SOURCE_FALLBACK, None)
                        data[CONF_LOGICAL_DEVICE_ORIGIN_ID] = origin_parent_id
                        data[CONF_PARTIAL_MIGRATION_DEVICE] = True
                        origin_source = next(
                            (
                                item for item_id, item in entry.subentries.items()
                                if item_id != source.subentry_id
                                and item.subentry_type == SUBENTRY_LOGICAL_DEVICE
                                and (item.data.get(CONF_LOGICAL_DEVICE_PARENT_ID) or item_id)
                                == origin_parent_id
                                and item.data.get(CONF_SOURCE_PRIMARY) == source_entity
                            ),
                            None,
                        )
                        if origin_source is not None:
                            data[CONF_LOGICAL_DEVICE_ORIGIN_SOURCE_ID] = origin_source.subentry_id
                        else:
                            data.pop(CONF_LOGICAL_DEVICE_ORIGIN_SOURCE_ID, None)
                        hass.config_entries.async_update_subentry(entry, source, data=data)
                    child_id = root.subentry_id
                    capability_id = source.subentry_id
                    created = False
                else:
                    origin_parent_id = (
                        source.data.get(CONF_LOGICAL_DEVICE_PARENT_ID) or source.subentry_id
                    )
                    partial_members = [
                        item for item in entry.subentries.values()
                        if item.subentry_type == SUBENTRY_LOGICAL_DEVICE
                        and item.data.get(CONF_PARTIAL_MIGRATION_DEVICE) is True
                        and item.data.get(CONF_LOGICAL_DEVICE_ORIGIN_ID) == origin_parent_id
                    ]
                    roots = [
                        item for item in partial_members
                        if item.data.get(CONF_LOGICAL_DEVICE_PARENT_ID) in (None, item.subentry_id)
                    ]
                    if partial_members and not roots:
                        raise ValueError("partial_migration_child_root_missing")
                    if len(roots) > 1:
                        raise ValueError("partial_migration_child_ambiguous")
                    root = roots[0] if roots else None
                    existing = next(
                        (
                            item for item in partial_members
                            if item.data.get(CONF_SOURCE_PRIMARY) == source_entity
                        ),
                        None,
                    )
                    if existing is not None:
                        child_id = root.subentry_id if root is not None else existing.subentry_id
                        capability_id = existing.subentry_id
                        created = False
                    else:
                        origin = entry.subentries.get(origin_parent_id) or source
                        origin_name = str(origin.data.get("name") or origin.title)
                        child_name = (
                            str(root.data.get("name") or root.title)
                            if root is not None
                            else f"{origin_name} (gedeeltelijke migratie)"
                        )
                        data = dict(source.data)
                        data[CONF_LOGICAL_DEVICE_ORIGIN_ID] = origin_parent_id
                        data[CONF_LOGICAL_DEVICE_ORIGIN_SOURCE_ID] = source.subentry_id
                        data[CONF_PARTIAL_MIGRATION_DEVICE] = True
                        data.pop(CONF_SOURCE_FALLBACK, None)
                        data.pop(CONF_SOURCE_REPLACEMENT_HISTORY, None)
                        if root is None:
                            data["name"] = child_name
                            data.pop(CONF_LOGICAL_DEVICE_PARENT_ID, None)
                        else:
                            data["name"] = str(source.data.get("name") or source.title)
                            data[CONF_LOGICAL_DEVICE_PARENT_ID] = root.subentry_id
                        child = ConfigSubentry(
                            data=MappingProxyType(data),
                            subentry_type=SUBENTRY_LOGICAL_DEVICE,
                            title=str(data.get("name") or child_name),
                            unique_id=None,
                        )
                        if not hass.config_entries.async_add_subentry(entry, child):
                            raise ValueError("partial_migration_child_create_failed")
                        child_id = root.subentry_id if root is not None else child.subentry_id
                        capability_id = child.subentry_id
                        created = True
        except (ValueError, KeyError) as err:
            await async_send_translated_error(
                hass, connection, msg["id"], "partial_migration_not_safe", str(err)
            )
            return

        connection.send_result(msg["id"], {
            "success": True,
            "created": created,
            "child_logical_id": child_id,
            "capability_logical_id": capability_id,
            "origin_parent_id": origin_parent_id,
            "source_entity_id": source_entity,
        })
        return

    await async_send_translated_error(
        hass, connection, msg["id"], "not_loaded",
        "Smart Device Manager is niet geladen",
    )

def _device_yaml_migration_plan(
    overview: dict[str, Any],
    logical_id: str | None = None,
    skip_dynamic_reference_ids: list[str] | None = None,
    *,
    logical_device_ids: set[str] | None = None,
    logical_device_name: str | None = None,
    physical_device_id: str | None = None,
    ignore_logical_device_ids: set[str] | None = None,
) -> dict[str, Any]:
    """Build a fresh YAML plan scoped to one logical or physical device."""
    discovery = overview.get("configuration_discovery", {}).get("yaml_entity_references", {})
    logical_devices = overview.get("logical_devices", [])
    plan = build_yaml_migration_plan(
        discovery,
        logical_devices,
        logical_device_id=logical_id,
        skip_dynamic_reference_ids=set(skip_dynamic_reference_ids or []),
        logical_device_ids=logical_device_ids,
        logical_device_name=logical_device_name,
        **({"physical_device_id": physical_device_id} if physical_device_id is not None else {}),
        **({"ignore_logical_device_ids": ignore_logical_device_ids}
           if ignore_logical_device_ids else {}),
    )
    return plan


def _device_id_reference_is_action(field: Any) -> bool:
    """Only migrate device IDs inside action sequences, never device triggers or conditions."""
    if not isinstance(field, str):
        return False
    normalized = field.casefold()
    if any(token in normalized for token in (
        ".trigger[", ".triggers[", ".condition[", ".conditions[",
        ".data.", ".variables.", ".metadata.",
    )):
        return False
    # Automations have an action/action-list ancestor. Script sequences do not;
    # they need a separate script.reload path and must remain blocked here.
    return ".action[" in normalized or ".actions[" in normalized


def _device_id_migration_items(
    hass: HomeAssistant,
    references: list[dict[str, Any]],
    logical_devices: list[dict[str, Any]],
    capability_ids: set[str],
    physical_device_id: str | None,
    entity_registry_references: list[dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], int, list[dict[str, Any]]]:
    """Plan physical ID replacements and identify already-SDM device targets."""
    registry = er.async_get(hass)
    logical_by_id = {
        item.get("id"): item
        for item in logical_devices
        if isinstance(item, dict) and isinstance(item.get("id"), str)
    }
    items: list[dict[str, Any]] = []
    remaining: list[dict[str, Any]] = []
    pending = 0
    preexisting_sdm_references: list[dict[str, Any]] = []

    reference_groups = (
        ("device_id", references or []),
        ("entity_registry_id", entity_registry_references or []),
    )
    for reference_type, candidates in reference_groups:
        relevant: list[tuple[dict[str, Any], list[dict[str, Any]]]] = []
        for reference in candidates:
            if not isinstance(reference, dict):
                continue
            if reference_type == "device_id":
                # Resolve device-action targets directly against the current
                # logical source inventory. The overview enrichment is useful
                # for display, but migration safety must not depend on the
                # optional sdm_matches annotation being present on a reference.
                source_matches = [
                    {
                        "logical_device_id": logical.get("id"),
                        "source_device_id": source.get("device_id"),
                        "source_ignored": source.get("ignored") is True,
                    }
                    for logical in logical_devices
                    if logical.get("id") in capability_ids
                    for source in logical.get("sources", [])
                    if source.get("device_id") == reference.get("device_id")
                    and (
                        physical_device_id is None
                        or source.get("device_id") == physical_device_id
                    )
                ]
                # Older overview fixtures and incomplete legacy snapshots may
                # not carry source records. Preserve their classified matches
                # for conservative pending-reference reporting; whenever source
                # records exist, the live inventory remains authoritative.
                has_source_inventory = any(
                    isinstance(logical.get("sources"), list)
                    and logical.get("sources")
                    for logical in logical_devices
                    if logical.get("id") in capability_ids
                )
                if not source_matches and has_source_inventory:
                    # An automation may already target the SDM device itself.
                    # It is not a physical source reference and must not be
                    # silently dropped or treated as a migration candidate.
                    target_matches = [
                        match for match in reference.get("sdm_target_matches", [])
                        if isinstance(match, dict)
                        and match.get("logical_device_id") in capability_ids
                    ]
                    if target_matches:
                        # The optional rollback must know which physical HA
                        # device the already-SDM target replaced. A logical
                        # device can only be restored automatically when its
                        # current source inventory resolves to one device ID.
                        restore_device_ids = {
                            source.get("device_id")
                            for match in target_matches
                            for source in logical_by_id.get(
                                match.get("logical_device_id"), {}
                            ).get("sources", [])
                            if isinstance(source, dict)
                            and isinstance(source.get("device_id"), str)
                            and source.get("device_id")
                        }
                        restore_source_entity_ids = {
                            source.get("id")
                            for match in target_matches
                            for source in logical_by_id.get(
                                match.get("logical_device_id"), {}
                            ).get("sources", [])
                            if isinstance(source, dict)
                            and source.get("role") == "primary"
                            and source.get("kind") == "entity"
                            and isinstance(source.get("id"), str)
                            and source.get("id")
                        }
                        target_entity_names = {
                            logical_by_id.get(match.get("logical_device_id"), {}).get("entity_id")
                            for match in target_matches
                            if isinstance(
                                logical_by_id.get(match.get("logical_device_id"), {}).get("entity_id"),
                                str,
                            )
                        }
                        preexisting_sdm_references.append({
                            **reference,
                            "reference_type": "device_id",
                            "status": "already_sdm_target",
                            "sdm_target_matches": target_matches,
                            **(
                                {"restore_device_id": next(iter(restore_device_ids))}
                                if len(restore_device_ids) == 1
                                else {}
                            ),
                            **(
                                {"source_entity_name": next(iter(restore_source_entity_ids))}
                                if len(restore_source_entity_ids) == 1
                                else {}
                            ),
                            **(
                                {"target_entity_name": next(iter(target_entity_names))}
                                if len(target_entity_names) == 1
                                else {}
                            ),
                        })
                        continue
                if not source_matches and not has_source_inventory:
                    source_matches = reference.get("sdm_matches", [])
            else:
                source_matches = reference.get("sdm_matches", [])
            matches = [
                match
                for match in source_matches
                if isinstance(match, dict)
                and match.get("logical_device_id") in capability_ids
                and match.get("source_ignored") is not True
                and (
                    physical_device_id is None
                    or reference_type == "device_id"
                    and reference.get("device_id") == physical_device_id
                    or reference_type == "entity_registry_id"
                    and match.get("source_device_id") == physical_device_id
                )
            ]
            if matches:
                relevant.append((reference, matches))

        span_counts: dict[tuple[str, int, int], int] = {}
        for reference, _matches in relevant:
            key = (
                reference.get("path"),
                reference.get("start_index"),
                reference.get("end_index"),
            )
            span_counts[key] = span_counts.get(key, 0) + 1

        source_field = (
            "device_id" if reference_type == "device_id" else "entity_registry_id"
        )
        for reference, matches in relevant:
            retained = {**reference, "reference_type": reference_type}
            if reference.get("ignored") is True:
                remaining.append(retained)
                continue

            source = reference.get(source_field)
            reason: str | None = None
            if not _device_id_reference_is_action(reference.get("field")):
                reason = "device_reference_not_action"
            elif not isinstance(source, str) or not source:
                reason = "device_reference_invalid"
            elif (
                not isinstance(reference.get("path"), str)
                or not reference.get("path")
                or not isinstance(reference.get("line"), int)
                or reference.get("line") < 1
                or not isinstance(reference.get("start_index"), int)
                or not isinstance(reference.get("end_index"), int)
                or reference.get("start_index") < 0
                or reference.get("end_index") <= reference.get("start_index")
            ):
                reason = "device_reference_span_unavailable"
            elif span_counts.get((
                reference.get("path"),
                reference.get("start_index"),
                reference.get("end_index"),
            )) != 1:
                reason = "device_reference_span_ambiguous"
            elif reference.get("tag") not in (None, "tag:yaml.org,2002:str"):
                reason = "device_reference_unsupported_yaml_tag"

            matched_ids = {
                match.get("logical_device_id")
                for match in matches
                if isinstance(match.get("logical_device_id"), str)
            }
            target_ids: set[str] = set()
            target_names: set[str] = set()
            target_entity_ids: set[str] = set()
            if reason is None:
                for logical_id in matched_ids:
                    logical = logical_by_id.get(logical_id)
                    entity_id = logical.get("entity_id") if logical else None
                    entity_entry = (
                        registry.async_get(entity_id)
                        if isinstance(entity_id, str)
                        else None
                    )
                    if (
                        entity_entry is None
                        or entity_entry.platform != DOMAIN
                    ):
                        reason = "sdm_entity_registry_unavailable"
                        break
                    target_value = (
                        entity_entry.device_id
                        if reference_type == "device_id"
                        else entity_entry.id
                    )
                    if not isinstance(target_value, str) or not target_value:
                        reason = (
                            "sdm_device_registry_unavailable"
                            if reference_type == "device_id"
                            else "sdm_entity_registry_unavailable"
                        )
                        break
                    target_ids.add(target_value)
                    target_names.add(
                        str(logical.get("parent_name") or logical.get("name") or logical_id)
                    )
                    target_entity_ids.add(entity_id)
                if reason is None and len(target_ids) != 1:
                    reason = (
                        "sdm_device_target_ambiguous"
                        if reference_type == "device_id" and target_ids
                        else "sdm_entity_target_ambiguous"
                        if reference_type == "entity_registry_id" and target_ids
                        else (
                            "sdm_device_registry_unavailable"
                            if reference_type == "device_id"
                            else "sdm_entity_registry_unavailable"
                        )
                    )

            target = next(iter(target_ids), None)
            if reason is None and target == source:
                reason = "device_reference_source_equals_target"

            style = reference.get("style")
            replacement: str | None = None
            if reason is None:
                if style in (None, ""):
                    replacement = target
                elif style == "'":
                    replacement = f"'{target}'"
                elif style == '"':
                    replacement = f'"{target}"'
                else:
                    reason = "device_reference_unsupported_yaml_style"

            if reason is not None:
                retained["migration_reason"] = reason
                remaining.append(retained)
                pending += 1
                continue

            identity = "\\0".join(str(value or "") for value in (
                reference.get("path"),
                reference.get("line"),
                reference.get("field"),
                source,
                target,
                reference.get("start_index"),
                reference.get("end_index"),
                reference_type,
            ))
            target_name = next(iter(target_names), None)
            target_entity_id = next(iter(target_entity_ids), None)
            items.append({
                "item_id": hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24],
                "path": reference["path"],
                "line": reference["line"],
                "field": reference["field"],
                "entity_id": source,
                "target_entity_id": target,
                "replacement": replacement,
                "start_index": reference["start_index"],
                "end_index": reference["end_index"],
                "style": style,
                "tag": reference.get("tag"),
                "reference_type": reference_type,
                "kind": "device_reference" if reference_type == "device_id" else "entity_registry_reference",
                "logical_device": target_name,
                "source_device_name": reference.get("zigbee_device_name"),
                "target_device_name": target_name if reference_type == "device_id" else None,
                "source_entity_name": reference.get("source_entity_id"),
                "target_entity_name": target_entity_id,
                "status": "ready",
                "reason": None,
            })

    return items, remaining, pending, preexisting_sdm_references


def _scan_preexisting_sdm_references(
    config_dir: str,
    references_by_path: dict[str, list[dict[str, Any]]],
) -> tuple[int, bool]:
    """Scan all affected YAML files in one executor job using safe snapshots."""
    started = time.perf_counter()
    count = 0
    complete = True
    for path, references in references_by_path.items():
        try:
            content, _mode = _read_safe_snapshot(config_dir, path)
            original_text = content.decode("utf-8")
            count += len(
                _preexisting_sdm_reference_manifest(original_text, references)
            )
        except (MigrationFileError, OSError, UnicodeDecodeError):
            complete = False
    _LOGGER.info(
        "SDM preexisting-reference safe file scan: files=%s elapsed_ms=%s complete=%s",
        len(references_by_path),
        round((time.perf_counter() - started) * 1000, 1),
        complete,
    )
    return count, complete


async def _async_device_migration_plan(
    hass: HomeAssistant,
    overview: dict[str, Any],
    logical_id: str | None,
    skip_dynamic_reference_ids: list[str] | None = None,
    *,
    physical_device_id: str | None = None,
    capability_only: bool = False,
    partial_migration: bool = False,
    partial_origin_parent_id: str | None = None,
    partial_origin_source_id: str | None = None,
    partial_source_entity_id: str | None = None,
    dashboard_inventory_is_fresh: bool = False,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Combine YAML and dashboard preflight for one logical capability or device."""
    logical_devices = overview.get("logical_devices", [])
    if physical_device_id is not None:
        if capability_only:
            raise ValueError("migration_scope_invalid")
        if not isinstance(physical_device_id, str) or not physical_device_id:
            raise ValueError("physical_device_not_found")
        parent_devices = [
            item for item in logical_devices
            if any(
                source.get("device_id") == physical_device_id
                for source in item.get("sources", [])
            )
        ]
        if not parent_devices:
            raise ValueError("physical_device_not_found")
        capability_ids = {item.get("id") for item in parent_devices}
        physical_names = [
            source.get("device_name")
            for item in parent_devices
            for source in item.get("sources", [])
            if source.get("device_id") == physical_device_id
            and isinstance(source.get("device_name"), str)
            and source.get("device_name").strip()
        ]
        parent_id = parent_devices[0].get("parent_id") or parent_devices[0].get("id")
        parent_name = (
            physical_names[0] if physical_names
            else parent_devices[0].get("parent_name")
            or parent_devices[0].get("name")
            or physical_device_id
        )
    else:
        selected_device = next(
            (item for item in logical_devices if item.get("id") == logical_id),
            None,
        )
        if selected_device is None:
            raise ValueError("logical_device_not_found")
        if capability_only:
            # A source-level migration is deliberately restricted to this one
            # logical capability. The normal device-level path below keeps all
            # capabilities belonging to the same SDM parent in one transaction.
            parent_id = selected_device.get("id")
            parent_name = selected_device.get("name") or selected_device.get("id")
            parent_devices = [selected_device]
        else:
            parent_id = selected_device.get("parent_id") or selected_device.get("id")
            parent_name = selected_device.get("parent_name") or selected_device.get("name")
            parent_devices = [
                item for item in logical_devices
                if (item.get("parent_id") or item.get("id")) == parent_id
            ]
        capability_ids = {item.get("id") for item in parent_devices}
        if not capability_ids or logical_id not in capability_ids:
            raise ValueError("logical_device_not_found")

    plan = _device_yaml_migration_plan(
        overview,
        skip_dynamic_reference_ids=skip_dynamic_reference_ids,
        logical_device_ids=capability_ids,
        logical_device_name=parent_name,
        physical_device_id=physical_device_id,
        **(
            {"ignore_logical_device_ids": {partial_origin_source_id}}
            if partial_migration and partial_origin_source_id else {}
        ),
    )
    plan["logical_device_id"] = parent_id
    plan["logical_device_name"] = parent_name
    plan["physical_device_id"] = physical_device_id
    plan["logical_device_ids"] = sorted(capability_ids)
    yaml_references = overview.get("configuration_discovery", {}).get(
        "yaml_entity_references", {}
    )
    legacy_references = yaml_references.get("device_references", [])
    entity_registry_references = yaml_references.get(
        "entity_registry_references", []
    )
    (
        device_reference_items,
        remaining_legacy_references,
        pending_legacy_references,
        preexisting_sdm_device_references,
    ) = _device_id_migration_items(
        hass,
        legacy_references,
        logical_devices,
        capability_ids,
        physical_device_id,
        entity_registry_references=entity_registry_references,
    )
    plan["legacy_device_references"] = remaining_legacy_references
    plan["legacy_device_references_pending"] = pending_legacy_references
    plan["preexisting_sdm_device_references"] = preexisting_sdm_device_references
    has_yaml_inventory = isinstance(plan.get("items"), list)
    yaml_items = plan.get("items", [])
    if has_yaml_inventory:
        yaml_items.extend(device_reference_items)
        yaml_items.sort(
            key=lambda item: (
                str(item.get("path") or ""),
                int(item.get("start_index") or 0),
                str(item.get("field") or ""),
            )
        )
    elif device_reference_items:
        plan["items"] = device_reference_items
    if device_reference_items:
        plan["total"] = int(plan.get("total", len(yaml_items))) + len(device_reference_items)
        plan["ready"] = int(plan.get("ready", 0)) + len(device_reference_items)
    plan["logical_device_capabilities"] = [
        {"id": item.get("id"), "name": item.get("name"), "entity_id": item.get("entity_id")}
        for item in parent_devices
    ]
    try:
        dashboard = await async_prepare_dashboard_storage_changes(
            hass,
            overview.get("dashboard_entity_references", {}),
            logical_devices,
            logical_device_ids=capability_ids,
            inventory_is_fresh=dashboard_inventory_is_fresh,
            **({"physical_device_id": physical_device_id} if physical_device_id is not None else {}),
            **(
                {"ignore_logical_device_ids": {partial_origin_source_id}}
                if partial_migration and partial_origin_source_id else {}
            ),
        )
    except ValueError as err:
        raise MigrationFileError(str(err)) from err
    source_targets: dict[str, str] = {}
    ambiguous_sources: set[str] = set()
    selected_source_ids = {
        source.get("id")
        for device in parent_devices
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
    if partial_migration:
        if len(selected_source_ids) != 1:
            raise ValueError("partial_migration_source_scope_invalid")
        if not isinstance(partial_source_entity_id, str) or not partial_source_entity_id:
            partial_source_entity_id = next(iter(selected_source_ids))
        plan["partial_source_entity_id"] = partial_source_entity_id
    candidate_devices = (
        [
            device for device in logical_devices
            if device.get("id") != partial_origin_source_id
        ]
        if partial_migration else parent_devices
    )
    for device in candidate_devices:
        target = device.get("entity_id")
        if not isinstance(target, str) or not target:
            continue
        for source in device.get("sources", []):
            source_id = source.get("id")
            if (
                source.get("kind") != "entity"
                or not isinstance(source_id, str)
                or source_id not in selected_source_ids
                or source.get("ignored")
                or (
                    physical_device_id is not None
                    and source.get("device_id") != physical_device_id
                )
            ):
                continue
            existing_target = source_targets.get(source_id)
            if existing_target is not None and existing_target != target:
                ambiguous_sources.add(source_id)
            else:
                source_targets[source_id] = target
    group_inventory = overview.get("ui_group_helpers", {})
    if ambiguous_sources:
        group_plan = {
            "items": [{"status": "blocked", "reason": "ambiguous_logical_target", "source_entity_ids": sorted(ambiguous_sources)}],
            "ready": 0, "blocked": 1, "excluded": 0,
            "scan_complete": group_inventory.get("scan_status") == "complete",
        }
    elif source_targets:
        try:
            group_plan = build_ui_group_migration_plan_for_sources(
                hass,
                group_inventory,
                source_targets,
                set(group_inventory.get("excluded_config_entry_ids", [])),
            )
        except ValueError as err:
            raise MigrationFileError(str(err)) from err
    else:
        group_plan = {
            "items": [], "ready": 0, "blocked": 0, "excluded": 0,
            "total": 0, "selected_reference_ids": [], "selected_reference_count": 0,
            "skipped_references": [],
            "scan_complete": group_inventory.get("scan_status") == "complete",
        }
    plan["group_migration"] = group_plan
    plan["group_scan_complete"] = group_plan.get("scan_complete") is True
    plan["group_ready"] = group_plan.get("ready", 0)
    plan["group_blocked"] = group_plan.get("blocked", 0)
    plan["group_reference_total"] = group_plan.get(
        "total", int(group_plan.get("ready", 0)) + int(group_plan.get("blocked", 0))
    )
    plan["group_reference_ready"] = group_plan.get("selected_reference_count", 0)
    plan["group_selected_reference_ids"] = group_plan.get("selected_reference_ids", [])
    plan["group_skipped_references"] = group_plan.get("skipped_references", [])
    plan["ready"] = int(plan.get("ready", 0)) + int(group_plan.get("ready", 0))
    plan["blocked"] = int(plan.get("blocked", 0)) + int(group_plan.get("blocked", 0))
    plan["total"] = int(plan.get("total", 0)) + int(plan.get("group_reference_total", 0))
    plan["dashboard_scan_status"] = dashboard.get("scan_status", "unavailable")
    plan["dashboard_scan_issues"] = dashboard.get("scan_issues", [])
    plan["dashboard_references"] = dashboard.get("items", [])
    plan["dashboard_ready"] = dashboard.get("ready", 0)
    plan["dashboard_total"] = dashboard.get("total", len(dashboard.get("items", [])))
    plan["dashboard_selected_reference_ids"] = dashboard.get("selected_reference_ids", [])
    plan["dashboard_skipped_references"] = dashboard.get("skipped_references", [])
    plan["dashboard_blocked"] = dashboard.get("blocked", 0)
    plan["ready"] = int(plan.get("ready", 0)) + int(dashboard.get("ready", 0))
    plan["blocked"] = int(plan.get("blocked", 0)) + int(dashboard.get("blocked", 0))
    plan["total"] = int(plan.get("total", 0)) + int(dashboard.get("total", len(dashboard.get("items", []))))

    if partial_migration:
        # A separate-source migration moves only references that were
        # positively identified as safe for this source. Incomplete scans,
        # ambiguous references and scan errors stay attached to the original
        # logical device; they must not suppress independent safe references.
        plan["status"] = (
            "review_required"
            if plan.get("legacy_device_references_pending", 0) > 0
            else "ready_for_review" if plan["ready"] else (
                "review_required" if plan["blocked"] or plan.get("scan_errors", 0)
                or plan.get("scan_complete") is not True
                or plan["dashboard_scan_status"] != "complete"
                or plan.get("group_scan_complete") is not True
                else "nothing_to_migrate"
            )
        )
        plan["partial_migration"] = True
        plan["partial_origin_parent_id"] = partial_origin_parent_id
        plan["partial_origin_source_id"] = partial_origin_source_id
        plan["partial_child_logical_id"] = logical_id
        plan["source_logical_id"] = logical_id
    elif (
        plan["blocked"]
        or plan.get("scan_complete") is not True
        or plan.get("unresolved_dynamic_references", 0)
        or plan.get("invalid_skip_dynamic_reference_ids")
        or plan.get("scan_errors", 0)
        or plan.get("legacy_device_references_pending", 0) > 0
        or plan["dashboard_scan_status"] != "complete"
        or plan.get("group_scan_complete") is not True
    ):
        plan["status"] = "review_required"
    else:
        plan["status"] = "ready_for_review" if plan["ready"] else "nothing_to_migrate"

    ready_by_path: dict[str, list[dict[str, Any]]] = {}
    for reference in plan.get("items", []):
        if (
            isinstance(reference, dict)
            and reference.get("status") == "ready"
            and isinstance(reference.get("path"), str)
        ):
            ready_by_path.setdefault(reference["path"], []).append(reference)
    if ready_by_path:
        preexisting_count, preexisting_scan_complete = (
            await async_add_executor_job_and_wait(
                hass,
                _scan_preexisting_sdm_references,
                hass.config.config_dir,
                ready_by_path,
            )
        )
    else:
        preexisting_count, preexisting_scan_complete = 0, True
    plan["preexisting_sdm_reference_count"] = (
        preexisting_count + len(preexisting_sdm_device_references)
    )
    plan["preexisting_sdm_reference_scan_complete"] = preexisting_scan_complete

    return plan, dashboard.get("changes", [])


@websocket_api.websocket_command(
    {
        "type": f"{DOMAIN}/yaml_migration_preview_device",
        vol.Optional("logical_id"): str,
        vol.Optional("physical_device_id"): str,
        vol.Optional("capability_only", default=False): bool,
        vol.Optional("partial_migration", default=False): bool,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_yaml_migration_preview_device(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return a fresh, read-only migration preview for one logical device."""
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.state is not ConfigEntryState.LOADED:
            continue
        try:
            overview = await async_build_overview(hass, entry)
            logical_id = msg.get("logical_id")
            physical_device_id = msg.get("physical_device_id")
            if bool(logical_id) == bool(physical_device_id):
                raise ValueError("migration_device_selector_invalid")
            partial_migration = msg.get("partial_migration") is True
            partial_origin_parent_id = None
            partial_origin_source_id = None
            if partial_migration:
                subentry = entry.subentries.get(logical_id)
                if (
                    not msg.get("capability_only")
                    or subentry is None
                    or subentry.data.get(CONF_PARTIAL_MIGRATION_DEVICE) is not True
                ):
                    raise ValueError("partial_migration_device_required")
                partial_origin_parent_id = subentry.data.get(CONF_LOGICAL_DEVICE_ORIGIN_ID)
                partial_origin_source_id = subentry.data.get(CONF_LOGICAL_DEVICE_ORIGIN_SOURCE_ID)
            plan, _dashboard_changes = await _async_device_migration_plan(
                hass,
                overview,
                logical_id,
                **(
                    {"physical_device_id": physical_device_id}
                    if physical_device_id is not None else {}
                ),
                **({"capability_only": True} if msg.get("capability_only") is True else {}),
                **({
                    "partial_migration": True,
                    "partial_origin_parent_id": partial_origin_parent_id,
                    "partial_origin_source_id": partial_origin_source_id,
                    "partial_source_entity_id": subentry.data.get(CONF_SOURCE_PRIMARY),
                } if partial_migration else {}),
            )
        except ValueError as err:
            await async_send_translated_error(hass, connection, msg["id"], "device_not_found", str(err))
            return
        connection.send_result(msg["id"], plan)
        return

    await async_send_translated_error(hass, connection, msg["id"], "not_loaded", "Smart Device Manager is niet geladen")


@websocket_api.websocket_command(
    {
        "type": f"{DOMAIN}/yaml_migration_apply_device",
        vol.Optional("logical_id"): str,
        vol.Optional("physical_device_id"): str,
        vol.Optional("capability_only", default=False): bool,
        vol.Optional("partial_migration", default=False): bool,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_yaml_migration_apply_device(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Re-scan and apply the complete safe scope or isolated source partition."""
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.state is not ConfigEntryState.LOADED:
            continue
        try:
            storage = entry.runtime_data.storage
            # Hold the same lock used by ignore/restore from the fresh scan
            # through the final file writes. A device cannot become ignored
            # between preflight and migration execution.
            async with storage.migration_lock:
                overview_started = time.perf_counter()
                overview = await async_build_overview(
                    hass, entry, refresh_dashboard_yaml=True
                )
                overview_ms = round((time.perf_counter() - overview_started) * 1000, 1)
                logical_id = msg.get("logical_id")
                physical_device_id = msg.get("physical_device_id")
                if bool(logical_id) == bool(physical_device_id):
                    raise ValueError("migration_device_selector_invalid")
                partial_migration = msg.get("partial_migration") is True
                partial_origin_parent_id = None
                partial_origin_source_id = None
                if partial_migration:
                    subentry = entry.subentries.get(logical_id)
                    if (
                        not msg.get("capability_only")
                        or subentry is None
                        or subentry.data.get(CONF_PARTIAL_MIGRATION_DEVICE) is not True
                    ):
                        raise MigrationFileError("partial_migration_device_required")
                    partial_origin_parent_id = subentry.data.get(CONF_LOGICAL_DEVICE_ORIGIN_ID)
                    partial_origin_source_id = subentry.data.get(CONF_LOGICAL_DEVICE_ORIGIN_SOURCE_ID)
                plan_started = time.perf_counter()
                plan, dashboard_changes = await _async_device_migration_plan(
                    hass,
                    overview,
                    logical_id,
                    [],
                    dashboard_inventory_is_fresh=True,
                    **(
                        {"physical_device_id": physical_device_id}
                        if physical_device_id is not None else {}
                    ),
                    **({"capability_only": True} if msg.get("capability_only") is True else {}),
                    **(
                        {
                            "partial_migration": True,
                            "partial_origin_parent_id": partial_origin_parent_id,
                            "partial_origin_source_id": partial_origin_source_id,
                            "partial_source_entity_id": subentry.data.get(CONF_SOURCE_PRIMARY),
                        }
                        if partial_migration else {}
                    ),
                )
                plan_ms = round((time.perf_counter() - plan_started) * 1000, 1)
                selection_started = time.perf_counter()
                try:
                    plan = select_yaml_migration_references(
                        plan,
                        None,
                        allow_incomplete_scan=partial_migration,
                    )
                except ValueError as err:
                    raise MigrationFileError(str(err)) from err
                selection_ms = round(
                    (time.perf_counter() - selection_started) * 1000, 1
                )
                # Every safe reference in the selected migration scope is
                # included. No per-reference selection or partial write is allowed.
                if partial_migration:
                    if (
                        plan.get("status") != "ready_for_review"
                        or plan.get("ready", 0) < 1
                        or plan.get("partial_migration") is not True
                        or not (
                            plan.get("yaml_selected_reference_ids")
                            or plan.get("dashboard_selected_reference_ids")
                            or plan.get("group_selected_reference_ids")
                        )
                        or plan.get("invalid_skip_dynamic_reference_ids")
                        or (
                            plan.get("preexisting_sdm_reference_scan_complete")
                            is not True
                        )
                    ):
                        raise MigrationFileError("migration_partial_plan_not_safe")
                elif (
                    plan.get("status") != "ready_for_review"
                    or plan.get("ready", 0) < 1
                    or plan.get("blocked") != 0
                    or plan.get("scan_complete") is not True
                    or plan.get("unresolved_dynamic_references") != 0
                    or plan.get("invalid_skip_dynamic_reference_ids")
                    or plan.get("scan_errors") != 0
                    or plan.get("legacy_device_references_pending", 0) != 0
                    or plan.get("dashboard_scan_status") != "complete"
                    or plan.get("group_scan_complete") is not True
                    or (
                        plan.get("preexisting_sdm_reference_scan_complete")
                        is not True
                    )
                ):
                    raise MigrationFileError("migration_plan_not_fully_safe")
                execution_started = time.perf_counter()
                transaction = await _async_apply_yaml_migration_locked(
                    hass,
                    storage,
                    plan,
                    include_dashboards=bool(dashboard_changes),
                    dashboard_changes=dashboard_changes,
                    group_changes=[
                        item for item in plan.get("group_migration", {}).get("items", [])
                        if item.get("status") == "ready"
                    ],
                )
                execution_ms = round((time.perf_counter() - execution_started) * 1000, 1)
                _LOGGER.info(
                    "SDM device migration phase timings: %s",
                    {
                        "overview_and_fresh_inventory_ms": overview_ms,
                        "migration_plan_ms": plan_ms,
                        "reference_selection_ms": selection_ms,
                        "transaction_execution_ms": execution_ms,
                        "total_ms": round(
                            overview_ms + plan_ms + selection_ms + execution_ms, 1
                        ),
                        "dashboard_inventory_reused": True,
                    },
                )
        except MigrationFileError as err:
            await async_send_translated_error(hass, connection, msg["id"], "migration_not_safe", str(err))
            return
        except (OSError, ValueError) as err:
            await async_send_translated_error(hass, connection, msg["id"], "migration_failed", str(err))
            return

        connection.send_result(
            msg["id"],
            {
                "success": True,
                "transaction_id": transaction["id"],
                "status": transaction["status"],
                "logical_device_id": plan.get("logical_device_id", logical_id),
                "physical_device_id": plan.get("physical_device_id"),
                "capability_ids": [
                    item.get("id") for item in plan.get("logical_device_capabilities", [])
                ],
                "changed_items": transaction.get("changed_items", plan["ready"]),
            },
        )
        return

    await async_send_translated_error(hass, connection, msg["id"], "not_loaded", "Smart Device Manager is niet geladen")


@websocket_api.websocket_command(
    {
        "type": f"{DOMAIN}/yaml_migration_rollback_preview",
        vol.Required("transaction_id"): str,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_yaml_migration_rollback_preview(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Count surviving pre-existing SDM references without changing files."""
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.state is not ConfigEntryState.LOADED:
            continue
        try:
            result = await async_preview_preexisting_rollback_choice(
                hass, entry.runtime_data.storage, msg["transaction_id"]
            )
        except MigrationFileError as err:
            await async_send_translated_error(
                hass, connection, msg["id"], "migration_rollback_blocked", str(err)
            )
            return
        except (OSError, ValueError) as err:
            await async_send_translated_error(
                hass, connection, msg["id"], "migration_rollback_failed", str(err)
            )
            return
        connection.send_result(msg["id"], {"success": True, **result})
        return

    await async_send_translated_error(
        hass, connection, msg["id"], "not_loaded", "Smart Device Manager is niet geladen"
    )


@websocket_api.websocket_command(
    {
        "type": f"{DOMAIN}/yaml_migration_rollback_current_source_preview",
        vol.Required("transaction_id"): str,
        vol.Optional("restore_preexisting_sdm_references", default=False): bool,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_yaml_migration_rollback_current_source_preview(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Preview which references can safely follow the current physical source."""
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.state is not ConfigEntryState.LOADED:
            continue
        async def current_source_provider(entry: Any = entry) -> dict[str, dict[str, Any]]:
            return await _build_rollback_current_source_inventory(hass, entry)

        try:
            result = await async_preview_current_source_rollback(
                hass,
                entry.runtime_data.storage,
                msg["transaction_id"],
                current_source_provider,
                restore_preexisting_sdm_references=msg.get(
                    "restore_preexisting_sdm_references", False
                ),
            )
        except MigrationFileError as err:
            await async_send_translated_error(
                hass, connection, msg["id"], "migration_rollback_blocked", str(err)
            )
            return
        except (OSError, ValueError) as err:
            await async_send_translated_error(
                hass, connection, msg["id"], "migration_rollback_failed", str(err)
            )
            return
        connection.send_result(msg["id"], result)
        return

    await async_send_translated_error(
        hass, connection, msg["id"], "not_loaded", "Smart Device Manager is niet geladen"
    )


@websocket_api.websocket_command(
    {
        "type": f"{DOMAIN}/yaml_migration_rollback",
        vol.Required("transaction_id"): str,
        vol.Optional("revert_added_sdm_references", default=False): bool,
        vol.Optional("restore_preexisting_sdm_references", default=False): bool,
        vol.Optional("keep_recovery_files", default=True): bool,
        vol.Optional("keep_current_source", default=False): bool,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_yaml_migration_rollback(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Draai een migratie terug na integriteits- en conflictcontrole."""
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.state is not ConfigEntryState.LOADED:
            continue
        try:
            async def current_source_provider(entry: Any = entry) -> dict[str, dict[str, Any]]:
                return await _build_rollback_current_source_inventory(hass, entry)

            transaction = await async_rollback_yaml_migration(
                hass, entry.runtime_data.storage, msg["transaction_id"],
                revert_added_sdm_references=msg.get("revert_added_sdm_references", False),
                restore_preexisting_sdm_references=msg.get("restore_preexisting_sdm_references", False),
                keep_recovery_files=msg.get("keep_recovery_files", True),
                keep_current_source=msg.get("keep_current_source", False),
                current_source_provider=(
                    current_source_provider
                    if msg.get("keep_current_source", False)
                    else None
                ),
            )
        except MigrationFileError as err:
            await async_send_translated_error(hass, connection, 
                msg["id"], "migration_rollback_blocked", str(err)
            )
            return
        except (OSError, ValueError) as err:
            await async_send_translated_error(hass, connection, 
                msg["id"], "migration_rollback_failed", str(err)
            )
            return
        connection.send_result(
            msg["id"],
            {
                "success": True,
                "transaction_id": transaction["id"],
                "status": transaction["status"],
                "rollback_verification": transaction["rollback_verification"],
            },
        )
        return

    await async_send_translated_error(hass, connection, 
        msg["id"], "not_loaded", "Smart Device Manager is niet geladen"
    )

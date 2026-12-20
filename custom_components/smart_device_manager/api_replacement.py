"""WebSocket-opdrachten voor het vervangen van fysieke SDM-bronnen."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .websocket_errors import async_send_translated_error

from .const import (
    CONF_CAPABILITY_REMOVED,
    CONF_EVENT_MAP,
    CONF_EVENT_TYPES,
    CONF_LOGICAL_DEVICE_ORIGIN_ID,
    CONF_LOGICAL_DEVICE_ORIGIN_SOURCE_ID,
    CONF_LOGICAL_DEVICE_PARENT_ID,
    CONF_LOGICAL_TYPE,
    CONF_PARTIAL_MIGRATION_DEVICE,
    CONF_SOURCE_FALLBACK,
    CONF_SOURCE_PRIMARY,
    CONF_SOURCE_SIGNATURE,
    CONF_SOURCE_REPLACEMENT_HISTORY,
    CONF_SOURCE_SUSPENDED,
    DOMAIN,
    LOGICAL_TYPES,
    SUBENTRY_LOGICAL_DEVICE,
)
from .core.replacement_detection import (
    _source_needs_replacement,
    _source_signature,
    find_replacement_candidates,
)
from .core.source_visibility import sync_source_entity_visibility


def _logical_entity_id_for_subentry(hass: HomeAssistant, entry: Any, subentry: Any) -> str | None:
    """Find the existing SDM entity registry row for one capability."""
    for item in er.async_get(hass).entities.values():
        if item.config_entry_id == entry.entry_id and item.unique_id == subentry.subentry_id:
            return item.entity_id
    return None


def _replacement_lineage_id(subentry: Any, entry: Any | None = None) -> str:
    """Identify copies of the same original physical source capability."""
    origin_id = subentry.data.get(CONF_LOGICAL_DEVICE_ORIGIN_SOURCE_ID)
    if origin_id:
        return str(origin_id)
    if entry is not None:
        parent_id = subentry.data.get(CONF_LOGICAL_DEVICE_PARENT_ID)
        parent = entry.subentries.get(parent_id) if parent_id else None
        origin_parent_id = (
            parent.data.get(CONF_LOGICAL_DEVICE_ORIGIN_ID)
            if parent is not None else subentry.data.get(CONF_LOGICAL_DEVICE_ORIGIN_ID)
        )
        if origin_parent_id:
            origin_parent = entry.subentries.get(origin_parent_id)
            original_group_id = (
                origin_parent.data.get(CONF_LOGICAL_DEVICE_PARENT_ID)
                or origin_parent.subentry_id
                if origin_parent is not None else origin_parent_id
            )
            source_entity = subentry.data.get(CONF_SOURCE_PRIMARY)
            logical_type = subentry.data.get(CONF_LOGICAL_TYPE)
            matches = [
                item for item_id, item in entry.subentries.items()
                if item.subentry_type == SUBENTRY_LOGICAL_DEVICE
                and (item.data.get(CONF_LOGICAL_DEVICE_PARENT_ID) or item_id)
                == original_group_id
                and not item.data.get(CONF_CAPABILITY_REMOVED)
                and item.data.get(CONF_SOURCE_PRIMARY) == source_entity
                and item.data.get(CONF_LOGICAL_TYPE) == logical_type
            ]
            if len(matches) == 1:
                return matches[0].subentry_id
    return str(subentry.subentry_id)


def _replacement_lineage_members(entry: Any, parent_id: str) -> list[Any]:
    """Return original and partial-child capabilities sharing one physical device."""
    def _members_for(group_id: str) -> list[Any]:
        return [
            item for item_id, item in entry.subentries.items()
            if item.subentry_type == SUBENTRY_LOGICAL_DEVICE
            and (item.data.get(CONF_LOGICAL_DEVICE_PARENT_ID) or item_id) == group_id
            and not item.data.get(CONF_CAPABILITY_REMOVED)
        ]

    parent = entry.subentries.get(parent_id)
    if parent is None:
        orphaned = _members_for(parent_id)
        if any(
            item.data.get(CONF_PARTIAL_MIGRATION_DEVICE) is True
            or item.data.get(CONF_LOGICAL_DEVICE_ORIGIN_SOURCE_ID)
            for item in orphaned
        ):
            raise ValueError("partial_migration_child_root_missing")
        return orphaned

    selected_group_id = (
        parent.data.get(CONF_LOGICAL_DEVICE_PARENT_ID) or parent.subentry_id
    )
    origin_parent_id = parent.data.get(CONF_LOGICAL_DEVICE_ORIGIN_ID)
    original_group_id = origin_parent_id or selected_group_id
    origin_parent = entry.subentries.get(origin_parent_id) if origin_parent_id else None
    if origin_parent is not None:
        original_group_id = (
            origin_parent.data.get(CONF_LOGICAL_DEVICE_PARENT_ID)
            or origin_parent.subentry_id
        )

    partial_roots = [
        item for item in entry.subentries.values()
        if item.subentry_type == SUBENTRY_LOGICAL_DEVICE
        and item.data.get(CONF_PARTIAL_MIGRATION_DEVICE) is True
        and item.data.get(CONF_LOGICAL_DEVICE_ORIGIN_ID) == original_group_id
        and (item.data.get(CONF_LOGICAL_DEVICE_PARENT_ID) or item.subentry_id)
        == item.subentry_id
        and not item.data.get(CONF_CAPABILITY_REMOVED)
    ]
    if len(partial_roots) > 1:
        raise ValueError("partial_migration_child_root_ambiguous")

    group_ids = {selected_group_id, original_group_id}
    group_ids.update(item.subentry_id for item in partial_roots)
    members: dict[str, Any] = {}
    for group_id in group_ids:
        for item in _members_for(group_id):
            members[item.subentry_id] = item
    return sorted(members.values(), key=lambda item: item.subentry_id)


def _parent_replacement_plan(
    hass: HomeAssistant,
    entry: Any,
    selected_subentry: Any,
    source_role: str,
    source_entity: str,
    candidate_entity: str,
    proposals: list[dict[str, Any]],
    candidate_entities: dict[str, str] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Resolve unique replacement mappings and collect all missing siblings."""
    if source_role != "primary" or selected_subentry.data.get(CONF_LOGICAL_TYPE) == "button":
        return ([{
            "subentry": selected_subentry,
            "source_entity": source_entity,
            "candidate_entity": candidate_entity,
        }], [])

    parent_id = selected_subentry.data.get(CONF_LOGICAL_DEVICE_PARENT_ID) or selected_subentry.subentry_id
    siblings = _replacement_lineage_members(entry, parent_id)
    if selected_subentry.subentry_id not in {item.subentry_id for item in siblings}:
        raise ValueError("parent_replacement_source_not_in_lineage")
    if len(siblings) <= 1:
        return ([{
            "subentry": selected_subentry,
            "source_entity": source_entity,
            "candidate_entity": candidate_entity,
        }], [])
    if any(item.data.get(CONF_LOGICAL_TYPE) == "button" for item in siblings):
        raise ValueError("parent_replacement_mixes_button_capability")

    registry = er.async_get(hass)
    candidate_entry = registry.async_get(candidate_entity)
    if candidate_entry is None or candidate_entry.device_id is None:
        raise ValueError("parent_replacement_device_identity_unknown")
    candidate_device_id = candidate_entry.device_id

    old_device_ids = set()
    suspended_device_ids = set()
    for sibling in siblings:
        stored_signature = sibling.data.get(CONF_SOURCE_SIGNATURE) or {}
        if sibling.data.get(CONF_SOURCE_SUSPENDED):
            if stored_signature.get("device_id"):
                suspended_device_ids.add(stored_signature["device_id"])
            continue
        sibling_source = sibling.data.get(CONF_SOURCE_PRIMARY)
        source_entry = registry.async_get(sibling_source) if isinstance(sibling_source, str) else None
        if source_entry is not None and source_entry.device_id is not None:
            old_device_ids.add(source_entry.device_id)
        elif stored_signature.get("device_id"):
            old_device_ids.add(stored_signature["device_id"])
    selected_source_entry = registry.async_get(source_entity)
    if not old_device_ids and selected_source_entry is not None and selected_source_entry.device_id is not None:
        old_device_ids.add(selected_source_entry.device_id)
    if not old_device_ids:
        old_device_ids.update(suspended_device_ids)
    if len(old_device_ids) != 1 or candidate_device_id in old_device_ids:
        raise ValueError("parent_replacement_device_identity_unknown")
    old_device_id = next(iter(old_device_ids))

    resolved = []
    missing = []
    used_candidates: dict[str, str] = {}
    candidate_entities = candidate_entities or {}
    sibling_ids = {item.subentry_id for item in siblings}
    if set(candidate_entities) - sibling_ids:
        raise ValueError("parent_replacement_mapping_unknown_capability")
    if candidate_entities.get(selected_subentry.subentry_id, candidate_entity) != candidate_entity:
        raise ValueError("selected_candidate_not_valid_for_parent")
    for sibling in siblings:
        sibling_source = sibling.data.get(CONF_SOURCE_PRIMARY)
        if not isinstance(sibling_source, str):
            raise ValueError("parent_capability_source_device_mismatch")
        source_entry = registry.async_get(sibling_source)
        if not sibling.data.get(CONF_SOURCE_SUSPENDED):
            if source_entry is not None and source_entry.device_id != old_device_id:
                raise ValueError("parent_capability_source_device_mismatch")
            if source_entry is None:
                stored_signature = sibling.data.get(CONF_SOURCE_SIGNATURE) or {}
                if stored_signature.get("device_id") != old_device_id:
                    raise ValueError("parent_capability_source_device_mismatch")

        sibling_proposal = next((
            item for item in proposals
            if item.get("logical_id") == sibling.subentry_id
            and item.get("source_role") == "primary"
            and item.get("source_entity") == sibling_source
        ), None)
        matches = []
        if sibling_proposal is None and not sibling.data.get(CONF_SOURCE_SUSPENDED):
            if not _source_needs_replacement(hass, sibling_source, hass.states.get(sibling_source)):
                raise ValueError("parent_capability_replacement_not_available")
        if sibling_proposal is not None:
            for item in sibling_proposal.get("candidates", []):
                candidate_id = item.get("entity_id")
                registered = registry.async_get(candidate_id) if isinstance(candidate_id, str) else None
                if registered is not None and registered.device_id == candidate_device_id and registered.disabled_by is None:
                    matches.append(candidate_id)

        requested_candidate = candidate_entities.get(
            sibling.subentry_id,
            candidate_entity if sibling.subentry_id == selected_subentry.subentry_id else None,
        )
        if requested_candidate is not None:
            if requested_candidate not in matches:
                raise ValueError("parent_capability_candidate_not_valid")
            replacement = requested_candidate
        elif len(matches) == 1:
            replacement = matches[0]
        elif not matches:
            info = LOGICAL_TYPES.get(sibling.data.get(CONF_LOGICAL_TYPE), {})
            entity_id = registry.async_get_entity_id(info.get("platform", ""), DOMAIN, sibling.subentry_id) if info else None
            missing.append({
                "logical_id": sibling.subentry_id,
                "name": sibling.data.get("name", sibling.title),
                "type": sibling.data.get(CONF_LOGICAL_TYPE),
                "entity_id": entity_id,
            })
            continue
        else:
            raise ValueError("parent_capability_replacement_ambiguous")

        lineage_id = _replacement_lineage_id(sibling, entry)
        previous_lineage = used_candidates.get(replacement)
        if previous_lineage is not None and previous_lineage != lineage_id:
            raise ValueError("parent_capabilities_share_replacement_entity")
        used_candidates[replacement] = lineage_id
        resolved.append({
            "subentry": sibling,
            "source_entity": sibling_source,
            "candidate_entity": replacement,
        })
    return resolved, missing




_REPLACEMENT_SNAPSHOT_KEYS = (
    CONF_SOURCE_PRIMARY,
    CONF_SOURCE_FALLBACK,
    CONF_SOURCE_SUSPENDED,
    CONF_SOURCE_SIGNATURE,
    CONF_CAPABILITY_REMOVED,
    CONF_EVENT_MAP,
    CONF_EVENT_TYPES,
)


def _replacement_snapshot(data: dict[str, Any]) -> dict[str, Any]:
    """Snapshot only source-routing fields, preserving absent-vs-present keys."""
    return {
        key: data[key]
        for key in _REPLACEMENT_SNAPSHOT_KEYS
        if key in data
    }


def _append_replacement_history(
    updated: dict[str, Any],
    original: dict[str, Any],
    subentry: Any,
    transaction_id: str,
    source_role: str,
    transaction_size: int,
    rollback_supported: bool,
) -> None:
    """Attach an immutable before/after record to the changed capability."""
    history = updated.get(CONF_SOURCE_REPLACEMENT_HISTORY, [])
    if not isinstance(history, list):
        history = []
    parent_id = (
        original.get(CONF_LOGICAL_DEVICE_PARENT_ID)
        or subentry.subentry_id
    )
    before = _replacement_snapshot(original)
    after = _replacement_snapshot(updated)
    source_key = (
        CONF_SOURCE_FALLBACK if source_role == "fallback"
        else CONF_SOURCE_PRIMARY
    )
    history.append({
        "transaction_id": transaction_id,
        "status": "active",
        "logical_id": subentry.subentry_id,
        "parent_id": parent_id,
        "source_role": source_role,
        "transaction_size": transaction_size,
        "rollback_supported": rollback_supported,
        "created_at": dt_util.utcnow().isoformat(),
        "source_from": original.get(source_key),
        "source_to": updated.get(source_key),
        "before": before,
        "after": after,
    })
    updated[CONF_SOURCE_REPLACEMENT_HISTORY] = history


def _apply_subentry_source_updates(
    hass: HomeAssistant,
    entry: Any,
    mappings: list[dict[str, Any]],
    missing: list[dict[str, Any]] | None = None,
    missing_action: str | None = None,
) -> None:
    """Apply replacement and missing-capability decisions with config rollback."""
    missing = missing or []
    # Entity-registry removal is not reversible through Home Assistant's public
    # API. Never delete a logical capability as part of this transaction until
    # a verified registry snapshot/restore mechanism exists.
    if missing_action == "delete" and missing:
        raise ValueError("parent_replacement_delete_unsafe")
    applied = []
    transaction_id = uuid4().hex
    transaction_size = len(mappings) + len(missing)
    rollback_supported = (
        missing_action != "delete"
        and all(
            mapping["subentry"].data.get(CONF_LOGICAL_TYPE) != "button"
            for mapping in mappings
        )
    )
    try:
        for mapping in mappings:
            subentry = mapping["subentry"]
            original = dict(subentry.data)
            updated = dict(original)
            source_key = CONF_SOURCE_FALLBACK if mapping.get("source_role") == "fallback" else CONF_SOURCE_PRIMARY
            updated[source_key] = mapping["candidate_entity"]
            updated.pop(CONF_SOURCE_SUSPENDED, None)
            updated.pop(CONF_SOURCE_SIGNATURE, None)
            if original.get(CONF_LOGICAL_TYPE) != "button":
                updated.pop(CONF_SOURCE_FALLBACK, None)
                signature = _source_signature(
                    hass, mapping["candidate_entity"],
                    hass.states.get(mapping["candidate_entity"]),
                )
                if signature:
                    if isinstance(signature.get("device"), tuple):
                        signature["device"] = list(signature["device"])
                    updated[CONF_SOURCE_SIGNATURE] = signature
            sync_source_entity_visibility(hass, original, updated)
            applied.append((subentry, original, dict(updated)))
            _append_replacement_history(
                updated, original, subentry, transaction_id,
                mapping.get("source_role", "primary"),
                transaction_size, rollback_supported,
            )
            hass.config_entries.async_update_subentry(entry, subentry, data=updated)

        for item in missing:
            subentry = entry.subentries.get(item["logical_id"])
            if subentry is None:
                raise ValueError("parent_replacement_stale_missing_capability")
            original = dict(subentry.data)
            updated = dict(original)
            if missing_action == "keep":
                if not updated.get(CONF_SOURCE_SUSPENDED):
                    source_id = updated.get(CONF_SOURCE_PRIMARY)
                    signature = updated.get(CONF_SOURCE_SIGNATURE) or {}
                    if not signature and isinstance(source_id, str):
                        signature = _source_signature(
                            hass, source_id, hass.states.get(source_id)
                        )
                    if not signature:
                        raise ValueError("parent_replacement_signature_unavailable")
                    if isinstance(signature.get("device"), tuple):
                        signature["device"] = list(signature["device"])
                    updated[CONF_SOURCE_SIGNATURE] = signature
                updated[CONF_SOURCE_SUSPENDED] = True
            elif missing_action == "delete":
                updated.pop(CONF_SOURCE_PRIMARY, None)
                updated.pop(CONF_SOURCE_SUSPENDED, None)
                updated.pop(CONF_SOURCE_SIGNATURE, None)
                updated[CONF_CAPABILITY_REMOVED] = True
            else:
                raise ValueError("parent_replacement_missing_action_required")
            sync_source_entity_visibility(hass, original, updated)
            applied.append((subentry, original, dict(updated)))
            _append_replacement_history(
                updated, original, subentry, transaction_id, "primary",
                transaction_size, rollback_supported,
            )
            hass.config_entries.async_update_subentry(entry, subentry, data=updated)
    except Exception as err:  # noqa: BLE001
        rollback_failed = False
        for subentry, original, applied_data in reversed(applied):
            current = entry.subentries.get(subentry.subentry_id)
            if current is None:
                rollback_failed = True
                continue
            try:
                sync_source_entity_visibility(hass, applied_data, original)
                hass.config_entries.async_update_subentry(entry, current, data=original)
            except Exception:  # noqa: BLE001
                rollback_failed = True
        if rollback_failed:
            raise ValueError("parent_replacement_rollback_failed") from err
        if isinstance(err, ValueError):
            raise
        raise ValueError("parent_replacement_update_failed") from err



@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/replacement_preview",
    vol.Required("logical_id"): str,
    vol.Required("source_role"): vol.In(["primary", "fallback"]),
    vol.Required("source_entity"): str,
    vol.Required("candidate_entity"): str,
    vol.Optional("candidate_entities"): {str: str},
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_replacement_preview(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Preview all missing capabilities before the grouped decision."""
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.state is not ConfigEntryState.LOADED:
            continue
        storage = entry.runtime_data.storage
        async with storage.migration_lock:
            subentry = entry.subentries.get(msg["logical_id"])
            if subentry is None or subentry.subentry_type != SUBENTRY_LOGICAL_DEVICE:
                await async_send_translated_error(hass, connection, msg["id"], "not_found", "Logisch SDM-apparaat niet gevonden")
                return
            source_key = CONF_SOURCE_PRIMARY if msg["source_role"] == "primary" else CONF_SOURCE_FALLBACK
            if subentry.data.get(source_key) != msg["source_entity"]:
                await async_send_translated_error(hass, connection, msg["id"], "stale_proposal", "De bron is intussen gewijzigd")
                return
            proposals = find_replacement_candidates(hass, entry, set(storage.list_ignored_devices()))
            proposal = next((
                item for item in proposals
                if item.get("logical_id") == msg["logical_id"]
                and item.get("source_role") == msg["source_role"]
                and item.get("source_entity") == msg["source_entity"]
            ), None)
            if proposal is None or not any(
                item.get("entity_id") == msg["candidate_entity"]
                for item in proposal.get("candidates", [])
            ):
                await async_send_translated_error(hass, connection, msg["id"], "candidate_not_valid", "Deze vervanger is niet langer beschikbaar")
                return
            capabilities = []
            missing = []
            if msg["source_role"] == "primary" and subentry.data.get(CONF_LOGICAL_TYPE) != "button":
                parent_id = subentry.data.get(CONF_LOGICAL_DEVICE_PARENT_ID) or subentry.subentry_id
                siblings = _replacement_lineage_members(entry, parent_id)
                if subentry.subentry_id not in {item.subentry_id for item in siblings}:
                    raise ValueError("parent_replacement_source_not_in_lineage")
            else:
                siblings = []
            if len(siblings) > 1:
                registry = er.async_get(hass)
                selected_entry = registry.async_get(msg["candidate_entity"])
                if selected_entry is None or selected_entry.device_id is None:
                    await async_send_translated_error(hass, connection, msg["id"], "parent_replacement_blocked", "parent_replacement_device_identity_unknown")
                    return
                for sibling in siblings:
                    source_id = sibling.data.get(CONF_SOURCE_PRIMARY)
                    sibling_proposal = next((
                        item for item in proposals
                        if item.get("logical_id") == sibling.subentry_id
                        and item.get("source_role") == "primary"
                        and item.get("source_entity") == source_id
                    ), None)
                    options = []
                    if sibling.subentry_id == subentry.subentry_id:
                        options = [item for item in proposal.get("candidates", []) if item.get("entity_id") == msg["candidate_entity"]]
                    elif sibling_proposal:
                        options = [
                            item for item in sibling_proposal.get("candidates", [])
                            if (candidate := registry.async_get(item.get("entity_id"))) is not None
                            and candidate.device_id == selected_entry.device_id
                            and candidate.disabled_by is None
                        ]
                    capability = {
                        "logical_id": sibling.subentry_id,
                        "name": sibling.data.get("name", sibling.title),
                        "type": sibling.data.get(CONF_LOGICAL_TYPE),
                        "source_entity": source_id,
                        "candidates": options,
                    }
                    capabilities.append(capability)
                    if not options:
                        info = LOGICAL_TYPES.get(sibling.data.get(CONF_LOGICAL_TYPE), {})
                        entity_id = registry.async_get_entity_id(info.get("platform", ""), DOMAIN, sibling.subentry_id) if info else None
                        missing.append({
                            "logical_id": sibling.subentry_id,
                            "name": capability["name"],
                            "type": capability["type"],
                            "entity_id": entity_id,
                        })
            else:
                try:
                    _mappings, missing = _parent_replacement_plan(
                        hass, entry, subentry, msg["source_role"], msg["source_entity"],
                        msg["candidate_entity"], proposals, msg.get("candidate_entities"),
                    )
                except ValueError as err:
                    await async_send_translated_error(hass, connection, msg["id"], "parent_replacement_blocked", str(err))
                    return
        connection.send_result(msg["id"], {
            "capabilities": capabilities,
            "missing_capabilities": missing,
            "missing_capability_ids": sorted(item["logical_id"] for item in missing),
        })
        return
    await async_send_translated_error(hass, connection, msg["id"], "not_loaded", "Smart Device Manager is niet geladen")


@websocket_api.websocket_command(
    {
        "type": f"{DOMAIN}/replacement_apply",
        vol.Required("logical_id"): str,
        vol.Required("source_role"): vol.In(["primary", "fallback"]),
        vol.Required("source_entity"): str,
        vol.Required("candidate_entity"): str,
        vol.Optional("candidate_entities"): {str: str},
        vol.Optional("missing_action"): vol.In(["keep", "delete"]),
        vol.Optional("missing_capability_ids"): [str],
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_replacement_apply(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Pas een door de beheerder gekozen vervanger toe na hercontrole."""
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.state is not ConfigEntryState.LOADED:
            continue

        storage = entry.runtime_data.storage
        # Serialize replacement against ignore/restore and migration. Re-read
        # the logical source and rebuild candidates only after acquiring the lock.
        async with storage.migration_lock:
            subentry = entry.subentries.get(msg["logical_id"])
            if subentry is None or subentry.subentry_type != SUBENTRY_LOGICAL_DEVICE:
                await async_send_translated_error(hass, connection, msg["id"], "not_found", "Logisch SDM-apparaat niet gevonden")
                return

            source_key = (
                CONF_SOURCE_PRIMARY
                if msg["source_role"] == "primary"
                else CONF_SOURCE_FALLBACK
            )
            if subentry.data.get(source_key) != msg["source_entity"]:
                await async_send_translated_error(hass, connection, msg["id"], "stale_proposal", "De bron is intussen gewijzigd")
                return

            current_proposals = find_replacement_candidates(
                hass, entry, set(storage.list_ignored_devices())
            )
            proposal = next(
                (
                    item for item in current_proposals
                    if item["logical_id"] == msg["logical_id"]
                    and item["source_role"] == msg["source_role"]
                    and item["source_entity"] == msg["source_entity"]
                ),
                None,
            )
            if proposal is None or not any(
                item["entity_id"] == msg["candidate_entity"]
                for item in proposal["candidates"]
            ):
                await async_send_translated_error(hass, connection, 
                    msg["id"],
                    "candidate_not_valid",
                    "Deze vervanger is niet langer beschikbaar of voldoet niet aan de veiligheidscontrole",
                )
                return

            try:
                mappings, missing = _parent_replacement_plan(
                    hass, entry, subentry, msg["source_role"], msg["source_entity"],
                    msg["candidate_entity"], current_proposals,
                    msg.get("candidate_entities"),
                )
                reviewed_ids = sorted(msg.get("missing_capability_ids", []))
                current_missing_ids = sorted(item["logical_id"] for item in missing)
                if missing and msg.get("missing_action") not in ("keep", "delete") and "missing_capability_ids" not in msg:
                    await async_send_translated_error(hass, connection, 
                        msg["id"], "missing_capabilities_require_choice",
                        "Kies of je de ontbrekende functies wilt bewaren of verwijderen.",
                    )
                    return
                if reviewed_ids != current_missing_ids and (
                    missing or msg.get("missing_action") is not None or "missing_capability_ids" in msg
                ):
                    await async_send_translated_error(hass, connection, 
                        msg["id"], "missing_capabilities_changed",
                        "De ontbrekende functies zijn intussen gewijzigd. Bekijk de vervanging opnieuw.",
                    )
                    return
                if missing and msg.get("missing_action") not in ("keep", "delete"):
                    await async_send_translated_error(hass, connection, 
                        msg["id"], "missing_capabilities_require_choice",
                        "Kies of je de ontbrekende functies wilt bewaren of verwijderen.",
                    )
                    return
                for mapping in mappings:
                    mapping["source_role"] = msg["source_role"]
                _apply_subentry_source_updates(
                    hass, entry, mappings, missing, msg.get("missing_action")
                )
            except ValueError as err:
                await async_send_translated_error(hass, connection, 
                    msg["id"],
                    "parent_replacement_blocked",
                    str(err),
                )
                return
        # Notify every connected SDM panel after the source mapping is committed.
        hass.bus.async_fire("sdm_config_updated")
        # Alle mappings zijn vooraf gevalideerd en in dezelfde event-loopstap bijgewerkt.
        connection.send_result(
            msg["id"],
            {
                "success": True,
                "logical_id": msg["logical_id"],
                "new_source": msg["candidate_entity"],
                "missing_action": msg.get("missing_action"),
                "missing_capabilities": [
                    {"logical_id": item["logical_id"], "entity_id": item.get("entity_id")}
                    for item in missing
                ],
                "updated_capabilities": [
                    {
                        "logical_id": mapping["subentry"].subentry_id,
                        "source_entity": mapping["source_entity"],
                        "new_source": mapping["candidate_entity"],
                    }
                    for mapping in mappings
                ],
            },
        )
        return

    await async_send_translated_error(hass, connection, 
        msg["id"], "not_loaded", "Smart Device Manager is niet geladen"
    )



@websocket_api.websocket_command({
    "type": f"{DOMAIN}/replacement_rollback",
    vol.Required("logical_id"): str,
    vol.Required("transaction_id"): str,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_replacement_rollback(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Rollback one complete, latest source-replacement transaction."""
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.state is not ConfigEntryState.LOADED:
            continue
        storage = entry.runtime_data.storage
        async with storage.migration_lock:
            selected = entry.subentries.get(msg["logical_id"])
            if selected is None or selected.subentry_type != SUBENTRY_LOGICAL_DEVICE:
                await async_send_translated_error(
                    hass, connection, msg["id"], "not_found",
                    "Logisch SDM-apparaat niet gevonden",
                )
                return
            parent_id = (
                selected.data.get(CONF_LOGICAL_DEVICE_PARENT_ID)
                or selected.subentry_id
            )
            affected = []
            expected_transaction_size = None
            registry = er.async_get(hass)
            for subentry in _replacement_lineage_members(entry, parent_id):
                history = subentry.data.get(CONF_SOURCE_REPLACEMENT_HISTORY, [])
                if not isinstance(history, list):
                    continue
                matches = [
                    item for item in history
                    if isinstance(item, dict)
                    and item.get("transaction_id") == msg["transaction_id"]
                ]
                if not matches:
                    continue
                record = matches[-1]
                latest_active = next(
                    (
                        item for item in reversed(history)
                        if isinstance(item, dict)
                        and item.get("status") != "rolled_back"
                    ),
                    None,
                )
                if (
                    not matches
                    or latest_active is None
                    or latest_active.get("transaction_id") != msg["transaction_id"]
                ):
                    await async_send_translated_error(
                        hass, connection, msg["id"], "replacement_rollback_order_conflict",
                        "Draai eerst de meest recente bronvervanging terug.",
                    )
                    return
                transaction_size = record.get("transaction_size")
                if (
                    not isinstance(transaction_size, int)
                    or isinstance(transaction_size, bool)
                    or transaction_size < 1
                    or (
                        expected_transaction_size is not None
                        and transaction_size != expected_transaction_size
                    )
                ):
                    await async_send_translated_error(
                        hass, connection, msg["id"], "replacement_history_invalid",
                        "De herstelgeschiedenis is onvolledig of ongeldig. Er is niets gewijzigd.",
                    )
                    return
                expected_transaction_size = transaction_size
                if record.get("rollback_supported") is False:
                    await async_send_translated_error(
                        hass, connection, msg["id"], "replacement_rollback_unsupported",
                        "Deze vervanging bevat een verwijderde functie of knopactie en kan niet veilig worden teruggedraaid.",
                    )
                    return
                if not isinstance(record.get("before"), dict) or not isinstance(record.get("after"), dict):
                    await async_send_translated_error(
                        hass, connection, msg["id"], "replacement_history_invalid",
                        "De herstelgeschiedenis is ongeldig. Er is niets gewijzigd.",
                    )
                    return
                if _replacement_snapshot(subentry.data) != record["after"]:
                    await async_send_translated_error(
                        hass, connection, msg["id"], "replacement_rollback_conflict",
                        "De bronconfiguratie is intussen gewijzigd. Er is niets teruggezet.",
                    )
                    return
                previous_source = record["before"].get(CONF_SOURCE_PRIMARY)
                restore_signature = None
                if subentry.data.get(CONF_LOGICAL_TYPE) == "button":
                    signature = record["before"].get(CONF_SOURCE_SIGNATURE) or {}
                    ieee_address = signature.get("zigbee_ieee_address")
                    adapter = entry.runtime_data.zigbee
                    if not isinstance(ieee_address, str) or not adapter.inventory_current:
                        await async_send_translated_error(
                            hass, connection, msg["id"], "replacement_rollback_source_unavailable",
                            "De vorige Zigbee-knop kan niet in de actuele inventaris worden bevestigd.",
                        )
                        return
                    device = next((item for item in adapter.real_devices
                                   if item.get("ieee_address") == ieee_address), None)
                    if device is None or adapter.availability.get(device.get("friendly_name")) == "offline":
                        await async_send_translated_error(
                            hass, connection, msg["id"], "replacement_rollback_source_unavailable",
                            "De vorige fysieke Zigbee-knop ontbreekt of is offline. Er is niets gewijzigd.",
                        )
                        return
                    previous_source = device.get("friendly_name")
                    restore_signature = {
                        "zigbee_ieee_address": ieee_address,
                        "manufacturer": device.get("vendor"),
                        "model": device.get("model"),
                    }
                else:
                    if (
                        not isinstance(previous_source, str)
                        or registry.async_get(previous_source) is None
                    ):
                        await async_send_translated_error(
                            hass, connection, msg["id"], "replacement_history_invalid",
                            "De vorige fysieke bron ontbreekt in de herstelgeschiedenis.",
                        )
                        return
                    previous_state = hass.states.get(previous_source)
                    if (
                        previous_state is None
                        or previous_state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN)
                    ):
                        await async_send_translated_error(
                            hass, connection, msg["id"], "replacement_rollback_source_unavailable",
                            "De vorige fysieke bron bestaat niet meer of is niet beschikbaar. Er is niets gewijzigd.",
                        )
                        return
                affected.append((subentry, record, history, previous_source, restore_signature))

            if not affected or len(affected) != expected_transaction_size:
                await async_send_translated_error(
                    hass, connection, msg["id"], "replacement_history_not_found",
                    "Deze bronvervanging staat niet meer in de herstelgeschiedenis.",
                )
                return

            applied = []
            rollback_completed_at = dt_util.utcnow().isoformat()
            try:
                for subentry, record, history, previous_source, restore_signature in affected:
                    original = dict(subentry.data)
                    updated = dict(original)
                    before = dict(record["before"])
                    if subentry.data.get(CONF_LOGICAL_TYPE) == "button":
                        before[CONF_SOURCE_PRIMARY] = previous_source
                        before[CONF_SOURCE_SIGNATURE] = restore_signature
                    for key in _REPLACEMENT_SNAPSHOT_KEYS:
                        if key in before:
                            updated[key] = before[key]
                        else:
                            updated.pop(key, None)
                    sync_source_entity_visibility(hass, original, updated)
                    applied.append((subentry, original, dict(updated)))
                    updated[CONF_SOURCE_REPLACEMENT_HISTORY] = [
                        {
                            **item,
                            "status": "rolled_back",
                            "rolled_back_at": rollback_completed_at,
                        }
                        if isinstance(item, dict)
                        and item.get("transaction_id") == msg["transaction_id"]
                        else item
                        for item in history
                    ]
                    hass.config_entries.async_update_subentry(
                        entry, subentry, data=updated
                    )
            except Exception as err:  # noqa: BLE001
                rollback_failed = False
                for subentry, original, applied_data in reversed(applied):
                    current = entry.subentries.get(subentry.subentry_id)
                    if current is None:
                        rollback_failed = True
                        continue
                    try:
                        sync_source_entity_visibility(hass, applied_data, original)
                        hass.config_entries.async_update_subentry(
                            entry, current, data=original
                        )
                    except Exception:  # noqa: BLE001
                        rollback_failed = True
                code = (
                    "replacement_rollback_restore_failed"
                    if rollback_failed else "replacement_rollback_failed"
                )
                await async_send_translated_error(
                    hass, connection, msg["id"], code, str(err)
                )
                return

        hass.bus.async_fire("sdm_config_updated")
        connection.send_result(msg["id"], {
            "success": True,
            "transaction_id": msg["transaction_id"],
            "restored_capabilities": [
                {"logical_id": item[0].subentry_id} for item in affected
            ],
        })
        return
    await async_send_translated_error(
        hass, connection, msg["id"], "not_loaded",
        "Smart Device Manager is niet geladen",
    )

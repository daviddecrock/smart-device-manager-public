"""WebSocket-opdrachten voor het beheerpaneel."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr

from .adapters.home_assistant.capabilities import build_device_capability_snapshot
from .const import CONF_SOURCE_PRIMARY, DOMAIN, SUBENTRY_LOGICAL_DEVICE
from .overview import (
    async_build_overview,
    manual_yaml_reference_id,
    migration_recovery_for_panel,
)
from .core.group_discovery import discover_ui_group_helpers
from .api_replacement import (
    _apply_subentry_source_updates,
    _logical_entity_id_for_subentry,
    _parent_replacement_plan,
    _source_needs_replacement,
    _source_signature,
    find_replacement_candidates,
    ws_replacement_apply,
    ws_replacement_rollback,
    ws_replacement_preview,
)
from .api_whole_device import (
    ws_logical_delete_apply,
    ws_logical_delete_preview,
    ws_whole_replacement_apply,
    ws_whole_replacement_preview,
)
from .api_yaml_migration import (
    _async_device_migration_plan,
    _device_yaml_migration_plan,
    async_prepare_dashboard_storage_changes,
    build_yaml_migration_plan,
    ws_yaml_migration_apply_device,
    ws_yaml_migration_create_partial_device,
    ws_yaml_migration_preview_device,
    ws_yaml_migration_rollback,
    ws_yaml_migration_rollback_current_source_preview,
    ws_yaml_migration_rollback_source_status,
    ws_yaml_migration_rollback_preview,
)
from .core.group_migration import build_ui_group_migration_plan_for_sources
from .core.migration_execution import (
    MigrationFileError,
    _async_apply_yaml_migration_locked,
    async_rollback_yaml_migration,
)

_LOGGER = logging.getLogger(__name__)

__all__ = [
    "_apply_subentry_source_updates",
    "_logical_entity_id_for_subentry",
    "_parent_replacement_plan",
    "_source_needs_replacement",
    "_source_signature",
    "find_replacement_candidates",
    "MigrationFileError",
    "_async_apply_yaml_migration_locked",
    "_async_device_migration_plan",
    "_device_yaml_migration_plan",
    "async_prepare_dashboard_storage_changes",
    "async_rollback_yaml_migration",
    "build_ui_group_migration_plan_for_sources",
    "build_yaml_migration_plan",
    "ws_yaml_migration_apply_device",
    "ws_yaml_migration_preview_device",
    "ws_yaml_migration_rollback",
    "ws_yaml_migration_rollback_current_source_preview",
]


@callback
def async_register_api(hass: HomeAssistant) -> None:
    websocket_api.async_register_command(hass, ws_overview)
    websocket_api.async_register_command(hass, ws_logbook)
    websocket_api.async_register_command(hass, ws_logbook_clear)
    websocket_api.async_register_command(hass, ws_replacement_preview)
    websocket_api.async_register_command(hass, ws_replacement_apply)
    websocket_api.async_register_command(hass, ws_replacement_rollback)
    websocket_api.async_register_command(hass, ws_whole_replacement_preview)
    websocket_api.async_register_command(hass, ws_whole_replacement_apply)
    websocket_api.async_register_command(hass, ws_logical_delete_preview)
    websocket_api.async_register_command(hass, ws_logical_delete_apply)
    websocket_api.async_register_command(hass, ws_device_ignore)
    websocket_api.async_register_command(hass, ws_group_exclusion)
    websocket_api.async_register_command(hass, ws_manual_reference_ignore)
    websocket_api.async_register_command(hass, ws_capability_acknowledge)
    websocket_api.async_register_command(hass, ws_yaml_migration_preview_device)
    websocket_api.async_register_command(hass, ws_yaml_migration_apply_device)
    websocket_api.async_register_command(hass, ws_yaml_migration_create_partial_device)
    websocket_api.async_register_command(hass, ws_yaml_migration_rollback)
    websocket_api.async_register_command(hass, ws_yaml_migration_rollback_current_source_preview)
    websocket_api.async_register_command(hass, ws_yaml_migration_rollback_source_status)
    websocket_api.async_register_command(hass, ws_yaml_migration_rollback_preview)
    websocket_api.async_register_command(hass, ws_recovery_delete)


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/overview",
    vol.Optional("include_discovery", default=False): bool,
    vol.Optional("include_logical_details", default=False): bool,
    vol.Optional("include_logbook", default=False): bool,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_overview(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Geef het snelle overzicht en optioneel gevraagde detailinventarissen."""
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.state is ConfigEntryState.LOADED:
            connection.send_result(
                msg["id"],
                await async_build_overview(
                    hass, entry,
                    include_discovery=msg.get("include_discovery", False),
                    include_logical_details=msg.get("include_logical_details", False),
                    include_logbook=msg.get("include_logbook", False),
                ),
            )
            return
    connection.send_error(msg["id"], "not_loaded", "Smart Device Manager is niet geladen")




@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/logbook",
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_logbook(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Geef alleen actuele logboekgebeurtenissen en hersteltransacties terug."""
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.state is ConfigEntryState.LOADED:
            runtime = entry.runtime_data
            connection.send_result(
                msg["id"],
                {
                    "logbook_loaded": True,
                    "sdm_log_events": runtime.storage.list_log_events(500),
                    "migration_recovery": migration_recovery_for_panel(runtime.storage),
                },
            )
            return
    connection.send_error(msg["id"], "not_loaded", "Smart Device Manager is niet geladen")




@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/logbook_clear",
    vol.Required("confirm"): bool,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_logbook_clear(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Wis alleen SDM-logboekgebeurtenissen na expliciete bevestiging."""
    if msg["confirm"] is not True:
        connection.send_error(
            msg["id"], "confirmation_required",
            "Wissen van het SDM-logboek vereist expliciete bevestiging",
        )
        return

    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.state is not ConfigEntryState.LOADED:
            continue
        try:
            removed = await entry.runtime_data.storage.async_clear_log_events()
        except Exception:
            _LOGGER.exception("SDM logbook could not be cleared")
            connection.send_error(
                msg["id"], "logbook_clear_failed",
                "Het SDM-logboek kon niet veilig worden opgeslagen; bestaande gebeurtenissen zijn behouden",
            )
            return
        hass.bus.async_fire("sdm_config_updated")
        connection.send_result(msg["id"], {"success": True, "removed_events": removed})
        return
    connection.send_error(msg["id"], "not_loaded", "Smart Device Manager is niet geladen")




@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/recovery_delete",
    vol.Required("transaction_id"): str,
    vol.Required("confirm"): bool,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_recovery_delete(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Delete inactive recovery history after explicit user confirmation."""
    if msg["confirm"] is not True:
        connection.send_error(
            msg["id"], "confirmation_required",
            "Verwijderen van herstelgeschiedenis vereist expliciete bevestiging",
        )
        return

    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.state is not ConfigEntryState.LOADED:
            continue
        storage = entry.runtime_data.storage
        transaction_id = msg["transaction_id"]
        async with storage.migration_lock:
            active = getattr(storage, "rollback_in_progress", {})
            is_running = (
                active.get(transaction_id, 0) > 0
                if isinstance(active, dict)
                else transaction_id in active
            )
            if is_running:
                connection.send_error(
                    msg["id"], "recovery_delete_busy",
                    "Herstel is nog bezig en kan niet worden verwijderd",
                )
                return
            try:
                result = await storage.async_delete_recovery_transaction(transaction_id)
            except KeyError:
                connection.send_error(
                    msg["id"], "recovery_not_found",
                    "De herstelregistratie bestaat niet meer",
                )
                return
            except ValueError as err:
                connection.send_error(
                    msg["id"], "recovery_delete_blocked", str(err)
                )
                return
            except OSError:
                _LOGGER.exception(
                    "Recovery deletion could not be persisted (transaction_id=%s)",
                    transaction_id,
                )
                connection.send_error(
                    msg["id"], "recovery_delete_failed",
                    "De herstelregistratie kon niet veilig worden opgeslagen",
                )
                return
            except Exception:
                _LOGGER.exception(
                    "Unexpected error while deleting recovery history (transaction_id=%s)",
                    transaction_id,
                )
                connection.send_error(
                    msg["id"], "recovery_delete_failed",
                    "Er trad een onverwachte fout op bij het verwijderen; de registratie is behouden",
                )
                return

        hass.bus.async_fire("sdm_config_updated")
        connection.send_result(msg["id"], {"success": True, **result})
        return

    connection.send_error(
        msg["id"], "not_loaded", "Smart Device Manager is niet geladen"
    )


@websocket_api.websocket_command(
    {
        "type": f"{DOMAIN}/device_ignore",
        vol.Required("device_id"): str,
        vol.Required("name"): str,
        vol.Required("ignored"): bool,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_device_ignore(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Negeer een volledig fysiek Home Assistant-apparaat of herstel het."""
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.state is not ConfigEntryState.LOADED:
            continue

        device = dr.async_get(hass).async_get(msg["device_id"])
        if device is None:
            connection.send_error(
                msg["id"], "device_not_found",
                "Het fysieke apparaat bestaat niet meer in de Home Assistant-apparatenlijst",
            )
            return

        try:
            storage = entry.runtime_data.storage
            # Serialize ignore/restore against the complete migration lifecycle.
            async with storage.migration_lock:
                await storage.async_set_device_ignored(
                    msg["device_id"], msg["name"], msg["ignored"]
                )
        except (OSError, ValueError):
            connection.send_error(
                msg["id"], "storage_error",
                "De instelling kon niet veilig worden opgeslagen",
            )
            return

        connection.send_result(
            msg["id"],
            {
                "success": True,
                "device_id": msg["device_id"],
                "ignored": msg["ignored"],
            },
        )
        return

    connection.send_error(
        msg["id"], "not_loaded", "Smart Device Manager is niet geladen"
    )



@websocket_api.websocket_command(
    {
        "type": f"{DOMAIN}/group_exclusion",
        vol.Required("group_entry_id"): str,
        vol.Required("excluded"): bool,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_group_exclusion(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Sla een expliciete, omkeerbare uitsluiting van een UI-groep op."""
    group_id = msg["group_entry_id"]
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.state is not ConfigEntryState.LOADED:
            continue

        storage = entry.runtime_data.storage
        try:
            async with storage.migration_lock:
                group_entry = hass.config_entries.async_get_entry(group_id)
                if msg["excluded"]:
                    if group_entry is None or group_entry.domain != "group":
                        connection.send_error(
                            msg["id"], "group_not_found",
                            "De Home Assistant-groep bestaat niet meer.",
                        )
                        return
                    inventory = discover_ui_group_helpers(hass)
                    item = next(
                        (
                            candidate for candidate in inventory.get("items", [])
                            if candidate.get("config_entry_id") == group_id
                        ),
                        None,
                    )
                    if item is None:
                        connection.send_error(
                            msg["id"], "group_not_found",
                            "De groep kon niet veilig worden geïnventariseerd.",
                        )
                        return
                    await storage.async_set_group_excluded(
                        group_id,
                        item.get("name") or group_entry.title or group_id,
                        item.get("group_type") or "unknown",
                        (item.get("entity_ids") or [None])[0],
                        "user_excluded",
                        True,
                    )
                else:
                    # Re-inclusion is allowed even if the HA group was removed;
                    # this also cleans up a stale exclusion record.
                    await storage.async_set_group_excluded(
                        group_id, "", "", None, None, False
                    )
        except (OSError, ValueError):
            connection.send_error(
                msg["id"], "storage_error",
                "De groepsinstelling kon niet veilig worden opgeslagen.",
            )
            return

        connection.send_result(
            msg["id"],
            {
                "success": True,
                "group_entry_id": group_id,
                "excluded": msg["excluded"],
            },
        )
        return

    connection.send_error(
        msg["id"], "not_loaded", "Smart Device Manager is niet geladen"
    )


@websocket_api.websocket_command(
    {
        "type": f"{DOMAIN}/manual_reference_ignore",
        vol.Required("reference_id"): str,
        vol.Required("kind"): vol.In(["legacy_device", "unlinked_zigbee_entity"]),
        vol.Required("ignored"): bool,
        vol.Optional("logical_id"): str,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_manual_reference_ignore(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Bewaar een omkeerbare overslaankeuze na een actuele YAML-hercontrole."""
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.state is not ConfigEntryState.LOADED:
            continue
        storage = entry.runtime_data.storage
        try:
            async with storage.migration_lock:
                overview = await async_build_overview(hass, entry)
                discovery = overview.get("configuration_discovery", {}).get(
                    "yaml_entity_references", {}
                )
                if msg["kind"] == "legacy_device":
                    candidates = discovery.get("device_references", [])
                else:
                    candidates = discovery.get("zigbee_entity_references", [])
                reference = next(
                    (
                        item for item in candidates
                        if manual_yaml_reference_id(msg["kind"], item)
                        == msg["reference_id"]
                    ),
                    None,
                )
                if reference is None:
                    connection.send_error(
                        msg["id"], "reference_not_found",
                        "De YAML-verwijzing is intussen gewijzigd of bestaat niet meer.",
                    )
                    return
                if msg["kind"] == "legacy_device":
                    selected = next(
                        (
                            item for item in overview.get("logical_devices", [])
                            if item.get("id") == msg.get("logical_id")
                        ),
                        None,
                    )
                    parent_id = (
                        selected.get("parent_id") or selected.get("id")
                        if isinstance(selected, dict) else None
                    )
                    capability_ids = {
                        item.get("id")
                        for item in overview.get("logical_devices", [])
                        if parent_id is not None
                        and (item.get("parent_id") or item.get("id")) == parent_id
                    }
                    matches = reference.get("sdm_matches", [])
                    if not capability_ids or not any(
                        item.get("logical_device_id") in capability_ids
                        for item in matches
                    ):
                        connection.send_error(
                            msg["id"], "reference_scope_invalid",
                            "Deze legacy-verwijzing hoort niet bij het geselecteerde SDM-apparaat.",
                        )
                        return
                elif reference.get("sdm_link_status") != "zigbee_device_not_linked":
                    connection.send_error(
                        msg["id"], "reference_scope_invalid",
                        "Alleen niet-gekoppelde Zigbee-entiteiten kunnen hier worden overgeslagen.",
                    )
                    return
                details = {
                    "kind": msg["kind"],
                    "path": reference.get("path"),
                    "line": reference.get("line"),
                    "field": reference.get("field"),
                    "entity_id": reference.get("entity_id"),
                    "device_id": reference.get("device_id"),
                }
                await storage.async_set_manual_reference_ignored(
                    msg["reference_id"], details, msg["ignored"]
                )
        except (OSError, ValueError):
            connection.send_error(
                msg["id"], "storage_error",
                "De overslaankeuze kon niet veilig worden opgeslagen.",
            )
            return
        connection.send_result(
            msg["id"],
            {
                "success": True,
                "reference_id": msg["reference_id"],
                "ignored": msg["ignored"],
            },
        )
        return
    connection.send_error(
        msg["id"], "not_loaded", "Smart Device Manager is niet geladen"
    )


@websocket_api.websocket_command(
    {
        "type": f"{DOMAIN}/capability_acknowledge",
        vol.Required("logical_id"): str,
        vol.Required("review_token"): str,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_capability_acknowledge(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Bevestig een beoordeelde capability-wijziging zonder entiteiten te wijzigen."""
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.state is not ConfigEntryState.LOADED:
            continue
        storage = entry.runtime_data.storage
        try:
            # Serialize the complete review against source replacement and migration.
            # Re-read the subentry only after acquiring the shared transaction lock.
            async with storage.migration_lock:
                subentry = entry.subentries.get(msg["logical_id"])
                if subentry is None or subentry.subentry_type != SUBENTRY_LOGICAL_DEVICE:
                    connection.send_error(msg["id"], "not_found", "Logisch SDM-apparaat niet gevonden")
                    return
                source_entity_id = subentry.data.get(CONF_SOURCE_PRIMARY)
                if not isinstance(source_entity_id, str) or "." not in source_entity_id:
                    connection.send_error(
                        msg["id"], "source_unavailable",
                        "De fysieke bron kan niet worden gecontroleerd",
                    )
                    return
                current_snapshot = build_device_capability_snapshot(
                    hass, source_entity_id
                )
                if (
                    current_snapshot.get("status") != "available"
                    or current_snapshot.get("complete") is not True
                ):
                    connection.send_error(
                        msg["id"], "source_unavailable",
                        "De fysieke bron of de apparaatmetadata is niet volledig beschikbaar",
                    )
                    return
                reconciliation = await storage.async_reconcile_capability_snapshot(
                    msg["logical_id"], current_snapshot
                )
                pending = reconciliation.get("pending")
                if not isinstance(pending, dict):
                    connection.send_error(
                        msg["id"], "no_pending_change",
                        "Er staat geen capability-wijziging meer open voor dit apparaat",
                    )
                    return
                if pending.get("review_token") != msg["review_token"]:
                    connection.send_error(
                        msg["id"], "stale_review",
                        "De mogelijkheden zijn intussen gewijzigd. Vernieuw het overzicht en beoordeel opnieuw.",
                    )
                    return
                acknowledged = await storage.async_acknowledge_capability_changes(
                    msg["logical_id"], expected_snapshot=current_snapshot
                )
        except (OSError, ValueError):
            connection.send_error(
                msg["id"], "storage_error",
                "De capability-beoordeling kon niet veilig worden opgeslagen",
            )
            return
        if not acknowledged:
            connection.send_error(
                msg["id"], "stale_review",
                "De mogelijkheden zijn intussen gewijzigd. Vernieuw het overzicht en beoordeel opnieuw.",
            )
            return
        connection.send_result(
            msg["id"], {"success": True, "logical_id": msg["logical_id"]}
        )
        return
    connection.send_error(
        msg["id"], "not_loaded", "Smart Device Manager is niet geladen"
    )

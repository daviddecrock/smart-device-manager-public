from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from homeassistant.components.cover import CoverEntityFeature
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant.common import MockConfigEntry

from custom_components.smart_device_manager.const import DOMAIN, WS_API_CONTRACT_VERSION
from custom_components.smart_device_manager.overview import (
    _recovery_transactions_for_overview,
    migration_recovery_for_panel,
)

from .test_logical import _setup, _sub

PANEL = "custom_components.smart_device_manager.panel"


def test_recovery_overview_allows_independent_mappings_in_shared_file() -> None:
    newer = {
        "id": "newer",
        "status": "verified",
        "scope": ["automations.yaml"],
        "mappings": [{"original_entity_id": "cover.rolluik_synthetic_device_2", "sdm_entity_id": "cover.sdm_rolluik_synthetic_device_2"}],
        "metadata": {"logical_device_id": "logical-newer", "logical_device_name": "Test Cover 2"},
    }
    older = {
        "id": "older",
        "status": "verified",
        "scope": ["automations.yaml"],
        "mappings": [{"original_entity_id": "cover.rolluik_synthetic_device_1", "sdm_entity_id": "cover.sdm_rolluik_synthetic_device_1"}],
        "metadata": {"logical_device_id": "logical-older", "logical_device_name": "Test Cover 1"},
    }
    storage = SimpleNamespace(list_recovery_transactions=lambda: [newer, older])

    transactions = _recovery_transactions_for_overview(storage)

    assert transactions[0]["rollback_blocked_by_later"] is False
    assert transactions[1]["rollback_blocked_by_later"] is False



def test_recovery_overview_ignores_newer_terminal_rollback_as_blocker() -> None:
    newer = {
        "id": "newer-completed",
        "status": "rolled_back",
        "scope": ["automations.yaml", ".storage/lovelace.dashboard_alpha"],
        "mappings": [{
            "original_entity_id": "cover.rolluik_synthetic_device_2",
            "sdm_entity_id": "cover.sdm_rolluik_synthetic_device_2",
        }],
        # Cleanup marker is authoritative even when old verification payloads
        # are incomplete or have already been compacted.
        "metadata": {
            "logical_device_name": "Test Cover 2",
            "recovery_artifacts_deleted": True,
        },
        "rollback_verification": {"success": True, "partial": True},
        "backup_ids": [],
    }
    older = {
        "id": "older-pending",
        "status": "rollback_pending",
        "scope": ["automations.yaml", ".storage/lovelace.dashboard_alpha"],
        "mappings": [{
            "original_entity_id": "cover.rolluik_synthetic_device_2",
            "sdm_entity_id": "cover.sdm_rolluik_synthetic_device_2",
        }],
        "metadata": {"logical_device_name": "Test Cover 2"},
    }
    storage = SimpleNamespace(list_recovery_transactions=lambda: [newer, older])

    transactions = _recovery_transactions_for_overview(storage)

    assert transactions[0]["rollback_blocked_by_later"] is False
    assert transactions[1]["rollback_blocked_by_later"] is False



def test_recovery_overview_ignores_fully_verified_rollback_with_backups_as_blocker() -> None:
    newer = {
        "id": "newer-verified",
        "status": "rolled_back",
        "scope": ["automations.yaml", ".storage/lovelace.dashboard_alpha"],
        "mappings": [{
            "original_entity_id": "cover.rolluik_synthetic_device_2",
            "sdm_entity_id": "cover.sdm_rolluik_synthetic_device_2",
        }],
        "metadata": {"logical_device_name": "Test Cover 2"},
        "backup_ids": ["backup-1", "backup-2", "backup-3", "backup-4", "backup-5"],
        "rollback_verification": {
            "success": True,
            "partial": False,
            "file_results": [
                {"path": "automations.yaml", "status": "restored"},
                {"path": ".storage/lovelace.dashboard_alpha", "status": "restored"},
            ],
            "component_results": [{"component": "automation:reload", "status": "restored"}],
            "dashboard_runtime_results": [
                {"path": ".storage/lovelace.dashboard_alpha", "status": "restored"},
            ],
            "automation_runtime_results": [{"component": "automation:reload", "status": "restored"}],
            "group_results": [],
        },
    }
    older = {
        "id": "older-pending",
        "status": "rollback_pending",
        "scope": ["automations.yaml", ".storage/lovelace.dashboard_alpha"],
        "mappings": [{
            "original_entity_id": "cover.rolluik_synthetic_device_2",
            "sdm_entity_id": "cover.sdm_rolluik_synthetic_device_2",
        }],
        "metadata": {"logical_device_name": "Oudere transactie"},
    }
    storage = SimpleNamespace(list_recovery_transactions=lambda: [newer, older])

    transactions = _recovery_transactions_for_overview(storage)

    assert transactions[0]["rollback_blocked_by_later"] is False
    assert transactions[1]["rollback_blocked_by_later"] is False

def test_recovery_overview_keeps_unverified_legacy_rollback_as_blocker() -> None:
    newer = {
        "id": "newer-unverified",
        "status": "rolled_back",
        "scope": ["automations.yaml"],
        "mappings": [{
            "original_entity_id": "cover.rolluik",
            "sdm_entity_id": "cover.sdm_rolluik",
        }],
        "metadata": {"logical_device_name": "Nieuw"},
        "rollback_verification": {"success": True, "partial": True},
    }
    older = {
        "id": "older-pending",
        "status": "rollback_pending",
        "scope": ["automations.yaml"],
        "mappings": [{
            "original_entity_id": "cover.rolluik",
            "sdm_entity_id": "cover.sdm_rolluik",
        }],
        "metadata": {"logical_device_name": "Ouder"},
    }
    storage = SimpleNamespace(list_recovery_transactions=lambda: [newer, older])

    transactions = _recovery_transactions_for_overview(storage)

    assert transactions[1]["rollback_blocked_by_later"] is True
    assert transactions[1]["rollback_blocked_by"] == ["Nieuw"]

def test_recovery_overview_keeps_guard_for_overlapping_or_legacy_mappings() -> None:
    newer = {
        "id": "newer",
        "status": "verified",
        "scope": ["automations.yaml"],
        "mappings": [{"original_entity_id": "cover.rolluik", "sdm_entity_id": "cover.sdm_rolluik"}],
        "metadata": {"logical_device_id": "logical-newer", "logical_device_name": "Nieuw"},
    }
    older = {
        "id": "older",
        "status": "verified",
        "scope": ["automations.yaml"],
        "mappings": [{"original_entity_id": "cover.rolluik", "sdm_entity_id": "cover.sdm_rolluik"}],
        "metadata": {"logical_device_id": "logical-older", "logical_device_name": "Ouder"},
    }
    storage = SimpleNamespace(list_recovery_transactions=lambda: [newer, older])

    transactions = _recovery_transactions_for_overview(storage)

    assert transactions[1]["rollback_blocked_by_later"] is True
    assert transactions[1]["rollback_blocked_by"] == ["Nieuw"]



async def test_panel_is_preserved_on_reload_and_removed_on_disable_or_delete(
    hass: HomeAssistant,
) -> None:
    hass.http = MagicMock()
    hass.http.async_register_static_paths = AsyncMock()
    hass.config.components.add("frontend")
    with patch(f"{PANEL}.panel_custom.async_register_panel", new=AsyncMock()) as register, patch(
        f"{PANEL}.frontend.async_remove_panel"
    ) as remove:
        entry = await _setup(hass, [])
        assert register.await_count == 1
        kwargs = register.await_args.kwargs
        assert kwargs["frontend_url_path"] == "smart-device-manager"
        assert kwargs["webcomponent_name"] == "sdm-panel"
        assert kwargs["require_admin"] is True
        assert kwargs["module_url"].startswith("/smart_device_manager_static/sdm-panel.js")
        assert hass.http.async_register_static_paths.await_count == 1

        # A normal unload/setup cycle is exactly what an options update,
        # scheduled reload, or manual integration reload performs.
        assert await hass.config_entries.async_unload(entry.entry_id)
        assert remove.call_count == 0
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert register.await_count == 1
        assert remove.call_count == 0

        # A deliberate disable must remove the sidebar item.
        from homeassistant.config_entries import ConfigEntryDisabler

        assert await hass.config_entries.async_set_disabled_by(
            entry.entry_id, ConfigEntryDisabler.USER
        )
        await hass.async_block_till_done()
        assert remove.call_count == 1

        # Re-enabling the entry registers the panel again.
        assert await hass.config_entries.async_set_disabled_by(entry.entry_id, None)
        await hass.async_block_till_done()
        assert register.await_count == 2
        assert hass.http.async_register_static_paths.await_count == 1

        # Permanent removal invokes async_remove_entry after unloading.
        result = await hass.config_entries.async_remove(entry.entry_id)
        assert result["require_restart"] is False
        assert remove.call_count == 2


async def test_overview_websocket(hass: HomeAssistant, hass_ws_client) -> None:
    hass.states.async_set("switch.tablet_oplader", "on", {"friendly_name": "Tablet oplader"})
    hass.states.async_set("switch.reserve", "unavailable")
    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": [
                {
                    "alias": "Oplader uit",
                    "id": "a1",
                    "trigger": {"platform": "event", "event_type": "x"},
                    "action": {"service": "switch.turn_off", "target": {"entity_id": "switch.tablet_oplader"}},
                }
            ]
        },
    )
    await _setup(
        hass,
        [
            _sub("Tablet oplader", "switch", "switch.tablet_oplader", "switch.reserve"),
            _sub("Rolluik zonder bron", "cover", "cover.bestaat_niet"),
        ],
    )
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": "smart_device_manager/overview"})
    msg = await client.receive_json()
    assert msg["success"], msg
    data = msg["result"]
    assert data["version"]
    assert data["api_contract_version"] == WS_API_CONTRACT_VERSION
    assert data["entry_id"]
    assert data["ha"]["entities"] > 0
    names = [d["name"] for d in data["logical_devices"]]
    assert names == ["Rolluik zonder bron", "Tablet oplader"]
    device = next(d for d in data["logical_devices"] if d["name"] == "Tablet oplader")
    assert device["entity_id"] == "switch.sdm_tablet_oplader"
    assert [s["role"] for s in device["sources"]] == ["primary"]
    assert device["sources"][0]["available"] is True
    assert device["sources"][0]["usage"]["total"] == 1
    assert device["sources"][0]["usage"]["items"]["automations"][0]["edit"] == "/config/automation/edit/a1"
    assert device["usage"]["total"] == 0
    codes = {(i["code"], i.get("device")) for i in data["issues"]}
    assert ("no_source", "Rolluik zonder bron") in codes
    assert ("source_missing", "Rolluik zonder bron") in codes
    assert not any(i.get("device") == "Tablet oplader" for i in data["issues"])
    assert data["zigbee"]["mqtt_available"] is False
    assert data["discovery_loaded"] is False
    assert data["configuration_discovery"]["yaml_include_graph"]["scan_status"] == "not_loaded"

    # The expensive discovery remains available on demand for migration/groups.
    await client.send_json({
        "id": 2,
        "type": "smart_device_manager/overview",
        "include_discovery": True,
    })
    detailed = await client.receive_json()
    assert detailed["success"], detailed
    assert detailed["result"]["discovery_loaded"] is True
    assert detailed["result"]["configuration_discovery"]["yaml_include_graph"]["scan_status"] != "not_loaded"

    # Logbook data has its own small on-demand request; it does not require YAML discovery.
    await client.send_json({
        "id": 3,
        "type": "smart_device_manager/overview",
        "include_logbook": True,
    })
    logbook = await client.receive_json()
    assert logbook["success"], logbook
    assert logbook["result"]["logbook_loaded"] is True
    assert logbook["result"]["discovery_loaded"] is False
    assert isinstance(logbook["result"]["sdm_log_events"], list)
    assert any(i["code"] == "mqtt_unavailable" for i in data["issues"])


async def test_logbook_websocket_returns_latest_events_and_recovery_history(
    hass: HomeAssistant, hass_ws_client
) -> None:
    entry = await _setup(hass, [])
    storage = entry.runtime_data.storage
    transaction = await storage.async_create_recovery_transaction(
        scope=["automations.yaml"],
        include_dashboards=True,
        mappings=[{
            "original_entity_id": "cover.rolluik_oud",
            "sdm_entity_id": "cover.sdm_rolluik",
        }],
        metadata={
            "logical_device_id": "logical-rolluik",
            "logical_device_name": "Rolluik test",
        },
    )
    await storage.async_add_log_event(
        event_type="recovery",
        severity="warning",
        title="Herstel vereist",
        message="Controleer de migratietransactie.",
        logical_device_name="Rolluik test",
        reference=transaction["id"],
    )
    await storage.async_update_recovery_transaction(
        transaction["id"],
        rollback_verification={
            "success": False,
            "partial": True,
            "reason": "rollback_partial_restore",
            "conflict": {
                "path": "automations.yaml",
                "current_sha256": "c" * 64,
            },
            "failed_files": [{
                "path": "automations.yaml",
                "reason": "rollback_partial_restore",
                "details": {
                    "failed_references": [{
                        "item_id": "failed-reference",
                        "reason": "rollback_reference_conflict_changed",
                    }],
                    "restored_reference_ids": ["restored-reference"],
                },
            }],
            "file_results": [{
                "path": "automations.yaml",
                "status": "partial",
                "details": {
                    "failed_references": [{
                        "item_id": "failed-reference",
                        "reason": "rollback_reference_conflict_changed",
                    }],
                    "restored_reference_ids": ["restored-reference"],
                },
                "reference_results": [{
                    "item_id": "reference-device",
                    "field": "target.device_id",
                    "entity_id": "physical-device",
                    "target_entity_id": "sdm-device",
                    "restore_entity_id": "physical-device",
                    "reference_type": "device_id",
                    "preexisting": True,
                    "status": "restored",
                }],
            }],
        },
        error={"reason": "rollback_partial_restore"},
    )

    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": "smart_device_manager/logbook"})
    message = await client.receive_json()

    assert message["success"], message
    result = message["result"]
    assert result["logbook_loaded"] is True
    assert result["sdm_log_events"][0]["title"] == "Herstel vereist"
    assert result["migration_recovery"][0]["id"] == transaction["id"]
    assert result["migration_recovery"][0]["logical_device_name"] == "Rolluik test"
    assert result["migration_recovery"][0]["mappings"] == [{
        "original_entity_id": "cover.rolluik_oud",
        "sdm_entity_id": "cover.sdm_rolluik",
    }]
    assert "items" not in result["migration_recovery"][0]
    assert "backup_ids" not in result["migration_recovery"][0]
    assert "payload" not in result["migration_recovery"][0]
    recovery = result["migration_recovery"][0]["rollback_verification"]
    assert recovery["reason"] == "rollback_partial_restore"
    assert recovery["conflict"]["current_sha256"] == "c" * 64
    assert recovery["failed_files"][0]["details"]["failed_references"][0]["item_id"] == "failed-reference"
    assert recovery["file_results"][0]["details"]["restored_reference_ids"] == ["restored-reference"]
    assert recovery["file_results"][0]["reference_results"][0]["preexisting"] is True
    assert recovery["file_results"][0]["reference_results"][0]["reference_type"] == "device_id"


async def test_recovery_delete_websocket_requires_inactive_status_and_confirmation(
    hass: HomeAssistant, hass_ws_client
) -> None:
    entry = await _setup(hass, [])
    storage = entry.runtime_data.storage
    removable = await storage.async_create_recovery_transaction(
        scope=["automations.yaml"],
        include_dashboards=False,
        metadata={"logical_device_id": "logical-old", "logical_device_name": "Oud apparaat"},
    )
    backup = await storage.async_create_recovery_backup(
        removable["id"], backup_type="yaml_file", payload="original"
    )
    manifest = [{
        "path": "automations.yaml",
        "backup_id": backup["id"],
        "original_sha256": "a" * 64,
        "migrated_sha256": "b" * 64,
        "mode": 0o644,
    }]
    await storage.async_update_recovery_transaction(
        removable["id"], status="backed_up", items=manifest
    )
    await storage.async_update_recovery_transaction(removable["id"], status="applying")
    await storage.async_update_recovery_transaction(
        removable["id"], status="verified", verification={"success": True}
    )
    await storage.async_update_recovery_transaction(removable["id"], status="rollback_pending")
    await storage.async_update_recovery_transaction(
        removable["id"],
        status="rolled_back",
        rollback_verification={"success": True},
    )
    active = await storage.async_create_recovery_transaction(
        scope=["scripts.yaml"], include_dashboards=False
    )

    client = await hass_ws_client(hass)
    await client.send_json({
        "id": 1,
        "type": "smart_device_manager/recovery_delete",
        "transaction_id": removable["id"],
        "confirm": True,
    })
    deleted = await client.receive_json()
    assert deleted["success"] is True, deleted
    assert deleted["result"]["transactions"] == 1
    assert storage.get_recovery_transaction(removable["id"]) is None

    await client.send_json({
        "id": 2,
        "type": "smart_device_manager/recovery_delete",
        "transaction_id": active["id"],
        "confirm": True,
    })
    blocked = await client.receive_json()
    assert blocked["success"] is False
    assert blocked["error"]["code"] == "recovery_delete_blocked"
    assert storage.get_recovery_transaction(active["id"]) is not None

    await client.send_json({
        "id": 3,
        "type": "smart_device_manager/recovery_delete",
        "transaction_id": active["id"],
        "confirm": False,
    })
    unconfirmed = await client.receive_json()
    assert unconfirmed["success"] is False
    assert unconfirmed["error"]["code"] == "confirmation_required"


async def test_capability_changes_are_reviewed_without_changing_logical_entity(
    hass: HomeAssistant, hass_ws_client
) -> None:
    config_entry = MockConfigEntry(domain="mqtt", title="MQTT")
    config_entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=config_entry.entry_id,
        identifiers={("mqtt", "capability-change-device")},
        manufacturer="Example",
        model="Smart shutter",
    )
    registry = er.async_get(hass)
    registry.async_get_or_create(
        "cover",
        "mqtt",
        "capability_shutter",
        suggested_object_id="capability_shutter",
        device_id=device.id,
    )
    hass.states.async_set(
        "cover.capability_shutter",
        "open",
        {
            "device_class": "shutter",
            "supported_features": int(CoverEntityFeature.SET_POSITION),
        },
    )
    entry = await _setup(
        hass, [_sub("Testrolluik", "cover", "cover.capability_shutter")]
    )
    logical_id = next(iter(entry.subentries))

    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": "smart_device_manager/overview"})
    initial = await client.receive_json()
    assert initial["success"], initial
    initial_device = next(
        item for item in initial["result"]["logical_devices"]
        if item["id"] == logical_id
    )
    stable_entity_id = initial_device["entity_id"]
    assert initial_device["capability_reconciliation"]["pending"] is False

    registry.async_get_or_create(
        "sensor",
        "mqtt",
        "new_power_meter",
        suggested_object_id="new_power_meter",
        device_id=device.id,
    )
    hass.states.async_set(
        "cover.capability_shutter",
        "open",
        {
            "device_class": "shutter",
            "supported_features": int(
                CoverEntityFeature.SET_POSITION
                | CoverEntityFeature.SET_TILT_POSITION
            ),
        },
    )
    hass.states.async_set(
        "sensor.new_power_meter",
        "120",
        {
            "device_class": "power",
            "unit_of_measurement": "W",
            "state_class": "measurement",
        },
    )
    await hass.async_block_till_done()

    await client.send_json({"id": 2, "type": "smart_device_manager/overview"})
    changed = await client.receive_json()
    assert changed["success"], changed
    changed_device = next(
        item for item in changed["result"]["logical_devices"]
        if item["id"] == logical_id
    )
    review = changed_device["capability_reconciliation"]
    assert review["pending"] is True
    assert {"cover_tilt", "power"}.issubset(review["added_capabilities"])
    assert [item["entity_id"] for item in review["suggested_entities"]] == [
        "sensor.new_power_meter"
    ]
    assert changed_device["entity_id"] == stable_entity_id
    logical_state = hass.states.get(stable_entity_id)
    assert logical_state is not None
    assert int(logical_state.attributes["supported_features"]) & int(
        CoverEntityFeature.SET_TILT_POSITION
    )

    await client.send_json(
        {
            "id": 3,
            "type": "smart_device_manager/capability_acknowledge",
            "logical_id": logical_id,
            "review_token": review["review_token"],
        }
    )
    acknowledged = await client.receive_json()
    assert acknowledged["success"], acknowledged

    hass.states.async_set(
        "cover.capability_shutter",
        "open",
        {
            "device_class": "shutter",
            "supported_features": int(CoverEntityFeature.SET_POSITION),
        },
    )
    await hass.async_block_till_done()
    await client.send_json({"id": 4, "type": "smart_device_manager/overview"})
    removed = await client.receive_json()
    removed_device = next(
        item for item in removed["result"]["logical_devices"]
        if item["id"] == logical_id
    )
    assert removed_device["entity_id"] == stable_entity_id
    assert removed_device["capability_reconciliation"]["pending"] is True
    assert "cover_tilt" in removed_device["capability_reconciliation"]["removed_capabilities"]
    logical_state = hass.states.get(stable_entity_id)
    assert logical_state is not None
    assert not (
        int(logical_state.attributes["supported_features"])
        & int(CoverEntityFeature.SET_TILT_POSITION)
    )

    await client.send_json(
        {
            "id": 5,
            "type": "smart_device_manager/capability_acknowledge",
            "logical_id": logical_id,
            "review_token": removed_device["capability_reconciliation"]["review_token"],
        }
    )
    assert (await client.receive_json())["success"] is True


async def test_overview_ignores_legacy_fallback_for_normal_devices(
    hass: HomeAssistant, hass_ws_client
) -> None:
    mqtt_entry = MockConfigEntry(domain="mqtt", title="MQTT")
    mqtt_entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=mqtt_entry.entry_id,
        identifiers={("mqtt", "single_physical_relay")},
        manufacturer="Example",
        model="Dual relay",
    )
    registry = er.async_get(hass)
    registry.async_get_or_create(
        "switch", "mqtt", "relay_primary",
        suggested_object_id="relay_primary", device_id=device.id,
    )
    registry.async_get_or_create(
        "switch", "mqtt", "relay_fallback",
        suggested_object_id="relay_fallback", device_id=device.id,
    )
    hass.states.async_set("switch.relay_primary", "on")
    hass.states.async_set("switch.relay_fallback", "off")

    await _setup(
        hass,
        [_sub("Dubbel relais", "switch", "switch.relay_primary", "switch.relay_fallback")],
    )
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": "smart_device_manager/overview"})
    msg = await client.receive_json()

    assert msg["success"], msg
    device = next(
        item for item in msg["result"]["logical_devices"]
        if item["name"] == "Dubbel relais"
    )
    assert [source["id"] for source in device["sources"]] == ["switch.relay_primary"]
    assert not any(
        issue.get("device") == "Dubbel relais"
        and issue["code"] in {"fallback_same_device", "on_fallback"}
        for issue in msg["result"]["issues"]
    )


def test_legacy_zigbee_button_fallback_identity_uses_ieee_address(
    hass: HomeAssistant,
) -> None:
    from custom_components.smart_device_manager.overview import (
        _fallback_shares_device,
    )

    zigbee = type(
        "ZigbeeFixture",
        (),
        {
            "real_devices": [
                {"friendly_name": "Knop hoofd", "ieee_address": "0x00124b0000000001"},
                {"friendly_name": "Knop reserve", "ieee_address": "0x00124b0000000001"},
                {"friendly_name": "Andere knop", "ieee_address": "0x00124b0000000002"},
            ]
        },
    )()

    data = {"source_primary": "Knop hoofd", "source_fallback": "Knop reserve"}
    assert _fallback_shares_device(hass, "button", data, zigbee)

    data["source_fallback"] = "Andere knop"
    assert not _fallback_shares_device(hass, "button", data, zigbee)


async def test_overview_requires_loaded_entry(hass: HomeAssistant, hass_ws_client) -> None:
    assert await async_setup_component(hass, DOMAIN, {})
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": "smart_device_manager/overview"})
    msg = await client.receive_json()
    assert not msg["success"] and msg["error"]["code"] == "not_loaded"



async def test_replacement_apply_updates_only_selected_source(
    hass: HomeAssistant, hass_ws_client, monkeypatch
) -> None:
    registry = er.async_get(hass)
    old = registry.async_get_or_create(
        "sensor", "modbus", "old_temperature", suggested_object_id="old_temperature"
    )
    fallback = registry.async_get_or_create(
        "sensor", "mqtt", "fallback_temperature", suggested_object_id="fallback_temperature"
    )
    candidate = registry.async_get_or_create(
        "sensor", "mqtt", "new_temperature", suggested_object_id="new_temperature"
    )
    hass.states.async_set(
        old.entity_id,
        "unavailable",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )
    old_state = hass.states.get(old.entity_id)
    assert old_state is not None
    monkeypatch.setattr(
        dt_util, "utcnow", lambda: old_state.last_changed + timedelta(minutes=6)
    )
    hass.states.async_set(
        fallback.entity_id,
        "19",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )
    hass.states.async_set(
        candidate.entity_id,
        "21",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )

    entry = await _setup(
        hass,
        [
            _sub("Living temperatuur", "temperature", old.entity_id, fallback.entity_id),
            _sub("Andere schakelaar", "switch", "switch.other", "switch.other_backup"),
        ],
    )
    logical_subentry = next(
        item for item in entry.subentries.values()
        if item.data["name"] == "Living temperatuur"
    )
    other_subentry = next(
        item for item in entry.subentries.values()
        if item.data["name"] == "Andere schakelaar"
    )
    other_data_before = dict(other_subentry.data)
    logical_entity_before = registry.async_get_entity_id(
        "sensor", DOMAIN, logical_subentry.subentry_id
    )
    assert logical_entity_before is not None

    client = await hass_ws_client(hass)
    await client.send_json(
        {
            "id": 1,
            "type": "smart_device_manager/replacement_apply",
            "logical_id": logical_subentry.subentry_id,
            "source_role": "primary",
            "source_entity": old.entity_id,
            "candidate_entity": candidate.entity_id,
        }
    )
    msg = await client.receive_json()

    assert msg["success"], msg
    assert msg["result"]["success"] is True
    await hass.async_block_till_done()
    updated = entry.subentries[logical_subentry.subentry_id]
    assert updated.data["source_primary"] == candidate.entity_id
    assert "source_fallback" not in updated.data
    assert dict(entry.subentries[other_subentry.subentry_id].data) == other_data_before
    logical_entity_after = registry.async_get_entity_id(
        "sensor", DOMAIN, logical_subentry.subentry_id
    )
    assert logical_entity_after == logical_entity_before
    logical_state = hass.states.get(logical_entity_after)
    assert logical_state is not None
    assert float(logical_state.state) == 21.0
    assert logical_state.attributes["bron_actief"] == candidate.entity_id


async def test_replacement_apply_rejects_stale_source(
    hass: HomeAssistant, hass_ws_client
) -> None:
    entry = await _setup(
        hass,
        [_sub("Living temperatuur", "temperature", "sensor.current_source")],
    )
    logical_subentry = next(iter(entry.subentries.values()))
    client = await hass_ws_client(hass)
    await client.send_json(
        {
            "id": 1,
            "type": "smart_device_manager/replacement_apply",
            "logical_id": logical_subentry.subentry_id,
            "source_role": "primary",
            "source_entity": "sensor.old_source",
            "candidate_entity": "sensor.candidate",
        }
    )
    msg = await client.receive_json()

    assert not msg["success"]
    assert msg["error"]["code"] == "stale_proposal"
    assert entry.subentries[logical_subentry.subentry_id].data[
        "source_primary"
    ] == "sensor.current_source"


async def test_replacement_apply_rejects_candidate_that_is_no_longer_valid(
    hass: HomeAssistant, hass_ws_client
) -> None:
    from custom_components.smart_device_manager import api

    entry = await _setup(
        hass,
        [_sub("Living temperatuur", "temperature", "sensor.old_source")],
    )
    logical_subentry = next(iter(entry.subentries.values()))
    with patch.object(api, "find_replacement_candidates", return_value=[]):
        client = await hass_ws_client(hass)
        await client.send_json(
            {
                "id": 1,
                "type": "smart_device_manager/replacement_apply",
                "logical_id": logical_subentry.subentry_id,
                "source_role": "primary",
                "source_entity": "sensor.old_source",
                "candidate_entity": "sensor.stale_candidate",
            }
        )
        msg = await client.receive_json()

    assert not msg["success"]
    assert msg["error"]["code"] == "candidate_not_valid"
    assert entry.subentries[logical_subentry.subentry_id].data[
        "source_primary"
    ] == "sensor.old_source"


def test_overview_marks_explicitly_offline_zigbee_button_source_unavailable(hass):
    from custom_components.smart_device_manager.overview import _button_source

    zigbee = SimpleNamespace(
        devices={
            "0x001": {
                "friendly_name": "Knop gang",
                "ieee_address": "0x001",
            }
        },
        availability={"Knop gang": "offline"},
        mqtt_available=True,
        devices_received=True,
    )

    source = _button_source(hass, zigbee, "primary", "Knop gang")

    assert source["state"] == "offline"
    assert source["exists"] is True
    assert source["available"] is False



def test_overview_keeps_button_unknown_before_first_device_inventory(hass):
    from custom_components.smart_device_manager.overview import _button_source

    zigbee = SimpleNamespace(
        devices={},
        availability={},
        mqtt_available=True,
        devices_received=False,
    )

    source = _button_source(hass, zigbee, "primary", "Knop gang")

    assert source["exists"] is None
    assert source["available"] is True


def test_overview_marks_button_missing_from_synced_inventory_unavailable(hass):
    from custom_components.smart_device_manager.overview import _button_source

    zigbee = SimpleNamespace(
        devices={},
        availability={},
        mqtt_available=True,
        devices_received=True,
    )

    source = _button_source(hass, zigbee, "primary", "Knop gang")

    assert source["exists"] is False
    assert source["available"] is False


def test_overview_marks_button_unavailable_when_bridge_is_offline(hass):
    from custom_components.smart_device_manager.overview import _button_source

    zigbee = SimpleNamespace(
        devices={
            "0x001": {
                "friendly_name": "Knop gang",
                "ieee_address": "0x001",
            }
        },
        availability={"Knop gang": "online"},
        mqtt_available=True,
        devices_received=True,
        bridge_state="offline",
    )

    source = _button_source(hass, zigbee, "primary", "Knop gang")

    assert source["exists"] is True
    assert source["available"] is False


def test_overview_keeps_button_source_unknown_during_inventory_resynchronization(hass):
    from custom_components.smart_device_manager.overview import _button_source

    zigbee = SimpleNamespace(
        devices={
            "0x001": {
                "friendly_name": "Knop gang",
                "ieee_address": "0x001",
            }
        },
        availability={"Knop gang": "online"},
        mqtt_available=True,
        devices_received=False,
        inventory_refresh_required=True,
    )

    source = _button_source(hass, zigbee, "primary", "Knop gang")

    # De oude cache mag niet als actuele aanwezigheid worden getoond.
    assert source["exists"] is None
    assert source["available"] is False


def test_panel_escapes_untrusted_mqtt_bridge_state() -> None:
    panel = (
        Path(__file__).parents[1]
        / "custom_components/smart_device_manager/frontend/sdm-panel.js"
    )
    source = panel.read_text(encoding="utf-8")

    assert 'esc(z.bridge_state || this.t("unknown"))' in source



async def test_per_device_yaml_migration_preview_and_apply_are_scoped(
    hass: HomeAssistant, hass_ws_client, monkeypatch
) -> None:
    from custom_components.smart_device_manager import api_yaml_migration as yaml_api

    hass.services.async_register("automation", "reload", lambda _call: None)

    # These API tests isolate YAML migration behavior. Dashboard handling has
    # dedicated tests; model a complete dashboard scan with no matching refs.
    monkeypatch.setattr(
        yaml_api,
        "async_prepare_dashboard_storage_changes",
        AsyncMock(return_value={
            "scan_status": "complete",
            "ready": 0,
            "blocked": 0,
            "items": [],
            "changes": [],
        }),
    )

    entry = await _setup(
        hass,
        [
            _sub("Testlamp", "light", "light.physical_testlamp"),
            _sub("Testswitch", "switch", "switch.physical_testswitch"),
        ],
    )
    lamp_subentry = next(
        item for item in entry.subentries.values()
        if item.data["name"] == "Testlamp"
    )
    switch_subentry = next(
        item for item in entry.subentries.values()
        if item.data["name"] == "Testswitch"
    )

    yaml_path = Path(hass.config.config_dir) / "automations.yaml"
    original = (
        "action:\n"
        "  - service: light.turn_on\n"
        "    target:\n"
        "      entity_id: light.physical_testlamp\n"
        "  - service: light.turn_off\n"
        "    target:\n"
        "      entity_id: light.physical_testlamp\n"
        "  - service: switch.turn_on\n"
        "    target:\n"
        "      entity_id: switch.physical_testswitch\n"
    )
    yaml_path.write_text(original, encoding="utf-8")
    lamp_source = "light.physical_testlamp"
    lamp_starts = [
        index for index in range(len(original))
        if original.startswith(lamp_source, index)
    ]
    switch_source = "switch.physical_testswitch"
    switch_start = original.index(switch_source)
    overview = {
        "logical_devices": [
            {
                "id": lamp_subentry.subentry_id,
                "name": "Testlamp",
                "entity_id": "light.sdm_testlamp",
                "sources": [{
                    "kind": "entity",
                    "id": lamp_source,
                    "ignored": False,
                }],
            },
            {
                "id": switch_subentry.subentry_id,
                "name": "Testswitch",
                "entity_id": "switch.sdm_testswitch",
                "sources": [{
                    "kind": "entity",
                    "id": switch_source,
                    "ignored": False,
                }],
            },
        ],
        "dashboard_entity_references": {"scan_status": "complete", "references": []},
        "ui_group_helpers": {
            "scan_status": "complete",
            "items": [],
            "excluded_config_entry_ids": [],
        },
        "configuration_discovery": {
            "yaml_entity_references": {
                "scan_status": "complete",
                "source_spans": [
                    {
                        "entity_id": lamp_source,
                        "path": "automations.yaml",
                        "line": 4,
                        "field": "action[0].target.entity_id",
                        "start_index": lamp_starts[0],
                        "end_index": lamp_starts[0] + len(lamp_source),
                        "style": None,
                        "tag": "tag:yaml.org,2002:str",
                    },
                    {
                        "entity_id": lamp_source,
                        "path": "automations.yaml",
                        "line": 7,
                        "field": "action[1].target.entity_id",
                        "start_index": lamp_starts[1],
                        "end_index": lamp_starts[1] + len(lamp_source),
                        "style": None,
                        "tag": "tag:yaml.org,2002:str",
                    },
                    {
                        "entity_id": switch_source,
                        "path": "automations.yaml",
                        "line": 7,
                        "field": "action[1].target.entity_id",
                        "start_index": switch_start,
                        "end_index": switch_start + len(switch_source),
                        "style": None,
                        "tag": "tag:yaml.org,2002:str",
                    },
                ],
                "dynamic_fields": [],
                "template_fields": [],
                "errors": [],
            }
        },
    }
    monkeypatch.setattr(
        yaml_api, "async_build_overview", AsyncMock(return_value=overview)
    )
    client = await hass_ws_client(hass)

    await client.send_json({
        "id": 1,
        "type": "smart_device_manager/yaml_migration_preview_device",
        "logical_id": lamp_subentry.subentry_id,
    })
    preview = await client.receive_json()
    assert preview["success"], preview
    plan = preview["result"]
    assert plan["logical_device_id"] == lamp_subentry.subentry_id
    assert [item["entity_id"] for item in plan["items"]] == [lamp_source, lamp_source]
    assert plan["ready"] == 2

    await client.send_json({
        "id": 2,
        "type": "smart_device_manager/yaml_migration_apply_device",
        "logical_id": lamp_subentry.subentry_id,
    })
    applied = await client.receive_json()
    assert applied["success"], applied
    assert applied["result"]["changed_items"] == 2

    migrated = yaml_path.read_text(encoding="utf-8")
    assert migrated.count("light.sdm_testlamp") == 2
    assert "light.physical_testlamp" not in migrated
    assert "switch.physical_testswitch" in migrated
    assert "switch.sdm_testswitch" not in migrated

    transaction = entry.runtime_data.storage.get_recovery_transaction(
        applied["result"]["transaction_id"]
    )
    assert transaction["metadata"]["logical_device_id"] == lamp_subentry.subentry_id
    assert transaction["metadata"]["logical_device_name"] == "Testlamp"

    from custom_components.smart_device_manager.core.migration_execution import (
        async_rollback_yaml_migration,
    )

    await async_rollback_yaml_migration(
        hass, entry.runtime_data.storage, applied["result"]["transaction_id"]
    )
    assert yaml_path.read_text(encoding="utf-8") == original


async def test_device_migration_rejects_entire_plan_when_one_reference_is_blocked(
    hass: HomeAssistant, hass_ws_client, monkeypatch
) -> None:
    from custom_components.smart_device_manager import api_yaml_migration as yaml_api

    # These API tests isolate YAML migration behavior. Dashboard handling has
    # dedicated tests; model a complete dashboard scan with no matching refs.
    monkeypatch.setattr(
        yaml_api,
        "async_prepare_dashboard_storage_changes",
        AsyncMock(return_value={
            "scan_status": "complete",
            "ready": 0,
            "blocked": 0,
            "items": [],
            "changes": [],
        }),
    )

    entry = await _setup(
        hass, [_sub("Testlamp", "light", "light.physical_testlamp")]
    )
    lamp = next(iter(entry.subentries.values()))
    yaml_path = Path(hass.config.config_dir) / "automations.yaml"
    original = (
        "action:\n"
        "  - service: light.turn_on\n"
        "    target:\n"
        "      entity_id: light.physical_testlamp\n"
        "  - service: light.turn_off\n"
        "    target:\n"
        "      entity_id: light.physical_testlamp\n"
    )
    yaml_path.write_text(original, encoding="utf-8")
    source = "light.physical_testlamp"
    starts = [
        index for index in range(len(original))
        if original.startswith(source, index)
    ]
    overview = {
        "logical_devices": [{
            "id": lamp.subentry_id,
            "name": "Testlamp",
            "entity_id": "light.sdm_testlamp",
            "sources": [{
                "kind": "entity",
                "id": source,
                "ignored": False,
            }],
        }],
        "dashboard_entity_references": {"scan_status": "complete", "references": []},
        "ui_group_helpers": {
            "scan_status": "complete",
            "items": [],
            "excluded_config_entry_ids": [],
        },
        "configuration_discovery": {
            "yaml_entity_references": {
                "scan_status": "complete",
                "source_spans": [
                    {
                        "entity_id": source,
                        "path": "automations.yaml",
                        "line": 4,
                        "field": "action[0].target.entity_id",
                        "start_index": starts[0],
                        "end_index": starts[0] + len(source),
                        "style": None,
                        "tag": "tag:yaml.org,2002:str",
                    },
                    {
                        "entity_id": source,
                        "path": "automations.yaml",
                        "line": 7,
                        "field": "action[1].target.entity_id",
                        "start_index": starts[1],
                        "end_index": starts[1] + len(source),
                        "style": None,
                        "tag": "!secret",
                    },
                ],
                "dynamic_fields": [],
                "template_fields": [],
                "errors": [],
            }
        },
    }
    monkeypatch.setattr(
        yaml_api, "async_build_overview", AsyncMock(return_value=overview)
    )
    client = await hass_ws_client(hass)

    await client.send_json({
        "id": 1,
        "type": "smart_device_manager/yaml_migration_preview_device",
        "logical_id": lamp.subentry_id,
    })
    preview = await client.receive_json()
    assert preview["success"], preview
    assert preview["result"]["ready"] == 1
    assert preview["result"]["blocked"] == 1
    assert preview["result"]["status"] == "review_required"

    await client.send_json({
        "id": 2,
        "type": "smart_device_manager/yaml_migration_apply_device",
        "logical_id": lamp.subentry_id,
    })
    rejected = await client.receive_json()
    assert not rejected["success"]
    assert yaml_path.read_text(encoding="utf-8") == original




async def test_device_migration_apply_rescans_and_rejects_changed_plan(
    hass: HomeAssistant, hass_ws_client, monkeypatch
) -> None:
    from custom_components.smart_device_manager import api_yaml_migration as yaml_api

    # These API tests isolate YAML migration behavior. Dashboard handling has
    # dedicated tests; model a complete dashboard scan with no matching refs.
    monkeypatch.setattr(
        yaml_api,
        "async_prepare_dashboard_storage_changes",
        AsyncMock(return_value={
            "scan_status": "complete",
            "ready": 0,
            "blocked": 0,
            "items": [],
            "changes": [],
        }),
    )

    entry = await _setup(
        hass, [_sub("Testlamp", "light", "light.physical_testlamp")]
    )
    lamp = next(iter(entry.subentries.values()))
    yaml_path = Path(hass.config.config_dir) / "automations.yaml"
    original = (
        "action:\n"
        "  - service: light.turn_on\n"
        "    target:\n"
        "      entity_id: light.physical_testlamp\n"
    )
    yaml_path.write_text(original, encoding="utf-8")
    source = "light.physical_testlamp"
    start = original.index(source)
    discovery = {
        "scan_status": "complete",
        "source_spans": [{
            "entity_id": source,
            "path": "automations.yaml",
            "line": 4,
            "field": "action[0].target.entity_id",
            "start_index": start,
            "end_index": start + len(source),
            "style": None,
            "tag": "tag:yaml.org,2002:str",
        }],
        "dynamic_fields": [],
        "template_fields": [],
        "errors": [],
    }
    device = {
        "id": lamp.subentry_id,
        "name": "Testlamp",
        "entity_id": "light.sdm_testlamp",
        "sources": [{
            "kind": "entity",
            "id": source,
            "ignored": False,
        }],
    }
    safe_overview = {
        "logical_devices": [device],
        "dashboard_entity_references": {"scan_status": "complete", "references": []},
        "ui_group_helpers": {
            "scan_status": "complete",
            "items": [],
            "excluded_config_entry_ids": [],
        },
        "configuration_discovery": {
            "yaml_entity_references": discovery,
        },
    }
    import hashlib

    changed_discovery = {
        **discovery,
        "dynamic_fields": [{
            "kind": "entity_reference",
            "path": "automations.yaml",
            "line": 8,
            "field": "action[1].target.entity_id",
            # This dynamic reference explicitly fingerprints the selected
            # physical source, so it must still invalidate the reviewed plan.
            "literal_entity_id_hashes": [
                hashlib.sha256(source.encode("utf-8")).hexdigest()
            ],
        }],
    }
    changed_overview = {
        **safe_overview,
        "configuration_discovery": {
            "yaml_entity_references": changed_discovery,
        },
    }
    build_overview = AsyncMock(side_effect=[safe_overview, changed_overview])
    monkeypatch.setattr(yaml_api, "async_build_overview", build_overview)
    client = await hass_ws_client(hass)

    await client.send_json({
        "id": 1,
        "type": "smart_device_manager/yaml_migration_preview_device",
        "logical_id": lamp.subentry_id,
    })
    preview = await client.receive_json()
    assert preview["success"], preview
    assert preview["result"]["status"] == "ready_for_review"

    await client.send_json({
        "id": 2,
        "type": "smart_device_manager/yaml_migration_apply_device",
        "logical_id": lamp.subentry_id,
    })
    rejected = await client.receive_json()
    assert not rejected["success"]
    assert build_overview.await_count == 2
    assert yaml_path.read_text(encoding="utf-8") == original




def test_device_migration_wizard_migrates_all_references_together() -> None:
    panel = (
        Path(__file__).parents[1]
        / "custom_components/smart_device_manager/frontend/sdm-panel.js"
    )
    source = panel.read_text(encoding="utf-8")

    assert "data-migration-item" not in source
    assert "selected_item_ids" not in source
    assert "All references are migrated together" in source
    assert "Alle verwijzingen worden samen gemigreerd" in source



def test_rollback_preview_lists_files_and_mappings_without_backup_contents() -> None:
    from custom_components.smart_device_manager.overview import (
        _recovery_transactions_for_overview,
    )

    class Storage:
        def list_recovery_transactions(self):
            return [{
                "id": "transaction-1",
                "status": "verified",
                "scope": ["automations.yaml"],
                "mappings": [{
                    "original_entity_id": "light.physical",
                    "sdm_entity_id": "light.sdm_logical",
                }],
                "metadata": {"logical_device_name": "Testlamp"},
            }]

    result = _recovery_transactions_for_overview(Storage())
    assert result[0]["mappings"] == [{
        "original_entity_id": "light.physical",
        "sdm_entity_id": "light.sdm_logical",
    }]
    assert "payload" not in result[0]


def test_migration_panel_does_not_render_unlinked_zigbee_entities() -> None:
    frontend = Path(
        "custom_components/smart_device_manager/frontend/sdm-panel.js"
    ).read_text(encoding="utf-8")

    assert "unlinkedZigbeeReferences" not in frontend
    assert 'this.t("unlinked_zigbee_title")' not in frontend


def test_logbook_recovery_metadata_includes_shared_file_rollback_blockers() -> None:
    newer = {
        "id": "newer",
        "status": "verified",
        "scope": ["automations.yaml", ".storage/lovelace.dashboard_alpha"],
        "created_at": "2026-11-23T19:00:00+00:00",
        "metadata": {"logical_device_id": "logical-newer", "logical_device_name": "Nieuw"},
        "mappings": [],
    }
    older = {
        "id": "older",
        "status": "verified",
        "scope": ["automations.yaml", ".storage/lovelace.dashboard_alpha"],
        "created_at": "2026-11-23T18:00:00+00:00",
        "metadata": {"logical_device_id": "logical-synthetic_device", "logical_device_name": "Test Cover 1"},
        "mappings": [],
    }
    storage = SimpleNamespace(list_recovery_transactions=lambda: [newer, older])

    result = migration_recovery_for_panel(storage)

    assert result[0]["id"] == "newer"
    assert result[0]["rollback_blocked_by_later"] is False
    assert result[1]["id"] == "older"
    assert result[1]["rollback_blocked_by_later"] is True


def test_preexisting_sdm_rollback_uses_explicit_choices() -> None:
    frontend = Path(
        "custom_components/smart_device_manager/frontend/sdm-panel.js"
    ).read_text(encoding="utf-8")

    assert 'kind === "rollback-preexisting-choice"' in frontend
    assert 'data-action="rollback-preexisting-restore"' in frontend
    assert 'data-action="rollback-preexisting-keep"' in frontend
    assert 'data-action="rollback-preexisting-cancel"' in frontend
    assert 'await this._askPreexistingRollbackChoice(preexistingCount)' in frontend
    assert "Kies Nee om deze bestaande SDM-verwijzingen te behouden" not in frontend


def test_logbook_recovery_exposes_cleanup_marker_and_runtime_verification() -> None:
    transaction = {
        "id": "completed-after-cleanup",
        "status": "rolled_back",
        "scope": ["automations.yaml"],
        "created_at": "2026-12-07T06:00:00+00:00",
        "backup_ids": [],
        "metadata": {
            "logical_device_id": "logical-synthetic_device",
            "logical_device_name": "Test Cover 1",
            "recovery_artifacts_deleted": True,
        },
        "mappings": [],
        "rollback_verification": {
            "success": True,
            "partial": False,
            "component_results": [{"component": "file", "status": "restored"}],
            "dashboard_runtime_results": [{"component": "dashboard_runtime", "status": "restored"}],
            "automation_runtime_results": [{"component": "automation_runtime", "status": "restored"}],
            "group_results": [{"component": "group", "status": "restored"}],
        },
    }
    storage = SimpleNamespace(list_recovery_transactions=lambda: [transaction])

    result = migration_recovery_for_panel(storage)

    assert len(result) == 1
    assert result[0]["backup_count"] == 0
    assert result[0]["recovery_artifacts_deleted"] is True
    verification = result[0]["rollback_verification"]
    assert verification["dashboard_runtime_results"][0]["status"] == "restored"
    assert verification["automation_runtime_results"][0]["status"] == "restored"
    assert verification["group_results"][0]["status"] == "restored"

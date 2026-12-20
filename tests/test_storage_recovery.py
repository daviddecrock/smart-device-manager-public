"""Tests voor de persistente basis van migratieherstel."""

from __future__ import annotations

import asyncio
import copy
import json
import logging
import stat
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest

from custom_components.smart_device_manager.core.storage import SDMStorage


async def test_recovery_persistence_logs_lock_write_and_readback(hass, caplog) -> None:
    storage = SDMStorage(hass)
    await storage.async_load()
    caplog.set_level(logging.INFO)

    await storage.async_create_recovery_transaction(
        scope=["automations.yaml"],
        include_dashboards=False,
    )

    messages = [record.getMessage() for record in caplog.records]
    assert any(
        "SDM storage mutation waiting for lock: recovery_transaction_create" in message
        for message in messages
    )
    assert any(
        "SDM storage mutation lock acquired: recovery_transaction_create" in message
        for message in messages
    )
    assert any(
        "SDM storage save started: recovery_transaction_create" in message
        for message in messages
    )
    assert any(
        "SDM storage executor worker started: operation=recovery_transaction_create step=store_file_write"
        in message
        for message in messages
    )
    assert any(
        "SDM storage executor worker completed: operation=recovery_transaction_create step=store_file_write"
        in message
        for message in messages
    )
    assert any(
        "SDM storage executor worker completed: operation=recovery_transaction_create step=store_file_readback"
        in message
        for message in messages
    )
    assert any(
        "SDM storage save verified: recovery_transaction_create" in message
        for message in messages
    )


async def test_recovery_transaction_and_backup_survive_reload(hass) -> None:
    storage = SDMStorage(hass)
    await storage.async_load()

    transaction = await storage.async_create_recovery_transaction(
        scope=["automations", "scripts"],
        include_dashboards=False,
        mappings=[
            {
                "original_entity_id": "light.keuken",
                "sdm_entity_id": "light.sdm_keuken",
            }
        ],
    )
    original = {
        "id": "automation.keuken",
        "trigger": [{"platform": "state", "entity_id": "light.keuken"}],
    }
    backup = await storage.async_create_recovery_backup(
        transaction["id"],
        backup_type="automation",
        payload=original,
        description="Voorafgaand aan SDM-migratie",
    )
    assert storage.get_recovery_transaction(transaction["id"])["status"] == "preparing"
    manifest = [{
        "path": "automations.yaml",
        "backup_id": backup["id"],
        "original_sha256": "a" * 64,
        "migrated_sha256": "b" * 64,
        "mode": 0o644,
    }]
    await storage.async_update_recovery_transaction(
        transaction["id"], status="backed_up", items=manifest
    )
    await storage.async_update_recovery_transaction(
        transaction["id"], status="applying"
    )

    reloaded = SDMStorage(hass)
    await reloaded.async_load()
    loaded_transaction = reloaded.get_recovery_transaction(transaction["id"])
    loaded_backup = reloaded.get_recovery_backup(backup["id"])

    assert loaded_transaction is not None
    assert loaded_transaction["status"] == "applying"
    assert loaded_transaction["include_dashboards"] is False
    assert loaded_transaction["backup_ids"] == [backup["id"]]
    assert loaded_backup is not None
    assert loaded_backup["payload"] == original
    assert loaded_backup["integrity_valid"] is True
    events = reloaded.list_log_events()
    assert any(event["title"] == "Migratie gestart" for event in events)
    assert any(event["title"] == "Migratiestatus: applying" for event in events)


async def test_preexisting_rollback_choice_is_persisted_once(hass) -> None:
    storage = SDMStorage(hass)
    await storage.async_load()
    transaction = await storage.async_create_recovery_transaction(
        scope=["automations.yaml"],
        include_dashboards=False,
        metadata={"preexisting_sdm_reference_count": 2},
    )
    backup = await storage.async_create_recovery_backup(
        transaction["id"],
        backup_type="yaml_file",
        payload="original",
    )
    manifest = [{
        "path": "automations.yaml",
        "backup_id": backup["id"],
        "original_sha256": "a" * 64,
        "migrated_sha256": "b" * 64,
        "mode": 0o644,
    }]
    await storage.async_update_recovery_transaction(
        transaction["id"], status="backed_up", items=manifest
    )
    await storage.async_update_recovery_transaction(
        transaction["id"], status="applying"
    )
    await storage.async_update_recovery_transaction(
        transaction["id"], status="verified", verification={"success": True}
    )

    updated = await storage.async_set_preexisting_rollback_choice(
        transaction["id"], True
    )
    assert updated["metadata"]["restore_preexisting_sdm_references"] is True
    with pytest.raises(ValueError):
        await storage.async_set_preexisting_rollback_choice(
            transaction["id"], False
        )

    reloaded = SDMStorage(hass)
    await reloaded.async_load()
    loaded = reloaded.get_recovery_transaction(transaction["id"])
    assert loaded["metadata"]["restore_preexisting_sdm_references"] is True


async def test_delete_terminal_recovery_removes_only_owned_records(hass) -> None:
    storage = SDMStorage(hass)
    await storage.async_load()

    removable = await storage.async_create_recovery_transaction(
        scope=["automations.yaml"],
        include_dashboards=False,
        metadata={"logical_device_id": "logical-1", "logical_device_name": "Keuken"},
    )
    backup = await storage.async_create_recovery_backup(
        removable["id"],
        backup_type="yaml_file",
        payload="original",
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

    retained = await storage.async_create_recovery_transaction(
        scope=["scripts.yaml"],
        include_dashboards=False,
        metadata={"logical_device_id": "logical-2"},
    )
    retained_backup = await storage.async_create_recovery_backup(
        retained["id"],
        backup_type="script",
        payload={"entity_id": "light.sdm_garage"},
    )

    await storage.async_update_recovery_transaction(retained["id"], status="failed")
    # A corrupted reference list must never authorize deleting another
    # transaction's backup.
    storage.data["migration_recovery"]["transactions"][removable["id"]]["backup_ids"].append(
        retained_backup["id"]
    )
    with pytest.raises(ValueError, match="Alleen een volledig geverifieerde rollbackgeschiedenis"):
        await storage.async_delete_recovery_transaction(retained["id"])

    expected_owned_events = sum(
        1
        for event in storage.list_log_events()
        if event.get("reference") == removable["id"]
    )
    result = await storage.async_delete_recovery_transaction(removable["id"])

    assert result == {
        "transactions": 1,
        "backups": 1,
        "logbook_events": expected_owned_events,
    }
    assert storage.get_recovery_transaction(removable["id"]) is None
    assert storage.get_recovery_backup(backup["id"]) is None
    assert storage.get_recovery_transaction(retained["id"]) is not None
    assert storage.get_recovery_backup(retained_backup["id"])["integrity_valid"] is True
    assert all(
        event.get("reference") != removable["id"]
        for event in storage.list_log_events()
    )
    assert any(
        event.get("reference") == retained["id"]
        for event in storage.list_log_events()
    )


async def test_rolled_back_recovery_can_be_explicitly_discarded(hass) -> None:
    storage = SDMStorage(hass)
    await storage.async_load()
    transaction = await storage.async_create_recovery_transaction(
        scope=["automations.yaml"], include_dashboards=False
    )
    backup = await storage.async_create_recovery_backup(
        transaction["id"], backup_type="automation", payload={"id": "test"}
    )
    manifest = [{
        "path": "automations.yaml",
        "backup_id": backup["id"],
        "original_sha256": "a" * 64,
        "migrated_sha256": "b" * 64,
        "mode": 0o644,
    }]
    await storage.async_update_recovery_transaction(
        transaction["id"], status="backed_up", items=manifest
    )
    await storage.async_update_recovery_transaction(transaction["id"], status="applying")
    await storage.async_update_recovery_transaction(
        transaction["id"], status="verified", verification={"success": True}
    )
    await storage.async_update_recovery_transaction(transaction["id"], status="rollback_pending")
    await storage.async_update_recovery_transaction(
        transaction["id"], status="rolled_back", rollback_verification={"success": True}
    )

    result = await storage.async_delete_recovery_transaction(transaction["id"])

    assert result["transactions"] == 1
    assert result["backups"] == 1
    assert storage.get_recovery_transaction(transaction["id"]) is None
    assert storage.get_recovery_backup(backup["id"]) is None


async def test_active_recovery_transaction_cannot_be_deleted(hass) -> None:
    storage = SDMStorage(hass)
    await storage.async_load()
    transaction = await storage.async_create_recovery_transaction(
        scope=["automations.yaml"], include_dashboards=False
    )

    with pytest.raises(ValueError, match="Alleen een volledig geverifieerde rollbackgeschiedenis"):
        await storage.async_delete_recovery_transaction(transaction["id"])

    assert storage.get_recovery_transaction(transaction["id"]) is not None


async def test_migration_cannot_start_without_intact_backups(hass) -> None:
    storage = SDMStorage(hass)
    await storage.async_load()
    transaction = await storage.async_create_recovery_transaction(
        scope=["automations"], include_dashboards=False
    )

    with pytest.raises(ValueError, match="volledige, intacte back-upset"):
        await storage.async_update_recovery_transaction(
            transaction["id"], status="backed_up"
        )

    backup = await storage.async_create_recovery_backup(
        transaction["id"],
        backup_type="automation",
        payload={"entity_id": "automation.keuken"},
    )
    manifest = [{
        "path": "automations.yaml",
        "backup_id": backup["id"],
        "original_sha256": "a" * 64,
        "migrated_sha256": "b" * 64,
        "mode": 0o644,
    }]
    await storage.async_update_recovery_transaction(
        transaction["id"], status="backed_up", items=manifest
    )

    # Ook na het vastleggen van de back-upset wordt de checksum vlak vóór
    # de eerste wijziging opnieuw gecontroleerd.
    storage.data["migration_recovery"]["backups"][backup["id"]]["payload"][
        "entity_id"
    ] = "automation.changed"
    with pytest.raises(ValueError, match="volledige, intacte back-upset"):
        await storage.async_update_recovery_transaction(
            transaction["id"], status="applying"
        )

    assert storage.get_recovery_transaction(transaction["id"])["status"] == "backed_up"


def _patch_storage_writer(storage, monkeypatch, error) -> None:
    """Patch the direct writer across the HA 2026.9 and 2026.11 Store APIs."""
    io = getattr(storage._store, "_io", None)
    writer = getattr(io, "_write", None)
    if callable(writer):
        monkeypatch.setattr(io, "_write", Mock(side_effect=error))
        return
    monkeypatch.setattr(
        storage._store, "_write_data", Mock(side_effect=error)
    )


async def test_recovery_storage_file_is_private(hass) -> None:
    """Recovery records may contain secrets from backed-up configuration."""
    storage = SDMStorage(hass)
    await storage.async_load()

    mode = stat.S_IMODE(Path(storage._store.path).stat().st_mode)
    assert mode & 0o077 == 0


async def test_storage_save_failure_rolls_back_in_memory_change(hass, monkeypatch) -> None:
    storage = SDMStorage(hass)
    await storage.async_load()
    before = copy.deepcopy(storage.data)
    _patch_storage_writer(storage, monkeypatch, OSError("disk full"))

    with pytest.raises(OSError, match="disk full"):
        await storage.async_create_recovery_transaction(
            scope=["automations"], include_dashboards=False
        )

    assert storage.data == before
    assert storage.list_recovery_transactions() == []


async def test_cancelled_storage_save_restores_in_memory_snapshot(hass, monkeypatch) -> None:
    storage = SDMStorage(hass)
    await storage.async_load()
    before = copy.deepcopy(storage.data)
    save_started = asyncio.Event()

    async def blocked_save(*, operation: str = "storage_mutation") -> None:
        save_started.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(storage, "_async_save_and_verify", blocked_save)
    task = asyncio.create_task(
        storage.async_create_recovery_transaction(
            scope=["automations.yaml"], include_dashboards=False
        )
    )
    await save_started.wait()
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    assert storage.data == before
    assert storage.list_recovery_transactions() == []





async def test_storage_commit_finishes_atomically_when_cancelled(hass, monkeypatch) -> None:
    import threading

    storage = SDMStorage(hass)
    await storage.async_load()
    started = threading.Event()
    release = threading.Event()

    def blocked_writer(*args) -> None:
        started.set()
        if not release.wait(timeout=5):
            raise TimeoutError("test storage writer release timed out")
        real_writer(*args)

    io = getattr(storage._store, "_io", None)
    real_writer = getattr(io, "_write", None)
    if callable(real_writer):
        monkeypatch.setattr(io, "_write", blocked_writer)
    else:
        real_writer = storage._store._write_data
        monkeypatch.setattr(storage._store, "_write_data", blocked_writer)

    task = asyncio.create_task(
        storage.async_create_recovery_transaction(
            scope=["automations.yaml"], include_dashboards=False
        )
    )
    assert await hass.async_add_executor_job(started.wait, 2)
    task.cancel()
    await asyncio.sleep(0)
    assert not task.done()

    release.set()
    transaction = await task
    assert transaction["status"] == "preparing"
    assert storage.get_recovery_transaction(transaction["id"])["status"] == "preparing"

    reloaded = SDMStorage(hass)
    await reloaded.async_load()
    assert reloaded.get_recovery_transaction(transaction["id"])["status"] == "preparing"


async def test_executor_operation_finishes_before_cancellation_propagates(hass) -> None:
    import threading

    from custom_components.smart_device_manager.core.async_utils import (
        async_add_executor_job_and_wait,
    )

    started = threading.Event()
    release = threading.Event()
    finished = threading.Event()

    def blocking_write() -> None:
        started.set()
        if not release.wait(timeout=5):
            raise TimeoutError("test executor release timed out")
        finished.set()

    task = asyncio.create_task(
        async_add_executor_job_and_wait(hass, blocking_write)
    )
    assert await hass.async_add_executor_job(started.wait, 2)
    task.cancel()

    # The executor thread is still writing; cancellation must not return yet.
    await asyncio.sleep(0)
    assert not task.done()
    assert not finished.is_set()

    release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert finished.is_set()


async def test_store_write_error_is_propagated_and_memory_is_restored(hass, monkeypatch) -> None:
    from homeassistant.util.file import WriteError

    storage = SDMStorage(hass)
    await storage.async_load()
    before = copy.deepcopy(storage.data)
    persisted_before = Path(storage._store.path)
    original_bytes = await hass.async_add_executor_job(persisted_before.read_bytes)
    _patch_storage_writer(
        storage, monkeypatch, WriteError("simulated disk full")
    )

    with pytest.raises(WriteError, match="simulated disk full"):
        await storage.async_create_recovery_transaction(
            scope=["automations.yaml"], include_dashboards=False
        )

    assert storage.data == before
    assert await hass.async_add_executor_job(persisted_before.read_bytes) == original_bytes
    reloaded = SDMStorage(hass)
    await reloaded.async_load()
    assert reloaded.data == before


async def test_backup_requires_existing_transaction(hass) -> None:
    storage = SDMStorage(hass)
    await storage.async_load()

    with pytest.raises(KeyError, match="Onbekende SDM-hersteltransactie"):
        await storage.async_create_recovery_backup(
            "missing", backup_type="automation", payload={"action": []}
        )


async def test_backup_payload_is_detached_from_caller(hass) -> None:
    storage = SDMStorage(hass)
    await storage.async_load()
    transaction = await storage.async_create_recovery_transaction(
        scope=["automations"], include_dashboards=False
    )
    payload = {"entity_id": ["light.keuken"]}
    backup = await storage.async_create_recovery_backup(
        transaction["id"], backup_type="automation", payload=payload
    )
    payload["entity_id"].append("light.badkamer")

    stored = storage.get_recovery_backup(backup["id"])
    assert stored is not None
    assert stored["payload"] == {"entity_id": ["light.keuken"]}
    assert stored["integrity_valid"] is True


async def test_backup_payload_is_normalized_to_json_before_checksum(hass) -> None:
    storage = SDMStorage(hass)
    await storage.async_load()
    transaction = await storage.async_create_recovery_transaction(
        scope=["automations"], include_dashboards=False
    )

    backup = await storage.async_create_recovery_backup(
        transaction["id"],
        backup_type="automation",
        payload={"sequence": ("first", "second")},
    )

    reloaded = SDMStorage(hass)
    await reloaded.async_load()
    stored = reloaded.get_recovery_backup(backup["id"])
    assert stored is not None
    assert stored["payload"] == {"sequence": ["first", "second"]}
    assert stored["integrity_valid"] is True


async def test_non_json_backup_payload_is_rejected_without_mutation(hass) -> None:
    storage = SDMStorage(hass)
    await storage.async_load()
    transaction = await storage.async_create_recovery_transaction(
        scope=["automations"], include_dashboards=False
    )

    cyclic: list[object] = []
    cyclic.append(cyclic)
    for payload in (
        {"unsupported": object()},
        {"not_finite": float("nan")},
        {"numeric_key": {1: "not a JSON object key"}},
        cyclic,
    ):
        with pytest.raises(ValueError, match="strikt JSON-compatibel"):
            await storage.async_create_recovery_backup(
                transaction["id"], backup_type="automation", payload=payload
            )

    stored = storage.get_recovery_transaction(transaction["id"])
    assert stored is not None
    assert stored["backup_ids"] == []
    assert storage.data["migration_recovery"]["backups"] == {}


async def test_invalid_status_and_protected_fields_are_rejected(hass) -> None:
    storage = SDMStorage(hass)
    await storage.async_load()
    transaction = await storage.async_create_recovery_transaction(
        scope=["automations"], include_dashboards=False
    )

    with pytest.raises(ValueError, match="Ongeldige herstelstatus"):
        await storage.async_update_recovery_transaction(
            transaction["id"], status="done"
        )
    for field, value in (
        ("backup_ids", []),
        ("scope", ["scripts"]),
        ("include_dashboards", True),
        ("mappings", [{"original_entity_id": "light.other"}]),
        ("metadata", {"changed": True}),
    ):
        with pytest.raises(ValueError, match="Vaste herstelvelden"):
            await storage.async_update_recovery_transaction(
                transaction["id"], **{field: value}
            )
    with pytest.raises(ValueError, match="Niet-ondersteunde herstelvelden"):
        await storage.async_update_recovery_transaction(
            transaction["id"], unexpected_field="ignored"
        )


async def test_recovery_status_transitions_are_enforced(hass) -> None:
    storage = SDMStorage(hass)
    await storage.async_load()
    transaction = await storage.async_create_recovery_transaction(
        scope=["automations"], include_dashboards=False
    )

    with pytest.raises(ValueError, match="Ongeldige herstelstatusovergang"):
        await storage.async_update_recovery_transaction(
            transaction["id"], status="verified"
        )

    backup = await storage.async_create_recovery_backup(
        transaction["id"], backup_type="automation", payload={"entity_id": "light.a"}
    )
    assert storage.get_recovery_transaction(transaction["id"])["status"] == "preparing"
    manifest = [{
        "path": "automations.yaml",
        "backup_id": backup["id"],
        "original_sha256": "a" * 64,
        "migrated_sha256": "b" * 64,
        "mode": 0o644,
    }]
    await storage.async_update_recovery_transaction(
        transaction["id"], status="backed_up", items=manifest
    )
    await storage.async_update_recovery_transaction(transaction["id"], status="applying")
    with pytest.raises(ValueError, match="verified vereist verification"):
        await storage.async_update_recovery_transaction(
            transaction["id"], status="verified"
        )
    with pytest.raises(ValueError, match="verified vereist verification"):
        await storage.async_update_recovery_transaction(
            transaction["id"],
            status="verified",
            verification={"success": False},
        )
    await storage.async_update_recovery_transaction(
        transaction["id"],
        status="verified",
        verification={"success": True, "checked_items": ["automation.keuken"]},
    )
    await storage.async_update_recovery_transaction(
        transaction["id"], status="rollback_pending"
    )
    pending_event = next(
        event for event in storage.list_log_events()
        if event["title"] == "Migratiestatus: rollback_pending"
    )
    assert pending_event["event_type"] == "recovery"
    assert pending_event["severity"] == "info"
    with pytest.raises(ValueError, match="rolled_back vereist rollback_verification"):
        await storage.async_update_recovery_transaction(
            transaction["id"], status="rolled_back"
        )
    with pytest.raises(ValueError, match="rolled_back vereist rollback_verification"):
        await storage.async_update_recovery_transaction(
            transaction["id"],
            status="rolled_back",
            rollback_verification={"success": False},
        )
    await storage.async_update_recovery_transaction(
        transaction["id"],
        status="rolled_back",
        rollback_verification={"success": True, "restored_items": ["automation.keuken"]},
    )
    completed = storage.get_recovery_transaction(transaction["id"])
    assert completed["verification"]["success"] is True
    assert completed["rollback_verification"]["success"] is True
    with pytest.raises(ValueError, match="Migratieverificatie kan na verified"):
        await storage.async_update_recovery_transaction(
            transaction["id"], verification={"success": False}
        )
    with pytest.raises(ValueError, match="Herstelverificatie kan na rolled_back"):
        await storage.async_update_recovery_transaction(
            transaction["id"], rollback_verification={"success": False}
        )
    assert storage.get_recovery_backup(backup["id"])["integrity_valid"] is True
    with pytest.raises(ValueError, match="Ongeldige herstelstatusovergang"):
        await storage.async_update_recovery_transaction(
            transaction["id"], status="applying"
        )


async def test_legacy_storage_gets_recovery_defaults(hass) -> None:
    storage = SDMStorage(hass)
    legacy_data = {
        "logical_devices": {"existing": {"name": "Bestaand"}},
        "bindings": {},
    }
    storage._store.async_load = AsyncMock(return_value=legacy_data)

    await storage.async_load()

    assert storage.data["logical_devices"] == {"existing": {"name": "Bestaand"}}
    assert storage.data["migration_recovery"] == {
        "schema_version": 1,
        "transactions": {},
        "backups": {},
    }
    persisted = json.loads(
        Path(storage._store.path).read_text(encoding="utf-8")
    )
    assert persisted["data"] == storage.data


async def test_backup_checksum_detects_payload_tampering(hass) -> None:
    storage = SDMStorage(hass)
    await storage.async_load()
    transaction = await storage.async_create_recovery_transaction(
        scope=["automations"], include_dashboards=False
    )
    backup = await storage.async_create_recovery_backup(
        transaction["id"],
        backup_type="automation",
        payload={"entity_id": "light.original"},
    )

    storage.data["migration_recovery"]["backups"][backup["id"]]["payload"][
        "entity_id"
    ] = "light.changed"

    assert storage.get_recovery_backup(backup["id"])["integrity_valid"] is False

    # Een correcte payload-checksum maakt een verkeerd gekoppeld record niet geldig.
    storage.data["migration_recovery"]["backups"][backup["id"]]["payload"] = {
        "entity_id": "light.original"
    }
    storage.data["migration_recovery"]["backups"][backup["id"]]["id"] = "wrong-id"
    assert storage.get_recovery_backup(backup["id"])["integrity_valid"] is False
    storage.data["migration_recovery"]["backups"][backup["id"]]["id"] = backup["id"]
    storage.data["migration_recovery"]["backups"][backup["id"]]["transaction_id"] = "missing"
    assert storage.get_recovery_backup(backup["id"])["integrity_valid"] is False
    storage.data["migration_recovery"]["backups"][backup["id"]]["transaction_id"] = transaction["id"]
    storage.data["migration_recovery"]["transactions"][transaction["id"]]["backup_ids"] = []
    assert storage.get_recovery_backup(backup["id"])["integrity_valid"] is False
    storage.data["migration_recovery"]["transactions"][transaction["id"]]["backup_ids"] = [
        backup["id"]
    ]

    storage.data["migration_recovery"]["backups"][backup["id"]]["payload"] = {
        "invalid_number": float("nan")
    }
    assert storage.get_recovery_backup(backup["id"])["integrity_valid"] is False

    storage.data["migration_recovery"]["backups"][backup["id"]] = {"sha256": "missing-payload"}
    assert storage.get_recovery_backup(backup["id"])["integrity_valid"] is False

    storage.data["migration_recovery"]["backups"][backup["id"]] = ["corrupt", "record"]
    corrupt = storage.get_recovery_backup(backup["id"])
    assert corrupt == {
        "integrity_valid": False,
        "record": ["corrupt", "record"],
    }


async def test_all_backups_must_be_explicitly_marked_complete(hass) -> None:
    storage = SDMStorage(hass)
    await storage.async_load()
    transaction = await storage.async_create_recovery_transaction(
        scope=["automations", "scripts"], include_dashboards=False
    )

    automation_backup = await storage.async_create_recovery_backup(
        transaction["id"],
        backup_type="automation",
        payload={"entity_id": "automation.keuken"},
    )
    assert storage.get_recovery_transaction(transaction["id"])["status"] == "preparing"

    script_backup = await storage.async_create_recovery_backup(
        transaction["id"],
        backup_type="script",
        payload={"entity_id": "script.keuken"},
    )
    assert storage.get_recovery_transaction(transaction["id"])["status"] == "preparing"

    # Alleen de migratieworkflow kan bevestigen dat de volledige set klaar is.
    manifest = [
        {
            "path": "automations.yaml",
            "backup_id": automation_backup["id"],
            "original_sha256": "a" * 64,
            "migrated_sha256": "b" * 64,
            "mode": 0o644,
        },
        {
            "path": "scripts.yaml",
            "backup_id": script_backup["id"],
            "original_sha256": "c" * 64,
            "migrated_sha256": "d" * 64,
            "mode": 0o644,
        },
    ]
    await storage.async_update_recovery_transaction(
        transaction["id"], status="backed_up", items=manifest
    )
    assert storage.get_recovery_transaction(transaction["id"])["status"] == "backed_up"

    # Na de bevestiging van de volledige set mogen geen backups meer bijkomen.
    with pytest.raises(ValueError, match="alleen worden toegevoegd tijdens preparing"):
        await storage.async_create_recovery_backup(
            transaction["id"],
            backup_type="automation",
            payload={"entity_id": "automation.te_laat"},
        )
    assert len(storage.list_recovery_transactions()[0]["backup_ids"]) == 2



async def test_corrupt_transaction_records_are_safe_to_read_and_update(hass) -> None:
    storage = SDMStorage(hass)
    await storage.async_load()
    transaction = await storage.async_create_recovery_transaction(
        scope=["automations"], include_dashboards=False
    )
    backup = await storage.async_create_recovery_backup(
        transaction["id"],
        backup_type="automation",
        payload={"entity_id": "automation.keuken"},
    )

    storage.data["migration_recovery"]["transactions"][transaction["id"]] = (
        "corrupt transaction"
    )

    assert storage.get_recovery_transaction(transaction["id"]) is None
    assert storage.list_recovery_transactions() == []
    assert storage.get_recovery_backup(backup["id"])["integrity_valid"] is False

    with pytest.raises(ValueError, match="transactie is beschadigd"):
        await storage.async_update_recovery_transaction(
            transaction["id"], status="failed"
        )
    with pytest.raises(ValueError, match="transactie is beschadigd"):
        await storage.async_create_recovery_backup(
            transaction["id"],
            backup_type="script",
            payload={"entity_id": "script.keuken"},
        )

    mismatched = {
        "id": "different-id",
        "status": "preparing",
        "backup_ids": [backup["id"]],
    }
    storage.data["migration_recovery"]["transactions"][transaction["id"]] = mismatched
    assert storage.get_recovery_transaction(transaction["id"]) is None
    assert storage.list_recovery_transactions() == []
    with pytest.raises(ValueError, match="transactie is beschadigd"):
        await storage.async_update_recovery_transaction(
            transaction["id"], status="failed"
        )
    with pytest.raises(ValueError, match="transactie is beschadigd"):
        await storage.async_create_recovery_backup(
            transaction["id"],
            backup_type="script",
            payload={"entity_id": "script.keuken"},
        )

    stored_transaction = storage.data["migration_recovery"]["transactions"][
        transaction["id"]
    ]
    stored_transaction["id"] = transaction["id"]
    stored_transaction.pop("status")
    with pytest.raises(ValueError, match="transactie is beschadigd"):
        await storage.async_update_recovery_transaction(
            transaction["id"], items=["automation.keuken"]
        )


async def test_migration_rejects_malformed_backup_references(hass) -> None:
    storage = SDMStorage(hass)
    await storage.async_load()
    transaction = await storage.async_create_recovery_transaction(
        scope=["automations"], include_dashboards=False
    )
    backup = await storage.async_create_recovery_backup(
        transaction["id"],
        backup_type="automation",
        payload={"entity_id": "automation.keuken"},
    )

    for malformed_ids in ([[]], [backup["id"], backup["id"]], [None]):
        storage.data["migration_recovery"]["transactions"][transaction["id"]][
            "backup_ids"
        ] = malformed_ids
        with pytest.raises(ValueError, match="volledige, intacte back-upset"):
            await storage.async_update_recovery_transaction(
                transaction["id"], status="backed_up"
            )

    storage.data["migration_recovery"]["transactions"][transaction["id"]][
        "backup_ids"
    ] = [backup["id"]]
    stored_backup = storage.data["migration_recovery"]["backups"][backup["id"]]
    stored_backup["id"] = "different-record-id"
    with pytest.raises(ValueError, match="volledige, intacte back-upset"):
        await storage.async_update_recovery_transaction(
            transaction["id"], status="backed_up"
        )

    storage.data["migration_recovery"]["backups"][backup["id"]][
        "id"
    ] = backup["id"]
    stored_transaction = storage.data["migration_recovery"]["transactions"][transaction["id"]]
    stored_transaction["id"] = "different-transaction-id"
    with pytest.raises(ValueError, match="transactie is beschadigd"):
        await storage.async_update_recovery_transaction(
            transaction["id"], status="backed_up"
        )
    storage.data["migration_recovery"]["transactions"][transaction["id"]][
        "id"
    ] = transaction["id"]

    storage.data["migration_recovery"]["backups"] = []
    with pytest.raises(ValueError, match="volledige, intacte back-upset"):
        await storage.async_update_recovery_transaction(
            transaction["id"], status="backed_up"
        )


async def test_backed_up_requires_complete_unique_file_manifest(hass) -> None:
    storage = SDMStorage(hass)
    await storage.async_load()
    transaction = await storage.async_create_recovery_transaction(
        scope=["automations.yaml"], include_dashboards=False
    )
    backup = await storage.async_create_recovery_backup(
        transaction["id"],
        backup_type="yaml_file",
        payload={"text": "entity_id: light.old\n"},
    )

    with pytest.raises(ValueError, match="volledig, uniek herstelmanifest"):
        await storage.async_update_recovery_transaction(
            transaction["id"], status="backed_up"
        )

    manifest = [{
        "path": "automations.yaml",
        "backup_id": backup["id"],
        "original_sha256": "a" * 64,
        "migrated_sha256": "b" * 64,
        "mode": 0o644,
    }]
    await storage.async_update_recovery_transaction(
        transaction["id"], status="backed_up", items=manifest
    )
    with pytest.raises(ValueError, match="na backed_up niet meer gewijzigd"):
        await storage.async_update_recovery_transaction(
            transaction["id"], items=[]
        )


async def test_sdm_log_events_persist_and_are_returned_newest_first(hass) -> None:
    storage = SDMStorage(hass)
    await storage.async_load()

    first = await storage.async_add_log_event(
        event_type="system",
        severity="info",
        title="SDM gestart",
        message="De integratie is geladen.",
    )
    second = await storage.async_add_log_event(
        event_type="migration",
        severity="warning",
        title="Migratie geblokkeerd",
        message="Dashboardcontrole vereist handmatige controle.",
        logical_device_name="Rolluik",
        reference="Dashboard › Weergave",
    )

    assert [event["id"] for event in storage.list_log_events()] == [
        second["id"], first["id"]
    ]
    reloaded = SDMStorage(hass)
    await reloaded.async_load()
    assert [event["title"] for event in reloaded.list_log_events()] == [
        "Migratie geblokkeerd", "SDM gestart"
    ]


async def test_sdm_log_events_reject_unknown_levels_and_types(hass) -> None:
    storage = SDMStorage(hass)
    await storage.async_load()

    with pytest.raises(ValueError, match="Ongeldig SDM-logniveau"):
        await storage.async_add_log_event(
            event_type="system", severity="debug",
            title="Debug", message="Niet toegestaan",
        )
    with pytest.raises(ValueError, match="Ongeldig SDM-logtype"):
        await storage.async_add_log_event(
            event_type="home_assistant", severity="info",
            title="Niet SDM", message="Niet toegestaan",
        )
    assert storage.list_log_events() == []


async def test_sdm_diagnostic_issue_transitions_are_logged_once(hass) -> None:
    storage = SDMStorage(hass)
    await storage.async_load()
    issue = {
        "level": "warning",
        "code": "mqtt_unavailable",
    }

    await storage.async_sync_system_issues([issue])
    await storage.async_sync_system_issues([issue])
    events = storage.list_log_events()
    assert len(events) == 1
    assert events[0]["event_type"] == "system"
    assert events[0]["severity"] == "warning"
    assert events[0]["reference"] == "mqtt_unavailable"

    await storage.async_sync_system_issues([])
    events = storage.list_log_events()
    assert len(events) == 2
    assert events[0]["title"].startswith("Opgelost:")

    reloaded = SDMStorage(hass)
    await reloaded.async_load()
    assert len(reloaded.list_log_events()) == 2
    assert reloaded.data["logbook"]["active_issues"] == []


async def test_yaml_proposal_changes_are_logged_without_yaml_content(hass) -> None:
    storage = SDMStorage(hass)
    await storage.async_load()
    plan = {
        "status": "ready_for_review",
        "ready": 2,
        "blocked": 2,
        "dashboard_blocked": 1,
        "items": [
            {
                "path": "automations.yaml",
                "line": 12,
                "field": "entity_id",
                "entity_id": "light.keuken",
                "replacement": "light.sdm_keuken",
                "status": "ready",
            },
            {
                "path": "automations.yaml",
                "line": 18,
                "field": "target.entity_id",
                "entity_id": "light.onbekend",
                "replacement": None,
                "status": "blocked",
                "reason": "unsupported_yaml_scalar_style",
            }
        ],
    }

    await storage.async_sync_yaml_proposal(plan)
    await storage.async_sync_yaml_proposal(plan)
    events = storage.list_log_events()
    assert len(events) == 1
    assert events[0]["event_type"] == "yaml_proposal"
    assert events[0]["severity"] == "warning"
    assert "2 klaar voor controle" in events[0]["message"]
    assert "YAML 1, dashboards 1, overige 0" in events[0]["message"]
    assert "unsupported_yaml_scalar_style=1" in events[0]["message"]
    assert "light.keuken" not in events[0]["message"]
    assert "light.onbekend" not in events[0]["message"]

    await storage.async_sync_yaml_proposal({
        "status": "nothing_to_migrate",
        "ready": 0,
        "blocked": 0,
        "items": [],
    })
    events = storage.list_log_events()
    assert len(events) == 2
    assert events[0]["title"] == "YAML-migratievoorstel niet langer actief"


async def test_panel_recovery_exposes_active_rollback_state(hass) -> None:
    from custom_components.smart_device_manager.overview import (
        migration_recovery_for_panel,
    )

    storage = SDMStorage(hass)
    await storage.async_load()
    transaction = await storage.async_create_recovery_transaction(
        scope=["automations.yaml"], include_dashboards=False
    )

    storage.rollback_in_progress[transaction["id"]] = 1
    active = migration_recovery_for_panel(storage)
    active_item = next(item for item in active if item["id"] == transaction["id"])
    assert active_item["rollback_in_progress"] is True

    storage.rollback_in_progress.clear()
    idle = migration_recovery_for_panel(storage)
    idle_item = next(item for item in idle if item["id"] == transaction["id"])
    assert idle_item["rollback_in_progress"] is False


async def test_manual_yaml_reference_skip_survives_reload_and_can_be_restored(hass) -> None:
    """Manual review choices are durable and individually reversible."""
    storage = SDMStorage(hass)
    await storage.async_load()
    reference_id = "a" * 64
    details = {
        "kind": "legacy_device",
        "path": "automations.yaml",
        "line": 17,
        "field": "automation[0].trigger[0].device_id",
        "device_id": "physical-device",
    }

    await storage.async_set_manual_reference_ignored(
        reference_id, details, True
    )
    reloaded = SDMStorage(hass)
    await reloaded.async_load()
    assert reloaded.list_manual_reference_ignores()[reference_id]["line"] == 17

    await reloaded.async_set_manual_reference_ignored(
        reference_id, details, False
    )
    restored = SDMStorage(hass)
    await restored.async_load()
    assert reference_id not in restored.list_manual_reference_ignores()


async def test_manual_yaml_reference_skip_rejects_invalid_location(hass) -> None:
    storage = SDMStorage(hass)
    await storage.async_load()
    with pytest.raises(ValueError, match="Onvolledige"):
        await storage.async_set_manual_reference_ignored(
            "b" * 64,
            {"kind": "legacy_device", "path": "automations.yaml", "line": 0, "field": "device_id"},
            True,
        )
    assert storage.list_manual_reference_ignores() == {}



async def test_recovery_retention_prunes_only_old_verified_rollback_backups(hass, monkeypatch):
    from datetime import UTC, datetime, timedelta

    storage = SDMStorage(hass)
    await storage.async_load()
    old = (datetime.now(UTC) - timedelta(days=120)).isoformat()
    recent = (datetime.now(UTC) - timedelta(days=3)).isoformat()

    storage.data["migration_recovery"] = {
        "schema_version": 1,
        "transactions": {
            transaction_id: {
                "id": transaction_id,
                "status": status,
                "created_at": timestamp,
                "updated_at": timestamp,
                "backup_ids": [backup_id],
                "rollback_verification": {"success": True} if status == "rolled_back" else {},
            }
            for transaction_id, status, timestamp, backup_id in (
                ("old-rollback", "rolled_back", old, "old-backup"),
                ("recent-rollback", "rolled_back", recent, "recent-backup"),
                ("verified-migration", "verified", old, "verified-backup"),
                ("failed-transaction", "failed", old, "failed-backup"),
                ("pending-rollback", "rollback_pending", old, "pending-backup"),
            )
        },
        "backups": {
            backup_id: {"id": backup_id, "transaction_id": transaction_id}
            for transaction_id, backup_id in (
                ("old-rollback", "old-backup"),
                ("recent-rollback", "recent-backup"),
                ("verified-migration", "verified-backup"),
                ("failed-transaction", "failed-backup"),
                ("pending-rollback", "pending-backup"),
            )
        },
    }
    save = AsyncMock()
    monkeypatch.setattr(storage, "_async_save_and_verify", save)

    pruned = await storage.async_prune_recovery_history()

    assert pruned == 1
    transactions = storage.data["migration_recovery"]["transactions"]
    backups = storage.data["migration_recovery"]["backups"]
    assert "old-rollback" in transactions
    assert transactions["old-rollback"]["backup_ids"] == []
    assert transactions["old-rollback"]["metadata"]["recovery_artifacts_deleted"] is True
    assert "old-backup" not in backups
    assert "recent-rollback" in transactions
    assert "recent-backup" in backups
    for transaction_id in ("verified-migration", "failed-transaction", "pending-rollback"):
        assert transaction_id in transactions
        backup_id = transactions[transaction_id]["backup_ids"][0]
        assert backup_id in backups
    save.assert_awaited_once()


async def test_recovery_retention_does_not_write_when_nothing_expired(hass, monkeypatch):
    from datetime import UTC, datetime

    storage = SDMStorage(hass)
    await storage.async_load()
    now = datetime.now(UTC).isoformat()
    storage.data["migration_recovery"]["transactions"]["recent"] = {
        "id": "recent",
        "status": "rolled_back",
        "created_at": now,
        "updated_at": now,
        "backup_ids": [],
        "rollback_verification": {"success": True},
    }
    save = AsyncMock()
    monkeypatch.setattr(storage, "_async_save_and_verify", save)

    assert await storage.async_prune_recovery_history() == 0
    save.assert_not_awaited()


async def test_recovery_retention_retries_immediate_cleanup_choice(hass, monkeypatch):
    from datetime import UTC, datetime

    storage = SDMStorage(hass)
    await storage.async_load()
    now = datetime.now(UTC).isoformat()
    storage.data["migration_recovery"]["transactions"]["retry-cleanup"] = {
        "id": "retry-cleanup",
        "status": "rolled_back",
        "created_at": now,
        "updated_at": now,
        "backup_ids": ["retry-backup"],
        "rollback_verification": {"success": True},
        "metadata": {"keep_recovery_files": False},
    }
    storage.data["migration_recovery"]["backups"]["retry-backup"] = {
        "id": "retry-backup",
        "transaction_id": "retry-cleanup",
        "payload": {"original": "light.test"},
    }
    save = AsyncMock()
    monkeypatch.setattr(storage, "_async_save_and_verify", save)

    assert await storage.async_prune_recovery_history() == 1
    transaction = storage.get_recovery_transaction("retry-cleanup")
    assert transaction is not None
    assert transaction["backup_ids"] == []
    assert transaction["metadata"]["recovery_artifacts_deleted"] is True
    assert storage.get_recovery_backup("retry-backup") is None
    save.assert_awaited_once()


async def test_recovery_retention_keeps_malformed_and_unowned_backup_records(hass):
    """Malformed dates and backups owned by another transaction are preserved."""
    from datetime import UTC, datetime, timedelta

    storage = SDMStorage(hass)
    await storage.async_load()
    old = (datetime.now(UTC) - timedelta(days=120)).isoformat()
    recovery = storage.data["migration_recovery"]
    recovery["transactions"].update({
        "old": {
            "id": "old",
            "status": "rolled_back",
            "created_at": old,
            "updated_at": old,
            "backup_ids": ["owned-backup", "foreign-backup"],
            "rollback_verification": {"success": True},
        },
        "malformed-date": {
            "id": "malformed-date",
            "status": "rolled_back",
            "created_at": "not-a-date",
            "updated_at": "not-a-date",
            "backup_ids": [],
            "rollback_verification": {"success": True},
        },
        "naive-date": {
            "id": "naive-date",
            "status": "rolled_back",
            "created_at": "2000-01-01T00:00:00",
            "updated_at": "2000-01-01T00:00:00",
            "backup_ids": [],
            "rollback_verification": {"success": True},
        },
    })
    recovery["backups"].update({
        "owned-backup": {"id": "owned-backup", "transaction_id": "old"},
        "foreign-backup": {"id": "foreign-backup", "transaction_id": "another-transaction"},
    })

    assert await storage.async_prune_recovery_history() == 1
    transactions = storage.data["migration_recovery"]["transactions"]
    backups = storage.data["migration_recovery"]["backups"]
    assert "old" in transactions
    assert transactions["old"]["backup_ids"] == ["foreign-backup"]
    assert "owned-backup" not in backups
    assert backups["foreign-backup"]["transaction_id"] == "another-transaction"
    assert "malformed-date" in transactions
    assert "naive-date" in transactions


async def test_recovery_retention_during_load_keeps_audit_history(hass, monkeypatch):
    """Startup cleanup removes expired backups but preserves the audit record."""
    from datetime import UTC, datetime, timedelta

    storage = SDMStorage(hass)
    await storage.async_load()
    old = (datetime.now(UTC) - timedelta(days=120)).isoformat()
    recovery = storage.data["migration_recovery"]
    recovery["transactions"]["expired"] = {
        "id": "expired",
        "status": "rolled_back",
        "created_at": old,
        "updated_at": old,
        "backup_ids": ["expired-backup"],
        "rollback_verification": {"success": True},
    }
    recovery["backups"]["expired-backup"] = {
        "id": "expired-backup",
        "transaction_id": "expired",
        "payload": {"original": "light.test"},
    }
    await storage.async_save()

    loaded = SDMStorage(hass)
    original_save = loaded._async_save_and_verify
    save_calls = 0

    async def counted_save(data=None):
        nonlocal save_calls
        save_calls += 1
        await original_save(data)

    monkeypatch.setattr(loaded, "_async_save_and_verify", counted_save)
    await loaded.async_load()
    assert save_calls == 1
    assert "expired" in loaded.data["migration_recovery"]["transactions"]
    assert loaded.data["migration_recovery"]["transactions"]["expired"]["backup_ids"] == []
    assert "expired-backup" not in loaded.data["migration_recovery"]["backups"]

    reloaded = SDMStorage(hass)
    await reloaded.async_load()
    assert "expired" in reloaded.data["migration_recovery"]["transactions"]
    assert "expired-backup" not in reloaded.data["migration_recovery"]["backups"]


async def test_startup_continues_when_optional_retention_write_fails(
    hass, monkeypatch, caplog
):
    """A failed housekeeping write must not hide intact recovery records."""
    from datetime import UTC, datetime, timedelta

    storage = SDMStorage(hass)
    await storage.async_load()
    old = (datetime.now(UTC) - timedelta(days=120)).isoformat()
    storage.data["migration_recovery"]["transactions"]["expired"] = {
        "id": "expired",
        "status": "rolled_back",
        "created_at": old,
        "updated_at": old,
        "backup_ids": ["expired-backup"],
        "rollback_verification": {"success": True},
    }
    storage.data["migration_recovery"]["backups"]["expired-backup"] = {
        "id": "expired-backup",
        "transaction_id": "expired",
        "payload": {"original": "light.test"},
    }
    await storage.async_save()

    loaded = SDMStorage(hass)
    monkeypatch.setattr(
        loaded,
        "_async_save_and_verify",
        AsyncMock(side_effect=OSError("temporary disk failure")),
    )
    await loaded.async_load()

    assert "expired" in loaded.data["migration_recovery"]["transactions"]
    assert "expired-backup" in loaded.data["migration_recovery"]["backups"]
    assert "Could not prune SDM recovery history" in caplog.text


async def test_failed_recovery_transition_is_logged_as_error(hass) -> None:
    storage = SDMStorage(hass)
    await storage.async_load()
    transaction = await storage.async_create_recovery_transaction(
        scope=["automations"], include_dashboards=False
    )

    await storage.async_update_recovery_transaction(
        transaction["id"], status="failed"
    )

    failed_event = next(
        event for event in storage.list_log_events()
        if event["title"] == "Migratiestatus: failed"
    )
    assert failed_event["severity"] == "error"


async def test_manual_logbook_clear_preserves_recovery_and_active_issues(hass) -> None:
    storage = SDMStorage(hass)
    await storage.async_load()
    transaction = await storage.async_create_recovery_transaction(
        scope=["automations.yaml"],
        include_dashboards=False,
    )
    await storage.async_sync_system_issues([{
        "code": "source_unavailable",
        "device": "Keuken",
        "source": "light.keuken",
    }])
    before = storage.list_log_events()
    assert before
    assert storage.data["logbook"]["active_issues"]

    removed = await storage.async_clear_log_events()

    assert removed == len(before)
    assert storage.list_log_events() == []
    assert storage.data["logbook"]["active_issues"]
    assert storage.get_recovery_transaction(transaction["id"]) is not None

    reloaded = SDMStorage(hass)
    await reloaded.async_load()
    assert reloaded.list_log_events() == []
    assert reloaded.data["logbook"]["active_issues"]
    assert reloaded.get_recovery_transaction(transaction["id"]) is not None



async def test_recovery_artifacts_can_be_discarded_after_verified_rollback(hass) -> None:
    storage = SDMStorage(hass)
    await storage.async_load()
    transaction = await storage.async_create_recovery_transaction(
        scope=["automations.yaml"], include_dashboards=False
    )
    backup = await storage.async_create_recovery_backup(
        transaction["id"], backup_type="automation", payload={"id": "automation.test"}
    )
    await storage.async_update_recovery_transaction(
        transaction["id"],
        status="backed_up",
        items=[{
            "path": "automations.yaml",
            "backup_id": backup["id"],
            "original_sha256": "a" * 64,
            "migrated_sha256": "b" * 64,
            "mode": 0o644,
        }],
    )
    await storage.async_update_recovery_transaction(transaction["id"], status="applying")
    await storage.async_update_recovery_transaction(
        transaction["id"], status="verified", verification={"success": True}
    )
    await storage.async_update_recovery_transaction(transaction["id"], status="rollback_pending")
    await storage.async_update_recovery_transaction(
        transaction["id"],
        status="rolled_back",
        rollback_verification={"success": True, "restored_items": ["automations.yaml"]},
    )
    await storage.async_set_recovery_artifact_retention_choice(transaction["id"], False)

    removed = await storage.async_discard_recovery_backups_after_rollback(transaction["id"])

    stored = storage.get_recovery_transaction(transaction["id"])
    assert removed == 1
    assert stored is not None
    assert stored["status"] == "rolled_back"
    assert stored["backup_ids"] == []
    assert stored["metadata"]["keep_recovery_files"] is False
    assert stored["metadata"]["recovery_artifacts_deleted"] is True
    assert storage.get_recovery_backup(backup["id"]) is None


async def test_recovery_artifacts_cannot_be_discarded_before_full_rollback(hass) -> None:
    storage = SDMStorage(hass)
    await storage.async_load()
    transaction = await storage.async_create_recovery_transaction(
        scope=["automations.yaml"], include_dashboards=False
    )
    backup = await storage.async_create_recovery_backup(
        transaction["id"], backup_type="automation", payload={"id": "automation.test"}
    )
    await storage.async_update_recovery_transaction(
        transaction["id"],
        status="backed_up",
        items=[{
            "path": "automations.yaml",
            "backup_id": backup["id"],
            "original_sha256": "a" * 64,
            "migrated_sha256": "b" * 64,
            "mode": 0o644,
        }],
    )
    await storage.async_update_recovery_transaction(transaction["id"], status="applying")
    await storage.async_update_recovery_transaction(
        transaction["id"], status="verified", verification={"success": True}
    )
    await storage.async_update_recovery_transaction(transaction["id"], status="rollback_pending")
    await storage.async_set_recovery_artifact_retention_choice(transaction["id"], False)

    with pytest.raises(ValueError, match="pas na volledige rollback"):
        await storage.async_discard_recovery_backups_after_rollback(transaction["id"])

    assert storage.get_recovery_backup(backup["id"])["integrity_valid"] is True




async def test_partial_rollback_is_not_terminal_or_discardable(hass) -> None:
    storage = SDMStorage(hass)
    await storage.async_load()
    transaction = await storage.async_create_recovery_transaction(
        scope=["automations.yaml"], include_dashboards=False
    )
    backup = await storage.async_create_recovery_backup(
        transaction["id"], backup_type="automation", payload={"id": "partial"},
    )
    await storage.async_update_recovery_transaction(transaction["id"], status="failed")
    await storage.async_update_recovery_transaction(transaction["id"], status="rollback_pending")

    with pytest.raises(ValueError, match="rolled_back vereist rollback_verification"):
        await storage.async_update_recovery_transaction(
            transaction["id"], status="rolled_back",
            rollback_verification={"success": True, "partial": True},
        )

    stored = storage.data["migration_recovery"]["transactions"][transaction["id"]]
    stored.update({
        "status": "rolled_back",
        "rollback_verification": {
            "success": True, "partial": True,
            "failed_files": [{"path": "automations.yaml", "reason": "partial"}],
        },
    })
    await storage.async_set_recovery_artifact_retention_choice(transaction["id"], False)
    # A legacy record can say rolled_back while its verification is partial.
    # A deletion rollback retry must be able to upgrade retention before retrying.
    await storage.async_set_recovery_artifact_retention_choice(transaction["id"], True)
    assert storage.get_recovery_transaction(transaction["id"])["metadata"]["keep_recovery_files"] is True

    with pytest.raises(ValueError, match="pas na volledige rollback"):
        await storage.async_discard_recovery_backups_after_rollback(transaction["id"])
    with pytest.raises(ValueError, match="volledig geverifieerde rollbackgeschiedenis"):
        await storage.async_delete_recovery_transaction(transaction["id"])

    assert storage.get_recovery_backup(backup["id"])["integrity_valid"] is True
    await storage.async_update_recovery_transaction(
        transaction["id"], status="rollback_pending"
    )
    reopened = storage.get_recovery_transaction(transaction["id"])
    assert reopened["status"] == "rollback_pending"
    assert storage.get_recovery_backup(backup["id"])["integrity_valid"] is True


async def test_partial_rollback_is_excluded_from_automatic_artifact_retention(hass) -> None:
    from datetime import UTC, datetime, timedelta

    storage = SDMStorage(hass)
    await storage.async_load()
    old = (datetime.now(UTC) - timedelta(days=120)).isoformat()
    storage.data["migration_recovery"]["transactions"]["legacy-partial"] = {
        "id": "legacy-partial",
        "status": "rolled_back",
        "created_at": old,
        "updated_at": old,
        "backup_ids": ["legacy-partial-backup"],
        "rollback_verification": {"success": True, "partial": True},
        "metadata": {"keep_recovery_files": False},
    }
    storage.data["migration_recovery"]["backups"]["legacy-partial-backup"] = {
        "id": "legacy-partial-backup",
        "transaction_id": "legacy-partial",
        "payload": {"original": "light.test"},
    }

    assert await storage.async_prune_recovery_history() == 0
    assert storage.get_recovery_transaction("legacy-partial") is not None
    assert storage.get_recovery_backup("legacy-partial-backup") is not None


async def test_fully_verified_rollback_cannot_be_reopened(hass) -> None:
    storage = SDMStorage(hass)
    await storage.async_load()
    transaction = await storage.async_create_recovery_transaction(
        scope=["automations.yaml"], include_dashboards=False
    )
    await storage.async_update_recovery_transaction(transaction["id"], status="failed")
    await storage.async_update_recovery_transaction(transaction["id"], status="rollback_pending")
    await storage.async_update_recovery_transaction(
        transaction["id"], status="rolled_back",
        rollback_verification={"success": True, "partial": False},
    )

    with pytest.raises(ValueError, match="volledig geverifieerde rollback kan niet opnieuw worden geopend"):
        await storage.async_update_recovery_transaction(
            transaction["id"], status="rollback_pending"
        )



def test_terminal_rollback_survives_recovery_artifact_cleanup_marker() -> None:
    from custom_components.smart_device_manager.core.storage_recovery import (
        _is_terminal_rollback,
    )

    transaction = {
        "status": "rolled_back",
        "backup_ids": [],
        "items": [{"backup_id": "already-deleted-backup"}],
        "metadata": {"recovery_artifacts_deleted": True},
        # The cleanup marker is written only after the guarded full-verification
        # check; it remains the durable terminal signal after backup IDs vanish.
        "rollback_verification": {"success": True, "partial": False},
    }

    assert _is_terminal_rollback(transaction) is True


def test_rollback_verification_rejects_unfinished_runtime_components() -> None:
    from custom_components.smart_device_manager.core.storage_recovery import (
        _is_fully_verified_rollback,
    )

    assert _is_fully_verified_rollback({
        "success": True,
        "partial": False,
        "dashboard_runtime_results": [{"status": "not_run"}],
    }) is False
    assert _is_fully_verified_rollback({
        "success": True,
        "partial": False,
        "automation_runtime_results": [{"status": "failed"}],
    }) is False

def test_legacy_partial_marker_is_reconciled_only_with_complete_component_journal() -> None:
    from custom_components.smart_device_manager.core.storage_recovery import (
        _is_fully_verified_rollback,
    )

    complete_legacy_result = {
        "success": True,
        "partial": True,
        "file_results": [{
            "path": "automations.yaml",
            "status": "restored",
            "reference_results": [{"status": "preserved", "preexisting": True}],
        }],
        "component_results": [
            {"component": "file", "path": "automations.yaml", "status": "restored"},
            {"component": "dashboard_runtime", "path": "dashboard", "status": "restored"},
            {"component": "automation_runtime", "path": "automation:reload", "status": "restored"},
        ],
    }
    assert _is_fully_verified_rollback(complete_legacy_result) is True

    incomplete_legacy_result = {
        **complete_legacy_result,
        "component_results": [
            *complete_legacy_result["component_results"][:-1],
            {"component": "automation_runtime", "path": "automation:reload", "status": "not_run"},
        ],
    }
    assert _is_fully_verified_rollback(incomplete_legacy_result) is False

    unjournaled_legacy_result = {
        "success": True,
        "partial": True,
        "file_results": [{"path": "automations.yaml", "status": "restored"}],
    }
    assert _is_fully_verified_rollback(unjournaled_legacy_result) is False

"""Crash-recovery regressions for persisted manifests and multi-file rollback."""

from __future__ import annotations

from pathlib import Path
import asyncio
import hashlib
import os
import subprocess
import sys
import time

import pytest

from custom_components.smart_device_manager.core import migration_files
from custom_components.smart_device_manager.core.migration_files import (
    cleanup_stale_migration_temps,
)
from custom_components.smart_device_manager.core.migration_errors import MigrationFileError
from custom_components.smart_device_manager.core.migration_execution import (
    async_apply_yaml_migration,
    async_rollback_yaml_migration,
)
from custom_components.smart_device_manager.core.storage import SDMStorage


def _item(path: Path, original: str, source: str, target: str) -> dict:
    start = original.index(source)
    return {
        "path": path.name,
        "line": 1,
        "field": "action.entity_id",
        "entity_id": source,
        "target_entity_id": target,
        "replacement": target,
        "start_index": start,
        "end_index": start + len(source),
        "status": "ready",
    }


def _plan(items: list[dict]) -> dict:
    return {
        "status": "ready_for_review",
        "scan_complete": True,
        "blocked": 0,
        "unresolved_dynamic_references": 0,
        "unresolved_template_fields": 0,
        "scan_errors": 0,
        "ready": len(items),
        "writes_performed": 0,
        "items": items,
    }


async def _two_file_transaction(hass, storage: SDMStorage, suffix: str):
    config = Path(hass.config.config_dir)
    first = config / f"sdm_crash_{suffix}_first.yaml"
    second = config / f"sdm_crash_{suffix}_second.yaml"
    originals = {
        first.name: "entity_id: light.physical_first\n",
        second.name: "entity_id: light.physical_second\n",
    }
    for path in (first, second):
        path.write_text(originals[path.name], encoding="utf-8")
    plan = _plan([
        _item(first, originals[first.name], "light.physical_first", "light.sdm_first"),
        _item(second, originals[second.name], "light.physical_second", "light.sdm_second"),
    ])
    transaction = await async_apply_yaml_migration(hass, storage, plan)
    return first, second, originals, transaction


async def test_partial_multi_file_rollback_resumes_after_storage_reload(hass, monkeypatch):
    storage = SDMStorage(hass)
    await storage.async_load()
    first, second, originals, transaction = await _two_file_transaction(
        hass, storage, "partial_rollback"
    )
    real_replace = migration_files._atomic_replace
    calls = 0

    def interrupt_second_restore(path, data, mode, expected_hash):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("forced process-stop point during second restore")
        return real_replace(path, data, mode, expected_hash)

    monkeypatch.setattr(migration_files, "_atomic_replace", interrupt_second_restore)
    try:
        with pytest.raises(OSError, match="forced process-stop point"):
            await async_rollback_yaml_migration(hass, storage, transaction["id"])

        pending = storage.get_recovery_transaction(transaction["id"])
        assert pending["status"] == "rollback_pending"
        assert first.read_text(encoding="utf-8") == originals[first.name]
        assert second.read_text(encoding="utf-8") != originals[second.name]

        # A second interruption proves that recovery remains retryable after
        # a rollback that already restored one of the files.
        def interrupt_retry(path, data, mode, expected_hash):
            raise OSError("second forced interruption during rollback retry")

        monkeypatch.setattr(migration_files, "_atomic_replace", interrupt_retry)
        reloaded = SDMStorage(hass)
        await reloaded.async_load()
        with pytest.raises(OSError, match="second forced interruption"):
            await async_rollback_yaml_migration(hass, reloaded, transaction["id"])
        assert reloaded.get_recovery_transaction(transaction["id"])["status"] == "rollback_pending"
        assert first.read_text(encoding="utf-8") == originals[first.name]
        assert second.read_text(encoding="utf-8") != originals[second.name]

        # A third process can finish the same rollback from the persisted journal.
        monkeypatch.setattr(migration_files, "_atomic_replace", real_replace)
        reloaded = SDMStorage(hass)
        await reloaded.async_load()
        resumed = await async_rollback_yaml_migration(hass, reloaded, transaction["id"])

        assert resumed["status"] == "rolled_back"
        assert resumed["rollback_verification"]["success"] is True
        assert first.read_text(encoding="utf-8") == originals[first.name]
        assert second.read_text(encoding="utf-8") == originals[second.name]
        assert reloaded.rollback_in_progress == {}
        assert reloaded.get_recovery_transaction(transaction["id"])["status"] == "rolled_back"
    finally:
        first.unlink(missing_ok=True)
        second.unlink(missing_ok=True)


async def test_persisted_manifest_corruption_fails_closed_after_reload(hass):
    storage = SDMStorage(hass)
    await storage.async_load()
    path = Path(hass.config.config_dir) / "sdm_crash_manifest_corruption.yaml"
    original = "entity_id: light.physical\n"
    path.write_text(original, encoding="utf-8")
    transaction = await async_apply_yaml_migration(
        hass,
        storage,
        _plan([_item(path, original, "light.physical", "light.sdm_physical")]),
    )
    migrated = path.read_text(encoding="utf-8")
    try:
        stored = storage.data["migration_recovery"]["transactions"][transaction["id"]]
        stored["items"][0]["mode"] = "not-a-file-mode"
        await storage.async_save()

        reloaded = SDMStorage(hass)
        await reloaded.async_load()
        with pytest.raises(MigrationFileError, match="transaction_manifest_invalid"):
            await async_rollback_yaml_migration(hass, reloaded, transaction["id"])

        assert path.read_text(encoding="utf-8") == migrated
        assert reloaded.get_recovery_transaction(transaction["id"])["status"] == "verified"
        assert reloaded.rollback_in_progress == {}
    finally:
        path.unlink(missing_ok=True)


@pytest.mark.parametrize("damage", ["missing_backup", "wrong_backup_reference"])
async def test_damaged_backup_linkage_survives_reload_and_never_writes(
    hass, damage: str
):
    storage = SDMStorage(hass)
    await storage.async_load()
    path = Path(hass.config.config_dir) / f"sdm_crash_{damage}.yaml"
    original = "entity_id: light.physical\n"
    path.write_text(original, encoding="utf-8")
    transaction = await async_apply_yaml_migration(
        hass,
        storage,
        _plan([_item(path, original, "light.physical", "light.sdm_physical")]),
    )
    migrated = path.read_text(encoding="utf-8")
    try:
        stored = storage.data["migration_recovery"]["transactions"][transaction["id"]]
        backup_id = stored["items"][0]["backup_id"]
        if damage == "missing_backup":
            storage.data["migration_recovery"]["backups"].pop(backup_id)
        else:
            stored["items"][0]["backup_id"] = "unrelated-backup-id"
        await storage.async_save()

        reloaded = SDMStorage(hass)
        await reloaded.async_load()
        expected = (
            "backup_integrity_check_failed"
            if damage == "missing_backup"
            else "transaction_manifest_invalid"
        )
        with pytest.raises(MigrationFileError, match=expected):
            await async_rollback_yaml_migration(hass, reloaded, transaction["id"])

        assert path.read_text(encoding="utf-8") == migrated
        assert reloaded.get_recovery_transaction(transaction["id"])["status"] in {
            "verified", "rollback_pending"
        }
        assert reloaded.rollback_in_progress == {}
    finally:
        path.unlink(missing_ok=True)



@pytest.mark.parametrize("kill_phase", ["before_replace", "after_replace"])
def test_real_process_kill_preserves_atomic_file_boundary(tmp_path, kill_phase):
    """Kill a child process at the rename boundary used by SDM file writes."""
    target = tmp_path / "automation.yaml"
    marker = tmp_path / "child-ready"
    target.write_bytes(b"old-complete-content")
    expected_hash = hashlib.sha256(target.read_bytes()).hexdigest()
    script = r"""
import sys
import time
from pathlib import Path
from custom_components.smart_device_manager.core import migration_files

target = Path(sys.argv[1])
marker = Path(sys.argv[2])
phase = sys.argv[3]
real_replace = migration_files.os.replace

def controlled_replace(source, destination):
    if phase == "after_replace":
        real_replace(source, destination)
        marker.write_text("renamed", encoding="utf-8")
        time.sleep(60)
    else:
        marker.write_text("ready-before-rename", encoding="utf-8")
        time.sleep(60)
        real_replace(source, destination)

migration_files.os.replace = controlled_replace
migration_files._atomic_replace(
    target,
    b"new-complete-content",
    0o600,
    sys.argv[4],
)
"""
    process = subprocess.Popen(
        [sys.executable, "-c", script, str(target), str(marker), kill_phase, expected_hash],
        cwd=Path(__file__).resolve().parents[1],
    )
    try:
        deadline = time.monotonic() + 8
        while not marker.exists() and time.monotonic() < deadline:
            if process.poll() is not None:
                pytest.fail(f"crash worker exited before injection point: {process.returncode}")
            time.sleep(0.02)
        assert marker.exists(), "child did not reach the requested atomic-rename boundary"
        process.kill()
        process.wait(timeout=5)

        expected = (
            b"old-complete-content"
            if kill_phase == "before_replace"
            else b"new-complete-content"
        )
        assert target.read_bytes() == expected
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=5)



def test_stale_atomic_write_temps_are_cleaned_without_touching_live_or_symlink_files(
    tmp_path,
):
    nested = tmp_path / "nested"
    nested.mkdir()
    stale = nested / ".sdm-migration-orphan.tmp"
    recent = nested / ".sdm-migration-active.tmp"
    unrelated = nested / ".other-tool.tmp"
    stale.write_bytes(b"orphan")
    recent.write_bytes(b"possibly active")
    unrelated.write_bytes(b"not owned by SDM")
    old_time = time.time() - 7200
    os.utime(stale, (old_time, old_time))

    outside = tmp_path.parent / f"{tmp_path.name}-outside.tmp"
    outside.write_bytes(b"outside target")
    symlink = nested / ".sdm-migration-symlink.tmp"
    try:
        symlink.symlink_to(outside)
    except (OSError, NotImplementedError):
        symlink = None

    assert cleanup_stale_migration_temps(tmp_path, min_age_seconds=3600) == 1
    assert not stale.exists()
    assert recent.read_bytes() == b"possibly active"
    assert unrelated.read_bytes() == b"not owned by SDM"
    if symlink is not None:
        assert symlink.is_symlink()
        assert outside.read_bytes() == b"outside target"


def test_temp_cleanup_rejects_invalid_age(tmp_path):
    with pytest.raises(ValueError, match="non-negative integer"):
        cleanup_stale_migration_temps(tmp_path, min_age_seconds=-1)
    with pytest.raises(ValueError, match="non-negative integer"):
        cleanup_stale_migration_temps(tmp_path, min_age_seconds=True)


async def test_concurrent_rollback_then_migration_are_serialized(hass):
    storage = SDMStorage(hass)
    await storage.async_load()
    path = Path(hass.config.config_dir) / "sdm_crash_concurrent_order.yaml"
    original = "entity_id: light.physical\n"
    path.write_text(original, encoding="utf-8")
    plan = _plan([_item(path, original, "light.physical", "light.sdm_physical")])
    first = await async_apply_yaml_migration(hass, storage, plan)

    try:
        rollback_task = asyncio.create_task(
            async_rollback_yaml_migration(hass, storage, first["id"])
        )
        migration_task = asyncio.create_task(
            async_apply_yaml_migration(hass, storage, plan)
        )
        rolled_back, migrated = await asyncio.gather(rollback_task, migration_task)

        assert rolled_back["status"] == "rolled_back"
        assert migrated["status"] == "verified"
        assert path.read_text(encoding="utf-8") == "entity_id: light.sdm_physical\n"
        assert storage.rollback_in_progress == {}
        assert [item["status"] for item in storage.list_recovery_transactions()[:2]] == [
            "verified",
            "rolled_back",
        ]
    finally:
        path.unlink(missing_ok=True)


class _SimulatedProcessDeath(BaseException):
    """Represent abrupt process loss after the durable Store commit."""


@pytest.mark.parametrize(
    "target_status",
    ["backed_up", "applying", "verified", "rollback_pending", "rolled_back"],
)
async def test_transaction_status_commit_survives_process_loss_after_disk_write(
    hass, target_status: str
):
    storage = SDMStorage(hass)
    await storage.async_load()
    transaction = await storage.async_create_recovery_transaction(
        scope=["transition.yaml"], include_dashboards=False
    )
    backup = await storage.async_create_recovery_backup(
        transaction["id"],
        backup_type="yaml_file",
        payload={"text": "entity_id: light.physical\\n"},
        metadata={"path": "transition.yaml", "kind": "yaml_file", "mode": 0o600},
    )
    item = {
        "path": "transition.yaml",
        "backup_id": backup["id"],
        "original_sha256": hashlib.sha256(b"original").hexdigest(),
        "migrated_sha256": hashlib.sha256(b"migrated").hexdigest(),
        "mode": 0o600,
        "kind": "yaml_file",
        "migrated_text": "entity_id: light.sdm_physical\\n",
    }
    if target_status != "backed_up":
        await storage.async_update_recovery_transaction(
            transaction["id"], status="backed_up", items=[item]
        )
    if target_status in {"verified", "rollback_pending", "rolled_back"}:
        await storage.async_update_recovery_transaction(
            transaction["id"], status="applying"
        )
    if target_status == "rolled_back":
        await storage.async_update_recovery_transaction(
            transaction["id"], status="rollback_pending"
        )

    changes = {"status": target_status}
    if target_status == "backed_up":
        changes["items"] = [item]
    elif target_status == "verified":
        changes["verification"] = {"success": True, "verification_scope": "test"}
    elif target_status == "rolled_back":
        changes["rollback_verification"] = {"success": True}

    real_save = storage._async_save_and_verify_impl

    async def commit_then_terminate(data=None, *, operation="storage_save"):
        await real_save(data, operation=operation)
        raise _SimulatedProcessDeath()

    storage._async_save_and_verify_impl = commit_then_terminate
    with pytest.raises(_SimulatedProcessDeath):
        await storage.async_update_recovery_transaction(transaction["id"], **changes)

    # A new storage instance models a fresh process: it must trust only the
    # committed on-disk snapshot, not the old instance's reverted memory.
    reloaded = SDMStorage(hass)
    await reloaded.async_load()
    persisted = reloaded.get_recovery_transaction(transaction["id"])
    assert persisted["status"] == target_status
    if target_status == "verified":
        assert persisted["verification"]["success"] is True
    if target_status == "rolled_back":
        assert persisted["rollback_verification"]["success"] is True


async def test_duplicate_concurrent_rollback_requests_are_idempotent(hass):
    storage = SDMStorage(hass)
    await storage.async_load()
    first, second, originals, transaction = await _two_file_transaction(
        hass, storage, "duplicate_rollback"
    )
    try:
        first_result, second_result = await asyncio.gather(
            async_rollback_yaml_migration(hass, storage, transaction["id"]),
            async_rollback_yaml_migration(hass, storage, transaction["id"]),
        )
        assert first_result["status"] == "rolled_back"
        assert second_result["status"] == "rolled_back"
        assert first.read_text(encoding="utf-8") == originals[first.name]
        assert second.read_text(encoding="utf-8") == originals[second.name]
        persisted = storage.get_recovery_transaction(transaction["id"])
        assert persisted["status"] == "rolled_back"
        assert persisted["rollback_verification"]["success"] is True
        assert storage.rollback_in_progress == {}
    finally:
        first.unlink(missing_ok=True)
        second.unlink(missing_ok=True)


async def test_crash_after_rollback_pending_commit_resumes_before_first_restore(
    hass, monkeypatch
):
    storage = SDMStorage(hass)
    await storage.async_load()
    path = Path(hass.config.config_dir) / "sdm_crash_before_first_restore.yaml"
    original = "entity_id: light.physical\\n"
    path.write_text(original, encoding="utf-8")
    transaction = await async_apply_yaml_migration(
        hass,
        storage,
        _plan([_item(path, original, "light.physical", "light.sdm_physical")]),
    )
    migrated = path.read_text(encoding="utf-8")
    real_update = storage.async_update_recovery_transaction

    async def persist_pending_then_terminate(transaction_id, **changes):
        result = await real_update(transaction_id, **changes)
        if changes.get("status") == "rollback_pending":
            raise _SimulatedProcessDeath()
        return result

    monkeypatch.setattr(
        storage, "async_update_recovery_transaction", persist_pending_then_terminate
    )
    try:
        with pytest.raises(_SimulatedProcessDeath):
            await async_rollback_yaml_migration(hass, storage, transaction["id"])
        assert path.read_text(encoding="utf-8") == migrated

        reloaded = SDMStorage(hass)
        await reloaded.async_load()
        assert reloaded.get_recovery_transaction(transaction["id"])["status"] == "rollback_pending"
        resumed = await async_rollback_yaml_migration(hass, reloaded, transaction["id"])
        assert resumed["status"] == "rolled_back"
        assert resumed["rollback_verification"]["success"] is True
        assert path.read_text(encoding="utf-8") == original
        assert reloaded.rollback_in_progress == {}
    finally:
        path.unlink(missing_ok=True)


async def test_startup_reconciliation_fails_only_preparing_transactions(hass):
    storage = SDMStorage(hass)
    await storage.async_load()
    config = Path(hass.config.config_dir)
    untouched = config / "sdm_startup_preparing_untouched.yaml"
    untouched.write_text("entity_id: light.physical\\n", encoding="utf-8")

    preparing = await storage.async_create_recovery_transaction(
        scope=[untouched.name], include_dashboards=False
    )
    await storage.async_create_recovery_backup(
        preparing["id"],
        backup_type="yaml_file",
        payload={"text": "entity_id: light.physical\\n"},
        metadata={"path": untouched.name, "kind": "yaml_file", "mode": 0o600},
    )

    pending = await storage.async_create_recovery_transaction(
        scope=["sdm_startup_pending.yaml"], include_dashboards=False
    )
    backup = await storage.async_create_recovery_backup(
        pending["id"],
        backup_type="yaml_file",
        payload={"text": "entity_id: light.physical\\n"},
        metadata={"path": "sdm_startup_pending.yaml", "kind": "yaml_file", "mode": 0o600},
    )
    item = {
        "path": "sdm_startup_pending.yaml",
        "backup_id": backup["id"],
        "original_sha256": hashlib.sha256(b"original").hexdigest(),
        "migrated_sha256": hashlib.sha256(b"migrated").hexdigest(),
        "mode": 0o600,
        "kind": "yaml_file",
    }
    await storage.async_update_recovery_transaction(
        pending["id"], status="backed_up", items=[item]
    )
    await storage.async_update_recovery_transaction(pending["id"], status="applying")
    await storage.async_update_recovery_transaction(pending["id"], status="rollback_pending")

    try:
        reloaded = SDMStorage(hass)
        await reloaded.async_load()
        result = await reloaded.async_reconcile_startup_recovery()

        assert result == {"preparing_failed": 1, "rollback_completed": 0, "recovery_required": 1}
        failed = reloaded.get_recovery_transaction(preparing["id"])
        assert failed["status"] == "failed"
        assert failed["error"]["reason"] == "interrupted_before_apply"
        assert reloaded.get_recovery_transaction(pending["id"])["status"] == "rollback_pending"
        assert untouched.read_text(encoding="utf-8") == "entity_id: light.physical\\n"

        # Repeated startup reconciliation is idempotent and preserves the pending work.
        second = await reloaded.async_reconcile_startup_recovery()
        assert second == {"preparing_failed": 0, "rollback_completed": 0, "recovery_required": 1}
        assert reloaded.get_recovery_transaction(pending["id"])["status"] == "rollback_pending"
    finally:
        untouched.unlink(missing_ok=True)



async def test_startup_reconciliation_completes_verified_rollback_left_pending(hass):
    """Recover the crash window between final verification and terminal status."""
    storage = SDMStorage(hass)
    await storage.async_load()
    transaction = await storage.async_create_recovery_transaction(
        scope=["sdm_startup_verified.yaml"], include_dashboards=False
    )
    backup = await storage.async_create_recovery_backup(
        transaction["id"],
        backup_type="yaml_file",
        payload={"text": "entity_id: light.physical\\n"},
        metadata={
            "path": "sdm_startup_verified.yaml",
            "kind": "yaml_file",
            "mode": 0o600,
        },
    )
    item = {
        "path": "sdm_startup_verified.yaml",
        "backup_id": backup["id"],
        "original_sha256": hashlib.sha256(b"original").hexdigest(),
        "migrated_sha256": hashlib.sha256(b"migrated").hexdigest(),
        "mode": 0o600,
        "kind": "yaml_file",
    }
    await storage.async_update_recovery_transaction(
        transaction["id"], status="backed_up", items=[item]
    )
    await storage.async_update_recovery_transaction(
        transaction["id"], status="applying"
    )
    await storage.async_update_recovery_transaction(
        transaction["id"],
        status="rollback_pending",
        rollback_verification={
            "success": True,
            "partial": False,
            "failed_files": [],
            "file_results": [{
                "path": "sdm_startup_verified.yaml",
                "status": "restored",
            }],
            "component_results": [{
                "component": "file",
                "path": "sdm_startup_verified.yaml",
                "status": "restored",
            }],
        },
    )

    reloaded = SDMStorage(hass)
    await reloaded.async_load()
    result = await reloaded.async_reconcile_startup_recovery()

    assert result == {
        "preparing_failed": 0,
        "rollback_completed": 1,
        "recovery_required": 0,
    }
    completed = reloaded.get_recovery_transaction(transaction["id"])
    assert completed["status"] == "rolled_back"
    assert completed["rollback_verification"]["success"] is True

    # Reconciliation is idempotent and never reopens a completed transaction.
    second = await reloaded.async_reconcile_startup_recovery()
    assert second == {
        "preparing_failed": 0,
        "rollback_completed": 0,
        "recovery_required": 0,
    }
    assert reloaded.get_recovery_transaction(transaction["id"])["status"] == "rolled_back"

"""Combined recovery regressions spanning YAML, Lovelace and UI groups."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.components.lovelace.const import LOVELACE_DATA
from homeassistant.components.lovelace.dashboard import LovelaceStorage
from pytest_homeassistant.common import MockConfigEntry

from custom_components.smart_device_manager.core import migration_execution, migration_files
from custom_components.smart_device_manager.core.dashboard_migration import (
    _prepare_storage_envelope,
    async_prepare_dashboard_storage_changes,
)
from custom_components.smart_device_manager.core.migration_execution import (
    async_apply_yaml_migration,
    async_rollback_yaml_migration,
)
from custom_components.smart_device_manager.core.storage import SDMStorage


def _yaml_item(path: Path, original: str, source: str, target: str) -> dict:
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


async def _combined_fixture(hass):
    """Create a real YAML file, storage dashboard and loaded UI group."""
    config_dir = Path(hass.config.config_dir)
    source = "cover.physical_combined"
    target = "cover.sdm_combined"

    yaml_path = config_dir / "sdm_combined_automation.yaml"
    yaml_original = f"entity_id: {source}\n"
    yaml_path.write_text(yaml_original, encoding="utf-8")

    dashboard_config = {
        "views": [{
            "title": "Combined recovery",
            "cards": [{"type": "tile", "entity": source}],
        }],
    }
    dashboard = LovelaceStorage(hass, None)
    store = dashboard._store
    envelope = {
        "version": store.version,
        "minor_version": store.minor_version,
        "key": store.key,
        "data": {"config": dashboard_config},
    }
    _save_mode, serialized = _prepare_storage_envelope(store, envelope)
    dashboard_path = Path(store.path)
    dashboard_path.parent.mkdir(parents=True, exist_ok=True)
    dashboard_path.write_text(
        serialized if isinstance(serialized, str) else serialized.decode("utf-8"),
        encoding="utf-8",
    )
    dashboard._data = {"config": dashboard_config}
    hass.data[LOVELACE_DATA] = SimpleNamespace(dashboards={None: dashboard})

    dashboard_inventory = {
        "scan_status": "complete",
        "references": [{
            "entity_id": source,
            "dashboard": None,
            "dashboard_title": "Overzicht",
            "view_index": 0,
            "view_title": "Combined recovery",
            "location": "views[0].cards[0].entity",
            "card_type": "tile",
            "card_name": "",
            "in_code": False,
            "edit": "/lovelace/0?edit=1",
        }],
    }
    devices = [{
        "id": "logical-combined-recovery",
        "name": "Combined recovery",
        "entity_id": target,
        "sources": [{"kind": "entity", "id": source, "ignored": False}],
    }]
    dashboard_plan = await async_prepare_dashboard_storage_changes(
        hass, dashboard_inventory, devices, "logical-combined-recovery"
    )
    assert dashboard_plan["status"] == "ready_for_review"
    assert dashboard_plan["ready"] == 1
    assert len(dashboard_plan["changes"]) == 1

    group_original = {
        "group_type": "cover",
        "entities": [source],
        "custom_option": "must-survive",
    }
    group_migrated = {
        **group_original,
        "entities": [target],
    }
    group_entry = MockConfigEntry(
        domain="group",
        title="Combined recovery group",
        options=group_original,
    )
    group_entry.add_to_hass(hass)
    object.__setattr__(group_entry, "state", ConfigEntryState.LOADED)

    plan = {
        "status": "ready_for_review",
        "scan_complete": True,
        "blocked": 0,
        "unresolved_dynamic_references": 0,
        "unresolved_template_fields": 0,
        "scan_errors": 0,
        "ready": 1,
        "writes_performed": 0,
        "logical_device_id": "logical-combined-recovery",
        "logical_device_name": "Combined recovery",
        "items": [_yaml_item(yaml_path, yaml_original, source, target)],
    }
    group_changes = [{
        "status": "ready",
        "config_entry_id": group_entry.entry_id,
        "original_options": group_original,
        "migrated_options": group_migrated,
    }]

    storage = SDMStorage(hass)
    await storage.async_load()
    transaction = await async_apply_yaml_migration(
        hass,
        storage,
        plan,
        include_dashboards=True,
        dashboard_changes=dashboard_plan["changes"],
        group_changes=group_changes,
    )
    assert transaction["status"] == "verified"
    assert yaml_path.read_text(encoding="utf-8") == f"entity_id: {target}\n"
    assert await dashboard.async_load(False) == {
        "views": [{
            "title": "Combined recovery",
            "cards": [{"type": "tile", "entity": target}],
        }],
    }
    assert dict(group_entry.options) == group_migrated
    return {
        "storage": storage,
        "transaction": transaction,
        "yaml_path": yaml_path,
        "yaml_original": yaml_original,
        "dashboard": dashboard,
        "dashboard_path": dashboard_path,
        "dashboard_original": dashboard_config,
        "group_entry": group_entry,
        "group_original": group_original,
        "group_migrated": group_migrated,
    }


@pytest.mark.parametrize(
    "failure_point",
    ["after_first_file_restore", "after_group_restore_commit", "dashboard_runtime_restore"],
)
async def test_combined_yaml_dashboard_group_rollback_resumes_after_interruption(
    hass, monkeypatch, failure_point: str
):
    """Every interrupted rollback resumes to one consistent three-part state."""
    state = await _combined_fixture(hass)
    storage = state["storage"]
    transaction_id = state["transaction"]["id"]
    yaml_path = state["yaml_path"]
    dashboard = state["dashboard"]
    dashboard_path = state["dashboard_path"]
    group_entry = state["group_entry"]

    real_atomic_replace = migration_files._atomic_replace
    real_update_entry = hass.config_entries.async_update_entry
    interrupted = False

    if failure_point == "after_first_file_restore":
        calls = 0

        def fail_second_file_restore(path, data, mode, expected_hash):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError("injected crash after first combined file restore")
            return real_atomic_replace(path, data, mode, expected_hash)

        monkeypatch.setattr(
            migration_files, "_atomic_replace", fail_second_file_restore
        )

    elif failure_point == "after_group_restore_commit":
        def fail_group_restore(entry, *args, **kwargs):
            nonlocal interrupted
            options = kwargs.get("options")
            if (
                not interrupted
                and entry.entry_id == group_entry.entry_id
                and options == state["group_original"]
            ):
                real_update_entry(entry, *args, **kwargs)
                interrupted = True
                raise OSError("injected crash after group restore commit")
            return real_update_entry(entry, *args, **kwargs)

        monkeypatch.setattr(
            hass.config_entries, "async_update_entry", fail_group_restore
        )

    else:
        real_config_updated = dashboard._config_updated

        def fail_dashboard_runtime_restore(*args, **kwargs):
            nonlocal interrupted
            if not interrupted:
                interrupted = True
                raise OSError("injected crash during dashboard runtime restore")
            return real_config_updated(*args, **kwargs)

        monkeypatch.setattr(dashboard, "_config_updated", fail_dashboard_runtime_restore)

    if failure_point == "dashboard_runtime_restore":
        # Dashboard runtime synchronization is isolated from safe file and
        # group restoration. It is reported as a retryable partial rollback.
        partial = await async_rollback_yaml_migration(hass, storage, transaction_id)
        assert partial["status"] == "rollback_pending"
        assert partial["rollback_verification"]["success"] is False
        assert any(
            item["reason"] == "dashboard_runtime_restore_failed"
            for item in partial["rollback_verification"]["failed_files"]
        )
    else:
        with pytest.raises(OSError, match="injected crash"):
            await async_rollback_yaml_migration(hass, storage, transaction_id)

    pending = storage.get_recovery_transaction(transaction_id)
    assert pending["status"] == "rollback_pending"
    verification = pending["rollback_verification"]
    assert verification["success"] is False

    # Each verified component must be durable before rollback advances. A
    # crash on the second file leaves the first file's outcome in the journal.
    if failure_point == "after_first_file_restore":
        assert len(verification["file_results"]) == 1
        assert verification["file_results"][0]["status"] == "restored"
        assert verification["phase"] == "files"
        components = verification["component_results"]
        assert any(
            item["component"] == "file" and item["status"] == "restored"
            for item in components
        )
        assert any(
            item["component"] == "file" and item["status"] == "not_run"
            for item in components
        )
        assert any(
            item["component"] == "group" and item["status"] == "not_run"
            for item in components
        )
        assert any(
            item["component"] == "dashboard_runtime" and item["status"] == "not_run"
            for item in components
        )
    elif failure_point == "dashboard_runtime_restore":
        assert len(verification["file_results"]) == 2
        assert all(
            item["status"] in {"restored", "already_restored", "already_original"}
            for item in verification["file_results"]
        )
        assert verification["dashboard_runtime_results"][-1]["status"] == "failed"
        assert verification["phase"] == "dashboard_runtime"
        components = verification["component_results"]
        assert any(
            item["component"] == "dashboard_runtime" and item["status"] == "failed"
            for item in components
        )
        assert any(
            item["component"] == "group" and item["status"] == "restored"
            for item in components
        )
    else:
        assert len(verification["file_results"]) == 2
        assert all(
            item["status"] in {"restored", "already_restored", "already_original"}
            for item in verification["file_results"]
        )

    # Simulate a fresh SDM storage instance after HA process restart. The
    # filesystem and Home Assistant runtime objects remain as the process left
    # them; only the persisted recovery journal is reloaded.
    reloaded = SDMStorage(hass)
    await reloaded.async_load()
    assert reloaded.get_recovery_transaction(transaction_id)["status"] == "rollback_pending"

    monkeypatch.undo()
    restored = await async_rollback_yaml_migration(hass, reloaded, transaction_id)

    assert restored["status"] == "rolled_back"
    assert restored["rollback_verification"]["success"] is True
    assert restored["rollback_verification"]["groups_restored"] == 1
    assert restored["rollback_verification"]["dashboard_runtime_restored"] == 1
    assert yaml_path.read_text(encoding="utf-8") == state["yaml_original"]
    assert dict(group_entry.options) == state["group_original"]
    assert await dashboard.async_load(False) == state["dashboard_original"]

    # Verify the on-disk dashboard envelope and the live Lovelace cache agree.
    envelope = json.loads(dashboard_path.read_text(encoding="utf-8"))
    assert envelope["data"]["config"] == state["dashboard_original"]
    assert reloaded.rollback_in_progress == {}


async def test_shutdown_cancellation_journals_storage_file_and_resumes_remaining_group(
    hass, monkeypatch,
):
    """HA shutdown cannot split a .storage restore from its durable progress record."""
    state = await _combined_fixture(hass)
    storage = state["storage"]
    transaction_id = state["transaction"]["id"]
    dashboard_path = state["dashboard_path"]
    dashboard_item_path = next(
        item["path"]
        for item in state["transaction"]["items"]
        if item.get("kind") == "dashboard_storage"
    )
    group_entry = state["group_entry"]

    real_executor = migration_execution.async_add_executor_job_and_wait
    storage_restore_finished = asyncio.Event()
    release_storage_restore = asyncio.Event()

    async def pause_after_storage_restore(hass_arg, target, *args):
        restored = await real_executor(hass_arg, target, *args)
        if (
            target is migration_execution.restore_yaml_backups
            and isinstance(args[1], list)
            and args[1]
            and args[1][0].get("kind") == "dashboard_storage"
        ):
            storage_restore_finished.set()
            await release_storage_restore.wait()
        return restored

    monkeypatch.setattr(
        migration_execution,
        "async_add_executor_job_and_wait",
        pause_after_storage_restore,
    )

    rollback_task = asyncio.create_task(
        async_rollback_yaml_migration(hass, storage, transaction_id)
    )
    try:
        await asyncio.wait_for(storage_restore_finished.wait(), timeout=2)
        # Simulate Home Assistant's final process-shutdown cancellation while
        # the .storage file has been restored but its outcome is not journaled.
        rollback_task.cancel()
        await asyncio.sleep(0)
        assert not rollback_task.done()
    finally:
        release_storage_restore.set()

    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(rollback_task, timeout=2)

    pending = storage.get_recovery_transaction(transaction_id)
    assert pending["status"] == "rollback_pending"
    verification = pending["rollback_verification"]
    assert verification["success"] is False
    assert any(
        item["path"] == dashboard_item_path and item["status"] == "restored"
        for item in verification["file_results"]
    )
    components = verification["component_results"]
    assert any(
        item["component"] == "group"
        and item["path"] == f"group:{group_entry.entry_id}"
        and item["status"] == "not_run"
        for item in components
    )
    assert any(
        item["component"] == "dashboard_runtime"
        and item["path"] == dashboard_item_path
        and item["status"] == "not_run"
        for item in components
    )

    # Reload the durable journal as a new HA process would. The next explicit
    # recovery attempt must continue the remaining group/runtime work without
    # rewriting or losing the already-restored dashboard file.
    reloaded = SDMStorage(hass)
    await reloaded.async_load()
    monkeypatch.undo()
    restored = await async_rollback_yaml_migration(
        hass, reloaded, transaction_id
    )

    assert restored["status"] == "rolled_back"
    assert restored["rollback_verification"]["success"] is True
    assert restored["rollback_verification"]["partial"] is False
    restored_envelope = json.loads(dashboard_path.read_text(encoding="utf-8"))
    assert restored_envelope["data"]["config"] == state["dashboard_original"]
    assert dict(group_entry.options) == state["group_original"]
    assert await state["dashboard"].async_load(False) == state["dashboard_original"]
    assert reloaded.rollback_in_progress == {}


async def test_missing_group_does_not_block_independent_rollback_and_can_retry(
    hass, monkeypatch,
):
    """A missing group is reported without blocking YAML/dashboard restoration."""
    state = await _combined_fixture(hass)
    storage = state["storage"]
    transaction_id = state["transaction"]["id"]
    group_entry = state["group_entry"]

    # Force the fixture to exercise automation reload ordering: an unresolved
    # group must keep the automation runtime untouched until the retry succeeds.
    storage.data["migration_recovery"]["transactions"][transaction_id]["metadata"][
        "reload_automations"
    ] = True
    await storage.async_save()
    service_calls = []

    async def record_automation_reload(_hass, required):
        service_calls.append(required)
        return required

    monkeypatch.setattr(
        migration_execution,
        "_async_reload_automations_if_needed",
        record_automation_reload,
    )

    real_get_entry = hass.config_entries.async_get_entry

    def hide_group(entry_id):
        if entry_id == group_entry.entry_id:
            return None
        return real_get_entry(entry_id)

    monkeypatch.setattr(hass.config_entries, "async_get_entry", hide_group)
    partial = await async_rollback_yaml_migration(hass, storage, transaction_id)

    assert partial["status"] == "rollback_pending"
    verification = partial["rollback_verification"]
    assert verification["success"] is False
    assert verification["partial"] is True
    assert verification["restored_files"]
    assert verification["dashboard_runtime_restored"] == 1
    assert verification["groups_restored"] == 0
    assert {
        (item["path"], item["status"], item["reason"])
        for item in verification["group_results"]
    } == {
        (
            f"group:{group_entry.entry_id}",
            "failed",
            "group_runtime_restore_unavailable",
        )
    }
    assert state["yaml_path"].read_text(encoding="utf-8") == state["yaml_original"]
    assert await state["dashboard"].async_load(False) == state["dashboard_original"]
    assert dict(group_entry.options) == state["group_migrated"]
    assert service_calls == []
    components = verification["component_results"]
    assert any(
        item["component"] == "automation_runtime"
        and item["status"] == "not_run"
        and item["reason"] == "rollback_components_pending"
        for item in components
    )
    assert any(
        item["component"] == "group" and item["status"] == "failed"
        for item in components
    )
    assert any(
        item["component"] == "file" and item["status"] == "restored"
        for item in components
    )
    assert any(
        item["component"] == "dashboard_runtime" and item["status"] == "restored"
        for item in components
    )

    # Once the missing runtime object is available again, retry only the
    # remaining group work; already-restored files and dashboard stay intact.
    monkeypatch.undo()
    monkeypatch.setattr(
        migration_execution,
        "_async_reload_automations_if_needed",
        record_automation_reload,
    )
    restored = await async_rollback_yaml_migration(hass, storage, transaction_id)

    assert restored["status"] == "rolled_back"
    assert restored["rollback_verification"]["success"] is True
    assert restored["rollback_verification"]["groups_restored"] == 1
    assert dict(group_entry.options) == state["group_original"]
    assert service_calls == [True]
    assert state["yaml_path"].read_text(encoding="utf-8") == state["yaml_original"]
    assert await state["dashboard"].async_load(False) == state["dashboard_original"]

@pytest.mark.parametrize("automation_deleted", [False, True])
async def test_preexisting_rollback_choice_counts_only_surviving_automation_references(
    hass, automation_deleted: bool
):
    """A deleted automation must not trigger a pre-existing-reference choice."""
    original = (
        '- id: "1796415374818"\n'
        '  alias: Test sdm delete\n'
        '  actions:\n'
        '    - target:\n'
        '        entity_id: cover.sdm_rolluik_synthetic_device_2\n'
    )
    current = (
        '- id: "another-automation"\n'
        '  alias: Surviving automation\n'
        '  actions:\n'
        '    - target:\n'
        '        entity_id: cover.sdm_rolluik_synthetic_device_2\n'
        if automation_deleted else original
    )
    automation_path = Path(hass.config.config_dir) / "automations.yaml"
    automation_path.write_text(current, encoding="utf-8")
    digest = migration_execution._sha256(original.encode("utf-8"))
    reference = {
        "item_id": "preexisting-synthetic_device-2",
        "field": "[0].actions[0].target.entity_id",
        "path": "[0].actions[0].target.entity_id",
        "root_item_id": "1796415374818",
        "entity_id": "cover.sdm_rolluik_synthetic_device_2",
        "target_entity_id": "cover.sdm_rolluik_synthetic_device_2",
        "restore_entity_id": "cover.rolluik_synthetic_device_2",
        "reference_type": "entity_id",
        "preexisting": True,
    }
    item = {
        "path": "automations.yaml",
        "backup_id": "backup-synthetic_device-2",
        "original_sha256": digest,
        "migrated_sha256": digest,
        "migrated_text": original,
        "mode": 0o644,
        "kind": "yaml_file",
        "preexisting_sdm_references": [reference],
    }
    transaction = {
        "id": "transaction-synthetic_device-2",
        "items": [item],
        "backup_ids": ["backup-synthetic_device-2"],
        "scope": ["automations.yaml"],
        "mappings": [],
        "rollback_verification": {},
    }

    class PreviewStorage:
        migration_lock = asyncio.Lock()

        def get_recovery_transaction(self, transaction_id):
            assert transaction_id == transaction["id"]
            return transaction

        def get_recovery_backup(self, backup_id):
            assert backup_id == "backup-synthetic_device-2"
            return {
                "integrity_valid": True,
                "payload": {"text": original},
            }

    preview = await migration_execution.async_preview_preexisting_rollback_choice(
        hass, PreviewStorage(), transaction["id"]
    )

    assert preview["preexisting_reference_total"] == 1
    assert preview["preexisting_reference_count"] == (0 if automation_deleted else 1)


async def test_missing_group_can_be_explicitly_skipped_during_rollback(
    hass, monkeypatch,
):
    """The user can skip a deleted group and still finish the remaining rollback."""
    state = await _combined_fixture(hass)
    storage = state["storage"]
    transaction_id = state["transaction"]["id"]
    group_entry = state["group_entry"]
    real_get_entry = hass.config_entries.async_get_entry

    def hide_group(entry_id):
        if entry_id == group_entry.entry_id:
            return None
        return real_get_entry(entry_id)

    monkeypatch.setattr(hass.config_entries, "async_get_entry", hide_group)

    preview = await migration_execution.async_preview_missing_rollback_groups(
        hass, storage, transaction_id
    )
    assert preview["success"] is True
    assert preview["can_skip"] is True
    assert len(preview["missing_components"]) == 1
    assert preview["missing_components"][0]["component"] == "group"
    assert preview["missing_components"][0]["config_entry_id"] == group_entry.entry_id
    # Preflight is read-only: it must not change the YAML, dashboard or group.
    assert state["yaml_path"].read_text(encoding="utf-8") == "entity_id: cover.sdm_combined\n"
    assert await state["dashboard"].async_load(False) == {
        "views": [{
            "title": "Combined recovery",
            "cards": [{"type": "tile", "entity": "cover.sdm_combined"}],
        }],
    }
    assert dict(group_entry.options) == state["group_migrated"]

    restored = await async_rollback_yaml_migration(
        hass, storage, transaction_id,
        skip_missing_groups=True,
        keep_recovery_files=False,
    )
    # Restore the real config-entry lookup before pytest tears down Home
    # Assistant; its config-entry manager must see the registered test entry.
    monkeypatch.undo()

    assert restored["status"] == "rolled_back"
    # Skipping a component is not a full restore: its backup must be retained
    # even when the caller requested immediate cleanup after full rollback.
    assert restored["metadata"]["keep_recovery_files"] is True
    assert restored["backup_ids"]
    verification = restored["rollback_verification"]
    assert verification["success"] is True
    assert verification["partial"] is True
    assert verification["failed_files"] == []
    assert any(
        item["component"] == "group" and item["status"] == "skipped"
        for item in verification["component_results"]
    )
    assert any(
        item["path"] == f"group:{group_entry.entry_id}"
        and item["status"] == "skipped"
        and item["reason"] == "group_runtime_restore_unavailable"
        for item in verification["group_results"]
    )
    assert state["yaml_path"].read_text(encoding="utf-8") == state["yaml_original"]
    assert await state["dashboard"].async_load(False) == state["dashboard_original"]
    assert dict(group_entry.options) == state["group_migrated"]


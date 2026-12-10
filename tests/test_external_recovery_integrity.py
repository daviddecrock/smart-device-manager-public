"""Adversarial regressions for recovery integrity under external edits."""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path

import pytest

from custom_components.smart_device_manager.core.migration_errors import MigrationFileError
from custom_components.smart_device_manager.core.migration_execution import (
    async_apply_yaml_migration,
    async_rollback_yaml_migration,
)
from custom_components.smart_device_manager.core.migration_rollback import (
    _merge_dashboard_storage_config,
    _merge_group_rollback_options,
    _merge_yaml_rollback_text,
)
from custom_components.smart_device_manager.core.storage import SDMStorage


def _item(path: Path, original: str) -> dict:
    source = "light.physical"
    target = "light.sdm_physical"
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


def _plan(item: dict) -> dict:
    return {
        "status": "ready_for_review",
        "scan_complete": True,
        "blocked": 0,
        "unresolved_dynamic_references": 0,
        "unresolved_template_fields": 0,
        "scan_errors": 0,
        "ready": 1,
        "writes_performed": 0,
        "items": [item],
    }


async def test_corrupted_backup_checksum_blocks_rollback_before_any_write(hass):
    """A valid-looking transaction must not restore from a tampered backup."""
    storage = SDMStorage(hass)
    await storage.async_load()
    path = Path(hass.config.config_dir) / "sdm_external_backup_corruption.yaml"
    original = "entity_id: light.physical\nalias: Original\n"
    path.write_text(original, encoding="utf-8")
    transaction = await async_apply_yaml_migration(
        hass, storage, _plan(_item(path, original))
    )
    migrated = path.read_text(encoding="utf-8")
    try:
        stored = storage.data["migration_recovery"]["transactions"][transaction["id"]]
        backup_id = stored["items"][0]["backup_id"]
        pristine_backup = deepcopy(
            storage.data["migration_recovery"]["backups"][backup_id]
        )
        storage.data["migration_recovery"]["backups"][backup_id]["payload"]["text"] = (
            "entity_id: light.attacker\nalias: Tampered\n"
        )
        await storage.async_save()

        reloaded = SDMStorage(hass)
        await reloaded.async_load()
        backup = reloaded.get_recovery_backup(backup_id)
        assert backup is not None
        assert backup["integrity_valid"] is False

        with pytest.raises(MigrationFileError, match="backup_integrity_check_failed"):
            await async_rollback_yaml_migration(hass, reloaded, transaction["id"])

        assert path.read_text(encoding="utf-8") == migrated
        assert reloaded.get_recovery_transaction(transaction["id"])["status"] == "rollback_pending"
        assert reloaded.rollback_in_progress == {}

        # Repair the exact backup record (including its original digest), then
        # retry from a fresh storage instance. Pending recovery must be resumable.
        reloaded.data["migration_recovery"]["backups"][backup_id] = pristine_backup
        await reloaded.async_save()
        repaired = SDMStorage(hass)
        await repaired.async_load()
        resumed = await async_rollback_yaml_migration(
            hass, repaired, transaction["id"]
        )
        assert resumed["status"] == "rolled_back"
        assert repaired.get_recovery_transaction(transaction["id"])[
            "rollback_verification"
        ]["success"] is True
        assert path.read_text(encoding="utf-8") == original
        assert repaired.rollback_in_progress == {}
    finally:
        path.unlink(missing_ok=True)


def test_yaml_rollback_preserves_unrelated_external_edits():
    original = (
        "entity_id: light.physical\n"
        "alias: Original\n"
        "enabled: true\n"
    )
    migrated = original.replace("light.physical", "light.sdm_physical")
    current = (
        "entity_id: light.sdm_physical\n"
        "alias: Renamed manually\n"
        "enabled: true\n"
        "description: Added outside SDM\n"
    )

    merged = _merge_yaml_rollback_text(original, migrated, current)

    assert merged == (
        "entity_id: light.physical\n"
        "alias: Renamed manually\n"
        "enabled: true\n"
        "description: Added outside SDM\n"
    )


def test_yaml_rollback_fails_closed_when_migrated_reference_was_manually_changed():
    original = "entity_id: light.physical\nalias: Original\n"
    migrated = original.replace("light.physical", "light.sdm_physical")
    current = migrated.replace("light.sdm_physical", "light.manual_choice")

    assert _merge_yaml_rollback_text(original, migrated, current) is None


def test_dashboard_rollback_preserves_independent_edits_and_reverts_only_sdm_field():
    original = {
        "views": [{
            "cards": [
                {"type": "tile", "entity": "light.physical", "name": "Old"},
                {"type": "markdown", "content": "Keep this card"},
            ]
        }]
    }
    migrated = {
        "views": [{
            "cards": [
                {"type": "tile", "entity": "light.sdm_physical", "name": "Old"},
                {"type": "markdown", "content": "Keep this card"},
            ]
        }]
    }
    current = {
        "views": [{
            "title": "Renamed outside SDM",
            "cards": [
                {"type": "tile", "entity": "light.sdm_physical", "name": "New name"},
                {"type": "markdown", "content": "Edited outside SDM"},
                {"type": "tile", "entity": "light.extra"},
            ]
        }]
    }
    import hashlib
    import json

    expected_hash = hashlib.sha256(
        json.dumps(migrated, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    ).hexdigest()
    references = [{
        "location": "views[0].cards[0].entity",
        "entity_id": "light.physical",
        "target_entity_id": "light.sdm_physical",
    }]

    merged = _merge_dashboard_storage_config(
        original, current, references, expected_hash
    )

    assert merged["views"][0]["title"] == "Renamed outside SDM"
    assert merged["views"][0]["cards"][0] == {
        "type": "tile", "entity": "light.physical", "name": "New name"
    }
    assert merged["views"][0]["cards"][1]["content"] == "Edited outside SDM"
    assert merged["views"][0]["cards"][2]["entity"] == "light.extra"


def test_dashboard_rollback_rejects_manual_change_to_sdm_owned_reference():
    import hashlib
    import json

    original = {"views": [{"cards": [{"entity": "light.physical"}]}]}
    migrated = {"views": [{"cards": [{"entity": "light.sdm_physical"}]}]}
    current = {"views": [{"cards": [{"entity": "light.manual_choice"}]}]}
    expected_hash = hashlib.sha256(
        json.dumps(migrated, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    ).hexdigest()

    with pytest.raises(MigrationFileError, match="rollback_conflict_file_changed"):
        _merge_dashboard_storage_config(
            original,
            current,
            [{
                "location": "views[0].cards[0].entity",
                "entity_id": "light.physical",
                "target_entity_id": "light.sdm_physical",
            }],
            expected_hash,
        )


def test_group_rollback_preserves_external_options_and_added_members():
    original = {
        "name": "Garage",
        "entities": ["light.physical", "light.other"],
        "icon": "mdi:lightbulb",
    }
    migrated = {
        "name": "Garage",
        "entities": ["light.sdm_physical", "light.other"],
        "icon": "mdi:lightbulb",
    }
    current = {
        "name": "Garage renamed",
        "entities": ["light.sdm_physical", "light.other", "light.added_manually"],
        "icon": "mdi:home",
        "user_option": "keep",
    }

    merged = _merge_group_rollback_options(original, migrated, current)

    assert merged == {
        "name": "Garage renamed",
        "entities": ["light.physical", "light.other", "light.added_manually"],
        "icon": "mdi:home",
        "user_option": "keep",
    }


def test_group_rollback_fails_closed_when_migrated_member_was_manually_replaced():
    original = {"entities": ["light.physical", "light.other"]}
    migrated = {"entities": ["light.sdm_physical", "light.other"]}
    current = {"entities": ["light.manual_choice", "light.other"]}

    with pytest.raises(MigrationFileError, match="group_rollback_conflict_changed"):
        _merge_group_rollback_options(original, migrated, current)


async def _combined_external_edit_fixture(hass):
    """Build a real YAML, storage dashboard and loaded group transaction."""
    from types import SimpleNamespace

    from homeassistant.config_entries import ConfigEntryState
    from homeassistant.components.lovelace.const import LOVELACE_DATA
    from homeassistant.components.lovelace.dashboard import LovelaceStorage
    from pytest_homeassistant.common import MockConfigEntry

    from custom_components.smart_device_manager.core.dashboard_migration import (
        _prepare_storage_envelope,
        async_prepare_dashboard_storage_changes,
    )

    source = "cover.physical_external"
    target = "cover.sdm_external"
    config_dir = Path(hass.config.config_dir)

    yaml_path = config_dir / "sdm_external_interleaving.yaml"
    yaml_original = f"entity_id: {source}\n"
    yaml_path.write_text(yaml_original, encoding="utf-8")

    dashboard_config = {
        "views": [{
            "title": "External rollback",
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
            "view_title": "External rollback",
            "location": "views[0].cards[0].entity",
            "card_type": "tile",
            "card_name": "",
            "in_code": False,
            "edit": "/lovelace/0?edit=1",
        }],
    }
    devices = [{
        "id": "logical-external-rollback",
        "name": "External rollback",
        "entity_id": target,
        "sources": [{"kind": "entity", "id": source, "ignored": False}],
    }]
    dashboard_plan = await async_prepare_dashboard_storage_changes(
        hass, dashboard_inventory, devices, "logical-external-rollback"
    )
    assert dashboard_plan["status"] == "ready_for_review"
    assert dashboard_plan["ready"] == 1

    group_original = {
        "group_type": "cover",
        "entities": [source],
        "custom_option": "must-survive",
    }
    group_migrated = {**group_original, "entities": [target]}
    group_entry = MockConfigEntry(
        domain="group",
        title="External rollback group",
        options=group_original,
    )
    group_entry.add_to_hass(hass)
    object.__setattr__(group_entry, "state", ConfigEntryState.LOADED)

    storage = SDMStorage(hass)
    await storage.async_load()
    transaction = await async_apply_yaml_migration(
        hass,
        storage,
        {
            "status": "ready_for_review",
            "scan_complete": True,
            "blocked": 0,
            "unresolved_dynamic_references": 0,
            "unresolved_template_fields": 0,
            "scan_errors": 0,
            "ready": 1,
            "writes_performed": 0,
            "logical_device_id": "logical-external-rollback",
            "logical_device_name": "External rollback",
            "items": [{
                "path": yaml_path.name,
                "line": 1,
                "field": "action.entity_id",
                "entity_id": source,
                "target_entity_id": target,
                "replacement": target,
                "start_index": yaml_original.index(source),
                "end_index": yaml_original.index(source) + len(source),
                "status": "ready",
            }],
        },
        include_dashboards=True,
        dashboard_changes=dashboard_plan["changes"],
        group_changes=[{
            "status": "ready",
            "config_entry_id": group_entry.entry_id,
            "original_options": group_original,
            "migrated_options": group_migrated,
        }],
    )
    assert transaction["status"] == "verified"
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
        "source": source,
        "target": target,
    }


@pytest.mark.parametrize("external_group_edit", ["independent", "owned_reference"])
async def test_external_edits_during_partial_rollback_are_preserved_or_blocked(
    hass, monkeypatch, external_group_edit: str
):
    """A concurrent external edit after file restore must not be overwritten."""
    import json

    from custom_components.smart_device_manager.core import migration_execution

    state = await _combined_external_edit_fixture(hass)
    storage = state["storage"]
    transaction_id = state["transaction"]["id"]
    group_entry = state["group_entry"]
    dashboard_path = state["dashboard_path"]
    dashboard = state["dashboard"]
    source = state["source"]
    target = state["target"]

    real_restore = migration_execution.restore_yaml_backups
    injected = False

    def restore_then_external_edits(*args, **kwargs):
        nonlocal injected
        result = real_restore(*args, **kwargs)
        if not injected:
            injected = True
            # This edit lands after SDM restored the dashboard file but before
            # the runtime cache is refreshed. It must survive the retry.
            envelope = json.loads(dashboard_path.read_text(encoding="utf-8"))
            envelope["data"]["config"]["views"][0]["cards"].append({
                "type": "markdown",
                "content": "Added during rollback",
            })
            dashboard_path.write_text(
                json.dumps(envelope, ensure_ascii=False, separators=(",", ":")),
                encoding="utf-8",
            )

            # The group was snapshotted before file restoration. Change it in
            # that exact window to exercise the compare-before-write guard.
            options = dict(group_entry.options)
            options["name"] = "Renamed during rollback"
            options["icon"] = "mdi:home"
            options["entities"] = (
                ["cover.manual_choice", "cover.added_manually"]
                if external_group_edit == "owned_reference"
                else [target, "cover.added_manually"]
            )
            # This wrapper runs in SDM's executor thread. Schedule the
            # config-entry mutation on HA's event loop and wait until it lands.
            from threading import Event

            updated = Event()
            update_error = []

            def update_group_on_event_loop():
                try:
                    state["storage"]._hass.config_entries.async_update_entry(
                        group_entry, options=options
                    )
                except BaseException as err:  # propagate callback failures
                    update_error.append(err)
                finally:
                    updated.set()

            state["storage"]._hass.loop.call_soon_threadsafe(
                update_group_on_event_loop
            )
            if not updated.wait(timeout=5):
                raise AssertionError("timed_out_updating_group_on_event_loop")
            if update_error:
                raise update_error[0]
        return result

    monkeypatch.setattr(
        migration_execution, "restore_yaml_backups", restore_then_external_edits
    )

    with pytest.raises(MigrationFileError, match="group_changed_during_rollback"):
        await async_rollback_yaml_migration(hass, storage, transaction_id)

    pending = storage.get_recovery_transaction(transaction_id)
    assert pending["status"] == "rollback_pending"
    assert pending["rollback_verification"]["success"] is False
    assert state["yaml_path"].read_text(encoding="utf-8") == state["yaml_original"]
    assert group_entry.options["name"] == "Renamed during rollback"
    assert group_entry.options["icon"] == "mdi:home"
    assert await dashboard.async_load(False) == {
        "views": [{
            "title": "External rollback",
            "cards": [{"type": "tile", "entity": target}],
        }],
    }

    monkeypatch.undo()
    reloaded = SDMStorage(hass)
    await reloaded.async_load()

    if external_group_edit == "owned_reference":
        # A manually replaced SDM-owned group member is a conflict, not a
        # license to restore the stale physical member over the user's choice.
        with pytest.raises(
            MigrationFileError, match="group_rollback_conflict_changed"
        ):
            await async_rollback_yaml_migration(hass, reloaded, transaction_id)
        assert reloaded.get_recovery_transaction(transaction_id)["status"] == "rollback_pending"
        assert group_entry.options["entities"] == [
            "cover.manual_choice", "cover.added_manually"
        ]
        assert json.loads(dashboard_path.read_text(encoding="utf-8"))["data"]["config"][
            "views"
        ][0]["cards"][-1]["content"] == "Added during rollback"
        return

    restored = await async_rollback_yaml_migration(hass, reloaded, transaction_id)
    assert restored["status"] == "rolled_back"
    assert restored["rollback_verification"]["success"] is True
    assert state["yaml_path"].read_text(encoding="utf-8") == state["yaml_original"]
    assert dict(group_entry.options) == {
        **state["group_original"],
        "name": "Renamed during rollback",
        "icon": "mdi:home",
        "entities": [source, "cover.added_manually"],
    }
    expected_dashboard = {
        "views": [{
            "title": "External rollback",
            "cards": [
                {"type": "tile", "entity": source},
                {"type": "markdown", "content": "Added during rollback"},
            ],
        }],
    }
    assert json.loads(dashboard_path.read_text(encoding="utf-8"))["data"]["config"] == expected_dashboard
    assert await dashboard.async_load(False) == expected_dashboard
    assert reloaded.rollback_in_progress == {}

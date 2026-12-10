"""Regression tests for deleted automations across independent device migrations."""

import hashlib
import json
from pathlib import Path

import pytest

from custom_components.smart_device_manager.core.migration_execution import (
    async_apply_yaml_migration,
    async_rollback_yaml_migration,
)
from custom_components.smart_device_manager.core.storage import SDMStorage


def _plan(path: Path, text: str, source: str, target: str) -> dict:
    items = []
    offset = 0
    while (start := text.find(source, offset)) >= 0:
        items.append(
            {
                "path": path.name,
                "line": text[:start].count(chr(10)) + 1,
                "field": "action.target.entity_id",
                "entity_id": source,
                "target_entity_id": target,
                "replacement": target,
                "start_index": start,
                "end_index": start + len(source),
                "status": "ready",
            }
        )
        offset = start + len(source)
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


@pytest.mark.parametrize(
    "rollback_order",
    ["synthetic_device_1_then_synthetic_device_2", "synthetic_device_2_then_synthetic_device_1"],
)
async def test_deleted_shared_automation_can_rollback_both_synthetic_device_migrations(
    hass, rollback_order: str
) -> None:
    """Deleting one automation must not conflict with surviving shared references."""
    path = Path(hass.config.config_dir) / "automations.yaml"
    deleted_automation = (
        "- id: '1795989785109'\n"
        "  alias: Test sdm\n"
        "  action:\n"
        "  - action: cover.open_cover\n"
        "    target:\n"
        "      device_id: physical_synthetic_device_1_device\n"
        "      entity_id:\n"
        "      - cover.physical_synthetic_device_1\n"
        "      - cover.physical_synthetic_device_2\n"
    )
    surviving_open_automation = (
        "- id: '1793643879517'\n"
        "  alias: openen rolluiken\n"
        "  action:\n"
        "  - action: cover.open_cover\n"
        "    target:\n"
        "      entity_id:\n"
        "      - cover.physical_synthetic_device_1\n"
        "      - cover.physical_synthetic_device_2\n"
    )
    surviving_close_automation = (
        "- id: '1793644343511'\n"
        "  alias: rolluiken sluiten\n"
        "  action:\n"
        "  - action: cover.close_cover\n"
        "    target:\n"
        "      entity_id:\n"
        "      - cover.physical_synthetic_device_1\n"
        "      - cover.physical_synthetic_device_2\n"
    )
    # A legacy item without an ID must not disable stable-ID matching for
    # neighbouring automations whose references are being rolled back.
    unrelated_automation = (
        "- alias: Unrelated automation retained by user\n"
        "  action:\n"
        "  - action: light.turn_on\n"
        "    target:\n"
        "      entity_id: light.kitchen\n"
    )
    original = (
        deleted_automation
        + surviving_open_automation
        + surviving_close_automation
        + unrelated_automation
    )
    path.write_text(original, encoding="utf-8")
    storage = SDMStorage(hass)
    await storage.async_load()

    if not hass.services.has_service("automation", "reload"):
        hass.services.async_register("automation", "reload", lambda _call: None)

    try:
        synthetic_device_1 = await async_apply_yaml_migration(
            hass,
            storage,
            _plan(
                path,
                original,
                "cover.physical_synthetic_device_1",
                "cover.sdm_rolluik_synthetic_device_1",
            ),
        )
        after_synthetic_device_1 = path.read_text(encoding="utf-8")
        assert synthetic_device_1["status"] == "verified"
        assert "cover.sdm_rolluik_synthetic_device_1" in after_synthetic_device_1
        assert "cover.physical_synthetic_device_1" not in after_synthetic_device_1
        assert "physical_synthetic_device_1_device" in after_synthetic_device_1

        synthetic_device_2 = await async_apply_yaml_migration(
            hass,
            storage,
            _plan(
                path,
                after_synthetic_device_1,
                "cover.physical_synthetic_device_2",
                "cover.sdm_rolluik_synthetic_device_2",
            ),
        )
        after_synthetic_device_2 = path.read_text(encoding="utf-8")
        assert synthetic_device_2["status"] == "verified"
        assert "cover.sdm_rolluik_synthetic_device_1" in after_synthetic_device_2
        assert "cover.sdm_rolluik_synthetic_device_2" in after_synthetic_device_2
        assert "cover.physical_synthetic_device_" not in after_synthetic_device_2
        assert "physical_synthetic_device_1_device" in after_synthetic_device_2

        # The user deletes only Test sdm. Other automations still use both shutters.
        migrated_deleted_automation = (
            deleted_automation.replace(
                "cover.physical_synthetic_device_1", "cover.sdm_rolluik_synthetic_device_1"
            ).replace(
                "cover.physical_synthetic_device_2", "cover.sdm_rolluik_synthetic_device_2"
            )
        )
        current = after_synthetic_device_2.replace(migrated_deleted_automation, "")
        assert "1795989785109" not in current
        path.write_text(current, encoding="utf-8")

        transactions = {
            "synthetic_device_1": synthetic_device_1["id"],
            "synthetic_device_2": synthetic_device_2["id"],
        }
        # Simulate recovery records created by the previous SDM version:
        # their immutable snapshots contain automation IDs, but the manifest
        # did not yet persist root_item_id explicitly.
        for transaction_id in transactions.values():
            # Deliberately downgrade only the in-memory fixture to model the
            # immutable legacy manifest; production storage rejects item edits
            # after the transaction reaches backed_up.
            stored = storage.data["migration_recovery"]["transactions"][transaction_id]
            for manifest_item in stored["items"]:
                for reference in manifest_item.get("rollback_references", []):
                    reference.pop("root_item_id", None)
        order = (
            ["synthetic_device_1", "synthetic_device_2"]
            if rollback_order == "synthetic_device_1_then_synthetic_device_2"
            else ["synthetic_device_2", "synthetic_device_1"]
        )

        first = await async_rollback_yaml_migration(
            hass, storage, transactions[order[0]]
        )
        assert first["status"] == "rolled_back"
        assert first["rollback_verification"]["success"] is True
        first_automation_result = next(
            item for item in first["rollback_verification"]["file_results"]
            if item["path"] == "automations.yaml"
        )
        assert any(
            reference["status"] == "skipped_deleted"
            and reference.get("automation_name") == "Test sdm"
            for reference in first_automation_result["reference_results"]
        )
        after_first_rollback = path.read_text(encoding="utf-8")
        assert "1795989785109" not in after_first_rollback
        assert "1793643879517" in after_first_rollback
        assert "1793644343511" in after_first_rollback
        assert "Unrelated automation retained by user" in after_first_rollback

        second = await async_rollback_yaml_migration(
            hass, storage, transactions[order[1]]
        )
        assert second["status"] == "rolled_back"
        assert second["rollback_verification"]["success"] is True
        second_automation_result = next(
            item for item in second["rollback_verification"]["file_results"]
            if item["path"] == "automations.yaml"
        )
        assert any(
            reference["status"] == "skipped_deleted"
            and reference.get("automation_name") == "Test sdm"
            for reference in second_automation_result["reference_results"]
        )

        restored = path.read_text(encoding="utf-8")
        assert "1795989785109" not in restored
        assert "cover.sdm_rolluik_synthetic_device_1" not in restored
        assert "cover.sdm_rolluik_synthetic_device_2" not in restored
        assert restored.count("cover.physical_synthetic_device_1") == 2
        assert restored.count("cover.physical_synthetic_device_2") == 2
        assert "physical_synthetic_device_1_device" not in restored
        assert "Unrelated automation retained by user" in restored
        assert (
            storage.get_recovery_transaction(synthetic_device_1["id"])["status"]
            == "rolled_back"
        )
        assert (
            storage.get_recovery_transaction(synthetic_device_2["id"])["status"]
            == "rolled_back"
        )
    finally:
        path.unlink(missing_ok=True)



async def test_deleted_automation_with_device_id_target_is_not_recreated(
    hass,
) -> None:
    """A removed automation stays deleted when rollback reverses a device_id."""
    path = Path(hass.config.config_dir) / "automations.yaml"
    deleted_automation = (
        "- id: 'device-target-test'\n"
        "  alias: Test device target\n"
        "  action:\n"
        "  - action: cover.open_cover\n"
        "    target:\n"
        "      device_id: physical_synthetic_device_1_device\n"
        "      entity_id:\n"
        "      - cover.physical_synthetic_device_1\n"
    )
    surviving_automation = (
        "- id: 'surviving-test'\n"
        "  alias: Surviving automation\n"
        "  action:\n"
        "  - action: cover.close_cover\n"
        "    target:\n"
        "      entity_id: cover.kitchen\n"
    )
    original = deleted_automation + surviving_automation
    path.write_text(original, encoding="utf-8")
    storage = SDMStorage(hass)
    await storage.async_load()

    if not hass.services.has_service("automation", "reload"):
        hass.services.async_register("automation", "reload", lambda _call: None)

    plan = _plan(
        path,
        original,
        "physical_synthetic_device_1_device",
        "sdm_synthetic_device_1_device",
    )
    plan["items"][0]["field"] = "action.target.device_id"
    plan["items"][0]["reference_type"] = "device_id"

    try:
        migration = await async_apply_yaml_migration(hass, storage, plan)
        assert migration["status"] == "verified"
        migrated = path.read_text(encoding="utf-8")
        assert "sdm_synthetic_device_1_device" in migrated
        assert "physical_synthetic_device_1_device" not in migrated

        # The user deletes the complete automation after migration.
        current = migrated.replace(
            deleted_automation.replace(
                "physical_synthetic_device_1_device", "sdm_synthetic_device_1_device"
            ),
            "",
        )
        assert "device-target-test" not in current
        path.write_text(current, encoding="utf-8")

        rollback = await async_rollback_yaml_migration(
            hass, storage, migration["id"]
        )
        assert rollback["status"] == "rolled_back"
        verification = rollback["rollback_verification"]
        assert verification["success"] is True
        automation_result = next(
            item for item in verification["file_results"]
            if item["path"] == "automations.yaml"
        )
        assert any(
            reference["status"] == "skipped_deleted"
            and reference.get("automation_name") == "Test device target"
            for reference in automation_result["reference_results"]
        )

        restored = path.read_text(encoding="utf-8")
        assert "device-target-test" not in restored
        assert "sdm_synthetic_device_1_device" not in restored
        assert "physical_synthetic_device_1_device" not in restored
        assert "Surviving automation" in restored
    finally:
        path.unlink(missing_ok=True)


async def test_deleted_automation_rolls_back_when_dashboard_runtime_is_unavailable(
    hass,
) -> None:
    """A missing Lovelace runtime object must not block automation recovery."""
    from custom_components.smart_device_manager.core.migration_execution import (
        async_apply_yaml_migration,
        async_rollback_yaml_migration,
    )
    from custom_components.smart_device_manager.core.storage import SDMStorage

    automation_path = Path(hass.config.config_dir) / "automations.yaml"
    dashboard_path = Path(hass.config.config_dir) / ".storage" / "lovelace.dashboard_test"
    dashboard_path.parent.mkdir(parents=True, exist_ok=True)

    original_automation = (
        "- id: 'delete-after-migration'\n"
        "  alias: Automation to delete\n"
        "  action:\n"
        "  - action: cover.open_cover\n"
        "    target:\n"
        "      entity_id: cover.physical_synthetic_device_1\n"
    )
    automation_path.write_text(original_automation, encoding="utf-8")
    plan = _plan(
        automation_path,
        original_automation,
        "cover.physical_synthetic_device_1",
        "cover.sdm_rolluik_synthetic_device_1",
    )
    # A separate YAML file contains a safe, independent reference. Its rollback
    # must complete even though the automation was deleted and the dashboard
    # runtime later becomes unavailable.
    safe_path = Path(hass.config.config_dir) / "scripts.yaml"
    safe_original = "lamp_test:\n  sequence:\n    - action: light.turn_on\n      target:\n        entity_id: light.physical_lamp\n"
    safe_path.write_text(safe_original, encoding="utf-8")
    plan["items"].append(
        _plan(safe_path, safe_original, "light.physical_lamp", "light.sdm_lamp")["items"][0]
    )

    original_config = {
        "views": [{"title": "Test Device", "cards": [{"entity": "cover.physical_synthetic_device_1"}]}]
    }
    migrated_config = {
        "views": [{"title": "Test Device", "cards": [{"entity": "cover.sdm_rolluik_synthetic_device_1"}]}]
    }
    from types import SimpleNamespace

    from homeassistant.components.lovelace.const import LOVELACE_DATA
    from homeassistant.components.lovelace.dashboard import LovelaceStorage

    from custom_components.smart_device_manager.core.dashboard_migration import (
        _prepare_storage_envelope,
    )

    dashboard = LovelaceStorage(hass, {"id": "dashboard_test", "url_path": "dashboard_test"})
    store = dashboard._store
    original_envelope = {
        "version": store.version,
        "minor_version": store.minor_version,
        "key": store.key,
        "data": {"config": original_config},
    }
    migrated_envelope = {
        **original_envelope,
        "data": {"config": migrated_config},
    }
    _save_mode, original_serialized = _prepare_storage_envelope(
        store, original_envelope
    )
    _save_mode, migrated_serialized = _prepare_storage_envelope(
        store, migrated_envelope
    )
    original_dashboard = (
        original_serialized
        if isinstance(original_serialized, str)
        else original_serialized.decode("utf-8")
    )
    migrated_dashboard = (
        migrated_serialized
        if isinstance(migrated_serialized, str)
        else migrated_serialized.decode("utf-8")
    )
    # The migration executor snapshots the current on-disk dashboard before
    # applying the prepared replacement, so seed the original storage file.
    dashboard_path.write_text(original_dashboard, encoding="utf-8")
    dashboard._data = {"config": original_config}
    hass.data[LOVELACE_DATA] = SimpleNamespace(
        dashboards={"dashboard_test": dashboard}
    )
    dashboard_changes = [{
        "path": ".storage/lovelace.dashboard_test",
        "original_text": original_dashboard,
        "migrated_text": migrated_dashboard,
        "migrated_config": migrated_config,
        "original_sha256": hashlib.sha256(
            original_dashboard.encode("utf-8")
        ).hexdigest(),
        "migrated_sha256": hashlib.sha256(
            migrated_dashboard.encode("utf-8")
        ).hexdigest(),
        "migrated_config_sha256": hashlib.sha256(
            json.dumps(
                migrated_config,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=False,
            ).encode("utf-8")
        ).hexdigest(),
        "mode": 0o600,
        "kind": "dashboard_storage",
        "url_path": "dashboard_test",
        "references": [{
            "item_id": "dashboard-synthetic_device-reference",
            "location": "views[0].cards[0].entity",
            "entity_id": "cover.physical_synthetic_device_1",
            "target_entity_id": "cover.sdm_rolluik_synthetic_device_1",
        }],
    }]

    storage = SDMStorage(hass)
    await storage.async_load()
    if not hass.services.has_service("automation", "reload"):
        hass.services.async_register("automation", "reload", lambda _call: None)

    try:
        migration = await async_apply_yaml_migration(
            hass,
            storage,
            plan,
            include_dashboards=True,
            dashboard_changes=dashboard_changes,
        )
        assert migration["status"] == "verified"
        assert "cover.sdm_rolluik_synthetic_device_1" in automation_path.read_text(
            encoding="utf-8"
        )
        assert "light.sdm_lamp" in safe_path.read_text(encoding="utf-8")

        # The automation is deliberately deleted after migration.
        automation_path.write_text("", encoding="utf-8")

        # Simulate the dashboard runtime disappearing after the file migration.
        # Apply needs a live Lovelace object; rollback must tolerate its absence.
        hass.data.pop(LOVELACE_DATA, None)
        rollback = await async_rollback_yaml_migration(
            hass, storage, migration["id"]
        )
        assert rollback["status"] == "rollback_pending"
        verification = rollback["rollback_verification"]
        assert verification["success"] is False
        assert any(
            item["path"] == ".storage/lovelace.dashboard_test"
            and item["reason"] == "dashboard_runtime_restore_unavailable"
            for item in verification["failed_files"]
        )

        # The deleted automation stays deleted; the independent safe YAML file
        # is restored despite the unavailable dashboard runtime.
        assert automation_path.read_text(encoding="utf-8") == ""
        assert safe_path.read_text(encoding="utf-8") == safe_original
        assert "scripts.yaml" in verification["restored_files"]
        dashboard_after = dashboard_path.read_text(encoding="utf-8")
        assert "cover.sdm_rolluik_synthetic_device_1" in dashboard_after

        # Once the dashboard runtime returns, retry only the remaining work.
        # The already-restored script and deleted automation remain untouched.
        hass.data[LOVELACE_DATA] = SimpleNamespace(
            dashboards={"dashboard_test": dashboard}
        )
        completed = await async_rollback_yaml_migration(
            hass, storage, migration["id"]
        )
        assert completed["status"] == "rolled_back"
        assert completed["rollback_verification"]["success"] is True
        assert automation_path.read_text(encoding="utf-8") == ""
        assert safe_path.read_text(encoding="utf-8") == safe_original
        dashboard_after_retry = dashboard_path.read_text(encoding="utf-8")
        assert "cover.physical_synthetic_device_1" in dashboard_after_retry
        assert "cover.sdm_rolluik_synthetic_device_1" not in dashboard_after_retry
    finally:
        automation_path.unlink(missing_ok=True)
        safe_path.unlink(missing_ok=True)
        dashboard_path.unlink(missing_ok=True)



async def test_async_rollback_restores_preexisting_sdm_references_when_selected(
    hass,
) -> None:
    """The async recovery path must pass the saved pre-existing manifest to file restore."""
    path = Path(hass.config.config_dir) / "automations.yaml"
    original = (
        "- id: 'existing-sdm-reference'\n"
        "  alias: Existing SDM automation\n"
        "  action:\n"
        "  - action: cover.open_cover\n"
        "    target:\n"
        "      entity_id: cover.sdm_blind\n"
        "- id: 'physical-reference'\n"
        "  alias: Physical automation\n"
        "  action:\n"
        "  - action: cover.close_cover\n"
        "    target:\n"
        "      entity_id: cover.physical_blind\n"
    )
    path.write_text(original, encoding="utf-8")
    storage = SDMStorage(hass)
    await storage.async_load()
    if not hass.services.has_service("automation", "reload"):
        hass.services.async_register("automation", "reload", lambda _call: None)

    plan = _plan(path, original, "cover.physical_blind", "cover.sdm_blind")
    try:
        migration = await async_apply_yaml_migration(hass, storage, plan)
        assert migration["status"] == "verified"
        transaction = storage.get_recovery_transaction(migration["id"])
        assert transaction["metadata"]["preexisting_sdm_reference_count"] == 1

        # A failed rollback remains eligible for a safe retry from the
        # Recovery Center; the persisted status must not disable restoration.
        await storage.async_update_recovery_transaction(
            migration["id"], status="rollback_pending"
        )
        await storage.async_update_recovery_transaction(
            migration["id"], status="failed", error="simulated_rollback_failure"
        )

        rollback = await async_rollback_yaml_migration(
            hass,
            storage,
            migration["id"],
            restore_preexisting_sdm_references=True,
        )
        assert rollback["status"] == "rolled_back"
        restored = path.read_text(encoding="utf-8")
        assert "entity_id: cover.physical_blind" in restored
        assert "entity_id: cover.sdm_blind" not in restored
        outcomes = [
            reference
            for file_result in rollback["rollback_verification"]["file_results"]
            for reference in file_result.get("reference_results", [])
        ]
        assert any(
            reference.get("preexisting") is True
            and reference.get("status") in {"restored", "already_restored"}
            for reference in outcomes
        )
    finally:
        path.unlink(missing_ok=True)

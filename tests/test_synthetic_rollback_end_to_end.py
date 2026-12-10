"""End-to-end regression using a fully synthetic rollback fixture."""

import json
from pathlib import Path

import yaml

from custom_components.smart_device_manager.core.migration_execution import (
    async_rollback_yaml_migration,
)
from custom_components.smart_device_manager.core.storage import SDMStorage


FIXTURE = Path(__file__).parent / "fixtures" / "synthetic_rollback_regression.json"
PENDING_TRANSACTION = "11111111-2222-4333-8444-555555555555"
PREVIOUS_TRANSACTION = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"


async def test_synthetic_rollback_preserves_current_edits_and_deleted_automations(
    hass,
) -> None:
    """The synthetic rollback path restores the test device and preserves current edits."""
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    transactions = {item["id"]: item for item in fixture["transactions"]}

    # The fixture confirms the previous test device was already rolled back. The current
    # YAML therefore contains the previous physical device and the pending SDM device.
    assert transactions[PREVIOUS_TRANSACTION]["status"] == "rolled_back"
    pending = transactions[PENDING_TRANSACTION]
    assert pending["status"] == "rollback_pending"
    assert pending["mappings"] == [
        {
            "original_entity_id": "cover.test_cover",
            "sdm_entity_id": "cover.sdm_test_cover",
        }
    ]

    current_text = fixture["current_automations"]
    assert current_text.count("cover.sdm_test_cover") == 2
    assert "cover.previous_device" in current_text
    assert "cover.sdm_previous_device" not in current_text

    # These synthetic deleted test automations exist in the historical snapshots,
    # but must not be reintroduced by rollback.
    deleted_test_ids = {
        "deleted_before_rollback_a",  # deleted synthetic automation A
        "deleted_before_rollback_b",  # deleted synthetic automation B
        "deleted_before_rollback_c",  # deleted synthetic automation C
    }
    for item_id in deleted_test_ids:
        assert f"- id: '{item_id}'" not in current_text

    config_dir = Path(hass.config.config_dir)
    automation_path = config_dir / "automations.yaml"
    automation_path.write_text(current_text, encoding="utf-8")

    storage = SDMStorage(hass)
    await storage.async_load()
    transaction = await storage.async_create_recovery_transaction(
        scope=["automations.yaml"],
        include_dashboards=False,
        mappings=pending["mappings"],
        metadata={
            "logical_device_name": "Test cover",
            "source_transaction_id": PENDING_TRANSACTION,
        },
    )
    transaction_id = transaction["id"]
    backup = await storage.async_create_recovery_backup(
        transaction_id,
        backup_type="yaml_file",
        payload={"text": pending["original_text"]},
        description="Synthetic original automations.yaml snapshot",
        metadata={"source_backup": "cccccccc-dddd-4eee-8fff-000000000000"},
    )
    items = [
        {
            "path": "automations.yaml",
            "backup_id": backup["id"],
            "original_sha256": pending["original_sha256"],
            "migrated_sha256": pending["migrated_sha256"],
            "migrated_text": pending["migrated_text"],
            "mode": 0o644,
            "kind": "yaml_file",
        }
    ]
    await storage.async_update_recovery_transaction(
        transaction_id, status="backed_up", items=items
    )
    await storage.async_update_recovery_transaction(
        transaction_id, status="applying"
    )
    await storage.async_update_recovery_transaction(
        transaction_id,
        status="verified",
        verification={
            "success": True,
            "verification_scope": "yaml_dashboard_and_automation_runtime",
            "runtime_reloaded": True,
            "automations_reloaded": True,
        },
    )

    if not hass.services.has_service("automation", "reload"):
        hass.services.async_register(
            "automation", "reload", lambda _call: None
        )

    result = await async_rollback_yaml_migration(
        hass, storage, transaction_id
    )

    merged_text = automation_path.read_text(encoding="utf-8")
    parsed = yaml.safe_load(merged_text)

    assert result["status"] == "rolled_back"
    assert result["rollback_verification"]["success"] is True
    assert result["rollback_verification"]["partial"] is False
    assert result["rollback_verification"]["restored_files"] == [
        "automations.yaml"
    ]
    assert merged_text == current_text.replace(
        "cover.sdm_test_cover", "cover.test_cover"
    )
    assert "cover.sdm_test_cover" not in merged_text
    assert "cover.test_cover" in merged_text
    assert "cover.previous_device" in merged_text
    assert "cover.sdm_previous_device" not in merged_text
    assert isinstance(parsed, list)
    assert deleted_test_ids.isdisjoint(
        {str(entry.get("id")) for entry in parsed if isinstance(entry, dict)}
    )

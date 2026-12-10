"""Regression tests for independent transactions sharing one automation YAML file."""

from pathlib import Path

import pytest

from custom_components.smart_device_manager.core.migration_execution import (
    async_apply_yaml_migration,
    async_rollback_yaml_migration,
)
from custom_components.smart_device_manager.core.storage import SDMStorage


def _plan(path: Path, text: str, source: str, target: str) -> dict:
    start = text.index(source)
    return {
        "status": "ready_for_review",
        "scan_complete": True,
        "blocked": 0,
        "unresolved_dynamic_references": 0,
        "unresolved_template_fields": 0,
        "scan_errors": 0,
        "ready": 1,
        "writes_performed": 0,
        "items": [
            {
                "path": path.name,
                "line": text[:start].count("\n") + 1,
                "field": "action.entity_id",
                "entity_id": source,
                "target_entity_id": target,
                "replacement": target,
                "start_index": start,
                "end_index": start + len(source),
                "status": "ready",
            }
        ],
    }


@pytest.mark.parametrize(
    "rollback_order",
    ["first_then_second", "second_then_first"],
)
async def test_independent_migrations_share_automation_file_and_rollback_in_either_order(
    hass, rollback_order: str
) -> None:
    """Each transaction must undo only its own entity reference."""
    path = Path(hass.config.config_dir) / "automations.yaml"
    original = (
        "- id: first_automation\n"
        "  alias: First automation\n"
        "  action:\n"
        "    - service: light.turn_on\n"
        "      target:\n"
        "        entity_id: light.physical_first\n"
        "- id: second_automation\n"
        "  alias: Second automation\n"
        "  action:\n"
        "    - service: light.turn_on\n"
        "      target:\n"
        "        entity_id: light.physical_second\n"
    )
    path.write_text(original, encoding="utf-8")
    storage = SDMStorage(hass)
    await storage.async_load()

    # The test environment may not load the automation integration. Register a
    # harmless reload endpoint so rollback exercises its normal completion path.
    if not hass.services.has_service("automation", "reload"):
        hass.services.async_register("automation", "reload", lambda _call: None)

    try:
        first = await async_apply_yaml_migration(
            hass,
            storage,
            _plan(path, original, "light.physical_first", "light.sdm_first"),
        )
        after_first = path.read_text(encoding="utf-8")
        assert first["status"] == "verified"
        assert "entity_id: light.sdm_first" in after_first
        assert "entity_id: light.physical_second" in after_first

        second = await async_apply_yaml_migration(
            hass,
            storage,
            _plan(
                path,
                after_first,
                "light.physical_second",
                "light.sdm_second",
            ),
        )
        after_second = path.read_text(encoding="utf-8")
        assert second["status"] == "verified"
        assert "entity_id: light.sdm_first" in after_second
        assert "entity_id: light.sdm_second" in after_second

        transactions = {"first": first["id"], "second": second["id"]}
        order = (
            ["first", "second"]
            if rollback_order == "first_then_second"
            else ["second", "first"]
        )

        first_rollback = await async_rollback_yaml_migration(
            hass, storage, transactions[order[0]]
        )
        after_first_rollback = path.read_text(encoding="utf-8")
        assert first_rollback["status"] == "rolled_back"
        assert first_rollback["rollback_verification"]["success"] is True

        retained = "second" if order[0] == "first" else "first"
        retained_target = (
            "light.sdm_second" if retained == "second" else "light.sdm_first"
        )
        retained_original = (
            "light.physical_second" if retained == "second" else "light.physical_first"
        )
        assert f"entity_id: {retained_target}" in after_first_rollback
        assert f"entity_id: {retained_original}" not in after_first_rollback

        second_rollback = await async_rollback_yaml_migration(
            hass, storage, transactions[order[1]]
        )
        assert second_rollback["status"] == "rolled_back"
        assert second_rollback["rollback_verification"]["success"] is True

        # The final file must be byte-for-byte identical to the initial file:
        # neither transaction may restore over or discard the other's changes.
        assert path.read_text(encoding="utf-8") == original
        assert storage.get_recovery_transaction(first["id"])["status"] == "rolled_back"
        assert storage.get_recovery_transaction(second["id"])["status"] == "rolled_back"
    finally:
        path.unlink(missing_ok=True)


async def test_rollback_allows_new_automation_added_after_migration(
    hass,
) -> None:
    """A new automation must not invalidate rollback of an earlier migration."""
    path = Path(hass.config.config_dir) / "automations.yaml"
    original = (
        "- id: existing_automation\n"
        "  alias: Existing automation\n"
        "  action:\n"
        "    - service: light.turn_on\n"
        "      target:\n"
        "        entity_id: light.physical_lamp\n"
    )
    path.write_text(original, encoding="utf-8")
    storage = SDMStorage(hass)
    await storage.async_load()

    if not hass.services.has_service("automation", "reload"):
        hass.services.async_register("automation", "reload", lambda _call: None)

    try:
        transaction = await async_apply_yaml_migration(
            hass,
            storage,
            _plan(path, original, "light.physical_lamp", "light.sdm_lamp"),
        )
        assert transaction["status"] == "verified"

        # Simulate the user creating a completely new automation after SDM
        # migrated the existing one. This changes the whole-file SHA-256.
        new_automation = (
            "- id: user_created_after_migration\n"
            "  alias: New user automation\n"
            "  action:\n"
            "    - service: light.turn_on\n"
            "      target:\n"
            "        entity_id: light.kitchen\n"
        )
        migrated_with_new_automation = (
            path.read_text(encoding="utf-8") + new_automation
        )
        path.write_text(migrated_with_new_automation, encoding="utf-8")

        rolled_back = await async_rollback_yaml_migration(
            hass, storage, transaction["id"]
        )

        assert rolled_back["status"] == "rolled_back"
        assert rolled_back["rollback_verification"]["success"] is True
        restored = path.read_text(encoding="utf-8")
        assert "entity_id: light.physical_lamp" in restored
        assert "entity_id: light.sdm_lamp" not in restored
        assert new_automation in restored
        assert (
            storage.get_recovery_transaction(transaction["id"])["status"]
            == "rolled_back"
        )
    finally:
        path.unlink(missing_ok=True)


@pytest.mark.parametrize(
    ("deleted_automation_id", "expected_reference"),
    [
        ("unrelated_automation", "light.physical_lamp"),
        ("migrated_automation", "light.kitchen"),
    ],
)
async def test_rollback_preserves_automation_deleted_after_migration(
    hass, deleted_automation_id: str, expected_reference: str
) -> None:
    """Rollback must not resurrect an automation deliberately deleted later."""
    path = Path(hass.config.config_dir) / "automations.yaml"
    migrated_automation = (
        "- id: migrated_automation\n"
        "  alias: Migrated automation\n"
        "  action:\n"
        "    - service: light.turn_on\n"
        "      target:\n"
        "        entity_id: light.physical_lamp\n"
    )
    unrelated_automation = (
        "- id: unrelated_automation\n"
        "  alias: Unrelated automation\n"
        "  action:\n"
        "    - service: light.turn_on\n"
        "      target:\n"
        "        entity_id: light.kitchen\n"
    )
    original = migrated_automation + unrelated_automation
    path.write_text(original, encoding="utf-8")
    storage = SDMStorage(hass)
    await storage.async_load()

    if not hass.services.has_service("automation", "reload"):
        hass.services.async_register("automation", "reload", lambda _call: None)

    try:
        transaction = await async_apply_yaml_migration(
            hass, storage,
            _plan(path, original, "light.physical_lamp", "light.sdm_lamp"),
        )
        assert transaction["status"] == "verified"

        if deleted_automation_id == "unrelated_automation":
            current = path.read_text(encoding="utf-8").replace(
                unrelated_automation, ""
            )
        else:
            current = path.read_text(encoding="utf-8").replace(
                migrated_automation.replace(
                    "light.physical_lamp", "light.sdm_lamp"
                ),
                "",
            )
        path.write_text(current, encoding="utf-8")

        rolled_back = await async_rollback_yaml_migration(
            hass, storage, transaction["id"]
        )

        assert rolled_back["status"] == "rolled_back"
        assert rolled_back["rollback_verification"]["success"] is True
        restored = path.read_text(encoding="utf-8")
        assert f"- id: {deleted_automation_id}" not in restored
        assert expected_reference in restored
    finally:
        path.unlink(missing_ok=True)


async def test_rollback_does_not_resurrect_deleted_automation_with_device_id_action(
    hass,
) -> None:
    """A deleted automation containing a device_id action must stay deleted."""
    path = Path(hass.config.config_dir) / "automations.yaml"
    logical_device_id = "5470925068082fc50b5e2e055af4c47a"
    migrated_automation = (
        "- id: retained_migrated_automation\n"
        "  alias: Retained migrated automation\n"
        "  action:\n"
        "    - service: light.turn_on\n"
        "      target:\n"
        "        entity_id: light.physical_lamp\n"
    )
    deleted_device_automation = (
        "- id: deleted_device_id_automation\n"
        "  alias: Automation deleted by user\n"
        "  action:\n"
        "    - action: cover.set_cover_position\n"
        "      target:\n"
        f"        device_id: {logical_device_id}\n"
        "      data: {}\n"
    )
    original = migrated_automation + deleted_device_automation
    path.write_text(original, encoding="utf-8")
    storage = SDMStorage(hass)
    await storage.async_load()

    if not hass.services.has_service("automation", "reload"):
        hass.services.async_register("automation", "reload", lambda _call: None)

    try:
        transaction = await async_apply_yaml_migration(
            hass,
            storage,
            _plan(path, original, "light.physical_lamp", "light.sdm_lamp"),
        )
        assert transaction["status"] == "verified"
        migrated = path.read_text(encoding="utf-8")
        assert "entity_id: light.sdm_lamp" in migrated
        assert f"device_id: {logical_device_id}" in migrated

        # The user deletes the complete automation that uses device_id after
        # migration. Rollback must not recreate it from the original snapshot.
        current = migrated.replace(deleted_device_automation, "")
        path.write_text(current, encoding="utf-8")

        rolled_back = await async_rollback_yaml_migration(
            hass, storage, transaction["id"]
        )

        assert rolled_back["status"] == "rolled_back"
        assert rolled_back["rollback_verification"]["success"] is True
        restored = path.read_text(encoding="utf-8")
        assert "- id: retained_migrated_automation" in restored
        assert "entity_id: light.physical_lamp" in restored
        assert "entity_id: light.sdm_lamp" not in restored
        assert "- id: deleted_device_id_automation" not in restored
        assert f"device_id: {logical_device_id}" not in restored
    finally:
        path.unlink(missing_ok=True)


async def test_rollback_does_not_resurrect_only_automation_deleted_after_migration(
    hass,
) -> None:
    """An intentionally emptied automations.yaml stays empty after rollback."""
    path = Path(hass.config.config_dir) / "automations.yaml"
    original = (
        "- id: only_automation\n"
        "  alias: Only automation\n"
        "  action:\n"
        "    - service: light.turn_on\n"
        "      target:\n"
        "        entity_id: light.physical_lamp\n"
    )
    path.write_text(original, encoding="utf-8")
    storage = SDMStorage(hass)
    await storage.async_load()

    if not hass.services.has_service("automation", "reload"):
        hass.services.async_register("automation", "reload", lambda _call: None)

    try:
        transaction = await async_apply_yaml_migration(
            hass, storage,
            _plan(path, original, "light.physical_lamp", "light.sdm_lamp"),
        )
        assert transaction["status"] == "verified"

        path.write_text("", encoding="utf-8")
        rolled_back = await async_rollback_yaml_migration(
            hass, storage, transaction["id"]
        )

        assert rolled_back["status"] == "rolled_back"
        assert rolled_back["rollback_verification"]["success"] is True
        assert path.read_text(encoding="utf-8") == ""
    finally:
        path.unlink(missing_ok=True)



async def test_rollback_restores_entity_reference_and_preserves_sdm_device_action(
    hass,
) -> None:
    """Entity rollback must not rewrite a separate SDM device_id action."""
    path = Path(hass.config.config_dir) / "automations.yaml"
    logical_device_id = "5470925068082fc50b5e2e055af4c47a"
    original = (
        "- id: mixed_entity_and_device_action\n"
        "  alias: Mixed entity and SDM device action\n"
        "  action:\n"
        "    - service: light.turn_on\n"
        "      target:\n"
        "        entity_id: light.physical_lamp\n"
        "    - action: cover.set_cover_position\n"
        "      target:\n"
        f"        device_id: {logical_device_id}\n"
        "      data: {}\n"
    )
    path.write_text(original, encoding="utf-8")
    storage = SDMStorage(hass)
    await storage.async_load()

    if not hass.services.has_service("automation", "reload"):
        hass.services.async_register("automation", "reload", lambda _call: None)

    try:
        transaction = await async_apply_yaml_migration(
            hass,
            storage,
            _plan(path, original, "light.physical_lamp", "light.sdm_lamp"),
        )
        assert transaction["status"] == "verified"
        migrated = path.read_text(encoding="utf-8")
        assert "entity_id: light.sdm_lamp" in migrated
        assert f"device_id: {logical_device_id}" in migrated

        rolled_back = await async_rollback_yaml_migration(
            hass, storage, transaction["id"]
        )

        assert rolled_back["status"] == "rolled_back"
        assert rolled_back["rollback_verification"]["success"] is True
        restored = path.read_text(encoding="utf-8")
        assert "entity_id: light.physical_lamp" in restored
        assert "entity_id: light.sdm_lamp" not in restored
        assert f"device_id: {logical_device_id}" in restored
    finally:
        path.unlink(missing_ok=True)

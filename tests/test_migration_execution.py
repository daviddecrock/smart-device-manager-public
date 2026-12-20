"""Isolated filesystem tests for reversible YAML migration execution."""

from __future__ import annotations

import asyncio
import hashlib
import inspect
import json
import logging
import os

import pytest
import yaml

from tests.conftest import set_writable_ha_config_dir

from custom_components.smart_device_manager.core import migration_files
from custom_components.smart_device_manager.core.migration_execution import (
    MigrationFileError,
    _validated_yaml_recovery_items,
    _preexisting_sdm_reference_manifest,
    apply_prepared_yaml_changes,
    prepare_yaml_file_changes,
    restore_yaml_backups,
)


@pytest.fixture(autouse=True)
def mock_group_config_entry_reload(request, monkeypatch):
    """Keep MockConfigEntry tests focused on SDM orchestration, not HA setup."""
    if "hass" not in inspect.signature(request.function).parameters:
        yield
        return

    hass = request.getfixturevalue("hass")
    real_reload = hass.config_entries.async_reload

    async def reload_entry(entry_id):
        entry = hass.config_entries.async_get_entry(entry_id)
        if entry is not None and entry.domain == "group":
            from homeassistant.config_entries import ConfigEntryState

            return entry.state is ConfigEntryState.LOADED
        return await real_reload(entry_id)

    monkeypatch.setattr(hass.config_entries, "async_reload", reload_entry)
    yield


def _plan_item(path: str, content: str, source: str, replacement: str) -> dict:
    start = content.index(source)
    if replacement.startswith(("'", '"')):
        start -= 1
        end = start + len(source) + 2
    else:
        end = start + len(source)
    return {
        "path": path,
        "line": 1,
        "field": "action.entity_id",
        "entity_id": source,
        "replacement": replacement,
        "start_index": start,
        "end_index": end,
        "status": "ready",
    }


def _register_partial_rollback_sources(hass, monkeypatch, sources):
    """Provide real registry/config-entry context for partial rollback tests."""
    from types import SimpleNamespace

    from homeassistant.config_entries import ConfigEntryState
    from homeassistant.helpers import entity_registry as er

    from custom_components.smart_device_manager.const import (
        CONF_SOURCE_PRIMARY,
        DOMAIN,
        SUBENTRY_LOGICAL_DEVICE,
    )

    registry = er.async_get(hass)
    subentries = {}
    for logical_id, entity_id in sources.items():
        domain, object_id = entity_id.split(".", 1)
        registry.async_get_or_create(
            domain,
            "test",
            object_id,
            suggested_object_id=object_id,
        )
        subentries[logical_id] = SimpleNamespace(
            subentry_type=SUBENTRY_LOGICAL_DEVICE,
            data={CONF_SOURCE_PRIMARY: entity_id},
        )
    entry = SimpleNamespace(
        state=ConfigEntryState.LOADED,
        subentries=subentries,
    )
    monkeypatch.setattr(
        hass.config_entries,
        "async_entries",
        lambda domain=None: [entry] if domain == DOMAIN else [],
    )
    return subentries



def test_storage_dashboard_rollback_accepts_home_assistant_envelope_reserialization(tmp_path):
    original_config = {"views": [{"title": "Rolluiken", "cards": [
        {"type": "tile", "entity": "cover.physical"}
    ]}]}
    migrated_config = {"views": [{"title": "Rolluiken", "cards": [
        {"type": "tile", "entity": "cover.sdm_rolluik"}
    ]}]}
    original_envelope = {
        "version": 1, "minor_version": 1, "key": "lovelace",
        "data": {"config": original_config},
    }
    migrated_envelope = {
        "version": 1, "minor_version": 1, "key": "lovelace",
        "data": {"config": migrated_config},
    }
    original_text = json.dumps(original_envelope, separators=(",", ":"))
    migrated_text = json.dumps(migrated_envelope, separators=(",", ":"))
    path = tmp_path / ".storage" / "lovelace.dashboard_test"
    path.parent.mkdir()
    # Simulate HA rewriting whitespace/key ordering but not dashboard content.
    path.write_text(json.dumps(migrated_envelope, indent=2, sort_keys=True), encoding="utf-8")
    canonical_config = json.dumps(
        migrated_config, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    backup = {
        "path": ".storage/lovelace.dashboard_test",
        "original_text": original_text,
        "original_sha256": hashlib.sha256(original_text.encode()).hexdigest(),
        "migrated_sha256": hashlib.sha256(migrated_text.encode()).hexdigest(),
        "migrated_config_sha256": hashlib.sha256(canonical_config.encode()).hexdigest(),
        "mode": 0o600,
        "kind": "dashboard_storage",
    }

    restored = restore_yaml_backups(tmp_path, [backup])

    assert restored["success"] is True
    assert path.read_text(encoding="utf-8") == original_text



def test_recovery_manifest_accepts_path_scoped_device_action_ids():
    transaction = {
        "backup_ids": ["backup-1"],
        "scope": ["automations.yaml"],
        "mappings": [],
        "items": [{
            "path": "automations.yaml",
            "backup_id": "backup-1",
            "original_sha256": "a" * 64,
            "migrated_sha256": "b" * 64,
            "mode": 0o640,
            "kind": "yaml_file",
            "rollback_references": [
                {
                    "item_id": "device-ref",
                    "field": "[0].actions[0].device_id",
                    "entity_id": "physical-device-id",
                    "target_entity_id": "sdm-device-id",
                    "reference_type": "device_id",
                },
                {
                    "item_id": "entity-ref",
                    "field": "[0].actions[0].entity_id",
                    "entity_id": "physical-entity-registry-id",
                    "target_entity_id": "sdm-entity-registry-id",
                    "reference_type": "entity_registry_id",
                },
            ],
        }],
    }

    assert _validated_yaml_recovery_items(transaction) == transaction["items"]


def test_device_action_ids_migrate_and_roll_back_without_overwriting_edits(tmp_path):
    original_text = (
        "- id: automation_device_action\n"
        "  actions:\n"
        "    - device_id: physical-device-id\n"
        "      domain: cover\n"
        "      entity_id: physical-entity-registry-id\n"
        "      type: open\n"
    )
    device_item = _plan_item(
        "automations.yaml",
        original_text,
        "physical-device-id",
        "sdm-device-id",
    )
    device_item.update({
        "item_id": "device-id-action-reference",
        "field": "[0].actions[0].device_id",
        "reference_type": "device_id",
    })
    entity_item = _plan_item(
        "automations.yaml",
        original_text,
        "physical-entity-registry-id",
        "sdm-entity-registry-id",
    )
    entity_item.update({
        "item_id": "entity-registry-action-reference",
        "field": "[0].actions[0].entity_id",
        "reference_type": "entity_registry_id",
    })

    (tmp_path / "automations.yaml").write_text(original_text, encoding="utf-8")
    prepared = prepare_yaml_file_changes(tmp_path, [device_item, entity_item])
    migrated_text = prepared[0]["migrated_text"]
    assert "device_id: sdm-device-id" in migrated_text
    assert "entity_id: sdm-entity-registry-id" in migrated_text

    # A user edit to another field in the same automation must survive rollback.
    current_text = migrated_text.replace("type: open", "type: close")
    path = tmp_path / "automations.yaml"
    path.write_text(current_text, encoding="utf-8")
    backup = {
        "path": "automations.yaml",
        "original_text": prepared[0]["original_text"],
        "original_sha256": prepared[0]["original_sha256"],
        "migrated_text": migrated_text,
        "migrated_sha256": prepared[0]["migrated_sha256"],
        "mode": prepared[0]["mode"],
        "kind": "yaml_file",
        "rollback_references": [
            {
                "item_id": "device-id-action-reference",
                "field": "[0].actions[0].device_id",
                "entity_id": "physical-device-id",
                "target_entity_id": "sdm-device-id",
                "reference_type": "device_id",
                "root_item_id": "automation_device_action",
            },
            {
                "item_id": "entity-registry-action-reference",
                "field": "[0].actions[0].entity_id",
                "entity_id": "physical-entity-registry-id",
                "target_entity_id": "sdm-entity-registry-id",
                "reference_type": "entity_registry_id",
                "root_item_id": "automation_device_action",
            },
        ],
    }

    result = restore_yaml_backups(tmp_path, [backup], mappings=[])

    assert result["success"] is True
    restored = path.read_text(encoding="utf-8")
    assert "device_id: physical-device-id" in restored
    assert "entity_id: physical-entity-registry-id" in restored
    assert "type: close" in restored
    assert "domain: cover" in restored


def test_yaml_reference_rollback_restores_safe_paths_when_another_reference_conflicts(
    tmp_path,
):
    original_text = """- id: automation_one
  actions:
    - target:
        entity_id: cover.physical_first
    - target:
        entity_id: cover.physical_second
"""
    migrated_text = """- id: automation_one
  actions:
    - target:
        entity_id: cover.sdm_first
    - target:
        entity_id: cover.sdm_second
"""
    current_text = """- id: automation_one
  actions:
    - target:
        entity_id: cover.sdm_first
    - target:
        entity_id: cover.user_edit
"""
    path = tmp_path / "automations.yaml"
    path.write_text(current_text, encoding="utf-8")
    references = [
        {
            "item_id": "yaml-first",
            "field": "[0].actions[0].target.entity_id",
            "entity_id": "cover.physical_first",
            "target_entity_id": "cover.sdm_first",
        },
        {
            "item_id": "yaml-second",
            "field": "[0].actions[1].target.entity_id",
            "entity_id": "cover.physical_second",
            "target_entity_id": "cover.sdm_second",
        },
    ]
    backup = {
        "path": "automations.yaml",
        "original_text": original_text,
        "original_sha256": hashlib.sha256(original_text.encode()).hexdigest(),
        "migrated_text": migrated_text,
        "migrated_sha256": hashlib.sha256(migrated_text.encode()).hexdigest(),
        "mode": 0o640,
        "kind": "yaml_file",
        "rollback_references": references,
    }

    result = restore_yaml_backups(tmp_path, [backup])

    assert result["success"] is False
    assert result["partial"] is True
    assert result["failed_files"][0]["reason"] == "rollback_partial_restore"
    assert path.read_text(encoding="utf-8") == current_text.replace(
        "cover.sdm_first", "cover.physical_first"
    )
    reference_results = result["file_results"][0]["reference_results"]
    assert {item["item_id"]: item["status"] for item in reference_results} == {
        "yaml-first": "restored",
        "yaml-second": "failed",
    }


def test_yaml_reference_rollback_retry_restores_only_remaining_reference(
    tmp_path,
):
    original_text = """- id: automation_one
  actions:
    - target:
        entity_id: cover.physical_first
    - target:
        entity_id: cover.physical_second
"""
    migrated_text = """- id: automation_one
  actions:
    - target:
        entity_id: cover.sdm_first
    - target:
        entity_id: cover.sdm_second
"""
    partial_text = """- id: automation_one
  actions:
    - target:
        entity_id: cover.physical_first
    - target:
        entity_id: cover.user_edit
"""
    retry_text = partial_text.replace("cover.user_edit", "cover.sdm_second")
    path = tmp_path / "automations.yaml"
    path.write_text(partial_text, encoding="utf-8")
    references = [
        {
            "item_id": "yaml-first",
            "field": "[0].actions[0].target.entity_id",
            "entity_id": "cover.physical_first",
            "target_entity_id": "cover.sdm_first",
        },
        {
            "item_id": "yaml-second",
            "field": "[0].actions[1].target.entity_id",
            "entity_id": "cover.physical_second",
            "target_entity_id": "cover.sdm_second",
        },
    ]
    backup = {
        "path": "automations.yaml",
        "original_text": original_text,
        "original_sha256": hashlib.sha256(original_text.encode()).hexdigest(),
        "migrated_text": migrated_text,
        "migrated_sha256": hashlib.sha256(migrated_text.encode()).hexdigest(),
        "mode": 0o640,
        "kind": "yaml_file",
        "rollback_references": references,
    }
    first = restore_yaml_backups(tmp_path, [backup])
    assert first["partial"] is True

    path.write_text(retry_text, encoding="utf-8")
    second = restore_yaml_backups(
        tmp_path, [backup], previous_file_results=first["file_results"]
    )

    assert second["success"] is True
    assert second["partial"] is False
    assert path.read_text(encoding="utf-8") == original_text
    reference_results = second["file_results"][0]["reference_results"]
    assert {item["item_id"]: item["status"] for item in reference_results} == {
        "yaml-first": "already_restored",
        "yaml-second": "restored",
    }


def test_group_member_rollback_preserves_addition_after_deduplicated_target():
    from custom_components.smart_device_manager.core.migration_execution import (
        _merge_group_members_rollback,
    )

    original = ["cover.physical", "cover.sdm"]
    migrated = ["cover.sdm"]
    current = ["cover.sdm", "light.new"]

    assert _merge_group_members_rollback(original, migrated, current) == [
        "cover.physical", "cover.sdm", "light.new"
    ]


def test_group_member_rollback_restores_preexisting_duplicate_target():
    from custom_components.smart_device_manager.core.migration_execution import (
        _merge_group_members_rollback,
    )

    original = ["cover.physical", "cover.sdm"]
    migrated = ["cover.sdm"]

    assert _merge_group_members_rollback(original, migrated, migrated) == original


def test_storage_dashboard_rollback_blocks_manual_edit_to_same_entity_reference():
    from custom_components.smart_device_manager.core.migration_execution import (
        MigrationFileError,
        _merge_dashboard_storage_config,
    )

    original = {"views": [{"cards": [{"type": "tile", "entity": "cover.physical"}]}]}
    migrated = {"views": [{"cards": [{"type": "tile", "entity": "cover.sdm"}]}]}
    current = {"views": [{"cards": [{
        "type": "tile",
        "entity": "cover.manual",
        "name": "Card aangepast",
    }]}]}
    references = [{
        "location": "views[0].cards[0].entity",
        "entity_id": "cover.physical",
        "target_entity_id": "cover.sdm",
    }]

    migrated_hash = hashlib.sha256(
        json.dumps(migrated, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    ).hexdigest()
    with pytest.raises(MigrationFileError, match="rollback_conflict_file_changed"):
        _merge_dashboard_storage_config(original, current, references, migrated_hash)


def test_storage_dashboard_rollback_reports_conflict_without_overwriting_user_edit(tmp_path):
    migrated_config = {"views": [{"title": "Rolluiken", "cards": [
        {"type": "tile", "entity": "cover.sdm_rolluik"}
    ]}]}
    manually_changed_config = {"views": [{"title": "Handmatige wijziging", "cards": [
        {"type": "tile", "entity": "cover.manual"}
    ]}]}
    original_envelope = {"version": 1, "data": {"config": {"views": []}}}
    migrated_envelope = {"version": 1, "data": {"config": migrated_config}}
    original_text = json.dumps(original_envelope, separators=(",", ":"))
    migrated_text = json.dumps(migrated_envelope, separators=(",", ":"))
    path = tmp_path / ".storage" / "lovelace.dashboard_test"
    path.parent.mkdir()
    path.write_text(
        json.dumps({"version": 1, "data": {"config": manually_changed_config}}, indent=2),
        encoding="utf-8",
    )
    canonical_config = json.dumps(
        migrated_config, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    backup = {
        "path": ".storage/lovelace.dashboard_test",
        "original_text": original_text,
        "original_sha256": hashlib.sha256(original_text.encode()).hexdigest(),
        "migrated_sha256": hashlib.sha256(migrated_text.encode()).hexdigest(),
        "migrated_config_sha256": hashlib.sha256(canonical_config.encode()).hexdigest(),
        "mode": 0o600,
        "kind": "dashboard_storage",
    }

    result = restore_yaml_backups(tmp_path, [backup])
    assert result["success"] is False
    assert result["failed_files"][0]["reason"] == "rollback_conflict_file_changed"
    assert "cover.manual" in path.read_text(encoding="utf-8")



def test_apply_prepared_yaml_changes_logs_each_file(tmp_path, caplog):
    first = 'entity_id: "light.old_one"\n'
    second = 'entity_id: "light.old_two"\n'
    (tmp_path / "first.yaml").write_text(first, encoding="utf-8")
    (tmp_path / "second.yaml").write_text(second, encoding="utf-8")
    prepared = prepare_yaml_file_changes(
        tmp_path,
        [
            _plan_item("first.yaml", first, "light.old_one", '"light.sdm_one"'),
            _plan_item("second.yaml", second, "light.old_two", '"light.sdm_two"'),
        ],
    )
    caplog.set_level(logging.INFO, logger=migration_files.__name__)

    apply_prepared_yaml_changes(tmp_path, prepared)

    messages = [record.getMessage() for record in caplog.records]
    for path in ("first.yaml", "second.yaml"):
        assert any(
            f"SDM migration file replacement started: path={path}" in message
            for message in messages
        )
        assert any(
            f"SDM migration file replacement completed: path={path}" in message
            for message in messages
        )


def test_apply_and_rollback_restore_exact_original_bytes(tmp_path):
    original = 'entity_id: "light.old_lamp"\nname: Keuken\n'
    path = tmp_path / "automations.yaml"
    path.write_text(original, encoding="utf-8")
    os.chmod(path, 0o640)

    prepared = prepare_yaml_file_changes(
        tmp_path,
        [_plan_item("automations.yaml", original, "light.old_lamp", '"light.sdm_lamp"')],
    )

    assert path.read_text(encoding="utf-8") == original
    assert prepared[0]["original_text"] == original
    assert prepared[0]["mode"] == 0o640

    applied = apply_prepared_yaml_changes(tmp_path, prepared)
    migrated = 'entity_id: "light.sdm_lamp"\nname: Keuken\n'
    assert applied == {"success": True, "written_files": ["automations.yaml"]}
    assert path.read_text(encoding="utf-8") == migrated

    restored = restore_yaml_backups(
        tmp_path,
        [{
            "path": "automations.yaml",
            "original_text": prepared[0]["original_text"],
            "original_sha256": prepared[0]["original_sha256"],
            "migrated_sha256": prepared[0]["migrated_sha256"],
            "mode": prepared[0]["mode"],
        }],
    )
    assert restored["success"] is True
    assert restored["restored_files"] == ["automations.yaml"]
    assert path.read_text(encoding="utf-8") == original
    assert path.stat().st_mode & 0o777 == 0o640


def test_preflight_rejects_changed_file_before_writing_any_file(tmp_path):
    first = tmp_path / "a.yaml"
    second = tmp_path / "b.yaml"
    first.write_text("entity_id: light.old_a\n", encoding="utf-8")
    second.write_text("entity_id: light.old_b\n", encoding="utf-8")
    prepared = prepare_yaml_file_changes(
        tmp_path,
        [
            _plan_item("a.yaml", first.read_text(), "light.old_a", "light.sdm_a"),
            _plan_item("b.yaml", second.read_text(), "light.old_b", "light.sdm_b"),
        ],
    )
    second.write_text("manual edit\n", encoding="utf-8")

    with pytest.raises(MigrationFileError, match="file_changed_after_backup"):
        apply_prepared_yaml_changes(tmp_path, prepared)

    assert first.read_text(encoding="utf-8") == "entity_id: light.old_a\n"
    assert second.read_text(encoding="utf-8") == "manual edit\n"


def test_rollback_reports_later_manual_edits_without_overwriting_them(tmp_path):
    path = tmp_path / "automations.yaml"
    original = "entity_id: light.old_lamp\n"
    path.write_text(original, encoding="utf-8")
    prepared = prepare_yaml_file_changes(
        tmp_path,
        [_plan_item("automations.yaml", original, "light.old_lamp", "light.sdm_lamp")],
    )
    apply_prepared_yaml_changes(tmp_path, prepared)
    path.write_text("entity_id: light.manual_change\n", encoding="utf-8")

    result = restore_yaml_backups(
        tmp_path,
        [{
            "path": "automations.yaml",
            "original_text": prepared[0]["original_text"],
            "original_sha256": prepared[0]["original_sha256"],
            "migrated_sha256": prepared[0]["migrated_sha256"],
            "mode": prepared[0]["mode"],
        }],
    )

    assert result["success"] is False
    assert result["failed_files"][0]["path"] == "automations.yaml"
    assert result["failed_files"][0]["reason"] == "rollback_automation_reference_scope_unavailable"
    assert path.read_text(encoding="utf-8") == "entity_id: light.manual_change\n"
    assert path.read_text(encoding="utf-8") == "entity_id: light.manual_change\n"



def test_rollback_restores_safe_files_when_another_file_conflicts(tmp_path):
    first = tmp_path / "a.yaml"
    second = tmp_path / "b.yaml"
    first.write_text("entity_id: light.old_a\n", encoding="utf-8")
    second.write_text("entity_id: light.old_b\n", encoding="utf-8")
    prepared = prepare_yaml_file_changes(
        tmp_path,
        [
            _plan_item("a.yaml", first.read_text(), "light.old_a", "light.sdm_a"),
            _plan_item("b.yaml", second.read_text(), "light.old_b", "light.sdm_b"),
        ],
    )
    apply_prepared_yaml_changes(tmp_path, prepared)
    second.write_text("manual edit\n", encoding="utf-8")

    backups = [
        {
            "path": item["path"],
            "original_text": item["original_text"],
            "original_sha256": item["original_sha256"],
            "migrated_sha256": item["migrated_sha256"],
            "mode": item["mode"],
        }
        for item in prepared
    ]
    result = restore_yaml_backups(tmp_path, backups)

    assert result["success"] is False
    assert result["partial"] is True
    assert result["restored_files"] == ["a.yaml"]
    assert result["failed_files"][0]["path"] == "b.yaml"
    assert result["failed_files"][0]["reason"] == "rollback_conflict_file_changed"
    assert first.read_text(encoding="utf-8") == "entity_id: light.old_a\n"
    assert second.read_text(encoding="utf-8") == "manual edit\n"



def test_rollback_is_idempotent_for_files_already_original(tmp_path):
    path = tmp_path / "automations.yaml"
    original = "entity_id: light.old_lamp\n"
    path.write_text(original, encoding="utf-8")
    prepared = prepare_yaml_file_changes(
        tmp_path,
        [_plan_item("automations.yaml", original, "light.old_lamp", "light.sdm_lamp")],
    )

    result = restore_yaml_backups(
        tmp_path,
        [{
            "path": "automations.yaml",
            "original_text": prepared[0]["original_text"],
            "original_sha256": prepared[0]["original_sha256"],
            "migrated_sha256": prepared[0]["migrated_sha256"],
            "mode": prepared[0]["mode"],
        }],
    )
    assert result["success"] is True
    assert result["restored_files"] == []
    assert result["already_original"] == ["automations.yaml"]


@pytest.mark.parametrize("relative_path", ["../outside.yaml", "/etc/passwd", "a/../../outside.yaml"])
def test_rejects_paths_outside_config_directory(tmp_path, relative_path):
    with pytest.raises(MigrationFileError):
        prepare_yaml_file_changes(
            tmp_path,
            [{
                "path": relative_path,
                "status": "ready",
                "start_index": 0,
                "end_index": 1,
                "entity_id": "x",
                "replacement": "y",
            }],
        )


def test_rejects_hardlinked_yaml_file(tmp_path):
    target = tmp_path / "target.yaml"
    target.write_text("entity_id: light.old_lamp\n", encoding="utf-8")
    alias = tmp_path / "hardlink.yaml"
    try:
        os.link(target, alias)
    except (OSError, NotImplementedError):
        pytest.skip("Hard links are unavailable on this filesystem")

    with pytest.raises(MigrationFileError, match="hardlink_file_excluded"):
        prepare_yaml_file_changes(
            tmp_path,
            [_plan_item("hardlink.yaml", target.read_text(), "light.old_lamp", "light.sdm_lamp")],
        )


def test_rejects_symlinked_yaml_file(tmp_path):
    target = tmp_path / "target.yaml"
    target.write_text("entity_id: light.old_lamp\n", encoding="utf-8")
    link = tmp_path / "linked.yaml"
    link.symlink_to(target)

    with pytest.raises(MigrationFileError, match="symlink_path_excluded"):
        prepare_yaml_file_changes(
            tmp_path,
            [_plan_item("linked.yaml", target.read_text(), "light.old_lamp", "light.sdm_lamp")],
        )


def test_rejects_overlapping_or_stale_source_spans(tmp_path):
    content = "entity_id: light.old_lamp\n"
    (tmp_path / "automations.yaml").write_text(content, encoding="utf-8")
    item = _plan_item("automations.yaml", content, "light.old_lamp", "light.sdm_lamp")
    overlap = {**item, "start_index": item["start_index"] + 1}

    with pytest.raises(MigrationFileError, match="stale_or_overlapping_source_span"):
        prepare_yaml_file_changes(tmp_path, [item, overlap])


def test_revalidates_reference_when_file_changes_after_inventory(tmp_path):
    original = "entity_id: light.old_lamp\n"
    path = tmp_path / "automations.yaml"
    path.write_text(original, encoding="utf-8")
    item = _plan_item(
        "automations.yaml", original, "light.old_lamp", "light.sdm_lamp"
    )

    # Simulate a user edit after the inventory was built but before apply.
    path.write_text("entity_id: light.new_lamp\n", encoding="utf-8")

    with pytest.raises(MigrationFileError, match="stale_or_overlapping_source_span"):
        prepare_yaml_file_changes(tmp_path, [item])


async def test_preexisting_sdm_device_reference_is_saved_for_rollback_choice(hass):
    from pathlib import Path

    from custom_components.smart_device_manager.core.migration_execution import (
        async_apply_yaml_migration,
        async_rollback_yaml_migration,
    )
    from custom_components.smart_device_manager.core.storage import SDMStorage

    path = Path(hass.config.config_dir) / "sdm_preexisting_device_target.yaml"
    original = (
        "- id: existing_sdm_target\n"
        "  actions:\n"
        "    - device_id: physical-device-new\n"
        "      domain: cover\n"
        "      type: set_position\n"
        "    - device_id: sdm-device-existing\n"
        "      domain: cover\n"
        "      type: open\n"
    )
    path.write_text(original, encoding="utf-8")
    source = "physical-device-new"
    start = original.index(source)
    item = {
        "path": path.name,
        "line": 3,
        "field": "[0].actions[0].device_id",
        "entity_id": source,
        "target_entity_id": "sdm-device-new",
        "replacement": "sdm-device-new",
        "reference_type": "device_id",
        "start_index": start,
        "end_index": start + len(source),
        "status": "ready",
    }
    plan = {
        "status": "ready_for_review",
        "scan_complete": True,
        "blocked": 0,
        "unresolved_dynamic_references": 0,
        "scan_errors": 0,
        "ready": 1,
        "writes_performed": 0,
        "items": [item],
        "preexisting_sdm_device_references": [{
            "path": path.name,
            "line": 6,
            "field": "[0].actions[1].device_id",
            "device_id": "sdm-device-existing",
            "restore_device_id": "physical-device-existing",
            "reference_type": "device_id",
            "status": "already_sdm_target",
        }],
    }
    storage = SDMStorage(hass)
    await storage.async_load()

    try:
        transaction = await async_apply_yaml_migration(hass, storage, plan)
        persisted = storage.get_recovery_transaction(transaction["id"])
        assert persisted["metadata"]["preexisting_sdm_reference_count"] == 1
        reference_keys = persisted["metadata"]["rollback_reference_keys"]
        assert {
            "reference_type": "device_id",
            "source_id": "physical-device-new",
            "target_id": "sdm-device-new",
        } in reference_keys
        assert {
            "reference_type": "device_id",
            "source_id": "physical-device-existing",
            "target_id": "sdm-device-existing",
        } in reference_keys
        manifest = persisted["items"][0]["preexisting_sdm_references"]
        assert len(manifest) == 1
        assert manifest[0]["reference_type"] == "device_id"
        assert manifest[0]["restore_entity_id"] == "physical-device-existing"

        restored = await async_rollback_yaml_migration(
            hass, storage, transaction["id"],
            restore_preexisting_sdm_references=True,
        )
        assert restored["status"] == "rolled_back"
        current = path.read_text(encoding="utf-8")
        assert "device_id: physical-device-existing" in current
        assert "device_id: sdm-device-existing" not in current
    finally:
        path.unlink(missing_ok=True)


async def test_storage_backed_migration_can_be_rolled_back(hass):
    from pathlib import Path

    from custom_components.smart_device_manager.core.migration_execution import (
        async_apply_yaml_migration,
        async_rollback_yaml_migration,
    )
    from custom_components.smart_device_manager.core.storage import SDMStorage

    path = Path(hass.config.config_dir) / "sdm_migration_recovery_test.yaml"
    original = 'entity_id: "light.old_lamp"\n'
    path.write_text(original, encoding="utf-8")
    start = original.index('"light.old_lamp"')
    plan = {
        "status": "ready_for_review",
        "scan_complete": True,
        "blocked": 0,
        "unresolved_dynamic_references": 0,
        "unresolved_template_fields": 0,
        "scan_errors": 0,
        "ready": 1,
        "writes_performed": 0,
        "items": [{
            "path": path.name,
            "line": 1,
            "field": "action.entity_id",
            "entity_id": "light.old_lamp",
            "target_entity_id": "light.sdm_lamp",
            "replacement": '"light.sdm_lamp"',
            "start_index": start,
            "end_index": start + len('"light.old_lamp"'),
            "status": "ready",
        }],
    }
    storage = SDMStorage(hass)
    await storage.async_load()

    try:
        transaction = await async_apply_yaml_migration(hass, storage, plan)
        assert transaction["status"] == "verified"
        assert path.read_text(encoding="utf-8") == 'entity_id: "light.sdm_lamp"\n'
        assert len(transaction["backup_ids"]) == 1
        rollback_references = transaction["items"][0]["rollback_references"]
        assert len(rollback_references) == 1
        assert rollback_references[0]["item_id"]
        assert len(rollback_references[0]["item_id"]) == 24
        assert rollback_references[0]["field"] == "action.entity_id"
        assert rollback_references[0]["path"] == "entity_id"

        # A fresh Store instance represents an HA restart after a completed
        # migration. The verified transaction and its backups must still be
        # available for a later manual rollback.
        reloaded = SDMStorage(hass)
        await reloaded.async_load()
        persisted = reloaded.get_recovery_transaction(transaction["id"])
        assert persisted is not None
        assert persisted["status"] == "verified"
        assert reloaded.get_recovery_backup(transaction["backup_ids"][0])[
            "integrity_valid"
        ] is True

        await reloaded.async_set_recovery_artifact_retention_choice(
            transaction["id"], False
        )
        restored = await async_rollback_yaml_migration(
            hass, reloaded, transaction["id"], keep_recovery_files=False
        )
        assert restored["status"] == "rolled_back"
        assert restored["rollback_verification"]["success"] is True
        assert path.read_text(encoding="utf-8") == original
        # A second click after verified cleanup must be a no-op. The historical
        # manifest still references backup IDs, but backup_ids has been cleared.
        cleaned = reloaded.get_recovery_transaction(transaction["id"])
        assert cleaned["metadata"]["recovery_artifacts_deleted"] is True
        assert cleaned["backup_ids"] == []
        repeated = await async_rollback_yaml_migration(
            hass, reloaded, transaction["id"]
        )
        assert repeated["status"] == "rolled_back"
        assert path.read_text(encoding="utf-8") == original
    finally:
        path.unlink(missing_ok=True)


async def test_selected_yaml_reference_is_the_only_migrated_and_rolled_back_item(hass):
    from pathlib import Path

    from custom_components.smart_device_manager.core.migration import (
        select_yaml_migration_references,
    )
    from custom_components.smart_device_manager.core.migration_execution import (
        async_apply_yaml_migration,
        async_rollback_yaml_migration,
    )
    from custom_components.smart_device_manager.core.storage import SDMStorage

    path = Path(hass.config.config_dir) / "sdm_selected_reference_test.yaml"
    original = "first: light.old_lamp\nsecond: light.old_lamp\n"
    path.write_text(original, encoding="utf-8")
    first = _plan_item(path.name, original, "light.old_lamp", "light.sdm_lamp")
    first["target_entity_id"] = "light.sdm_lamp"
    first["item_id"] = "reference-first"
    first_end = original.index("light.old_lamp") + len("light.old_lamp")
    second_start = original.index("light.old_lamp", first_end)
    second = {
        **first,
        "field": "second.entity_id",
        "start_index": second_start,
        "end_index": second_start + len("light.old_lamp"),
        "item_id": "reference-second",
    }
    plan = {
        "status": "ready_for_review",
        "scan_complete": True,
        "blocked": 0,
        "unresolved_dynamic_references": 0,
        "scan_errors": 0,
        "ready": 2,
        "writes_performed": 0,
        "items": [first, second],
    }
    selected_plan = select_yaml_migration_references(plan, ["reference-first"])
    storage = SDMStorage(hass)
    await storage.async_load()

    try:
        transaction = await async_apply_yaml_migration(hass, storage, selected_plan)
        migrated = "first: light.sdm_lamp\nsecond: light.old_lamp\n"
        assert path.read_text(encoding="utf-8") == migrated
        persisted = storage.get_recovery_transaction(transaction["id"])
        decisions = persisted["metadata"]["yaml_reference_decisions"]
        assert [(item["item_id"], item["decision"]) for item in decisions] == [
            ("reference-first", "selected"),
            ("reference-second", "skipped"),
        ]

        restored = await async_rollback_yaml_migration(
            hass, storage, transaction["id"]
        )
        assert restored["status"] == "rolled_back"
        assert path.read_text(encoding="utf-8") == original
    finally:
        path.unlink(missing_ok=True)


async def test_partial_migration_can_be_recovered_after_restart_safe_state(hass, monkeypatch):
    from pathlib import Path

    from custom_components.smart_device_manager.core import migration_execution
    from custom_components.smart_device_manager.core.migration_execution import (
        async_apply_yaml_migration,
        async_rollback_yaml_migration,
    )
    from custom_components.smart_device_manager.core.storage import SDMStorage

    first = Path(hass.config.config_dir) / "sdm_partial_first.yaml"
    second = Path(hass.config.config_dir) / "sdm_partial_second.yaml"
    originals = {
        first.name: "entity_id: light.old_first\n",
        second.name: "entity_id: light.old_second\n",
    }
    for path in (first, second):
        path.write_text(originals[path.name], encoding="utf-8")

    items = []
    for path, old, new in (
        (first, "light.old_first", "light.sdm_first"),
        (second, "light.old_second", "light.sdm_second"),
    ):
        text = originals[path.name]
        start = text.index(old)
        items.append({
            "path": path.name,
            "line": 1,
            "field": "action.entity_id",
            "entity_id": old,
            "target_entity_id": new,
            "replacement": new,
            "start_index": start,
            "end_index": start + len(old),
            "status": "ready",
        })

    plan = {
        "status": "ready_for_review",
        "scan_complete": True,
        "blocked": 0,
        "unresolved_dynamic_references": 0,
        "unresolved_template_fields": 0,
        "scan_errors": 0,
        "ready": 2,
        "writes_performed": 0,
        "items": items,
    }
    storage = SDMStorage(hass)
    await storage.async_load()
    real_apply = migration_execution.apply_prepared_yaml_changes

    def write_first_then_fail(config_dir, prepared):
        real_apply(config_dir, prepared[:1])
        raise OSError("simulated power loss during multi-file migration")

    monkeypatch.setattr(
        migration_execution, "apply_prepared_yaml_changes", write_first_then_fail
    )

    def interrupted_rollback(*args, **kwargs):
        raise OSError("simulated process interruption during rollback")

    monkeypatch.setattr(
        migration_execution,
        "_async_rollback_yaml_migration_locked",
        interrupted_rollback,
    )
    try:
        with pytest.raises(OSError, match="simulated power loss"):
            await async_apply_yaml_migration(hass, storage, plan)

        transaction = storage.list_recovery_transactions()[0]
        assert transaction["status"] == "rollback_pending"

        # A fresh storage instance represents recovery after an HA restart.
        reloaded = SDMStorage(hass)
        await reloaded.async_load()
        pending = reloaded.get_recovery_transaction(transaction["id"])
        assert pending["status"] == "rollback_pending"

        # Resume recovery after the simulated interruption has ended.
        monkeypatch.undo()
        restored = await async_rollback_yaml_migration(
            hass, reloaded, transaction["id"]
        )
        assert restored["status"] == "rolled_back"
        assert first.read_text(encoding="utf-8") == originals[first.name]
        assert second.read_text(encoding="utf-8") == originals[second.name]
        assert restored["rollback_verification"]["already_original"] == [second.name]
    finally:
        first.unlink(missing_ok=True)
        second.unlink(missing_ok=True)


async def test_concurrent_migration_requests_are_serialized(hass):
    import asyncio
    from pathlib import Path

    from custom_components.smart_device_manager.core.migration_execution import (
        async_apply_yaml_migration,
        MigrationFileError,
    )
    from custom_components.smart_device_manager.core.storage import SDMStorage

    path = Path(hass.config.config_dir) / "sdm_concurrent_migration_test.yaml"
    original = "entity_id: light.old_lamp\n"
    path.write_text(original, encoding="utf-8")
    start = original.index("light.old_lamp")
    plan = {
        "status": "ready_for_review",
        "scan_complete": True,
        "blocked": 0,
        "unresolved_dynamic_references": 0,
        "unresolved_template_fields": 0,
        "scan_errors": 0,
        "ready": 1,
        "writes_performed": 0,
        "items": [{
            "path": path.name,
            "line": 1,
            "field": "action.entity_id",
            "entity_id": "light.old_lamp",
            "target_entity_id": "light.sdm_lamp",
            "replacement": "light.sdm_lamp",
            "start_index": start,
            "end_index": start + len("light.old_lamp"),
            "status": "ready",
        }],
    }
    storage = SDMStorage(hass)
    await storage.async_load()

    try:
        results = await asyncio.gather(
            async_apply_yaml_migration(hass, storage, plan),
            async_apply_yaml_migration(hass, storage, plan),
            return_exceptions=True,
        )

        successes = [item for item in results if isinstance(item, dict)]
        failures = [item for item in results if isinstance(item, Exception)]
        assert len(successes) == 1
        assert len(failures) == 1
        assert isinstance(failures[0], MigrationFileError)
        assert path.read_text(encoding="utf-8") == "entity_id: light.sdm_lamp\n"
        transactions = storage.list_recovery_transactions()
        assert len(transactions) == 1
        assert transactions[0]["status"] == "verified"
    finally:
        path.unlink(missing_ok=True)


async def test_rollback_uses_validated_manifest_mode_not_backup_metadata(hass):
    from pathlib import Path

    from custom_components.smart_device_manager.core.migration_execution import (
        async_apply_yaml_migration,
        async_rollback_yaml_migration,
    )
    from custom_components.smart_device_manager.core.storage import SDMStorage

    path = Path(hass.config.config_dir) / "sdm_manifest_mode_test.yaml"
    original = "entity_id: light.old_lamp\n"
    path.write_text(original, encoding="utf-8")
    start = original.index("light.old_lamp")
    plan = {
        "status": "ready_for_review",
        "scan_complete": True,
        "blocked": 0,
        "unresolved_dynamic_references": 0,
        "unresolved_template_fields": 0,
        "scan_errors": 0,
        "ready": 1,
        "writes_performed": 0,
        "items": [{
            "path": path.name,
            "line": 1,
            "field": "action.entity_id",
            "entity_id": "light.old_lamp",
            "target_entity_id": "light.sdm_lamp",
            "replacement": "light.sdm_lamp",
            "start_index": start,
            "end_index": start + len("light.old_lamp"),
            "status": "ready",
        }],
    }
    storage = SDMStorage(hass)
    await storage.async_load()

    try:
        transaction = await async_apply_yaml_migration(hass, storage, plan)
        backup_id = transaction["backup_ids"][0]
        storage.data["migration_recovery"]["backups"][backup_id]["metadata"]["mode"] = "corrupt"

        restored = await async_rollback_yaml_migration(hass, storage, transaction["id"])
        assert restored["status"] == "rolled_back"
        assert path.read_text(encoding="utf-8") == original
    finally:
        path.unlink(missing_ok=True)


async def test_rollback_rejects_corrupt_persisted_manifest_without_writing(hass):
    from pathlib import Path

    from custom_components.smart_device_manager.core.migration_execution import (
        MigrationFileError,
        async_apply_yaml_migration,
        async_rollback_yaml_migration,
    )
    from custom_components.smart_device_manager.core.storage import SDMStorage

    path = Path(hass.config.config_dir) / "sdm_corrupt_manifest_test.yaml"
    original = "entity_id: light.old_lamp\n"
    path.write_text(original, encoding="utf-8")
    start = original.index("light.old_lamp")
    plan = {
        "status": "ready_for_review",
        "scan_complete": True,
        "blocked": 0,
        "unresolved_dynamic_references": 0,
        "unresolved_template_fields": 0,
        "scan_errors": 0,
        "ready": 1,
        "writes_performed": 0,
        "items": [{
            "path": path.name,
            "line": 1,
            "field": "action.entity_id",
            "entity_id": "light.old_lamp",
            "target_entity_id": "light.sdm_lamp",
            "replacement": "light.sdm_lamp",
            "start_index": start,
            "end_index": start + len("light.old_lamp"),
            "status": "ready",
        }],
    }
    storage = SDMStorage(hass)
    await storage.async_load()

    try:
        transaction = await async_apply_yaml_migration(hass, storage, plan)
        storage.data["migration_recovery"]["transactions"][transaction["id"]]["items"][0]["mode"] = "invalid"

        with pytest.raises(MigrationFileError, match="transaction_manifest_invalid"):
            await async_rollback_yaml_migration(hass, storage, transaction["id"])

        assert storage.get_recovery_transaction(transaction["id"])["status"] == "verified"
        assert path.read_text(encoding="utf-8") == "entity_id: light.sdm_lamp\n"

        # A malformed scope must also be rejected as a controlled recovery error.
        storage.data["migration_recovery"]["transactions"][transaction["id"]]["items"][0]["mode"] = 0o644
        storage.data["migration_recovery"]["transactions"][transaction["id"]]["scope"] = [{}]
        with pytest.raises(MigrationFileError, match="transaction_manifest_invalid"):
            await async_rollback_yaml_migration(hass, storage, transaction["id"])
        assert path.read_text(encoding="utf-8") == "entity_id: light.sdm_lamp\n"
    finally:
        path.unlink(missing_ok=True)





async def test_cancelled_executor_migration_waits_then_rolls_back(hass, monkeypatch):
    import threading
    from pathlib import Path

    from custom_components.smart_device_manager.core import migration_execution
    from custom_components.smart_device_manager.core.migration_execution import (
        async_apply_yaml_migration,
    )
    from custom_components.smart_device_manager.core.storage import SDMStorage

    path = Path(hass.config.config_dir) / "sdm_cancelled_executor_migration.yaml"
    original = "entity_id: light.physical_lamp\n"
    path.write_text(original, encoding="utf-8")
    started = threading.Event()
    release = threading.Event()
    real_apply = migration_execution.apply_prepared_yaml_changes

    def blocked_apply(config_dir, prepared):
        started.set()
        if not release.wait(timeout=5):
            raise TimeoutError("test migration release timed out")
        return real_apply(config_dir, prepared)

    monkeypatch.setattr(
        migration_execution, "apply_prepared_yaml_changes", blocked_apply
    )
    storage = SDMStorage(hass)
    await storage.async_load()
    start = original.index("light.physical_lamp")
    plan = {
        "status": "ready_for_review",
        "scan_complete": True,
        "blocked": 0,
        "unresolved_dynamic_references": 0,
        "unresolved_template_fields": 0,
        "scan_errors": 0,
        "ready": 1,
        "writes_performed": 0,
        "items": [{
            "path": path.name,
            "line": 1,
            "field": "action.entity_id",
            "entity_id": "light.physical_lamp",
            "target_entity_id": "light.sdm_lamp",
            "replacement": "light.sdm_lamp",
            "start_index": start,
            "end_index": start + len("light.physical_lamp"),
            "status": "ready",
        }],
    }

    try:
        task = asyncio.create_task(async_apply_yaml_migration(hass, storage, plan))
        assert await hass.async_add_executor_job(started.wait, 2)
        task.cancel()
        await asyncio.sleep(0)
        assert not task.done()

        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task

        transactions = storage.list_recovery_transactions()
        assert len(transactions) == 1
        assert transactions[0]["status"] == "rolled_back"
        assert path.read_text(encoding="utf-8") == original
        assert transactions[0]["rollback_verification"]["success"] is True
    finally:
        release.set()
        path.unlink(missing_ok=True)


async def test_partial_write_failure_attempts_automatic_rollback(hass, monkeypatch):
    from pathlib import Path

    from custom_components.smart_device_manager.core import migration_execution
    from custom_components.smart_device_manager.core.migration_execution import (
        async_apply_yaml_migration,
    )
    from custom_components.smart_device_manager.core.storage import SDMStorage

    first = Path(hass.config.config_dir) / "sdm_auto_rollback_first.yaml"
    second = Path(hass.config.config_dir) / "sdm_auto_rollback_second.yaml"
    originals = {
        first.name: "entity_id: light.old_first\n",
        second.name: "entity_id: light.old_second\n",
    }
    for path in (first, second):
        path.write_text(originals[path.name], encoding="utf-8")

    items = []
    for path, old, new in (
        (first, "light.old_first", "light.sdm_first"),
        (second, "light.old_second", "light.sdm_second"),
    ):
        source = originals[path.name]
        start = source.index(old)
        items.append({
            "path": path.name,
            "line": 1,
            "field": "action.entity_id",
            "entity_id": old,
            "target_entity_id": new,
            "replacement": new,
            "start_index": start,
            "end_index": start + len(old),
            "status": "ready",
        })

    plan = {
        "status": "ready_for_review",
        "scan_complete": True,
        "blocked": 0,
        "unresolved_dynamic_references": 0,
        "unresolved_template_fields": 0,
        "scan_errors": 0,
        "ready": 2,
        "writes_performed": 0,
        "items": items,
    }
    storage = SDMStorage(hass)
    await storage.async_load()
    real_replace = migration_files._atomic_replace
    real_rollback = migration_execution._async_rollback_yaml_migration_locked
    calls = 0

    def fail_second_replace(path, data, mode, expected_hash):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("simulated second-file write failure")
        return real_replace(path, data, mode, expected_hash)

    async def assert_rollback_marker(_hass, passed_storage, transaction_id):
        assert passed_storage.rollback_in_progress[transaction_id] == 1
        return await real_rollback(_hass, passed_storage, transaction_id)

    monkeypatch.setattr(migration_files, "_atomic_replace", fail_second_replace)
    monkeypatch.setattr(
        migration_execution,
        "_async_rollback_yaml_migration_locked",
        assert_rollback_marker,
    )
    try:
        with pytest.raises(OSError, match="simulated second-file write failure"):
            await async_apply_yaml_migration(hass, storage, plan)

        transaction = storage.list_recovery_transactions()[0]
        assert transaction["status"] == "rolled_back"
        assert transaction["rollback_verification"]["success"] is True
        assert first.read_text(encoding="utf-8") == originals[first.name]
        assert second.read_text(encoding="utf-8") == originals[second.name]
        assert calls == 3  # two apply attempts, then one restore
    finally:
        first.unlink(missing_ok=True)
        second.unlink(missing_ok=True)



async def test_unrelated_template_inventory_does_not_block_safe_static_apply(hass):
    from pathlib import Path

    from custom_components.smart_device_manager.core.migration_execution import (
        async_apply_yaml_migration,
        async_rollback_yaml_migration,
    )
    from custom_components.smart_device_manager.core.storage import SDMStorage

    path = Path(hass.config.config_dir) / "sdm_unrelated_template_test.yaml"
    original = "entity_id: light.old_lamp\n"
    path.write_text(original, encoding="utf-8")
    start = original.index("light.old_lamp")
    plan = {
        "status": "ready_for_review",
        "scan_complete": True,
        "blocked": 0,
        "unresolved_dynamic_references": 0,
        "unresolved_template_fields": 121,
        "scan_errors": 0,
        "ready": 1,
        "writes_performed": 0,
        "items": [{
            "path": path.name,
            "line": 1,
            "field": "action.entity_id",
            "entity_id": "light.old_lamp",
            "target_entity_id": "light.sdm_lamp",
            "replacement": "light.sdm_lamp",
            "start_index": start,
            "end_index": start + len("light.old_lamp"),
            "status": "ready",
        }],
    }
    storage = SDMStorage(hass)
    await storage.async_load()

    try:
        transaction = await async_apply_yaml_migration(hass, storage, plan)
        assert transaction["status"] == "verified"
        assert path.read_text(encoding="utf-8") == "entity_id: light.sdm_lamp\n"

        restored = await async_rollback_yaml_migration(hass, storage, transaction["id"])
        assert restored["status"] == "rolled_back"
        assert path.read_text(encoding="utf-8") == original
    finally:
        path.unlink(missing_ok=True)


async def test_sequential_device_transactions_allow_independent_rollback(hass):
    """Independent entity migrations in one file can be rolled back in any order."""
    from pathlib import Path

    from custom_components.smart_device_manager.core.migration_execution import (
        async_apply_yaml_migration,
        async_rollback_yaml_migration,
    )
    from custom_components.smart_device_manager.core.storage import SDMStorage

    path = Path(hass.config.config_dir) / "sdm_transaction_order_test.yaml"
    original = (
        "first: light.physical_one\n"
        "second: light.physical_two\n"
    )
    path.write_text(original, encoding="utf-8")
    storage = SDMStorage(hass)
    await storage.async_load()

    def plan_for(content: str, source: str, target: str, logical_id: str) -> dict:
        item = _plan_item(path.name, content, source, target)
        item["target_entity_id"] = target
        return {
            "status": "ready_for_review",
            "scan_complete": True,
            "blocked": 0,
            "unresolved_dynamic_references": 0,
            "scan_errors": 0,
            "ready": 1,
            "writes_performed": 0,
            "logical_device_id": logical_id,
            "logical_device_name": logical_id,
            "items": [item],
        }

    try:
        first = await async_apply_yaml_migration(
            hass,
            storage,
            plan_for(original, "light.physical_one", "light.sdm_one", "device-one"),
        )
        after_first = path.read_text(encoding="utf-8")
        second = await async_apply_yaml_migration(
            hass,
            storage,
            plan_for(after_first, "light.physical_two", "light.sdm_two", "device-two"),
        )
        after_second = path.read_text(encoding="utf-8")

        assert "light.sdm_one" in after_second
        assert "light.sdm_two" in after_second

        rolled_back_first = await async_rollback_yaml_migration(
            hass, storage, first["id"]
        )
        assert rolled_back_first["status"] == "rolled_back"
        after_first_rollback = path.read_text(encoding="utf-8")
        assert "light.physical_one" in after_first_rollback
        assert "light.sdm_one" not in after_first_rollback
        assert "light.sdm_two" in after_first_rollback

        rolled_back_second = await async_rollback_yaml_migration(
            hass, storage, second["id"]
        )
        assert rolled_back_second["status"] == "rolled_back"
        assert path.read_text(encoding="utf-8") == original
    finally:
        path.unlink(missing_ok=True)


async def test_overlapping_entity_migrations_still_require_reverse_rollback(hass):
    """A chained migration of the same entity remains protected by rollback ordering."""
    from pathlib import Path

    from custom_components.smart_device_manager.core.migration_execution import (
        MigrationFileError,
        async_apply_yaml_migration,
        async_rollback_yaml_migration,
    )
    from custom_components.smart_device_manager.core.storage import SDMStorage

    path = Path(hass.config.config_dir) / "sdm_overlapping_entity_rollback.yaml"
    original = "entity_id: light.physical\n"
    path.write_text(original, encoding="utf-8")
    storage = SDMStorage(hass)
    await storage.async_load()

    def plan_for(content: str, source: str, target: str, logical_id: str) -> dict:
        item = _plan_item(path.name, content, source, target)
        item["target_entity_id"] = target
        return {
            "status": "ready_for_review",
            "scan_complete": True,
            "blocked": 0,
            "unresolved_dynamic_references": 0,
            "scan_errors": 0,
            "ready": 1,
            "writes_performed": 0,
            "logical_device_id": logical_id,
            "logical_device_name": logical_id,
            "items": [item],
        }

    try:
        first = await async_apply_yaml_migration(
            hass, storage, plan_for(original, "light.physical", "light.sdm", "device-one")
        )
        after_first = path.read_text(encoding="utf-8")
        second = await async_apply_yaml_migration(
            hass, storage, plan_for(after_first, "light.sdm", "light.sdm_v2", "device-two")
        )

        with pytest.raises(MigrationFileError, match="rollback_order_conflict"):
            await async_rollback_yaml_migration(hass, storage, first["id"])
        assert path.read_text(encoding="utf-8") == "entity_id: light.sdm_v2\n"

        assert (await async_rollback_yaml_migration(hass, storage, second["id"]))["status"] == "rolled_back"
        assert (await async_rollback_yaml_migration(hass, storage, first["id"]))["status"] == "rolled_back"
        assert path.read_text(encoding="utf-8") == original
    finally:
        path.unlink(missing_ok=True)


@pytest.mark.parametrize("rollback_order", [("first", "second"), ("second", "first")])
async def test_independent_devices_in_same_automation_can_rollback_in_either_order(hass, rollback_order):
    """Two device migrations in one automation must not require reverse order."""
    from pathlib import Path

    from custom_components.smart_device_manager.core.migration_execution import (
        async_apply_yaml_migration,
        async_rollback_yaml_migration,
    )
    from custom_components.smart_device_manager.core.storage import SDMStorage

    path = Path(hass.config.config_dir) / "sdm_same_automation_independent_rollback.yaml"
    original = (
        "- id: rolluiken-synthetic_device\n"
        "  alias: Test Covers\n"
        "  entity_id:\n"
        "    - cover.rolluik_synthetic_device_1\n"
        "    - cover.rolluik_synthetic_device_2\n"
    )
    path.write_text(original, encoding="utf-8")
    storage = SDMStorage(hass)
    await storage.async_load()

    def plan_for(content: str, source: str, target: str, logical_id: str) -> dict:
        item = _plan_item(path.name, content, source, target)
        item["target_entity_id"] = target
        return {
            "status": "ready_for_review",
            "scan_complete": True,
            "blocked": 0,
            "unresolved_dynamic_references": 0,
            "scan_errors": 0,
            "ready": 1,
            "writes_performed": 0,
            "logical_device_id": logical_id,
            "logical_device_name": logical_id,
            "items": [item],
        }

    try:
        first = await async_apply_yaml_migration(
            hass,
            storage,
            plan_for(
                original,
                "cover.rolluik_synthetic_device_1",
                "cover.sdm_rolluik_synthetic_device_1",
                "rolluik-synthetic_device-1",
            ),
        )
        after_first = path.read_text(encoding="utf-8")
        second = await async_apply_yaml_migration(
            hass,
            storage,
            plan_for(
                after_first,
                "cover.rolluik_synthetic_device_2",
                "cover.sdm_rolluik_synthetic_device_2",
                "rolluik-synthetic_device-2",
            ),
        )

        transactions = {"first": first, "second": second}
        for device in rollback_order:
            rolled_back = await async_rollback_yaml_migration(
                hass, storage, transactions[device]["id"]
            )
            assert rolled_back["status"] == "rolled_back"
            current = path.read_text(encoding="utf-8")
            if device == "first":
                assert "cover.rolluik_synthetic_device_1" in current
                assert "cover.sdm_rolluik_synthetic_device_1" not in current
                if "second" not in rollback_order[:rollback_order.index(device)]:
                    assert "cover.sdm_rolluik_synthetic_device_2" in current
            else:
                assert "cover.rolluik_synthetic_device_2" in current
                assert "cover.sdm_rolluik_synthetic_device_2" not in current
                if "first" not in rollback_order[:rollback_order.index(device)]:
                    assert "cover.sdm_rolluik_synthetic_device_1" in current

        assert path.read_text(encoding="utf-8") == original
    finally:
        path.unlink(missing_ok=True)


async def test_dashboard_storage_is_migrated_and_exactly_rolled_back(hass, monkeypatch):
    import threading
    from pathlib import Path
    from types import SimpleNamespace

    from homeassistant.components.lovelace.const import LOVELACE_DATA
    from homeassistant.components.lovelace.dashboard import LovelaceStorage

    from custom_components.smart_device_manager.core.dashboard_migration import (
        _prepare_storage_envelope,
        async_prepare_dashboard_storage_changes,
    )
    from custom_components.smart_device_manager.core import migration_execution
    from custom_components.smart_device_manager.core.migration_execution import (
        async_apply_yaml_migration,
        async_rollback_yaml_migration,
    )
    from custom_components.smart_device_manager.core.storage import SDMStorage

    dashboard = LovelaceStorage(hass, None)
    original_config = {
        "views": [{
            "title": "Rolluiken",
            "cards": [{"type": "tile", "entity": "cover.physical"}],
        }],
    }
    store = dashboard._store
    envelope = {
        "version": store.version,
        "minor_version": store.minor_version,
        "key": store.key,
        "data": {"config": original_config},
    }
    _save_mode, serialized = _prepare_storage_envelope(store, envelope)
    storage_path = Path(store.path)
    storage_path.parent.mkdir(parents=True, exist_ok=True)
    storage_path.write_text(
        serialized if isinstance(serialized, str) else serialized.decode("utf-8"),
        encoding="utf-8",
    )
    dashboard._data = {"config": original_config}
    hass.data[LOVELACE_DATA] = SimpleNamespace(dashboards={None: dashboard})

    logical_devices = [{
        "id": "logical-cover",
        "name": "Rolluik",
        "entity_id": "cover.sdm_rolluik",
        "sources": [{"kind": "entity", "id": "cover.physical", "ignored": False}],
    }]
    inventory = {
        "scan_status": "complete",
        "references": [{
            "entity_id": "cover.physical",
            "dashboard": None,
            "dashboard_title": "Overzicht",
            "mode": "storage",
            "view_index": 0,
            "view_title": "Rolluiken",
            "location": "cards[0].entity",
            "card_type": "tile",
            "in_code": False,
            "edit": "/lovelace/0?edit=1",
        }],
    }
    prepared = await async_prepare_dashboard_storage_changes(
        hass, inventory, logical_devices, "logical-cover"
    )
    assert prepared["status"] == "ready_for_review"
    assert prepared["ready"] == 1
    assert prepared["blocked"] == 0

    storage = SDMStorage(hass)
    await storage.async_load()

    # Every migration snapshot read must run in HA's executor, never on the
    # event loop. Guard the old direct helpers and record safe executor reads.
    event_loop_thread = threading.get_ident()
    snapshot_threads: list[int] = []
    original_read_safe_snapshot = migration_execution._read_safe_snapshot
    original_read_safe_snapshot_with_path = (
        migration_execution._read_safe_snapshot_with_path
    )
    path_snapshot_threads: list[int] = []

    def track_safe_snapshot(config_dir, relative_path):
        current_thread = threading.get_ident()
        assert current_thread != event_loop_thread
        snapshot_threads.append(current_thread)
        return original_read_safe_snapshot(config_dir, relative_path)

    def track_safe_snapshot_with_path(config_dir, relative_path):
        current_thread = threading.get_ident()
        assert current_thread != event_loop_thread
        path_snapshot_threads.append(current_thread)
        return original_read_safe_snapshot_with_path(config_dir, relative_path)

    for helper_name in ("_safe_file_path", "_read_snapshot"):
        original_helper = getattr(migration_execution, helper_name)

        def guard_direct_file_access(*args, _helper=original_helper, **kwargs):
            assert threading.get_ident() != event_loop_thread
            return _helper(*args, **kwargs)

        monkeypatch.setattr(migration_execution, helper_name, guard_direct_file_access)
    monkeypatch.setattr(
        migration_execution, "_read_safe_snapshot", track_safe_snapshot
    )
    monkeypatch.setattr(
        migration_execution,
        "_read_safe_snapshot_with_path",
        track_safe_snapshot_with_path,
    )

    plan = {
        "status": "ready_for_review",
        "scan_complete": True,
        "blocked": 0,
        "unresolved_dynamic_references": 0,
        "scan_errors": 0,
        "ready": 1,
        "writes_performed": 0,
        "items": [],
        "logical_device_id": "logical-cover",
        "logical_device_name": "Rolluik",
    }
    transaction = await async_apply_yaml_migration(
        hass,
        storage,
        plan,
        include_dashboards=True,
        dashboard_changes=prepared["changes"],
    )
    assert transaction["status"] == "verified"
    assert len(path_snapshot_threads) >= 1
    assert len(snapshot_threads) >= 1
    assert transaction["include_dashboards"] is True
    assert transaction["verification"]["verification_scope"] == (
        "yaml_and_dashboard_files_sha256"
    )
    assert (await dashboard.async_load(False))["views"][0]["cards"][0]["entity"] == (
        "cover.sdm_rolluik"
    )

    rolled_back = await async_rollback_yaml_migration(
        hass, storage, transaction["id"]
    )
    assert rolled_back["status"] == "rolled_back"
    assert len(snapshot_threads) >= 2
    assert rolled_back["rollback_verification"]["dashboard_runtime_restored"] == 1
    assert (await dashboard.async_load(False)) == original_config


async def test_dashboard_storage_failure_rolls_back_yaml_and_dashboard_together(
    hass, tmp_path, monkeypatch
):
    from pathlib import Path
    from types import SimpleNamespace

    from homeassistant.components.lovelace.const import LOVELACE_DATA
    from homeassistant.components.lovelace.dashboard import LovelaceStorage

    from custom_components.smart_device_manager.core.dashboard_migration import (
        _prepare_storage_envelope,
        async_prepare_dashboard_storage_changes,
    )
    import custom_components.smart_device_manager.core.migration_execution as migration_execution
    from custom_components.smart_device_manager.core.migration_execution import (
        MigrationFileError,
        async_apply_yaml_migration,
    )
    from custom_components.smart_device_manager.core.storage import SDMStorage

    set_writable_ha_config_dir(hass, tmp_path)
    hass.services.async_register("automation", "reload", lambda _call: None)
    dashboard = LovelaceStorage(hass, None)
    original_config = {
        "views": [{
            "title": "Rolluiken",
            "cards": [{"type": "tile", "entity": "cover.physical"}],
        }],
    }
    store = dashboard._store
    envelope = {
        "version": store.version,
        "minor_version": store.minor_version,
        "key": store.key,
        "data": {"config": original_config},
    }
    _save_mode, serialized = _prepare_storage_envelope(store, envelope)
    storage_path = Path(store.path)
    storage_path.parent.mkdir(parents=True, exist_ok=True)
    storage_path.write_text(
        serialized if isinstance(serialized, str) else serialized.decode("utf-8"),
        encoding="utf-8",
    )
    dashboard._data = {"config": original_config}
    hass.data[LOVELACE_DATA] = SimpleNamespace(dashboards={None: dashboard})
    original_bytes = storage_path.read_bytes()

    logical_devices = [{
        "id": "logical-cover",
        "name": "Rolluik",
        "entity_id": "cover.sdm_rolluik",
        "sources": [{"kind": "entity", "id": "cover.physical", "ignored": False}],
    }]
    inventory = {
        "scan_status": "complete",
        "references": [{
            "entity_id": "cover.physical",
            "dashboard": None,
            "dashboard_title": "Overzicht",
            "mode": "storage",
            "view_index": 0,
            "view_title": "Rolluiken",
            "location": "cards[0].entity",
            "card_type": "tile",
            "in_code": False,
        }],
    }
    prepared = await async_prepare_dashboard_storage_changes(
        hass, inventory, logical_devices, "logical-cover"
    )
    yaml_path = Path(tmp_path) / "automations.yaml"
    yaml_original = "entity_id: cover.physical\n"
    yaml_path.write_text(yaml_original, encoding="utf-8")
    yaml_item = _plan_item(
        yaml_path.name, yaml_original, "cover.physical", "cover.sdm_rolluik"
    )
    yaml_item["target_entity_id"] = "cover.sdm_rolluik"

    storage = SDMStorage(hass)
    await storage.async_load()
    plan = {
        "status": "ready_for_review",
        "scan_complete": True,
        "blocked": 0,
        "unresolved_dynamic_references": 0,
        "scan_errors": 0,
        "ready": 2,
        "writes_performed": 0,
        "items": [yaml_item],
        "logical_device_id": "logical-cover",
    }
    original_apply = migration_execution.apply_prepared_yaml_changes

    def fail_after_all_files_are_written(config_dir, prepared_files):
        original_apply(config_dir, prepared_files)
        raise MigrationFileError("simulated_dashboard_write_failure")

    monkeypatch.setattr(
        migration_execution,
        "apply_prepared_yaml_changes",
        fail_after_all_files_are_written,
    )

    with pytest.raises(
        MigrationFileError, match="simulated_dashboard_write_failure"
    ):
        await async_apply_yaml_migration(
            hass,
            storage,
            plan,
            include_dashboards=True,
            dashboard_changes=prepared["changes"],
        )

    assert storage_path.read_bytes() == original_bytes
    assert yaml_path.read_text(encoding="utf-8") == yaml_original
    assert (await dashboard.async_load(False)) == original_config
    assert storage.list_recovery_transactions()[0]["status"] == "rolled_back"



async def test_group_only_migration_is_allowed_without_yaml_references(hass):
    from homeassistant.config_entries import ConfigEntryState
    from pytest_homeassistant.common import MockConfigEntry
    from custom_components.smart_device_manager.core.migration_execution import (
        async_apply_yaml_migration,
        async_rollback_yaml_migration,
    )
    from custom_components.smart_device_manager.core.storage import SDMStorage

    original_options = {
        "group_type": "cover",
        "entities": ["cover.physical"],
    }
    migrated_options = {
        "group_type": "cover",
        "entities": ["cover.sdm"],
    }
    group = MockConfigEntry(
        domain="group", title="Groep zonder YAML-verwijzingen",
        options=original_options,
    )
    group.add_to_hass(hass)
    object.__setattr__(group, "state", ConfigEntryState.LOADED)
    storage = SDMStorage(hass)
    await storage.async_load()
    plan = {
        "status": "ready_for_review",
        "scan_complete": True,
        "blocked": 0,
        "unresolved_dynamic_references": 0,
        "unresolved_template_fields": 0,
        "scan_errors": 0,
        "ready": 0,
        "writes_performed": 0,
        "items": [],
    }

    transaction = await async_apply_yaml_migration(
        hass,
        storage,
        plan,
        group_changes=[{
            "status": "ready",
            "config_entry_id": group.entry_id,
            "original_options": original_options,
            "migrated_options": migrated_options,
        }],
    )
    assert transaction["status"] == "verified"
    assert dict(group.options) == migrated_options

    # Reload SDM storage to simulate Home Assistant restarting between
    # migration and rollback; the group snapshots must survive persistence.
    reloaded_storage = SDMStorage(hass)
    await reloaded_storage.async_load()
    persisted = reloaded_storage.get_recovery_transaction(transaction["id"])
    assert persisted is not None
    assert persisted["status"] == "verified"

    restored = await async_rollback_yaml_migration(
        hass, reloaded_storage, transaction["id"]
    )
    assert restored["status"] == "rolled_back"
    assert dict(group.options) == original_options


async def test_multi_group_rollback_resumes_after_partial_group_restore(hass, monkeypatch):
    from homeassistant.config_entries import ConfigEntryState
    from pytest_homeassistant.common import MockConfigEntry
    from custom_components.smart_device_manager.core.migration_execution import (
        async_apply_yaml_migration,
        async_rollback_yaml_migration,
    )
    from custom_components.smart_device_manager.core.storage import SDMStorage

    groups = []
    changes = []
    for index in (1, 2):
        original = {
            "group_type": "cover",
            "entities": [f"cover.physical_{index}"],
            "name": f"Groep {index}",
        }
        migrated = {
            **original,
            "entities": [f"cover.sdm_{index}"],
        }
        group = MockConfigEntry(
            domain="group", title=f"Groep {index}", options=original
        )
        group.add_to_hass(hass)
        object.__setattr__(group, "state", ConfigEntryState.LOADED)
        groups.append((group, original, migrated))
        changes.append({
            "status": "ready",
            "config_entry_id": group.entry_id,
            "original_options": original,
            "migrated_options": migrated,
        })

    storage = SDMStorage(hass)
    await storage.async_load()
    plan = {
        "status": "ready_for_review",
        "scan_complete": True,
        "blocked": 0,
        "unresolved_dynamic_references": 0,
        "unresolved_template_fields": 0,
        "scan_errors": 0,
        "ready": 0,
        "writes_performed": 0,
        "items": [],
    }
    transaction = await async_apply_yaml_migration(
        hass, storage, plan, group_changes=changes
    )
    assert transaction["status"] == "verified"
    assert all(dict(group.options) == migrated for group, _original, migrated in groups)

    real_update = hass.config_entries.async_update_entry
    failed = False
    second_group_id = groups[1][0].entry_id

    def fail_once(entry, **kwargs):
        nonlocal failed
        if entry.entry_id == second_group_id and not failed:
            failed = True
            raise OSError("simulated interruption during second group restore")
        return real_update(entry, **kwargs)

    monkeypatch.setattr(hass.config_entries, "async_update_entry", fail_once)
    with pytest.raises(OSError, match="simulated interruption"):
        await async_rollback_yaml_migration(hass, storage, transaction["id"])

    pending = storage.get_recovery_transaction(transaction["id"])
    assert pending["status"] == "rollback_pending"
    assert dict(groups[0][0].options) == groups[0][1]
    assert dict(groups[1][0].options) == groups[1][2]

    monkeypatch.setattr(hass.config_entries, "async_update_entry", real_update)
    restored = await async_rollback_yaml_migration(
        hass, storage, transaction["id"]
    )
    assert restored["status"] == "rolled_back"
    assert all(dict(group.options) == original for group, original, _migrated in groups)
    assert restored["rollback_verification"]["groups_restored"] == 2


async def test_group_config_entry_is_part_of_recoverable_migration_transaction(
    hass, monkeypatch
):
    from pathlib import Path

    from homeassistant.config_entries import ConfigEntryState
    from pytest_homeassistant.common import MockConfigEntry
    from custom_components.smart_device_manager.core.migration_execution import (
        async_apply_yaml_migration,
        async_rollback_yaml_migration,
    )
    from custom_components.smart_device_manager.core.storage import SDMStorage

    source = "cover.physical_shutter"
    target = "cover.sdm_shutter"
    original_options = {
        "group_type": "cover",
        "entities": [source],
        "custom_option": "keep-me",
    }
    migrated_options = {
        "group_type": "cover",
        "entities": [target],
        "custom_option": "keep-me",
    }
    group = MockConfigEntry(
        domain="group", title="Testgroep", options=original_options
    )
    group.add_to_hass(hass)
    object.__setattr__(group, "state", ConfigEntryState.LOADED)

    folder = Path(hass.config.config_dir) / "sdm_group_automation_order"
    folder.mkdir(exist_ok=True)
    automation_path = folder / "automations.yaml"
    automation_original = f"entity_id: {source}\n"
    automation_path.write_text(automation_original, encoding="utf-8")
    reload_group_snapshots = []
    group_reload_calls = []

    async def fake_group_reload(entry_id):
        group_reload_calls.append(entry_id)
        return True

    async def unexpected_global_task_drain():
        raise AssertionError(
            "Group migration must not wait for unrelated Home Assistant tasks"
        )

    monkeypatch.setattr(
        hass.config_entries, "async_reload", fake_group_reload
    )
    real_async_block_till_done = hass.async_block_till_done
    monkeypatch.setattr(
        hass, "async_block_till_done", unexpected_global_task_drain
    )

    async def fake_automation_reload(_call):
        reload_group_snapshots.append(dict(group.options))

    hass.services.async_register(
        "automation", "reload", fake_automation_reload
    )
    storage = SDMStorage(hass)
    await storage.async_load()

    item = _plan_item(
        "sdm_group_automation_order/automations.yaml",
        automation_original,
        source,
        target,
    )
    item["target_entity_id"] = target
    item["field"] = "automation[0].action[0].target.entity_id"
    plan = {
        "status": "ready_for_review",
        "scan_complete": True,
        "blocked": 0,
        "unresolved_dynamic_references": 0,
        "scan_errors": 0,
        "ready": 1,
        "writes_performed": 0,
        "items": [item],
        "logical_device_id": "test-device",
        "logical_device_name": "Testapparaat",
    }
    group_changes = [{
        "status": "ready",
        "config_entry_id": group.entry_id,
        "original_options": original_options,
        "migrated_options": migrated_options,
    }]

    try:
        transaction = await async_apply_yaml_migration(
            hass, storage, plan, group_changes=group_changes
        )
        assert transaction["status"] == "verified"
        assert dict(group.options) == migrated_options
        assert transaction["verification"]["group_count"] == 1

        restored = await async_rollback_yaml_migration(
            hass, storage, transaction["id"]
        )
        assert restored["status"] == "rolled_back"
        assert dict(group.options) == original_options
        assert restored["rollback_verification"]["groups_restored"] == 1
        assert reload_group_snapshots == [migrated_options, original_options]
        assert group_reload_calls == [group.entry_id, group.entry_id]
        assert automation_path.read_text(encoding="utf-8") == automation_original
    finally:
        # Restore HA's normal task drain before pytest tears down hass.
        monkeypatch.setattr(
            hass, "async_block_till_done", real_async_block_till_done
        )
        automation_path.unlink(missing_ok=True)
        folder.rmdir()



async def test_group_rollback_preserves_unrelated_options_and_members(hass):
    from homeassistant.config_entries import ConfigEntryState
    from pytest_homeassistant.common import MockConfigEntry
    from custom_components.smart_device_manager.core.migration_execution import (
        async_apply_yaml_migration,
        async_rollback_yaml_migration,
    )
    from custom_components.smart_device_manager.core.storage import SDMStorage

    original_options = {
        "group_type": "cover",
        "entities": ["cover.physical"],
        "name": "Originele groep",
    }
    migrated_options = {
        "group_type": "cover",
        "entities": ["cover.sdm"],
        "name": "Originele groep",
    }
    group = MockConfigEntry(domain="group", title="Testgroep", options=original_options)
    group.add_to_hass(hass)
    object.__setattr__(group, "state", ConfigEntryState.LOADED)
    storage = SDMStorage(hass)
    await storage.async_load()
    plan = {
        "status": "ready_for_review",
        "scan_complete": True,
        "blocked": 0,
        "unresolved_dynamic_references": 0,
        "scan_errors": 0,
        "ready": 1,
        "writes_performed": 0,
        "items": [],
    }
    transaction = await async_apply_yaml_migration(
        hass,
        storage,
        plan,
        group_changes=[{
            "status": "ready",
            "config_entry_id": group.entry_id,
            "original_options": original_options,
            "migrated_options": migrated_options,
        }],
    )
    manual_options = {
        **migrated_options,
        "name": "Naam handmatig aangepast",
        "entities": ["cover.sdm", "light.new"],
    }
    hass.config_entries.async_update_entry(group, options=manual_options)

    restored = await async_rollback_yaml_migration(
        hass, storage, transaction["id"]
    )

    assert restored["status"] == "rolled_back"
    assert dict(group.options) == {
        "group_type": "cover",
        "entities": ["cover.physical", "light.new"],
        "name": "Naam handmatig aangepast",
    }


async def test_group_rollback_refuses_to_overwrite_later_manual_options(hass):
    from homeassistant.config_entries import ConfigEntryState
    from pytest_homeassistant.common import MockConfigEntry
    from custom_components.smart_device_manager.core.migration_execution import (
        MigrationFileError,
        async_apply_yaml_migration,
        async_rollback_yaml_migration,
    )
    from custom_components.smart_device_manager.core.storage import SDMStorage

    original_options = {"group_type": "cover", "entities": ["cover.physical"]}
    migrated_options = {"group_type": "cover", "entities": ["cover.sdm"]}
    manual_options = {"group_type": "cover", "entities": ["cover.manual"]}
    group = MockConfigEntry(domain="group", title="Testgroep", options=original_options)
    group.add_to_hass(hass)
    object.__setattr__(group, "state", ConfigEntryState.LOADED)
    storage = SDMStorage(hass)
    await storage.async_load()
    plan = {
        "status": "ready_for_review",
        "scan_complete": True,
        "blocked": 0,
        "unresolved_dynamic_references": 0,
        "scan_errors": 0,
        "ready": 1,
        "writes_performed": 0,
        "items": [],
    }
    transaction = await async_apply_yaml_migration(
        hass,
        storage,
        plan,
        group_changes=[{
            "status": "ready",
            "config_entry_id": group.entry_id,
            "original_options": original_options,
            "migrated_options": migrated_options,
        }],
    )
    hass.config_entries.async_update_entry(group, options=manual_options)

    with pytest.raises(MigrationFileError, match="group_rollback_conflict_changed"):
        await async_rollback_yaml_migration(hass, storage, transaction["id"])

    assert dict(group.options) == manual_options
    assert storage.get_recovery_transaction(transaction["id"])["status"] == "rollback_pending"



async def test_yaml_rollback_preserves_unrelated_automation_edits(hass):
    """Rollback only SDM's entity replacement, retaining later user edits."""
    from pathlib import Path

    from custom_components.smart_device_manager.core.migration_execution import (
        async_apply_yaml_migration,
        async_rollback_yaml_migration,
    )
    from custom_components.smart_device_manager.core.storage import SDMStorage

    path = Path(hass.config.config_dir) / "sdm_unrelated_automation_rollback.yaml"
    original = (
        "- id: shutter\n"
        "  entity_id: cover.physical\n"
        "- id: lamp\n"
        "  entity_id: light.old\n"
    )
    path.write_text(original, encoding="utf-8")
    item = _plan_item(path.name, original, "cover.physical", "cover.sdm_shutter")
    item["target_entity_id"] = "cover.sdm_shutter"
    plan = {
        "status": "ready_for_review",
        "scan_complete": True,
        "blocked": 0,
        "unresolved_dynamic_references": 0,
        "scan_errors": 0,
        "ready": 1,
        "writes_performed": 0,
        "items": [item],
    }
    storage = SDMStorage(hass)
    await storage.async_load()
    try:
        transaction = await async_apply_yaml_migration(hass, storage, plan)
        assert transaction["status"] == "verified"
        # Simulate an unrelated automation edit after migration.
        current = path.read_text(encoding="utf-8").replace(
            "light.old", "light.new"
        )
        path.write_text(current, encoding="utf-8")

        restored = await async_rollback_yaml_migration(
            hass, storage, transaction["id"]
        )
        assert restored["status"] == "rolled_back"
        final = path.read_text(encoding="utf-8")
        assert "cover.physical" in final
        assert "cover.sdm_shutter" not in final
        assert "light.new" in final
        assert "light.old" not in final
        assert path.name in restored["rollback_verification"]["merged_files"]
    finally:
        path.unlink(missing_ok=True)


async def test_yaml_rollback_preserves_new_automation_with_same_sdm_reference(hass):
    """A newly-added SDM automation is not part of the older rollback."""
    from pathlib import Path

    from custom_components.smart_device_manager.core.migration_execution import (
        async_apply_yaml_migration,
        async_rollback_yaml_migration,
    )
    from custom_components.smart_device_manager.core.storage import SDMStorage

    path = Path(hass.config.config_dir) / "sdm_new_automation_rollback.yaml"
    original = (
        "- id: rolluiken-openen\n"
        "  entity_id: cover.rolluik_synthetic_device_1\n"
        "- id: badkamer\n"
        "  entity_id: light.old\n"
    )
    path.write_text(original, encoding="utf-8")
    item = _plan_item(
        path.name, original, "cover.rolluik_synthetic_device_1",
        "cover.sdm_rolluik_synthetic_device_1",
    )
    item["target_entity_id"] = "cover.sdm_rolluik_synthetic_device_1"
    item["field"] = "automation[0].action.entity_id"
    plan = {
        "status": "ready_for_review",
        "scan_complete": True,
        "blocked": 0,
        "unresolved_dynamic_references": 0,
        "scan_errors": 0,
        "ready": 1,
        "writes_performed": 0,
        "items": [item],
    }
    async def fake_automation_reload(_call):
        return None

    hass.services.async_register(
        "automation", "reload", fake_automation_reload
    )
    storage = SDMStorage(hass)
    await storage.async_load()
    try:
        transaction = await async_apply_yaml_migration(hass, storage, plan)
        assert transaction["status"] == "verified"
        added = (
            "- id: Test badkamer\n"
            "  entity_id: cover.sdm_rolluik_synthetic_device_1\n"
        )
        current = added + path.read_text(encoding="utf-8").replace(
            "light.old", "light.new"
        )
        path.write_text(current, encoding="utf-8")

        restored = await async_rollback_yaml_migration(
            hass, storage, transaction["id"]
        )

        assert restored["status"] == "rolled_back"
        final = path.read_text(encoding="utf-8")
        assert final == added + original.replace("light.old", "light.new")
        assert "cover.sdm_rolluik_synthetic_device_1" in final
        assert "cover.rolluik_synthetic_device_1" in final
        assert "light.new" in final
        assert "light.old" not in final
    finally:
        path.unlink(missing_ok=True)


async def test_yaml_rollback_reports_overlapping_manual_entity_edit(hass):
    """A later edit to the migrated entity reference remains protected."""
    from pathlib import Path

    from custom_components.smart_device_manager.core.migration_execution import (
        async_apply_yaml_migration,
        async_rollback_yaml_migration,
    )
    from custom_components.smart_device_manager.core.storage import SDMStorage

    path = Path(hass.config.config_dir) / "sdm_overlapping_automation_rollback.yaml"
    original = "entity_id: cover.physical\n"
    path.write_text(original, encoding="utf-8")
    item = _plan_item(path.name, original, "cover.physical", "cover.sdm_shutter")
    item["target_entity_id"] = "cover.sdm_shutter"
    plan = {
        "status": "ready_for_review",
        "scan_complete": True,
        "blocked": 0,
        "unresolved_dynamic_references": 0,
        "scan_errors": 0,
        "ready": 1,
        "writes_performed": 0,
        "items": [item],
    }
    storage = SDMStorage(hass)
    await storage.async_load()
    try:
        transaction = await async_apply_yaml_migration(hass, storage, plan)
        path.write_text("entity_id: cover.manual\n", encoding="utf-8")
        result = await async_rollback_yaml_migration(hass, storage, transaction["id"])
        assert result["status"] == "rollback_pending"
        assert result["rollback_verification"]["success"] is False
        assert result["rollback_verification"]["failed_files"][0]["path"] == path.name
        assert path.read_text(encoding="utf-8") == "entity_id: cover.manual\n"
        assert storage.get_recovery_transaction(transaction["id"])["status"] == "rollback_pending"
    finally:
        path.unlink(missing_ok=True)




async def test_partial_rollback_keeps_transaction_pending_and_retries_only_failed_file(hass):
    from pathlib import Path

    from custom_components.smart_device_manager.core.migration_execution import (
        async_apply_yaml_migration,
        async_rollback_yaml_migration,
    )
    from custom_components.smart_device_manager.core.storage import SDMStorage
    from custom_components.smart_device_manager.overview import migration_recovery_for_panel

    config_dir = Path(hass.config.config_dir)
    safe_path = config_dir / "sdm_partial_safe_restore.yaml"
    conflict_path = config_dir / "sdm_partial_conflict_restore.yaml"
    safe_original = "entity_id: light.physical_safe\n"
    conflict_original = "entity_id: light.physical_conflict\n"
    safe_path.write_text(safe_original, encoding="utf-8")
    conflict_path.write_text(conflict_original, encoding="utf-8")

    safe_item = _plan_item(
        safe_path.name, safe_original, "light.physical_safe", "light.sdm_safe"
    )
    safe_item["target_entity_id"] = "light.sdm_safe"
    conflict_item = _plan_item(
        conflict_path.name,
        conflict_original,
        "light.physical_conflict",
        "light.sdm_conflict",
    )
    conflict_item["target_entity_id"] = "light.sdm_conflict"
    plan = {
        "status": "ready_for_review",
        "scan_complete": True,
        "blocked": 0,
        "unresolved_dynamic_references": 0,
        "scan_errors": 0,
        "ready": 2,
        "writes_performed": 0,
        "items": [safe_item, conflict_item],
    }

    storage = SDMStorage(hass)
    await storage.async_load()
    try:
        transaction = await async_apply_yaml_migration(hass, storage, plan)
        safe_migrated = safe_path.read_bytes()
        conflict_path.write_text("entity_id: light.manual\n", encoding="utf-8")

        partial = await async_rollback_yaml_migration(
            hass, storage, transaction["id"]
        )
        assert partial["status"] == "rollback_pending"
        assert partial["error"] == "rollback_partial_restore"
        panel_transaction = next(
            item for item in migration_recovery_for_panel(storage)
            if item["id"] == transaction["id"]
        )
        assert panel_transaction["error"] == "rollback_partial_restore"
        assert panel_transaction["rollback_verification"]["partial"] is True
        assert panel_transaction["rollback_verification"]["failed_files"][0]["path"] == conflict_path.name
        verification = partial["rollback_verification"]
        assert verification["success"] is False
        assert verification["partial"] is True
        assert safe_path.read_text(encoding="utf-8") == safe_original
        assert conflict_path.read_text(encoding="utf-8") == "entity_id: light.manual\n"
        assert {
            item["path"]: item["status"]
            for item in verification["file_results"]
        } == {
            safe_path.name: "restored",
            conflict_path.name: "failed",
        }

        # Resolve the conflict by restoring the exact migrated reference.
        conflict_path.write_text("entity_id: light.sdm_conflict\n", encoding="utf-8")
        completed = await async_rollback_yaml_migration(
            hass, storage, transaction["id"]
        )
        assert completed["status"] == "rolled_back"
        assert completed["rollback_verification"]["success"] is True
        assert safe_path.read_text(encoding="utf-8") == safe_original
        assert conflict_path.read_text(encoding="utf-8") == conflict_original
        statuses = {
            item["path"]: item["status"]
            for item in completed["rollback_verification"]["file_results"]
        }
        assert statuses == {
            safe_path.name: "already_restored",
            conflict_path.name: "restored",
        }
        assert safe_path.read_bytes() == safe_original.encode("utf-8")
        assert safe_path.read_bytes() != safe_migrated
    finally:
        safe_path.unlink(missing_ok=True)
        conflict_path.unlink(missing_ok=True)



def test_yaml_rollback_preserves_unrelated_edits_with_duplicate_sdm_references():
    """Repeated SDM entity references remain independently reversible."""
    from custom_components.smart_device_manager.core.migration_execution import (
        _merge_yaml_rollback_text,
    )

    original = (
        "- id: first\n"
        "  entity_id: cover.rolluik_synthetic_device_1\n"
        "  name: eerste\n"
        "- id: second\n"
        "  entity_id: cover.rolluik_synthetic_device_1\n"
        "  name: tweede\n"
        "- id: unrelated\n"
        "  transition: 10\n"
    )
    migrated = original.replace(
        "cover.rolluik_synthetic_device_1", "cover.sdm_rolluik_synthetic_device_1"
    )
    current = migrated.replace("transition: 10", "transition: 5")

    merged = _merge_yaml_rollback_text(original, migrated, current)

    assert merged == original.replace("transition: 10", "transition: 5")


def test_yaml_rollback_preserves_manual_edits_before_duplicate_sdm_references():
    """Preserve earlier unrelated edits when duplicate entity IDs are restored."""
    from custom_components.smart_device_manager.core.migration_execution import (
        _merge_yaml_rollback_text,
    )

    original = (
        "- id: badkamer\n"
        "  trigger: turned_on\n"
        "  transition: 10\n"
        "- id: rolluiken-openen\n"
        "  entity_id:\n"
        "  - cover.rolluik_synthetic_device_1\n"
        "  - cover.rolluik_synthetic_device_1\n"
    )
    migrated = original.replace(
        "cover.rolluik_synthetic_device_1", "cover.sdm_rolluik_synthetic_device_1"
    )
    current = migrated.replace("turned_on", "changed_states").replace(
        "transition: 10", "transition: 5"
    )

    merged = _merge_yaml_rollback_text(original, migrated, current)

    assert merged == original.replace("turned_on", "changed_states").replace(
        "transition: 10", "transition: 5"
    )


def test_merge_yaml_rollback_preserves_new_automation_with_same_sdm_reference():
    """Do not roll back an SDM reference added after migration in a new automation."""
    from custom_components.smart_device_manager.core.migration_execution import (
        _merge_yaml_rollback_text,
    )

    original = (
        "- id: badkamer\n"
        "  trigger: turned_on\n"
        "  transition: 10\n"
        "- id: rolluiken-openen\n"
        "  entity_id:\n"
        "  - cover.rolluik_synthetic_device_1\n"
        "  - cover.rolluik_synthetic_device_1\n"
    )
    migrated = original.replace(
        "cover.rolluik_synthetic_device_1", "cover.sdm_rolluik_synthetic_device_1"
    )
    # A user adds a separate automation after migration. Its SDM entity
    # reference must remain untouched when the original transaction is undone.
    added_automation = (
        "- id: Test badkamer\n"
        "  alias: onafhankelijke wijziging\n"
        "  entity_id:\n"
        "  - cover.sdm_rolluik_synthetic_device_1\n"
    )
    current = added_automation + migrated.replace(
        "transition: 10", "transition: 5"
    )

    merged = _merge_yaml_rollback_text(original, migrated, current)

    assert merged == added_automation + original.replace(
        "transition: 10", "transition: 5"
    )


async def test_automation_yaml_migration_reloads_runtime_after_apply_and_rollback(
    hass
):
    from pathlib import Path

    from custom_components.smart_device_manager.core.migration_execution import (
        async_apply_yaml_migration,
        async_rollback_yaml_migration,
    )
    from custom_components.smart_device_manager.core.storage import SDMStorage

    path = Path(hass.config.config_dir) / "sdm_reload_test" / "shutters.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    original = "- id: test\n  action:\n    - service: light.turn_on\n      target:\n        entity_id: light.old_lamp\n"
    migrated = original.replace("light.old_lamp", "light.sdm_lamp")
    path.write_text(original, encoding="utf-8")
    start = original.index("light.old_lamp")
    calls = []

    async def fake_automation_reload(call):
        calls.append((call.domain, call.service, True))

    hass.services.async_register(
        "automation", "reload", fake_automation_reload
    )

    storage = SDMStorage(hass)
    await storage.async_load()
    plan = {
        "status": "ready_for_review",
        "scan_complete": True,
        "blocked": 0,
        "unresolved_dynamic_references": 0,
        "unresolved_template_fields": 0,
        "scan_errors": 0,
        "ready": 1,
        "writes_performed": 0,
        "items": [{
            "path": "sdm_reload_test/shutters.yaml",
            "line": 6,
            "field": "automation[0].action[0].target.entity_id",
            "entity_id": "light.old_lamp",
            "target_entity_id": "light.sdm_lamp",
            "replacement": "light.sdm_lamp",
            "start_index": start,
            "end_index": start + len("light.old_lamp"),
            "status": "ready",
        }],
    }

    try:
        transaction = await async_apply_yaml_migration(hass, storage, plan)
        assert transaction["status"] == "verified"
        assert transaction["verification"]["automations_reloaded"] is True
        assert transaction["verification"]["runtime_reloaded"] is True
        assert path.read_text(encoding="utf-8") == migrated
        assert calls == [("automation", "reload", True)]

        restored = await async_rollback_yaml_migration(
            hass, storage, transaction["id"]
        )
        assert restored["status"] == "rolled_back"
        assert restored["rollback_verification"]["automations_reloaded"] is True
        assert path.read_text(encoding="utf-8") == original
        assert calls == [
            ("automation", "reload", True),
            ("automation", "reload", True),
        ]
    finally:
        path.unlink(missing_ok=True)
        path.parent.rmdir()


async def test_rollback_is_reported_in_progress_while_waiting_for_migration_lock(
    hass, monkeypatch
):
    import asyncio

    from custom_components.smart_device_manager.core import migration_execution
    from custom_components.smart_device_manager.core.storage import SDMStorage

    storage = SDMStorage(hass)
    await storage.async_load()
    transaction_id = "rollback-in-progress-test"

    # This test isolates lock visibility; the rollback-retention choice is
    # covered by the storage recovery tests and does not need a real record here.
    async def record_retention_choice(_transaction_id, _keep):
        return {}

    monkeypatch.setattr(
        storage, "async_set_recovery_artifact_retention_choice",
        record_retention_choice,
    )
    await storage.migration_lock.acquire()

    async def fake_rollback(_hass, _storage, _transaction_id, **_kwargs):
        return {"id": _transaction_id, "status": "rolled_back"}

    monkeypatch.setattr(
        migration_execution, "_async_rollback_yaml_migration_locked", fake_rollback
    )
    task = asyncio.create_task(
        migration_execution.async_rollback_yaml_migration(
            hass, storage, transaction_id
        )
    )
    await asyncio.sleep(0)

    assert storage.rollback_in_progress == {transaction_id: 1}

    storage.migration_lock.release()
    result = await task

    assert result["status"] == "rolled_back"
    assert storage.rollback_in_progress == {}

    async def fail_rollback(_hass, _storage, _transaction_id, **_kwargs):
        raise RuntimeError("controlled rollback failure")

    monkeypatch.setattr(
        migration_execution, "_async_rollback_yaml_migration_locked", fail_rollback
    )
    with pytest.raises(RuntimeError, match="controlled rollback failure"):
        await migration_execution.async_rollback_yaml_migration(
            hass, storage, transaction_id
        )
    assert storage.rollback_in_progress == {}


def test_yaml_rollback_merge_scales_with_repetitive_automation_lines():
    """Large repetitive automation YAML must merge without a whole-file char diff."""
    from custom_components.smart_device_manager.core.migration_execution import (
        _merge_yaml_rollback_text,
    )

    block = (
        "- id: automation\n"
        "  alias: test\n"
        "  action:\n"
        "    - service: light.turn_on\n"
        "      target:\n"
        "        entity_id: light.old\n"
    )
    original = block * 1200
    migrated = original.replace("light.old", "light.sdm_old")
    current = migrated.replace("alias: test", "alias: test aangepast", 1)

    merged = _merge_yaml_rollback_text(original, migrated, current)

    assert merged == original.replace("alias: test", "alias: test aangepast", 1)


def test_rollback_can_revert_sdm_references_in_new_automation_lines():
    from custom_components.smart_device_manager.core.migration_execution import (
        _revert_added_sdm_references,
    )

    migrated = (
        "- id: rolluiken-openen\n"
        "  alias: bestaande automatisering\n"
        "  entity_id: cover.sdm_rolluik\n"
    )
    added = (
        "- id: nieuwe-automatisering\n"
        "  alias: nieuwe automatisering\n"
        "  entity_id: cover.sdm_rolluik\n"
    )
    current = added + migrated

    restored, count = _revert_added_sdm_references(
        migrated,
        current,
        [{
            "original_entity_id": "cover.rolluik",
            "sdm_entity_id": "cover.sdm_rolluik",
        }],
    )

    assert count == 1
    assert restored == added.replace(
        "cover.sdm_rolluik", "cover.rolluik"
    ) + migrated


def test_rollback_new_sdm_reference_does_not_match_longer_entity_id_suffix():
    from custom_components.smart_device_manager.core.migration_execution import (
        _revert_added_sdm_references,
    )

    migrated = (
        "- id: existing\n"
        "  entity_id: cover.sdm_rolluik\n"
    )
    added = (
        "- id: test\n"
        "  entity_id: cover.sdm_rolluik_backup\n"
    )

    restored, count = _revert_added_sdm_references(
        migrated,
        migrated + added,
        [{
            "original_entity_id": "cover.rolluik",
            "sdm_entity_id": "cover.sdm_rolluik",
        }],
    )

    assert count == 0
    assert restored == migrated + added


def test_rollback_new_sdm_reference_rewrite_fails_closed_on_ambiguous_edit():
    from custom_components.smart_device_manager.core.migration_execution import (
        MigrationFileError,
        _revert_added_sdm_references,
    )

    migrated = "- id: bestaand\n  entity_id: cover.sdm_rolluik\n"
    current = "- id: bestaand\n  entity_id: cover.sdm_rolluik_manual\n"

    with pytest.raises(
        MigrationFileError, match="rollback_new_sdm_reference_ambiguous"
    ):
        _revert_added_sdm_references(
            migrated,
            current,
            [{
                "original_entity_id": "cover.rolluik",
                "sdm_entity_id": "cover.sdm_rolluik",
            }],
        )


async def test_yaml_rollback_choice_reverts_new_automation_to_physical_entity(hass):
    from pathlib import Path

    from custom_components.smart_device_manager.core.migration_execution import (
        async_apply_yaml_migration,
        async_rollback_yaml_migration,
    )
    from custom_components.smart_device_manager.core.storage import SDMStorage

    folder = Path(hass.config.config_dir) / "sdm_rollback_choice"
    folder.mkdir(exist_ok=True)
    path = folder / "automations.yaml"
    original = (
        "- id: rolluiken-openen\n"
        "  alias: bestaande automatisering\n"
        "  entity_id: cover.rolluik\n"
        "- id: badkamer\n"
        "  entity_id: light.old\n"
    )
    path.write_text(original, encoding="utf-8")
    item = _plan_item(
        "sdm_rollback_choice/automations.yaml",
        original,
        "cover.rolluik",
        "cover.sdm_rolluik",
    )
    item["target_entity_id"] = "cover.sdm_rolluik"
    item["field"] = "automation[0].action.entity_id"
    plan = {
        "status": "ready_for_review",
        "scan_complete": True,
        "blocked": 0,
        "unresolved_dynamic_references": 0,
        "scan_errors": 0,
        "ready": 1,
        "writes_performed": 0,
        "items": [item],
    }
    async def fake_automation_reload(call):
        return None

    hass.services.async_register(
        "automation", "reload", fake_automation_reload
    )
    storage = SDMStorage(hass)
    await storage.async_load()
    try:
        transaction = await async_apply_yaml_migration(hass, storage, plan)
        assert transaction["status"] == "verified"
        added = (
            "- id: nieuwe-automatisering\n"
            "  alias: nieuw na migratie\n"
            "  entity_id: cover.sdm_rolluik\n"
        )
        path.write_text(
            added + path.read_text(encoding="utf-8").replace(
                "light.old", "light.new"
            ),
            encoding="utf-8",
        )

        restored = await async_rollback_yaml_migration(
            hass,
            storage,
            transaction["id"],
            revert_added_sdm_references=True,
        )

        assert restored["status"] == "rolled_back"
        assert path.read_text(encoding="utf-8") == (
            added.replace("cover.sdm_rolluik", "cover.rolluik")
            + original.replace("light.old", "light.new")
        )
    finally:
        path.unlink(missing_ok=True)
        folder.rmdir()


@pytest.mark.parametrize(
    ("style_block", "source_text", "expected_text"),
    [
        (
            ">-\n    cover.old_shutter\n",
            "cover.old_shutter",
            ">-\n    cover.sdm_shutter\n",
        ),
        (
            "|-\n    cover.old_shutter\n",
            "cover.old_shutter",
            "|-\n    cover.sdm_shutter\n",
        ),
    ],
)
def test_block_scalar_migration_preserves_yaml_style_and_indentation(
    tmp_path, style_block, source_text, expected_text
):
    path = tmp_path / "automations.yaml"
    original = f"target:\n  entity_id: {style_block}"
    path.write_text(original, encoding="utf-8")
    start = original.index(style_block)
    item = {
        "path": "automations.yaml",
        "line": 2,
        "field": "target.entity_id",
        "entity_id": source_text,
        "target_entity_id": "cover.sdm_shutter",
        "replacement": "cover.sdm_shutter",
        "style": style_block[0],
        "start_index": start,
        "end_index": start + len(style_block),
        "status": "ready",
    }

    prepared = prepare_yaml_file_changes(tmp_path, [item])

    assert prepared[0]["migrated_text"] == (
        f"target:\n  entity_id: {expected_text}"
    )
    assert yaml.safe_load(prepared[0]["migrated_text"]) == {
        "target": {"entity_id": "cover.sdm_shutter"}
    }



async def test_partially_migrated_group_rollback_restores_all_original_members(hass):
    """A group already partly using SDM must roll back to its exact prior membership."""
    from homeassistant.config_entries import ConfigEntryState
    from pytest_homeassistant.common import MockConfigEntry

    from custom_components.smart_device_manager.core.migration_execution import (
        async_apply_yaml_migration,
        async_rollback_yaml_migration,
    )
    from custom_components.smart_device_manager.core.storage import SDMStorage

    original_options = {
        "group_type": "cover",
        "entities": ["cover.sdm_first", "cover.physical_second"],
        "name": "Garage",
        "custom_option": {"keep": True},
    }
    migrated_options = {
        "group_type": "cover",
        "entities": ["cover.sdm_first", "cover.sdm_second"],
        "name": "Garage",
        "custom_option": {"keep": True},
    }
    group = MockConfigEntry(
        domain="group", title="Garage", options=original_options
    )
    group.add_to_hass(hass)
    object.__setattr__(group, "state", ConfigEntryState.LOADED)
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
            "scan_errors": 0,
            "ready": 1,
            "writes_performed": 0,
            "items": [],
        },
        group_changes=[{
            "status": "ready",
            "config_entry_id": group.entry_id,
            "original_options": original_options,
            "migrated_options": migrated_options,
        }],
    )

    group_item = next(
        item for item in transaction["items"]
        if item.get("kind") == "group_config_entry"
    )
    backup = storage.get_recovery_backup(group_item["backup_id"])
    assert backup["integrity_valid"] is True
    assert json.loads(backup["payload"]["text"]) == original_options
    assert json.loads(backup["payload"]["migrated_text"]) == migrated_options

    restored = await async_rollback_yaml_migration(
        hass, storage, transaction["id"]
    )

    assert restored["status"] == "rolled_back"
    assert dict(group.options) == original_options


async def test_legacy_group_backup_uses_exact_live_migrated_snapshot(hass):
    """Legacy group-only transactions can recover without entity mappings."""
    from homeassistant.config_entries import ConfigEntryState
    from pytest_homeassistant.common import MockConfigEntry

    from custom_components.smart_device_manager.core.migration_execution import (
        async_apply_yaml_migration,
        async_rollback_yaml_migration,
    )
    from custom_components.smart_device_manager.core.storage import (
        SDMStorage,
        _payload_checksum,
    )

    original_options = {
        "group_type": "cover",
        "entities": ["cover.physical"],
        "custom_option": "preserve",
    }
    migrated_options = {
        "group_type": "cover",
        "entities": ["cover.sdm"],
        "custom_option": "preserve",
    }
    group = MockConfigEntry(
        domain="group", title="Garage", options=original_options
    )
    group.add_to_hass(hass)
    object.__setattr__(group, "state", ConfigEntryState.LOADED)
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
            "scan_errors": 0,
            "ready": 1,
            "writes_performed": 0,
            "items": [],
        },
        group_changes=[{
            "status": "ready",
            "config_entry_id": group.entry_id,
            "original_options": original_options,
            "migrated_options": migrated_options,
        }],
    )

    backup_id = next(
        item["backup_id"] for item in transaction["items"]
        if item.get("kind") == "group_config_entry"
    )
    payload = storage.data["migration_recovery"]["backups"][backup_id]["payload"]
    payload.pop("migrated_text")
    storage.data["migration_recovery"]["backups"][backup_id]["sha256"] = (
        _payload_checksum(payload)
    )
    assert storage.get_recovery_backup(backup_id)["integrity_valid"] is True
    assert dict(group.options) == migrated_options

    restored = await async_rollback_yaml_migration(
        hass, storage, transaction["id"]
    )

    assert restored["status"] == "rolled_back"
    assert dict(group.options) == original_options


async def test_legacy_group_backup_fails_closed_when_live_snapshot_is_ambiguous(hass):
    from homeassistant.config_entries import ConfigEntryState
    from pytest_homeassistant.common import MockConfigEntry

    from custom_components.smart_device_manager.core.migration_execution import (
        MigrationFileError,
        async_apply_yaml_migration,
        async_rollback_yaml_migration,
    )
    from custom_components.smart_device_manager.core.storage import (
        SDMStorage,
        _payload_checksum,
    )

    original_options = {
        "group_type": "cover",
        "entities": ["cover.physical"],
    }
    migrated_options = {
        "group_type": "cover",
        "entities": ["cover.sdm"],
    }
    group = MockConfigEntry(
        domain="group", title="Garage", options=original_options
    )
    group.add_to_hass(hass)
    object.__setattr__(group, "state", ConfigEntryState.LOADED)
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
            "scan_errors": 0,
            "ready": 1,
            "writes_performed": 0,
            "items": [],
        },
        group_changes=[{
            "status": "ready",
            "config_entry_id": group.entry_id,
            "original_options": original_options,
            "migrated_options": migrated_options,
        }],
    )

    backup_id = next(
        item["backup_id"] for item in transaction["items"]
        if item.get("kind") == "group_config_entry"
    )
    payload = storage.data["migration_recovery"]["backups"][backup_id]["payload"]
    payload.pop("migrated_text")
    storage.data["migration_recovery"]["backups"][backup_id]["sha256"] = (
        _payload_checksum(payload)
    )
    manual_options = {
        "group_type": "cover",
        "entities": ["cover.manual"],
    }
    hass.config_entries.async_update_entry(group, options=manual_options)

    with pytest.raises(
        MigrationFileError, match="group_rollback_conflict_changed"
    ):
        await async_rollback_yaml_migration(hass, storage, transaction["id"])

    assert dict(group.options) == manual_options
    assert storage.get_recovery_transaction(transaction["id"])["status"] == "rollback_pending"


@pytest.mark.parametrize(
    ("target_status", "setup_steps"),
    [
        ("preparing", ()),
        ("backed_up", ("backed_up",)),
        ("applying", ("backed_up", "applying")),
        ("verified", ("backed_up", "applying", "verified")),
        ("rollback_pending", ("backed_up", "applying", "rollback_pending")),
        ("rolled_back", ("backed_up", "applying", "rollback_pending", "rolled_back")),
        ("failed", ("failed",)),
    ],
)
async def test_every_recovery_phase_survives_storage_reload(
    hass, target_status, setup_steps
):
    from custom_components.smart_device_manager.core.storage import SDMStorage

    storage = SDMStorage(hass)
    await storage.async_load()
    transaction = await storage.async_create_recovery_transaction(
        scope=["automations.yaml"], include_dashboards=False
    )
    backup = await storage.async_create_recovery_backup(
        transaction["id"], backup_type="yaml_file",
        payload={"text": "entity_id: light.physical\n"},
    )
    manifest = [{
        "path": "automations.yaml",
        "backup_id": backup["id"],
        "original_sha256": "a" * 64,
        "migrated_sha256": "b" * 64,
        "mode": 0o644,
    }]
    for step in setup_steps:
        changes = {"status": step}
        if step == "backed_up":
            changes["items"] = manifest
        elif step == "verified":
            changes["verification"] = {"success": True}
        elif step == "rolled_back":
            changes["rollback_verification"] = {"success": True}
        await storage.async_update_recovery_transaction(
            transaction["id"], **changes
        )

    # A new storage object reads the persisted Store envelope, as after HA restart.
    restarted = SDMStorage(hass)
    await restarted.async_load()
    recovered = restarted.get_recovery_transaction(transaction["id"])
    assert recovered is not None
    assert recovered["status"] == target_status
    assert restarted.get_recovery_backup(backup["id"])["integrity_valid"] is True


async def test_rollback_with_corrupt_backup_changes_no_files(hass):
    from pathlib import Path
    from custom_components.smart_device_manager.core.migration_execution import (
        async_apply_yaml_migration, async_rollback_yaml_migration,
    )
    from custom_components.smart_device_manager.core.storage import SDMStorage

    path = Path(hass.config.config_dir) / "sdm_corrupt_backup.yaml"
    original = "entity_id: light.physical\n"
    path.write_text(original, encoding="utf-8")
    item = _plan_item(path.name, original, "light.physical", "light.sdm_physical")
    item["target_entity_id"] = "light.sdm_physical"
    storage = SDMStorage(hass)
    await storage.async_load()
    plan = {
        "status": "ready_for_review", "scan_complete": True, "blocked": 0,
        "unresolved_dynamic_references": 0, "scan_errors": 0, "ready": 1,
        "writes_performed": 0, "items": [item],
    }
    try:
        transaction = await async_apply_yaml_migration(hass, storage, plan)
        migrated = path.read_text(encoding="utf-8")
        backup_id = transaction["items"][0]["backup_id"]
        storage.data["migration_recovery"]["backups"][backup_id]["payload"]["text"] = (
            "entity_id: light.tampered\n"
        )

        with pytest.raises(MigrationFileError, match="backup_integrity_check_failed"):
            await async_rollback_yaml_migration(hass, storage, transaction["id"])

        assert path.read_text(encoding="utf-8") == migrated
        pending = storage.get_recovery_transaction(transaction["id"])
        assert pending["status"] == "rollback_pending"
        assert pending["rollback_verification"]["success"] is False
        assert storage.get_recovery_backup(backup_id)["integrity_valid"] is False
    finally:
        path.unlink(missing_ok=True)


async def test_duplicate_rollback_requests_are_idempotent(hass):
    from pathlib import Path
    from custom_components.smart_device_manager.core.migration_execution import (
        async_apply_yaml_migration, async_rollback_yaml_migration,
    )
    from custom_components.smart_device_manager.core.storage import SDMStorage

    path = Path(hass.config.config_dir) / "sdm_duplicate_rollback.yaml"
    original = "entity_id: light.physical\n"
    path.write_text(original, encoding="utf-8")
    item = _plan_item(path.name, original, "light.physical", "light.sdm_physical")
    item["target_entity_id"] = "light.sdm_physical"
    storage = SDMStorage(hass)
    await storage.async_load()
    plan = {
        "status": "ready_for_review", "scan_complete": True, "blocked": 0,
        "unresolved_dynamic_references": 0, "scan_errors": 0, "ready": 1,
        "writes_performed": 0, "items": [item],
    }
    try:
        transaction = await async_apply_yaml_migration(hass, storage, plan)
        results = await asyncio.gather(
            async_rollback_yaml_migration(hass, storage, transaction["id"]),
            async_rollback_yaml_migration(hass, storage, transaction["id"]),
            return_exceptions=True,
        )
        assert all(isinstance(result, dict) for result in results)
        assert all(result["status"] == "rolled_back" for result in results)
        assert path.read_text(encoding="utf-8") == original
        assert len(storage.list_recovery_transactions()) == 1
    finally:
        path.unlink(missing_ok=True)


async def test_migration_and_rollback_requests_share_one_serialized_queue(hass):
    from pathlib import Path
    from custom_components.smart_device_manager.core.migration_execution import (
        async_apply_yaml_migration, async_rollback_yaml_migration,
    )
    from custom_components.smart_device_manager.core.storage import SDMStorage

    path = Path(hass.config.config_dir) / "sdm_migration_rollback_race.yaml"
    original = (
        "first: light.physical_first\n"
        "second: light.physical_second\n"
    )
    path.write_text(original, encoding="utf-8")
    storage = SDMStorage(hass)
    await storage.async_load()
    first = _plan_item(
        path.name, original, "light.physical_first", "light.sdm_first"
    )
    first["target_entity_id"] = "light.sdm_first"
    first_plan = {
        "status": "ready_for_review", "scan_complete": True, "blocked": 0,
        "unresolved_dynamic_references": 0, "scan_errors": 0, "ready": 1,
        "writes_performed": 0, "items": [first],
    }
    old_transaction = await async_apply_yaml_migration(hass, storage, first_plan)

    current = path.read_text(encoding="utf-8")
    second = _plan_item(
        path.name, current, "light.physical_second", "light.sdm_second"
    )
    second["target_entity_id"] = "light.sdm_second"
    second_plan = {
        "status": "ready_for_review", "scan_complete": True, "blocked": 0,
        "unresolved_dynamic_references": 0, "scan_errors": 0, "ready": 1,
        "writes_performed": 0, "items": [second],
    }

    await storage.migration_lock.acquire()
    rollback_task = asyncio.create_task(
        async_rollback_yaml_migration(hass, storage, old_transaction["id"])
    )
    await asyncio.sleep(0)
    migration_task = asyncio.create_task(
        async_apply_yaml_migration(hass, storage, second_plan)
    )
    await asyncio.sleep(0)
    assert storage.rollback_in_progress == {old_transaction["id"]: 1}
    storage.migration_lock.release()

    try:
        rolled_back, stale_migration = await asyncio.gather(
            rollback_task, migration_task, return_exceptions=True
        )
        assert rolled_back["status"] == "rolled_back"
        # Rollback changed the earlier scalar's length. The queued plan must
        # fail its exact-source-span preflight rather than write at stale offsets.
        assert isinstance(stale_migration, MigrationFileError)
        assert path.read_text(encoding="utf-8") == original
        assert storage.rollback_in_progress == {}

        refreshed = path.read_text(encoding="utf-8")
        retry_item = _plan_item(
            path.name, refreshed, "light.physical_second", "light.sdm_second"
        )
        retry_item["target_entity_id"] = "light.sdm_second"
        retry_plan = {
            "status": "ready_for_review", "scan_complete": True, "blocked": 0,
            "unresolved_dynamic_references": 0, "scan_errors": 0, "ready": 1,
            "writes_performed": 0, "items": [retry_item],
        }
        migrated = await async_apply_yaml_migration(hass, storage, retry_plan)
        assert migrated["status"] == "verified"
        assert path.read_text(encoding="utf-8") == (
            "first: light.physical_first\n"
            "second: light.sdm_second\n"
        )
    finally:
        if storage.migration_lock.locked():
            storage.migration_lock.release()
        path.unlink(missing_ok=True)


def test_yaml_rollback_preserves_new_automation_and_does_not_restore_deleted_ones():
    """Deleting migrated automations and adding a different one is a safe edit."""
    from custom_components.smart_device_manager.core.migration_execution import (
        _merge_yaml_rollback_text,
    )

    original = (
        "- id: synthetic_device1-open\n"
        "  alias: oude Test Device 1 automatisering\n"
        "  entity_id: cover.rolluik_synthetic_device_1\n"
        "- id: synthetic_device2-open\n"
        "  alias: oude Test Device 2 automatisering\n"
        "  entity_id: cover.rolluik_synthetic_device_2\n"
        "- id: retained\n"
        "  alias: behouden automatisering\n"
        "  entity_id: cover.rolluik_synthetic_device_1\n"
    )
    migrated = original.replace(
        "cover.rolluik_synthetic_device_1", "cover.sdm_rolluik_synthetic_device_1"
    ).replace("cover.rolluik_synthetic_device_2", "cover.sdm_rolluik_synthetic_device_2")
    added = (
        "- id: new-independent\n"
        "  alias: nieuwe onafhankelijke automatisering\n"
        "  entity_id: light.garage\n"
    )
    current = added + (
        "- id: retained\n"
        "  alias: aangepast door gebruiker\n"
        "  entity_id: cover.sdm_rolluik_synthetic_device_1\n"
    )

    merged = _merge_yaml_rollback_text(original, migrated, current)

    assert merged == added + (
        "- id: retained\n"
        "  alias: aangepast door gebruiker\n"
        "  entity_id: cover.rolluik_synthetic_device_1\n"
    )


def test_revert_added_sdm_references_handles_new_automation_replacing_deleted_ones():
    """A new automation with a different ID is not confused with deleted migrated items."""
    from custom_components.smart_device_manager.core.migration_execution import (
        _revert_added_sdm_references,
    )

    migrated = (
        "- id: old-synthetic_device\n"
        "  entity_id: cover.sdm_rolluik_synthetic_device_1\n"
        "- id: retained\n"
        "  entity_id: cover.sdm_rolluik_synthetic_device_1\n"
    )
    added = (
        "- id: new-automation\n"
        "  alias: nieuw\n"
        "  entity_id: cover.sdm_rolluik_synthetic_device_1\n"
    )
    current = added + (
        "- id: retained\n"
        "  entity_id: cover.sdm_rolluik_synthetic_device_1\n"
    )

    restored, count = _revert_added_sdm_references(
        migrated,
        current,
        [{
            "original_entity_id": "cover.rolluik_synthetic_device_1",
            "sdm_entity_id": "cover.sdm_rolluik_synthetic_device_1",
        }],
    )

    assert count == 1
    assert restored == added.replace(
        "cover.sdm_rolluik_synthetic_device_1", "cover.rolluik_synthetic_device_1"
    ) + (
        "- id: retained\n"
        "  entity_id: cover.sdm_rolluik_synthetic_device_1\n"
    )


def test_restore_yaml_backups_keeps_new_automation_and_user_deletions(tmp_path):
    """Rollback only reverses migrated references and preserves post-migration edits."""
    import hashlib

    from custom_components.smart_device_manager.core.migration_execution import (
        restore_yaml_backups,
    )

    original = (
        "- id: old-synthetic_device\n"
        "  entity_id: cover.rolluik_synthetic_device_1\n"
        "- id: retained\n"
        "  entity_id: cover.rolluik_synthetic_device_1\n"
    )
    migrated = original.replace(
        "cover.rolluik_synthetic_device_1", "cover.sdm_rolluik_synthetic_device_1"
    )
    added = (
        "- id: new-automation\n"
        "  alias: nieuw\n"
        "  entity_id: cover.sdm_rolluik_synthetic_device_1\n"
    )
    current = added + (
        "- id: retained\n"
        "  entity_id: cover.sdm_rolluik_synthetic_device_1\n"
    )
    path = tmp_path / "automations.yaml"
    path.write_text(current, encoding="utf-8")
    backup = {
        "path": "automations.yaml",
        "original_text": original,
        "original_sha256": hashlib.sha256(original.encode()).hexdigest(),
        "migrated_sha256": hashlib.sha256(migrated.encode()).hexdigest(),
        "migrated_text": migrated,
        "mode": 0o600,
        "kind": "yaml_file",
    }

    result = restore_yaml_backups(
        tmp_path,
        [backup],
        revert_added_sdm_references=True,
        mappings=[{
            "original_entity_id": "cover.rolluik_synthetic_device_1",
            "sdm_entity_id": "cover.sdm_rolluik_synthetic_device_1",
        }],
    )

    assert result["success"] is True
    assert path.read_text(encoding="utf-8") == added.replace(
        "cover.sdm_rolluik_synthetic_device_1", "cover.rolluik_synthetic_device_1"
    ) + (
        "- id: retained\n"
        "  entity_id: cover.rolluik_synthetic_device_1\n"
    )


def test_yaml_rollback_does_not_restore_deleted_reference_into_new_automation():
    """An identical SDM reference in a new automation must not be mistaken for an old line."""
    from custom_components.smart_device_manager.core.migration_execution import (
        _merge_yaml_rollback_text,
    )

    original = (
        "- id: deleted-old\n"
        "  entity_id: cover.rolluik_synthetic_device_1\n"
        "- id: retained-old\n"
        "  entity_id: cover.rolluik_synthetic_device_1\n"
    )
    migrated = original.replace(
        "cover.rolluik_synthetic_device_1", "cover.sdm_rolluik_synthetic_device_1"
    )
    new_automation = (
        "- id: newly-created\n"
        "  alias: nieuwe automatisering\n"
        "  entity_id: cover.sdm_rolluik_synthetic_device_1\n"
    )
    current = new_automation + (
        "- id: retained-old\n"
        "  entity_id: cover.sdm_rolluik_synthetic_device_1\n"
    )

    merged = _merge_yaml_rollback_text(original, migrated, current)

    assert merged == new_automation + (
        "- id: retained-old\n"
        "  entity_id: cover.rolluik_synthetic_device_1\n"
    )


def test_revert_added_sdm_references_ignores_new_item_inside_mixed_replace_block():
    """Deleted items plus an edited retained item do not make new IDs ambiguous."""
    from custom_components.smart_device_manager.core.migration_execution import (
        _revert_added_sdm_references,
    )

    migrated = (
        "- id: deleted-old\n"
        "  alias: oude automatisering\n"
        "  entity_id: cover.sdm_rolluik_synthetic_device_1\n"
        "- id: retained\n"
        "  alias: behouden\n"
        "  entity_id: cover.sdm_rolluik_synthetic_device_1\n"
    )
    current = (
        "- id: new-automation\n"
        "  alias: nieuwe automatisering\n"
        "  entity_id: cover.sdm_rolluik_synthetic_device_1  # nieuw gebruik\n"
        "- id: retained\n"
        "  alias: behouden maar aangepast\n"
        "  entity_id: cover.sdm_rolluik_synthetic_device_1\n"
    )

    restored, count = _revert_added_sdm_references(
        migrated,
        current,
        [{
            "original_entity_id": "cover.rolluik_synthetic_device_1",
            "sdm_entity_id": "cover.sdm_rolluik_synthetic_device_1",
        }],
    )

    assert count == 1
    assert restored == current.replace(
        "cover.sdm_rolluik_synthetic_device_1  # nieuw gebruik",
        "cover.rolluik_synthetic_device_1  # nieuw gebruik",
    )

def test_revert_added_sdm_references_restores_reference_on_edited_line():
    """A retained reference moved onto an edited line is restored in place."""
    from custom_components.smart_device_manager.core.migration_execution import (
        _revert_added_sdm_references,
    )

    migrated = (
        "- id: retained\n"
        "  alias: behouden\n"
        "  entity_id: cover.sdm_rolluik_synthetic_device_1\n"
    )
    current = (
        "- id: retained\n"
        "  alias: behouden\n"
        "  entity_id: cover.sdm_rolluik_synthetic_device_1  # aangepast\n"
    )

    restored, count = _revert_added_sdm_references(
        migrated,
        current,
        [{
            "original_entity_id": "cover.rolluik_synthetic_device_1",
            "sdm_entity_id": "cover.sdm_rolluik_synthetic_device_1",
        }],
    )

    assert count == 1
    assert restored.endswith("entity_id: cover.rolluik_synthetic_device_1  # aangepast\n")




def test_yaml_rollback_preserves_deleted_reference_inside_retained_automation():
    """A user-deleted action/reference is not recreated during rollback."""
    from custom_components.smart_device_manager.core.migration_execution import (
        _merge_yaml_rollback_text,
    )

    original = (
        "- id: retained-automation\n"
        "  alias: retained\n"
        "  action:\n"
        "    - service: cover.open_cover\n"
        "      target:\n"
        "        entity_id: cover.rolluik_synthetic_device_1\n"
        "    - service: light.turn_on\n"
        "      target:\n"
        "        entity_id: light.garage\n"
    )
    migrated = original.replace(
        "cover.rolluik_synthetic_device_1", "cover.sdm_rolluik_synthetic_device_1"
    )
    current = (
        "- id: retained-automation\n"
        "  alias: retained\n"
        "  action:\n"
        "    - service: light.turn_on\n"
        "      target:\n"
        "        entity_id: light.garage\n"
    )

    restored = _merge_yaml_rollback_text(original, migrated, current)

    assert restored == current


def test_revert_added_sdm_reference_in_existing_automation_scalar_to_list():
    """A second SDM device added to an existing entity list is independently reverted."""
    from custom_components.smart_device_manager.core.migration_execution import (
        _revert_added_sdm_references,
    )

    migrated = (
        "- id: openen-rolluiken\n"
        "  alias: openen rolluiken\n"
        "  target:\n"
        "    entity_id: cover.sdm_rolluik_synthetic_device_1\n"
    )
    current = (
        "- id: openen-rolluiken\n"
        "  alias: openen rolluiken aangepast\n"
        "  target:\n"
        "    entity_id:\n"
        "      - cover.sdm_rolluik_synthetic_device_1\n"
        "      - cover.sdm_rolluik_synthetic_device_2\n"
    )

    restored, count = _revert_added_sdm_references(
        migrated,
        current,
        [{
            "original_entity_id": "cover.rolluik_synthetic_device_1",
            "sdm_entity_id": "cover.sdm_rolluik_synthetic_device_1",
        }],
    )

    assert count == 1
    assert restored == current.replace(
        "      - cover.sdm_rolluik_synthetic_device_1\n",
        "      - cover.rolluik_synthetic_device_1\n",
    )


def test_revert_added_sdm_reference_only_rewrites_excess_reference_in_existing_item():
    """An extra mapped reference in a retained automation is reverted, not rejected."""
    from custom_components.smart_device_manager.core.migration_execution import (
        _revert_added_sdm_references,
    )

    migrated = (
        "- id: openen-rolluiken\n"
        "  alias: openen rolluiken\n"
        "  target:\n"
        "    entity_id: cover.sdm_rolluik_synthetic_device_1\n"
    )
    current = (
        "- id: openen-rolluiken\n"
        "  alias: openen rolluiken aangepast\n"
        "  target:\n"
        "    entity_id:\n"
        "      - cover.sdm_rolluik_synthetic_device_1\n"
        "      - cover.sdm_rolluik_synthetic_device_1\n"
        "      - cover.sdm_rolluik_synthetic_device_2\n"
    )

    restored, count = _revert_added_sdm_references(
        migrated,
        current,
        [{
            "original_entity_id": "cover.rolluik_synthetic_device_1",
            "sdm_entity_id": "cover.sdm_rolluik_synthetic_device_1",
        }],
    )

    assert count == 2
    assert restored == (
        "- id: openen-rolluiken\n"
        "  alias: openen rolluiken aangepast\n"
        "  target:\n"
        "    entity_id:\n"
        "      - cover.rolluik_synthetic_device_1\n"
        "      - cover.rolluik_synthetic_device_1\n"
        "      - cover.sdm_rolluik_synthetic_device_2\n"
    )


def test_restore_yaml_backups_reverts_new_device_reference_in_existing_automation(tmp_path):
    """Rollback removes only the newly-added device from an existing multi-device action."""
    import hashlib

    from custom_components.smart_device_manager.core.migration_execution import (
        restore_yaml_backups,
    )

    original = (
        "- id: test-sdm\n"
        "  alias: Test sdm\n"
        "  target:\n"
        "    entity_id: cover.sdm_rolluik_synthetic_device_2\n"
        "- id: openen-rolluiken\n"
        "  target:\n"
        "    entity_id: cover.rolluik_synthetic_device_1\n"
    )
    migrated = original.replace(
        "cover.rolluik_synthetic_device_1", "cover.sdm_rolluik_synthetic_device_1"
    )
    current = (
        "- id: test-sdm\n"
        "  alias: Test sdm aangepast\n"
        "  target:\n"
        "    entity_id:\n"
        "      - cover.sdm_rolluik_synthetic_device_2\n"
        "      - cover.sdm_rolluik_synthetic_device_1\n"
        "- id: openen-rolluiken\n"
        "  target:\n"
        "    entity_id: cover.sdm_rolluik_synthetic_device_1\n"
    )
    path = tmp_path / "automations.yaml"
    path.write_text(current, encoding="utf-8")
    backup = {
        "path": "automations.yaml",
        "original_text": original,
        "original_sha256": hashlib.sha256(original.encode()).hexdigest(),
        "migrated_sha256": hashlib.sha256(migrated.encode()).hexdigest(),
        "migrated_text": migrated,
        "mode": 0o600,
        "kind": "yaml_file",
    }

    result = restore_yaml_backups(
        tmp_path,
        [backup],
        revert_added_sdm_references=True,
        mappings=[{
            "original_entity_id": "cover.rolluik_synthetic_device_1",
            "sdm_entity_id": "cover.sdm_rolluik_synthetic_device_1",
        }],
    )

    assert result["success"] is True
    assert path.read_text(encoding="utf-8") == (
        "- id: test-sdm\n"
        "  alias: Test sdm aangepast\n"
        "  target:\n"
        "    entity_id:\n"
        "      - cover.sdm_rolluik_synthetic_device_2\n"
        "      - cover.rolluik_synthetic_device_1\n"
        "- id: openen-rolluiken\n"
        "  target:\n"
        "    entity_id: cover.rolluik_synthetic_device_1\n"
    )


def test_rollback_mapping_merge_handles_scalar_to_list_and_preserves_other_sdm_device(tmp_path):
    original = (
        "- id: test-sdm\n"
        "  alias: Test sdm\n"
        "  target:\n"
        "    entity_id: cover.rolluik_synthetic_device_2\n"
    )
    migrated = original.replace(
        "cover.rolluik_synthetic_device_2", "cover.sdm_rolluik_synthetic_device_2"
    )
    current = (
        "- id: test-sdm\n"
        "  alias: Test sdm aangepast\n"
        "  target:\n"
        "    entity_id:\n"
        "      - cover.sdm_rolluik_synthetic_device_2\n"
        "      - cover.sdm_rolluik_synthetic_device_1\n"
    )
    path = tmp_path / "automations.yaml"
    path.write_text(current, encoding="utf-8")
    result = restore_yaml_backups(
        tmp_path,
        [{
            "path": "automations.yaml",
            "original_text": original,
            "migrated_text": migrated,
            "original_sha256": hashlib.sha256(original.encode()).hexdigest(),
            "migrated_sha256": hashlib.sha256(migrated.encode()).hexdigest(),
            "mode": 0o644,
            "kind": "yaml_file",
        }],
        mappings=[{
            "original_entity_id": "cover.rolluik_synthetic_device_2",
            "sdm_entity_id": "cover.sdm_rolluik_synthetic_device_2",
        }],
    )
    assert result["success"] is True
    assert path.read_text(encoding="utf-8") == (
        "- id: test-sdm\n"
        "  alias: Test sdm aangepast\n"
        "  target:\n"
        "    entity_id:\n"
        "      - cover.rolluik_synthetic_device_2\n"
        "      - cover.sdm_rolluik_synthetic_device_1\n"
    )


def test_rollback_mapping_merge_can_explicitly_revert_post_migration_references(tmp_path):
    original = (
        "- id: test-sdm\n"
        "  target:\n"
        "    entity_id: cover.rolluik_synthetic_device_1\n"
    )
    migrated = original.replace(
        "cover.rolluik_synthetic_device_1", "cover.sdm_rolluik_synthetic_device_1"
    )
    current = (
        "- id: test-sdm\n"
        "  target:\n"
        "    entity_id:\n"
        "      - cover.sdm_rolluik_synthetic_device_1\n"
        "      - cover.sdm_rolluik_synthetic_device_1\n"
        "      - cover.sdm_rolluik_synthetic_device_2\n"
    )
    path = tmp_path / "automations.yaml"
    path.write_text(current, encoding="utf-8")
    result = restore_yaml_backups(
        tmp_path,
        [{
            "path": "automations.yaml",
            "original_text": original,
            "migrated_text": migrated,
            "original_sha256": hashlib.sha256(original.encode()).hexdigest(),
            "migrated_sha256": hashlib.sha256(migrated.encode()).hexdigest(),
            "mode": 0o644,
            "kind": "yaml_file",
        }],
        revert_added_sdm_references=True,
        mappings=[{
            "original_entity_id": "cover.rolluik_synthetic_device_1",
            "sdm_entity_id": "cover.sdm_rolluik_synthetic_device_1",
        }],
    )
    assert result["success"] is True
    assert path.read_text(encoding="utf-8") == (
        "- id: test-sdm\n"
        "  target:\n"
        "    entity_id:\n"
        "      - cover.rolluik_synthetic_device_1\n"
        "      - cover.rolluik_synthetic_device_1\n"
        "      - cover.sdm_rolluik_synthetic_device_2\n"
    )



@pytest.mark.parametrize(
    "rollback_order",
    [
        ("synthetic_device_2", "synthetic_device_1"),
        ("synthetic_device_1", "synthetic_device_2"),
    ],
)
def test_independent_synthetic_device_rollbacks_preserve_each_other_after_list_edit(
    tmp_path, rollback_order
):
    """Two device transactions remain independently reversible in either order."""
    import hashlib

    from custom_components.smart_device_manager.core.migration_execution import (
        restore_yaml_backups,
    )

    original = (
        "- id: openen-rolluiken\n"
        "  alias: Rolluiken openen\n"
        "  target:\n"
        "    entity_id:\n"
        "      - cover.rolluik_synthetic_device_1\n"
        "      - cover.rolluik_synthetic_device_2\n"
        "- id: test-sdm\n"
        "  alias: Test sdm\n"
        "  target:\n"
        "    entity_id: cover.rolluik_synthetic_device_2\n"
    )
    migrated_2 = original.replace(
        "cover.rolluik_synthetic_device_2", "cover.sdm_rolluik_synthetic_device_2"
    )
    migrated_1 = migrated_2.replace(
        "cover.rolluik_synthetic_device_1", "cover.sdm_rolluik_synthetic_device_1"
    )
    current = (
        "- id: openen-rolluiken\n"
        "  alias: Rolluiken openen aangepast\n"
        "  target:\n"
        "    entity_id:\n"
        "      - cover.sdm_rolluik_synthetic_device_1\n"
        "      - cover.sdm_rolluik_synthetic_device_2\n"
        "- id: test-sdm\n"
        "  alias: Test sdm aangepast\n"
        "  target:\n"
        "    entity_id:\n"
        "      - cover.sdm_rolluik_synthetic_device_2\n"
        "      - cover.sdm_rolluik_synthetic_device_1\n"
    )
    path = tmp_path / "automations.yaml"
    path.write_text(current, encoding="utf-8")

    snapshots = {
        "synthetic_device_2": {
            "original_text": original,
            "migrated_text": migrated_2,
            "mapping": {
                "original_entity_id": "cover.rolluik_synthetic_device_2",
                "sdm_entity_id": "cover.sdm_rolluik_synthetic_device_2",
            },
            "revert_added": False,
        },
        "synthetic_device_1": {
            "original_text": migrated_2,
            "migrated_text": migrated_1,
            "mapping": {
                "original_entity_id": "cover.rolluik_synthetic_device_1",
                "sdm_entity_id": "cover.sdm_rolluik_synthetic_device_1",
            },
            "revert_added": True,
        },
    }

    for device in rollback_order:
        snapshot = snapshots[device]
        original_text = snapshot["original_text"]
        migrated_text = snapshot["migrated_text"]
        result = restore_yaml_backups(
            tmp_path,
            [{
                "path": "automations.yaml",
                "original_text": original_text,
                "migrated_text": migrated_text,
                "original_sha256": hashlib.sha256(
                    original_text.encode()
                ).hexdigest(),
                "migrated_sha256": hashlib.sha256(
                    migrated_text.encode()
                ).hexdigest(),
                "mode": 0o644,
                "kind": "yaml_file",
            }],
            revert_added_sdm_references=snapshot["revert_added"],
            mappings=[snapshot["mapping"]],
        )
        assert result["success"] is True

    assert path.read_text(encoding="utf-8") == (
        "- id: openen-rolluiken\n"
        "  alias: Rolluiken openen aangepast\n"
        "  target:\n"
        "    entity_id:\n"
        "      - cover.rolluik_synthetic_device_1\n"
        "      - cover.rolluik_synthetic_device_2\n"
        "- id: test-sdm\n"
        "  alias: Test sdm aangepast\n"
        "  target:\n"
        "    entity_id:\n"
        "      - cover.rolluik_synthetic_device_2\n"
        "      - cover.rolluik_synthetic_device_1\n"
    )


def test_automation_rollback_uses_only_this_device_mapping_after_other_automation_deleted(tmp_path):
    """A deleted multi-device automation must not block rollback of surviving references."""
    original = (
        "- id: shared-multi-device\n"
        "  alias: Gedeelde automatisatie\n"
        "  target:\n"
        "    entity_id:\n"
        "      - cover.rolluik_synthetic_device_1\n"
        "      - cover.rolluik_synthetic_device_2\n"
        "- id: retained-automation\n"
        "  alias: Andere automatisatie\n"
        "  target:\n"
        "    entity_id: cover.rolluik_synthetic_device_1\n"
    )
    after_device_1 = original.replace(
        "cover.rolluik_synthetic_device_1", "cover.sdm_rolluik_synthetic_device_1"
    )
    after_device_2 = after_device_1.replace(
        "cover.rolluik_synthetic_device_2", "cover.sdm_rolluik_synthetic_device_2"
    )
    # The user deletes the automation containing both SDM devices and edits
    # another automation. Rollback must restore only this transaction's
    # device reference in the surviving automation.
    current = (
        "- id: retained-automation\n"
        "  alias: Andere automatisatie aangepast\n"
        "  target:\n"
        "    entity_id: cover.sdm_rolluik_synthetic_device_1\n"
    )
    path = tmp_path / "automations.yaml"
    path.write_text(current, encoding="utf-8")
    result = restore_yaml_backups(
        tmp_path,
        [{
            "path": "automations.yaml",
            "original_text": original,
            "migrated_text": after_device_1,
            "original_sha256": hashlib.sha256(original.encode()).hexdigest(),
            "migrated_sha256": hashlib.sha256(after_device_1.encode()).hexdigest(),
            "mode": 0o644,
            "kind": "yaml_file",
        }],
        mappings=[{
            "original_entity_id": "cover.rolluik_synthetic_device_1",
            "sdm_entity_id": "cover.sdm_rolluik_synthetic_device_1",
        }],
    )
    assert result["success"] is True
    after_first_rollback = current.replace(
        "cover.sdm_rolluik_synthetic_device_1", "cover.rolluik_synthetic_device_1"
    )
    assert path.read_text(encoding="utf-8") == after_first_rollback

    # A second, independent device transaction from the same deleted
    # multi-device automation must also complete without recreating it.
    second_result = restore_yaml_backups(
        tmp_path,
        [{
            "path": "automations.yaml",
            "original_text": after_device_1,
            "migrated_text": after_device_2,
            "original_sha256": hashlib.sha256(after_device_1.encode()).hexdigest(),
            "migrated_sha256": hashlib.sha256(after_device_2.encode()).hexdigest(),
            "mode": 0o644,
            "kind": "yaml_file",
        }],
        mappings=[{
            "original_entity_id": "cover.rolluik_synthetic_device_2",
            "sdm_entity_id": "cover.sdm_rolluik_synthetic_device_2",
        }],
    )
    assert second_result["success"] is True
    assert path.read_text(encoding="utf-8") == after_first_rollback



def test_automation_rollback_skips_deleted_multi_device_automation_by_stable_id(
    tmp_path,
):
    """Both device transactions must finish without recreating a deleted automation."""
    original = (
        "- id: shared-multi-device\n"
        "  alias: Gedeelde automatisatie\n"
        "  target:\n"
        "    entity_id:\n"
        "      - cover.rolluik_synthetic_device_1\n"
        "      - cover.rolluik_synthetic_device_2\n"
        "- id: retained-automation\n"
        "  alias: Andere automatisatie\n"
        "  target:\n"
        "    entity_id: cover.rolluik_synthetic_device_1\n"
    )
    after_device_1 = original.replace(
        "cover.rolluik_synthetic_device_1", "cover.sdm_rolluik_synthetic_device_1"
    )
    after_device_2 = after_device_1.replace(
        "cover.rolluik_synthetic_device_2", "cover.sdm_rolluik_synthetic_device_2"
    )
    current = (
        "- id: retained-automation\n"
        "  alias: Andere automatisatie door gebruiker aangepast\n"
        "  target:\n"
        "    entity_id: cover.sdm_rolluik_synthetic_device_1\n"
    )
    path = tmp_path / "automations.yaml"
    path.write_text(current, encoding="utf-8")

    def backup(before, after, references):
        return {
            "path": "automations.yaml",
            "original_text": before,
            "original_sha256": hashlib.sha256(before.encode()).hexdigest(),
            "migrated_text": after,
            "migrated_sha256": hashlib.sha256(after.encode()).hexdigest(),
            "mode": 0o644,
            "kind": "yaml_file",
            "rollback_references": references,
        }

    first = restore_yaml_backups(
        tmp_path,
        [backup(
            original,
            after_device_1,
            [
                {
                    "item_id": "device-1-shared",
                    "field": "[0].target.entity_id[0]",
                    "path": "[0].target.entity_id[0]",
                    "root_item_id": "shared-multi-device",
                    "entity_id": "cover.rolluik_synthetic_device_1",
                    "target_entity_id": "cover.sdm_rolluik_synthetic_device_1",
                },
                {
                    "item_id": "device-1-retained",
                    "field": "[1].target.entity_id",
                    "path": "[1].target.entity_id",
                    "root_item_id": "retained-automation",
                    "entity_id": "cover.rolluik_synthetic_device_1",
                    "target_entity_id": "cover.sdm_rolluik_synthetic_device_1",
                },
            ],
        )],
    )

    expected_after_first = current.replace(
        "cover.sdm_rolluik_synthetic_device_1", "cover.rolluik_synthetic_device_1"
    )
    assert first["success"] is True, first
    assert path.read_text(encoding="utf-8") == expected_after_first
    first_refs = {
        item["item_id"]: item["status"]
        for item in first["file_results"][0]["reference_results"]
    }
    assert first_refs == {
        "device-1-shared": "skipped_deleted",
        "device-1-retained": "restored",
    }

    second = restore_yaml_backups(
        tmp_path,
        [backup(
            after_device_1,
            after_device_2,
            [
                {
                    "item_id": "device-2-shared",
                    "field": "[0].target.entity_id[1]",
                    "path": "[0].target.entity_id[1]",
                    "root_item_id": "shared-multi-device",
                    "entity_id": "cover.rolluik_synthetic_device_2",
                    "target_entity_id": "cover.sdm_rolluik_synthetic_device_2",
                },
            ],
        )],
    )

    assert second["success"] is True
    assert path.read_text(encoding="utf-8") == expected_after_first
    second_refs = second["file_results"][0]["reference_results"]
    assert second_refs[0]["status"] == "skipped_deleted"

def test_automation_rollback_never_uses_whole_file_diff_without_stable_device_scope(tmp_path):
    """If the device cannot be identified safely, preserve the file and report scope failure."""
    original = (
        "- alias: Automatisatie zonder stabiele id\n"
        "  entity_id: cover.rolluik_synthetic_device_1\n"
        "- alias: Andere automatisatie\n"
        "  entity_id: light.keuken\n"
    )
    migrated = original.replace(
        "cover.rolluik_synthetic_device_1", "cover.sdm_rolluik_synthetic_device_1"
    )
    current = migrated.replace("light.keuken", "light.keuken_aangepast")
    path = tmp_path / "automations.yaml"
    path.write_text(current, encoding="utf-8")
    result = restore_yaml_backups(
        tmp_path,
        [{
            "path": "automations.yaml",
            "original_text": original,
            "migrated_text": migrated,
            "original_sha256": hashlib.sha256(original.encode()).hexdigest(),
            "migrated_sha256": hashlib.sha256(migrated.encode()).hexdigest(),
            "mode": 0o644,
            "kind": "yaml_file",
        }],
        mappings=[{
            "original_entity_id": "cover.rolluik_synthetic_device_1",
            "sdm_entity_id": "cover.sdm_rolluik_synthetic_device_1",
        }],
    )
    assert result["success"] is False
    assert result["failed_files"][0]["reason"] == "rollback_automation_reference_scope_unavailable"
    assert path.read_text(encoding="utf-8") == current


@pytest.mark.asyncio
async def test_every_rollback_retry_writes_attempt_and_outcome_log_events(monkeypatch):
    from custom_components.smart_device_manager.core import migration_execution

    class Storage:
        migration_lock = asyncio.Lock()

        def __init__(self):
            self.events = []

        def get_recovery_transaction(self, transaction_id):
            return {
                "id": transaction_id,
                "metadata": {"logical_device_name": "Test Cover 2"},
            }

        async def async_set_recovery_artifact_retention_choice(self, transaction_id, keep):
            return {"id": transaction_id, "metadata": {"keep_recovery_files": keep}}

        async def async_add_log_event(self, **event):
            self.events.append(event)

    storage = Storage()
    monkeypatch.setattr(
        migration_execution,
        "_mark_rollback_in_progress",
        lambda _storage, transaction_id: transaction_id,
    )
    monkeypatch.setattr(
        migration_execution,
        "_unmark_rollback_in_progress",
        lambda _active, _transaction_id: None,
    )

    async def pending_result(*_args, **_kwargs):
        return {
            "id": "transaction-1",
            "status": "rollback_pending",
            "rollback_verification": {"success": False, "partial": True},
        }

    monkeypatch.setattr(
        migration_execution,
        "_async_rollback_yaml_migration_locked",
        pending_result,
    )

    result = await migration_execution.async_rollback_yaml_migration(
        object(), storage, "transaction-1"
    )

    assert result["status"] == "rollback_pending"
    assert [event["title"] for event in storage.events] == [
        "Terugmigratiepoging gestart",
        "Terugmigratiepoging gedeeltelijk",
    ]
    assert all(event["reference"] == "transaction-1" for event in storage.events)
    assert all(
        event["logical_device_name"] == "Test Cover 2"
        for event in storage.events
    )


@pytest.mark.asyncio
async def test_failed_rollback_attempt_is_logged_before_error_is_reraised(monkeypatch):
    from custom_components.smart_device_manager.core import migration_execution

    class Storage:
        migration_lock = asyncio.Lock()

        def __init__(self):
            self.events = []

        def get_recovery_transaction(self, transaction_id):
            return {"id": transaction_id, "metadata": {}}

        async def async_set_recovery_artifact_retention_choice(self, transaction_id, keep):
            return {
                "id": transaction_id,
                "metadata": {"keep_recovery_files": keep},
            }

        async def async_add_log_event(self, **event):
            self.events.append(event)

    storage = Storage()
    monkeypatch.setattr(
        migration_execution,
        "_mark_rollback_in_progress",
        lambda _storage, transaction_id: transaction_id,
    )
    monkeypatch.setattr(
        migration_execution,
        "_unmark_rollback_in_progress",
        lambda _active, _transaction_id: None,
    )

    async def blocked_result(*_args, **_kwargs):
        raise MigrationFileError("rollback_conflict_file_changed")

    monkeypatch.setattr(
        migration_execution,
        "_async_rollback_yaml_migration_locked",
        blocked_result,
    )

    with pytest.raises(MigrationFileError, match="rollback_conflict_file_changed"):
        await migration_execution.async_rollback_yaml_migration(
            object(), storage, "transaction-2"
        )

    assert [event["title"] for event in storage.events] == [
        "Terugmigratiepoging gestart",
        "Terugmigratiepoging geblokkeerd",
    ]
    assert storage.events[-1]["severity"] == "error"
    assert storage.events[-1]["reference"] == "transaction-2"


def test_ui_group_member_selection_rejects_stale_and_duplicate_ids(hass):
    from homeassistant.config_entries import ConfigEntryState
    from pytest_homeassistant.common import MockConfigEntry

    from custom_components.smart_device_manager.core.group_migration import (
        build_ui_group_migration_plan_for_sources,
    )

    group = MockConfigEntry(
        domain="group",
        title="Testgroep",
        options={"group_type": "cover", "entities": ["cover.physical"]},
    )
    group.add_to_hass(hass)
    object.__setattr__(group, "state", ConfigEntryState.LOADED)
    inventory = {
        "scan_status": "complete",
        "items": [{
            "config_entry_id": group.entry_id,
            "name": "Testgroep",
            "entity_ids": ["cover.testgroep"],
            "group_type": "cover",
            "members": ["cover.physical"],
            "compatibility": {
                "status": "compatible",
                "allowed_member_domains": ["cover"],
            },
        }],
    }
    source_targets = {"cover.physical": "cover.sdm"}
    preview = build_ui_group_migration_plan_for_sources(
        hass, inventory, source_targets
    )
    reference_id = preview["items"][0]["member_references"][0]["item_id"]

    with pytest.raises(ValueError, match="group_reference_selection_stale"):
        build_ui_group_migration_plan_for_sources(
            hass, inventory, source_targets,
            selected_reference_ids=["unknown-reference"],
        )
    with pytest.raises(ValueError, match="group_reference_selection_duplicate"):
        build_ui_group_migration_plan_for_sources(
            hass, inventory, source_targets,
            selected_reference_ids=[reference_id, reference_id],
        )


async def test_ui_group_member_selection_rechecks_current_group_configuration(hass):
    from homeassistant.config_entries import ConfigEntryState
    from pytest_homeassistant.common import MockConfigEntry

    from custom_components.smart_device_manager.core.group_migration import (
        build_ui_group_migration_plan_for_sources,
    )

    group = MockConfigEntry(
        domain="group",
        title="Testgroep",
        options={"group_type": "cover", "entities": ["cover.physical"]},
    )
    group.add_to_hass(hass)
    object.__setattr__(group, "state", ConfigEntryState.LOADED)
    inventory = {
        "scan_status": "complete",
        "items": [{
            "config_entry_id": group.entry_id,
            "name": "Testgroep",
            "entity_ids": ["cover.testgroep"],
            "group_type": "cover",
            "members": ["cover.physical"],
            "compatibility": {
                "status": "compatible",
                "allowed_member_domains": ["cover"],
            },
        }],
    }
    hass.config_entries.async_update_entry(
        group,
        options={"group_type": "cover", "entities": ["cover.manual"]},
    )
    await hass.async_block_till_done()
    object.__setattr__(group, "state", ConfigEntryState.LOADED)

    plan = build_ui_group_migration_plan_for_sources(
        hass, inventory, {"cover.physical": "cover.sdm"}
    )

    assert plan["blocked"] == 1
    assert plan["items"][0]["status"] == "blocked"
    assert plan["items"][0]["reason"] == "group_members_changed_after_discovery"


async def test_partial_ui_group_member_migration_rolls_back_only_selected_reference(hass):
    from homeassistant.config_entries import ConfigEntryState
    from pytest_homeassistant.common import MockConfigEntry

    from custom_components.smart_device_manager.core.migration_execution import (
        async_apply_yaml_migration,
        async_rollback_yaml_migration,
    )
    from custom_components.smart_device_manager.core.storage import SDMStorage

    original_options = {
        "group_type": "cover",
        "entities": ["cover.physical_first", "cover.physical_second"],
        "custom_option": "preserve",
    }
    migrated_options = {
        "group_type": "cover",
        "entities": ["cover.sdm_first", "cover.physical_second"],
        "custom_option": "preserve",
    }
    member_references = [
        {
            "item_id": "group-member-first",
            "member_index": 0,
            "original_member_entity_id": "cover.physical_first",
            "source_entity_id": "cover.physical_first",
            "target_entity_id": "cover.sdm_first",
            "status": "ready",
            "selected": True,
        },
        {
            "item_id": "group-member-second",
            "member_index": 1,
            "original_member_entity_id": "cover.physical_second",
            "source_entity_id": "cover.physical_second",
            "target_entity_id": "cover.sdm_second",
            "status": "ready",
            "selected": False,
        },
    ]
    group = MockConfigEntry(
        domain="group", title="Rolluiken groep", options=original_options
    )
    group.add_to_hass(hass)
    object.__setattr__(group, "state", ConfigEntryState.LOADED)
    storage = SDMStorage(hass)
    await storage.async_load()
    plan = {
        "status": "ready_for_review",
        "scan_complete": True,
        "blocked": 0,
        "unresolved_dynamic_references": 0,
        "scan_errors": 0,
        "ready": 1,
        "writes_performed": 0,
        "items": [],
        "group_selected_reference_ids": ["group-member-first"],
        "group_migration": {
            "items": [{
                "config_entry_id": group.entry_id,
                "name": "Rolluiken groep",
                "status": "ready",
                "member_references": member_references,
            }],
        },
    }
    transaction = await async_apply_yaml_migration(
        hass,
        storage,
        plan,
        group_changes=[{
            "status": "ready",
            "config_entry_id": group.entry_id,
            "original_options": original_options,
            "migrated_options": migrated_options,
            "member_references": member_references,
        }],
    )

    assert transaction["status"] == "verified"
    assert dict(group.options) == migrated_options
    assert transaction["mappings"] == [{
        "original_entity_id": "cover.physical_first",
        "sdm_entity_id": "cover.sdm_first",
    }]
    group_transaction_item = next(
        item for item in transaction["items"]
        if item.get("kind") == "group_config_entry"
    )
    assert group_transaction_item["rollback_references"] == [{
        "member_index": 0,
        "original_entity_id": "cover.physical_first",
        "source_entity_id": "cover.physical_first",
        "target_entity_id": "cover.sdm_first",
    }]
    decisions = transaction["metadata"]["group_reference_decisions"]
    assert [item["decision"] for item in decisions] == ["selected", "skipped"]

    # A later user addition must survive rollback, and the skipped second
    # physical member must never be treated as an SDM rollback target.
    hass.config_entries.async_update_entry(
        group,
        options={
            **migrated_options,
            "entities": ["cover.sdm_first", "cover.physical_second", "light.new"],
            "custom_option": "user-updated",
        },
    )
    restored = await async_rollback_yaml_migration(hass, storage, transaction["id"])

    assert restored["status"] == "rolled_back"
    assert dict(group.options) == {
        "group_type": "cover",
        "entities": ["cover.physical_first", "cover.physical_second", "light.new"],
        "custom_option": "user-updated",
    }

async def test_partial_source_transaction_can_apply_and_rollback_despite_global_scan_blockers(
    hass, monkeypatch,
):
    from pathlib import Path

    from custom_components.smart_device_manager.core.migration_execution import (
        async_apply_yaml_migration,
        async_rollback_yaml_migration,
    )
    from custom_components.smart_device_manager.core.storage import SDMStorage

    _register_partial_rollback_sources(
        hass, monkeypatch, {"partial-child-capability": "light.physical_lamp"}
    )
    path = Path(hass.config.config_dir) / "sdm_partial_source_transaction.yaml"
    original = "entity_id: light.physical_lamp\n"
    path.write_text(original, encoding="utf-8")
    item = _plan_item(
        path.name, original, "light.physical_lamp", "light.sdm_partial_lamp"
    )
    item.update({
        "item_id": "partial-source-reference",
        "target_entity_id": "light.sdm_partial_lamp",
    })
    plan = {
        "status": "review_required",
        "scan_complete": False,
        "blocked": 3,
        "unresolved_dynamic_references": 2,
        "scan_errors": 1,
        "ready": 1,
        "writes_performed": 0,
        "items": [item],
        "yaml_selected_reference_ids": ["partial-source-reference"],
        "partial_migration": True,
        "partial_origin_parent_id": "origin-parent",
        "partial_origin_source_id": "origin-capability",
        "partial_child_logical_id": "partial-child-capability",
        "source_logical_id": "partial-child-capability",
        "partial_source_entity_id": "light.physical_lamp",
        "logical_device_id": "partial-child-capability",
        "logical_device_ids": ["partial-child-capability"],
        "logical_device_name": "Partial source",
    }
    storage = SDMStorage(hass)
    await storage.async_load()

    try:
        transaction = await async_apply_yaml_migration(hass, storage, plan)
        assert transaction["status"] == "verified"
        assert path.read_text(encoding="utf-8") == (
            "entity_id: light.sdm_partial_lamp\n"
        )
        persisted = storage.get_recovery_transaction(transaction["id"])
        assert persisted["metadata"]["partial_migration"] is True
        assert persisted["metadata"]["rollback_scope"] == "source"
        assert persisted["metadata"]["source_logical_id"] == (
            "partial-child-capability"
        )
        assert persisted["metadata"]["partial_origin_parent_id"] == "origin-parent"

        restored = await async_rollback_yaml_migration(
            hass, storage, transaction["id"]
        )
        assert restored["status"] == "rolled_back"
        assert path.read_text(encoding="utf-8") == original
    finally:
        path.unlink(missing_ok=True)



async def test_partial_migration_rollback_requires_source_replacement_to_be_rolled_back_first(
    hass, monkeypatch
):
    from pathlib import Path
    from types import SimpleNamespace

    from homeassistant.config_entries import ConfigEntryState
    from homeassistant.helpers import entity_registry as er

    from custom_components.smart_device_manager.const import (
        CONF_SOURCE_PRIMARY,
        DOMAIN,
        SUBENTRY_LOGICAL_DEVICE,
    )
    from custom_components.smart_device_manager.core.migration_execution import (
        MigrationFileError,
        async_apply_yaml_migration,
        async_rollback_yaml_migration,
    )
    from custom_components.smart_device_manager.core.storage import SDMStorage

    path = Path(hass.config.config_dir) / "scripts.yaml"
    original = "entity_id: light.physical_a\n"
    path.write_text(original, encoding="utf-8")
    source_entity_id = "light.physical_a"
    registry = er.async_get(hass)
    registry.async_get_or_create(
        "light", "test", "physical_a", suggested_object_id="physical_a"
    )
    source_subentry = SimpleNamespace(
        subentry_type=SUBENTRY_LOGICAL_DEVICE,
        data={CONF_SOURCE_PRIMARY: source_entity_id},
    )
    entry = SimpleNamespace(
        state=ConfigEntryState.LOADED,
        subentries={"child-source-a": source_subentry},
    )
    monkeypatch.setattr(
        hass.config_entries,
        "async_entries",
        lambda domain=None: [entry] if domain == DOMAIN else [],
    )

    item = _plan_item(path.name, original, source_entity_id, "light.sdm_a")
    item["item_id"] = "partial-source-a"
    item["target_entity_id"] = "light.sdm_a"
    plan = {
        "status": "review_required",
        "scan_complete": False,
        "blocked": 1,
        "unresolved_dynamic_references": 1,
        "scan_errors": 1,
        "ready": 1,
        "writes_performed": 0,
        "items": [item],
        "yaml_selected_reference_ids": [item["item_id"]],
        "partial_migration": True,
        "partial_origin_parent_id": "origin-parent",
        "partial_origin_source_id": "origin-source-a",
        "partial_child_logical_id": "child-source-a",
        "source_logical_id": "child-source-a",
        "partial_source_entity_id": source_entity_id,
        "logical_device_id": "child-source-a",
        "logical_device_ids": ["child-source-a"],
        "logical_device_name": "Partial source",
    }
    storage = SDMStorage(hass)
    await storage.async_load()

    try:
        transaction = await async_apply_yaml_migration(hass, storage, plan)
        assert "light.sdm_a" in path.read_text(encoding="utf-8")

        # A physical source replacement must be rolled back before the
        # migration rollback can restore references to the original source.
        source_subentry.data[CONF_SOURCE_PRIMARY] = "light.replacement_a"
        with pytest.raises(MigrationFileError, match="rollback_partial_source_changed"):
            await async_rollback_yaml_migration(hass, storage, transaction["id"])
        assert "light.sdm_a" in path.read_text(encoding="utf-8")

        source_subentry.data[CONF_SOURCE_PRIMARY] = source_entity_id
        restored = await async_rollback_yaml_migration(hass, storage, transaction["id"])
        assert restored["status"] == "rolled_back"
        assert path.read_text(encoding="utf-8") == original
    finally:
        path.unlink(missing_ok=True)


async def test_partial_source_rollbacks_are_independent_in_one_stable_yaml_file(
    hass, monkeypatch,
):
    from pathlib import Path

    from custom_components.smart_device_manager.core.migration_execution import (
        async_apply_yaml_migration,
        async_rollback_yaml_migration,
    )
    from custom_components.smart_device_manager.core.storage import SDMStorage

    _register_partial_rollback_sources(
        hass,
        monkeypatch,
        {
            "child-source-a": "light.physical_a",
            "child-source-b": "light.physical_b",
        },
    )
    path = Path(hass.config.config_dir) / "scripts.yaml"
    original = (
        "- id: script_source_a\n"
        "  sequence:\n"
        "    - service: light.turn_on\n"
        "      target:\n"
        "        entity_id: light.physical_a\n"
        "- id: script_source_b\n"
        "  sequence:\n"
        "    - service: light.turn_on\n"
        "      target:\n"
        "        entity_id: light.physical_b\n"
    )
    path.write_text(original, encoding="utf-8")
    storage = SDMStorage(hass)
    await storage.async_load()

    def partial_plan(text, source, target, source_id):
        item = _plan_item(path.name, text, source, target)
        item.update({
            "item_id": f"partial-{source_id}",
            "target_entity_id": target,
        })
        return {
            "status": "review_required",
            "scan_complete": False,
            "blocked": 2,
            "unresolved_dynamic_references": 1,
            "scan_errors": 1,
            "ready": 1,
            "writes_performed": 0,
            "items": [item],
            "yaml_selected_reference_ids": [item["item_id"]],
            "partial_migration": True,
            "partial_origin_parent_id": "origin-parent",
            "partial_origin_source_id": f"origin-{source_id}",
            "partial_child_logical_id": source_id,
            "source_logical_id": source_id,
            "partial_source_entity_id": source,
            "logical_device_id": source_id,
            "logical_device_ids": [source_id],
            "logical_device_name": source_id,
        }

    try:
        transaction_a = await async_apply_yaml_migration(
            hass, storage,
            partial_plan(original, "light.physical_a", "light.sdm_a", "child-source-a"),
        )
        after_a = path.read_text(encoding="utf-8")
        assert "light.sdm_a" in after_a
        assert "light.physical_b" in after_a

        transaction_b = await async_apply_yaml_migration(
            hass, storage,
            partial_plan(after_a, "light.physical_b", "light.sdm_b", "child-source-b"),
        )
        after_b = path.read_text(encoding="utf-8")
        assert "light.sdm_a" in after_b
        assert "light.sdm_b" in after_b

        rollback_a = await async_rollback_yaml_migration(hass, storage, transaction_a["id"])
        assert rollback_a["status"] == "rolled_back"
        after_rollback_a = path.read_text(encoding="utf-8")
        assert "light.physical_a" in after_rollback_a
        assert "light.sdm_b" in after_rollback_a
        assert "light.sdm_a" not in after_rollback_a

        rollback_b = await async_rollback_yaml_migration(hass, storage, transaction_b["id"])
        assert rollback_b["status"] == "rolled_back"
        assert path.read_text(encoding="utf-8") == original
    finally:
        path.unlink(missing_ok=True)



def test_preexisting_sdm_reference_manifest_tracks_entity_device_and_registry_ids():
    original = """- id: existing_sdm_automation
  actions:
    - action: cover.open_cover
      target:
        entity_id: cover.sdm_blind
        device_id: sdm-device-id
    - device_id: sdm-device-id
      domain: cover
      entity_id: sdm-entity-registry-id
      type: open
"""
    references = [
        {
            "path": "automations.yaml",
            "entity_id": "cover.blind",
            "target_entity_id": "cover.sdm_blind",
            "reference_type": "entity_id",
            "status": "ready",
        },
        {
            "path": "automations.yaml",
            "entity_id": "physical-device-id",
            "target_entity_id": "sdm-device-id",
            "reference_type": "device_id",
            "status": "ready",
        },
        {
            "path": "automations.yaml",
            "entity_id": "physical-entity-registry-id",
            "target_entity_id": "sdm-entity-registry-id",
            "reference_type": "entity_registry_id",
            "status": "ready",
        },
    ]

    manifest = _preexisting_sdm_reference_manifest(original, references)

    assert {item["reference_type"] for item in manifest} == {
        "entity_id", "device_id", "entity_registry_id"
    }
    assert {item["restore_entity_id"] for item in manifest} == {
        "cover.blind", "physical-device-id", "physical-entity-registry-id"
    }
    assert all(
        item["root_item_id"] == "existing_sdm_automation" for item in manifest
    )
    assert len({item["item_id"] for item in manifest}) == 4


@pytest.mark.parametrize(
    ("restore_preexisting", "expected_existing"),
    [
        (False, "cover.sdm_blind"),
        (True, "cover.blind"),
    ],
)
def test_rollback_optionally_restores_preexisting_sdm_references(
    tmp_path, restore_preexisting, expected_existing
):
    original = """- id: existing_sdm_automation
  actions:
    - action: cover.open_cover
      target:
        entity_id: cover.sdm_blind
        device_id: sdm-device-id
    - device_id: sdm-device-id
      domain: cover
      entity_id: sdm-entity-registry-id
      type: open
- id: physical_automation
  actions:
    - action: cover.open_cover
      target:
        entity_id: cover.blind
        device_id: physical-device-id
    - device_id: physical-device-id
      domain: cover
      entity_id: physical-entity-registry-id
      type: open
"""
    migrated = (
        original.replace("cover.blind", "cover.sdm_blind")
        .replace("physical-device-id", "sdm-device-id")
        .replace("physical-entity-registry-id", "sdm-entity-registry-id")
    )
    preexisting = _preexisting_sdm_reference_manifest(
        original,
        [
            {
                "path": "automations.yaml",
                "entity_id": "cover.blind",
                "target_entity_id": "cover.sdm_blind",
                "reference_type": "entity_id",
                "status": "ready",
            },
            {
                "path": "automations.yaml",
                "entity_id": "physical-device-id",
                "target_entity_id": "sdm-device-id",
                "reference_type": "device_id",
                "status": "ready",
            },
            {
                "path": "automations.yaml",
                "entity_id": "physical-entity-registry-id",
                "target_entity_id": "sdm-entity-registry-id",
                "reference_type": "entity_registry_id",
                "status": "ready",
            },
        ],
    )
    current_path = tmp_path / "automations.yaml"
    current_path.write_text(migrated, encoding="utf-8")
    rollback_references = [
        {
            "item_id": "new-physical-reference",
            "field": "[1].actions[0].target.entity_id",
            "path": "[1].actions[0].target.entity_id",
            "root_item_id": "physical_automation",
            "entity_id": "cover.blind",
            "target_entity_id": "cover.sdm_blind",
            "reference_type": "entity_id",
        },
        {
            "item_id": "new-physical-device-reference",
            "field": "[1].actions[0].target.device_id",
            "path": "[1].actions[0].target.device_id",
            "root_item_id": "physical_automation",
            "entity_id": "physical-device-id",
            "target_entity_id": "sdm-device-id",
            "reference_type": "device_id",
        },
        {
            "item_id": "new-physical-device-action-reference",
            "field": "[1].actions[1].device_id",
            "path": "[1].actions[1].device_id",
            "root_item_id": "physical_automation",
            "entity_id": "physical-device-id",
            "target_entity_id": "sdm-device-id",
            "reference_type": "device_id",
        },
        {
            "item_id": "new-physical-entity-registry-reference",
            "field": "[1].actions[1].entity_id",
            "path": "[1].actions[1].entity_id",
            "root_item_id": "physical_automation",
            "entity_id": "physical-entity-registry-id",
            "target_entity_id": "sdm-entity-registry-id",
            "reference_type": "entity_registry_id",
        },
    ]

    result = restore_yaml_backups(
        tmp_path,
        [{
            "path": "automations.yaml",
            "original_text": original,
            "migrated_text": migrated,
            "original_sha256": hashlib.sha256(original.encode()).hexdigest(),
            "migrated_sha256": hashlib.sha256(migrated.encode()).hexdigest(),
            "rollback_references": rollback_references,
            "preexisting_sdm_references": preexisting,
            "mode": 0o600,
            "kind": "yaml_file",
        }],
        restore_preexisting_sdm_references=restore_preexisting,
    )

    restored = current_path.read_text(encoding="utf-8")
    assert result["success"] is True
    assert "entity_id: cover.blind" in restored
    assert "device_id: physical-device-id" in restored
    assert "entity_id: physical-entity-registry-id" in restored
    assert f"entity_id: {expected_existing}" in restored
    if restore_preexisting:
        assert "entity_id: cover.sdm_blind" not in restored
        assert "device_id: sdm-device-id" not in restored
        assert "entity_id: sdm-entity-registry-id" not in restored
    else:
        assert restored.count("entity_id: cover.sdm_blind") == 1
        assert restored.count("device_id: sdm-device-id") == 2
        assert restored.count("entity_id: sdm-entity-registry-id") == 1
        assert any(
            item.get("status") == "preserved"
            for item in result["file_results"][0]["reference_results"]
        )



@pytest.mark.parametrize("initial_status", [
    "backed_up", "applying", "verified", "rollback_pending", "failed", "rolled_back"
])
@pytest.mark.asyncio
async def test_fully_verified_rollback_is_reconciled_before_retention_choice(
    monkeypatch, initial_status,
):
    """A completed result survives a crash between verification and status persistence."""
    from custom_components.smart_device_manager.core import migration_execution

    completed = {
        "id": "transaction-already-complete",
        "status": initial_status,
        "metadata": {
            "logical_device_name": "Test Cover 1",
            "keep_recovery_files": False,
        },
        "rollback_verification": {
            "success": True,
            "partial": False,
            "failed_files": [],
            "component_results": [{"component": "file", "status": "restored"}],
        },
    }

    class Storage:
        migration_lock = asyncio.Lock()

        def __init__(self):
            self.events = []
            self.retention_choice_calls = 0
            self.status_reconciliation_calls = 0

        def get_recovery_transaction(self, transaction_id):
            assert transaction_id == completed["id"]
            return completed

        async def async_update_recovery_transaction(self, transaction_id, **changes):
            assert transaction_id == completed["id"]
            self.status_reconciliation_calls += 1
            completed.update(changes)
            return completed

        async def async_set_recovery_artifact_retention_choice(self, *_args):
            self.retention_choice_calls += 1
            raise AssertionError("A completed rollback's retention choice is immutable")

        async def async_discard_recovery_backups_after_rollback(self, *_args):
            return 0

        async def async_add_log_event(self, **event):
            self.events.append(event)

    storage = Storage()
    rollback_calls = []
    monkeypatch.setattr(
        migration_execution,
        "_mark_rollback_in_progress",
        lambda _storage, transaction_id: transaction_id,
    )
    monkeypatch.setattr(
        migration_execution,
        "_unmark_rollback_in_progress",
        lambda _active, _transaction_id: None,
    )

    async def should_not_run(*_args, **_kwargs):
        rollback_calls.append(True)
        raise AssertionError("A fully verified rollback must not execute again")

    monkeypatch.setattr(
        migration_execution,
        "_async_rollback_yaml_migration_locked",
        should_not_run,
    )

    result = await migration_execution.async_rollback_yaml_migration(
        object(),
        storage,
        completed["id"],
        keep_recovery_files=True,
    )

    assert result["status"] == "rolled_back"
    assert result["rollback_verification"]["success"] is True
    assert storage.status_reconciliation_calls == (
        0 if initial_status == "rolled_back"
        else 1 if initial_status == "rollback_pending"
        else 2
    )
    assert storage.retention_choice_calls == 0
    assert rollback_calls == []
    assert storage.events[0]["title"] == "Terugmigratie al volledig bevestigd"
    assert storage.events[-1]["title"] == "Terugmigratiepoging afgerond"
    assert storage.events[0]["severity"] == "info"


async def test_rollback_retry_preserves_existing_keep_recovery_choice(monkeypatch):
    """A stale retry cannot downgrade a persisted keep-backups decision."""
    from custom_components.smart_device_manager.core import migration_execution

    transaction = {
        "id": "transaction-retention-retry",
        "status": "rollback_pending",
        "metadata": {
            "logical_device_name": "Test Cover 1",
            "keep_recovery_files": True,
        },
        "rollback_verification": {
            "success": False,
            "partial": True,
            "failed_files": [{"path": "automations.yaml", "reason": "pending"}],
        },
    }

    class Storage:
        migration_lock = asyncio.Lock()

        def __init__(self):
            self.events = []
            self.retention_choices = []

        def get_recovery_transaction(self, transaction_id):
            assert transaction_id == transaction["id"]
            return transaction

        async def async_set_recovery_artifact_retention_choice(self, transaction_id, keep):
            assert transaction_id == transaction["id"]
            self.retention_choices.append(keep)
            if keep is not transaction["metadata"]["keep_recovery_files"]:
                raise ValueError("Keuze voor bewaren van herstelbestanden ligt al vast")
            return transaction

        async def async_add_log_event(self, **event):
            self.events.append(event)

    storage = Storage()
    monkeypatch.setattr(
        migration_execution,
        "_mark_rollback_in_progress",
        lambda _storage, transaction_id: transaction_id,
    )
    monkeypatch.setattr(
        migration_execution,
        "_unmark_rollback_in_progress",
        lambda _active, _transaction_id: None,
    )

    async def remain_pending(*_args, **_kwargs):
        return {
            "status": "rollback_pending",
            "success": False,
            "rollback_verification": transaction["rollback_verification"],
        }

    monkeypatch.setattr(
        migration_execution,
        "_async_rollback_yaml_migration_locked",
        remain_pending,
    )

    result = await migration_execution.async_rollback_yaml_migration(
        object(),
        storage,
        transaction["id"],
        keep_recovery_files=False,
    )

    assert result["status"] == "rollback_pending"
    assert storage.retention_choices == [True]



@pytest.mark.asyncio
async def test_timed_migration_step_logs_duration_and_returns_result(caplog):
    """A slow migration dependency has an identifiable start and completion."""
    from custom_components.smart_device_manager.core.migration_execution import _async_timed_step

    caplog.set_level(
        "INFO",
        logger="custom_components.smart_device_manager.core.migration_execution",
    )

    async def operation():
        return "complete"

    assert await _async_timed_step("test.dependency", operation()) == "complete"
    messages = [record.getMessage() for record in caplog.records]
    assert any("SDM migration step started: test.dependency" in m for m in messages)
    assert any("SDM migration step completed: test.dependency duration_ms=" in m for m in messages)


@pytest.mark.asyncio
async def test_timed_migration_step_logs_failure_and_reraises(caplog):
    """A failed migration dependency is logged without changing its exception."""
    from custom_components.smart_device_manager.core.migration_execution import _async_timed_step

    caplog.set_level(
        "WARNING",
        logger="custom_components.smart_device_manager.core.migration_execution",
    )

    async def operation():
        raise RuntimeError("controlled failure")

    with pytest.raises(RuntimeError, match="controlled failure"):
        await _async_timed_step("test.dependency", operation())

    assert any(
        "SDM migration step failed: test.dependency" in record.getMessage()
        for record in caplog.records
    )



@pytest.mark.asyncio
async def test_automation_reload_timing_is_logged(caplog):
    """The service call has a distinct start and completion log."""
    from custom_components.smart_device_manager.core.migration_execution import (
        _async_reload_automations_if_needed,
    )

    calls = []

    class Services:
        async def async_call(self, domain, service, data, *, blocking):
            calls.append((domain, service, data, blocking))

    class Hass:
        services = Services()

    caplog.set_level(
        "INFO",
        logger="custom_components.smart_device_manager.core.migration_execution",
    )
    assert await _async_reload_automations_if_needed(Hass(), True) is True
    assert calls == [("automation", "reload", {}, True)]
    messages = [record.getMessage() for record in caplog.records]
    assert any("SDM migration step started: automation.reload" in m for m in messages)
    assert any("SDM migration step completed: automation.reload duration_ms=" in m for m in messages)


@pytest.mark.asyncio
async def test_automation_reload_not_required_is_not_logged(caplog):
    """A migration without automation changes does not call or log a reload."""
    from custom_components.smart_device_manager.core.migration_execution import (
        _async_reload_automations_if_needed,
    )

    class Hass:
        class Services:
            async def async_call(self, *_args, **_kwargs):
                raise AssertionError("automation.reload must not run")

        services = Services()

    caplog.set_level(
        "INFO",
        logger="custom_components.smart_device_manager.core.migration_execution",
    )
    assert await _async_reload_automations_if_needed(Hass(), False) is False
    assert not any("automation.reload" in record.getMessage() for record in caplog.records)



@pytest.mark.asyncio
async def test_timed_migration_step_logs_cancellation_and_reraises(caplog):
    """Cancellation is identified separately from an operation failure."""
    from custom_components.smart_device_manager.core.migration_execution import _async_timed_step

    started = asyncio.Event()

    async def operation():
        started.set()
        await asyncio.Event().wait()

    caplog.set_level(
        "INFO",
        logger="custom_components.smart_device_manager.core.migration_execution",
    )
    task = asyncio.create_task(_async_timed_step("test.cancelled_dependency", operation()))
    await started.wait()
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    messages = [record.getMessage() for record in caplog.records]
    assert any("SDM migration step started: test.cancelled_dependency" in m for m in messages)
    assert any("SDM migration step cancelled: test.cancelled_dependency duration_ms=" in m for m in messages)
    assert not any("SDM migration step failed: test.cancelled_dependency" in m for m in messages)



@pytest.mark.asyncio
async def test_migration_lock_wait_logs_cancellation(caplog):
    """Cancellation while queued for the migration lock has a terminal timing log."""
    from custom_components.smart_device_manager.core.migration_execution import (
        async_apply_yaml_migration,
    )

    class Storage:
        migration_lock = asyncio.Lock()

    storage = Storage()
    await storage.migration_lock.acquire()
    caplog.set_level(
        "INFO",
        logger="custom_components.smart_device_manager.core.migration_execution",
    )
    task = asyncio.create_task(async_apply_yaml_migration(object(), storage, {}))
    await asyncio.sleep(0)
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    storage.migration_lock.release()
    messages = [record.getMessage() for record in caplog.records]
    assert any("SDM migration step started: migration_lock_wait" in m for m in messages)
    assert any("SDM migration step cancelled: migration_lock_wait duration_ms=" in m for m in messages)


def test_missing_storage_dashboard_is_skipped_and_never_recreated(tmp_path):
    original_text = json.dumps({
        "version": 1,
        "minor_version": 1,
        "key": "lovelace",
        "data": {"config": {"views": []}},
    }, separators=(",", ":"))
    backup = {
        "path": ".storage/lovelace.dashboard_test",
        "original_text": original_text,
        "original_sha256": hashlib.sha256(original_text.encode()).hexdigest(),
        "migrated_sha256": hashlib.sha256(b"migrated").hexdigest(),
        "mode": 0o600,
        "kind": "dashboard_storage",
    }

    first = restore_yaml_backups(tmp_path, [backup])

    assert first["success"] is True
    assert first["failed_files"] == []
    assert first["file_results"] == [{
        "path": ".storage/lovelace.dashboard_test",
        "status": "skipped",
        "reason": "dashboard_storage_file_missing_manual_backup_required",
    }]
    path = tmp_path / ".storage" / "lovelace.dashboard_test"
    assert not path.exists()

    # Even if the user later restores a file from a Home Assistant backup,
    # retrying SDM rollback must not overwrite or recreate it from SDM data.
    path.parent.mkdir(parents=True)
    ha_backup_content = '{"restored":"by_home_assistant_backup"}'
    path.write_text(ha_backup_content, encoding="utf-8")
    second = restore_yaml_backups(
        tmp_path,
        [backup],
        previous_file_results=first["file_results"],
    )

    assert second["success"] is True
    assert second["failed_files"] == []
    assert second["file_results"] == first["file_results"]
    assert path.read_text(encoding="utf-8") == ha_backup_content


def test_dashboard_runtime_preflight_failure_is_not_a_file_restore_failure():
    from custom_components.smart_device_manager.core.migration_execution import (
        _rollback_component_results,
    )

    backup = {
        "path": ".storage/lovelace.dashboard_test",
        "kind": "dashboard_storage",
    }
    result = {
        "file_results": [{
            "path": backup["path"],
            "status": "not_run",
            "reason": "dashboard_runtime_restore_unavailable",
        }],
        "dashboard_runtime_results": [{
            "path": backup["path"],
            "status": "failed",
            "reason": "dashboard_runtime_restore_unavailable",
        }],
    }

    components = _rollback_component_results([backup], result)

    assert components == [
        {
            "component": "file",
            "path": backup["path"],
            "status": "not_run",
            "raw_status": "not_run",
            "reason": "dashboard_runtime_restore_unavailable",
            "reference_results": [],
        },
        {
            "component": "dashboard_runtime",
            "path": backup["path"],
            "status": "failed",
            "raw_status": "failed",
            "reason": "dashboard_runtime_restore_unavailable",
        },
    ]

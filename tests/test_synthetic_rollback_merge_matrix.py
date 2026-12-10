"""Adversarial rollback merge cases based on synthetic entity mappings."""

import hashlib
import json
from pathlib import Path


import pytest
import yaml

from custom_components.smart_device_manager.core.migration_errors import MigrationFileError
from custom_components.smart_device_manager.core.migration_files import restore_yaml_backups
from custom_components.smart_device_manager.core.migration_rollback import (
    _dashboard_path_parts,
    _dashboard_set_path,
    _merge_yaml_rollback_text_by_entity_mapping,
)


FIXTURE = Path(__file__).parent / "fixtures" / "synthetic_rollback_regression.json"
MAPPING = {
    "original_entity_id": "cover.test_cover",
    "sdm_entity_id": "cover.sdm_test_cover",
}


def _fixture_texts():
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    transaction = next(
        item for item in fixture["transactions"]
        if item["id"] == "11111111-2222-4333-8444-555555555555"
    )
    return transaction["original_text"], transaction["migrated_text"], fixture["current_automations"]


def test_synthetic_snapshot_merge_preserves_user_edits_and_deleted_automations():
    original, migrated, current = _fixture_texts()
    # Add an unrelated user edit after the current snapshot was exported.
    edited = current.replace(
        "alias: Test cover automation",
        "alias: Test cover automation - manual edit",
    )
    assert edited != current

    merged = _merge_yaml_rollback_text_by_entity_mapping(
        original, migrated, edited, [MAPPING]
    )

    assert merged is not None
    assert merged.count("cover.test_cover") == 2
    assert "cover.sdm_test_cover" not in merged
    assert "cover.previous_device" in merged
    assert "cover.sdm_previous_device" not in merged
    assert "Test cover automation - manual edit" in merged
    assert "deleted_before_rollback_a" not in merged
    assert "deleted_before_rollback_b" not in merged
    assert "deleted_before_rollback_c" not in merged
    assert yaml.safe_load(merged)


def test_deleted_migrated_automation_is_not_recreated():
    original = """- id: 'keep'
  alias: Keep
  action:
    entity_id: cover.test_cover
- id: 'delete-me'
  alias: Migrated automation
  action:
    entity_id: cover.test_cover
"""
    migrated = original.replace(
        "cover.test_cover", "cover.sdm_test_cover"
    )
    current = """- id: 'keep'
  alias: Keep, edited by user
  action:
    entity_id: cover.sdm_test_cover
"""
    merged = _merge_yaml_rollback_text_by_entity_mapping(
        original, migrated, current, [MAPPING]
    )
    assert merged == """- id: 'keep'
  alias: Keep, edited by user
  action:
    entity_id: cover.test_cover
"""


def test_new_automation_with_same_sdm_entity_is_not_modified():
    original = """- id: 'existing'
  alias: Existing
  action:
    entity_id: cover.test_cover
"""
    migrated = original.replace(
        "cover.test_cover", "cover.sdm_test_cover"
    )
    current = migrated + """- id: 'new-after-migration'
  alias: New user automation
  action:
    entity_id: cover.sdm_test_cover
"""
    merged = _merge_yaml_rollback_text_by_entity_mapping(
        original, migrated, current, [MAPPING]
    )
    assert merged is not None
    parsed = yaml.safe_load(merged)
    assert parsed[0]["action"]["entity_id"] == "cover.test_cover"
    assert parsed[1]["action"]["entity_id"] == "cover.sdm_test_cover"


def test_new_action_before_migrated_action_is_preserved_and_original_is_restored():
    original = """- id: 'existing'
  alias: Existing
  actions:
  - action: cover.open_cover
    entity_id: cover.test_cover
"""
    migrated = original.replace(
        "cover.test_cover", "cover.sdm_test_cover"
    )
    # A user inserts a distinct action before the original migrated action.
    current = migrated.replace(
        "  actions:\n",
        "  actions:\n  - action: cover.close_cover\n"
        "    entity_id: cover.sdm_test_cover\n",
    )
    merged = _merge_yaml_rollback_text_by_entity_mapping(
        original, migrated, current, [MAPPING]
    )
    assert merged is not None
    actions = yaml.safe_load(merged)[0]["actions"]
    assert actions == [
        {
            "action": "cover.close_cover",
            "entity_id": "cover.sdm_test_cover",
        },
        {
            "action": "cover.open_cover",
            "entity_id": "cover.test_cover",
        },
    ]



def test_identical_added_action_in_same_automation_fails_closed():
    original = """- id: 'existing'
  alias: Existing
  actions:
  - action: cover.open_cover
    entity_id: cover.test_cover
"""
    migrated = original.replace(
        "cover.test_cover", "cover.sdm_test_cover"
    )
    # Two identical actions cannot be distinguished by content or position:
    # rollback must not guess which one was added after migration.
    current = migrated.replace(
        "  actions:\n",
        "  actions:\n  - action: cover.open_cover\n"
        "    entity_id: cover.sdm_test_cover\n",
    )
    assert current != migrated
    with pytest.raises(
        MigrationFileError,
        match="rollback_yaml_item_reference_ambiguous",
    ):
        _merge_yaml_rollback_text_by_entity_mapping(
            original, migrated, current, [MAPPING]
        )


def test_identical_added_action_fails_closed_through_file_restore(tmp_path):
    original = """- id: 'existing'
  alias: Existing
  actions:
  - action: cover.open_cover
    entity_id: cover.test_cover
"""
    migrated = original.replace(
        "cover.test_cover", "cover.sdm_test_cover"
    )
    current = migrated.replace(
        "  actions:\n",
        "  actions:\n  - action: cover.open_cover\n"
        "    entity_id: cover.sdm_test_cover\n",
    )
    assert current != migrated
    path = tmp_path / "automations.yaml"
    path.write_text(current, encoding="utf-8")
    item = {
        "path": "automations.yaml",
        "original_text": original,
        "migrated_text": migrated,
        "original_sha256": hashlib.sha256(original.encode("utf-8")).hexdigest(),
        "migrated_sha256": hashlib.sha256(migrated.encode("utf-8")).hexdigest(),
        "mode": 0o644,
        "kind": "yaml_file",
    }

    result = restore_yaml_backups(tmp_path, [item], mappings=[MAPPING])

    assert result["success"] is False
    assert result["failed_files"][0]["reason"] == (
        "rollback_yaml_item_reference_ambiguous"
    )
    assert path.read_text(encoding="utf-8") == current


def test_conflicting_mapping_for_same_sdm_entity_fails_closed():
    original = """- id: 'existing'
  alias: Existing
  action:
    entity_id: cover.test_cover
"""
    migrated = original.replace(
        "cover.test_cover", "cover.sdm_test_cover"
    )
    with pytest.raises(MigrationFileError, match="rollback_new_sdm_reference_ambiguous"):
        _merge_yaml_rollback_text_by_entity_mapping(
            original,
            migrated,
            migrated + "- id: 'new'\n  alias: New\n",
            [
                MAPPING,
                {
                    "original_entity_id": "cover.previous_device",
                    "sdm_entity_id": "cover.sdm_test_cover",
                },
            ],
        )


def test_snapshot_root_item_identity_mismatch_fails_closed():
    original = """- id: 'original-id'
  alias: Existing
  action:
    entity_id: cover.test_cover
"""
    migrated = original.replace(
        "original-id", "different-id"
    ).replace("cover.test_cover", "cover.sdm_test_cover")
    current = migrated + "# user edit\n"
    with pytest.raises(MigrationFileError, match="rollback_yaml_snapshot_identity_mismatch"):
        _merge_yaml_rollback_text_by_entity_mapping(
            original, migrated, current, [MAPPING]
        )



def _five_file_fixture():
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    transaction = next(
        item for item in fixture["transactions"]
        if item["id"] == "11111111-2222-4333-8444-555555555555"
    )
    return fixture, transaction


def _prepare_dashboard_current(original_text, reference, *, conflict=False):
    envelope = json.loads(original_text)
    config = envelope["data"]["config"]
    parts = _dashboard_path_parts(reference["location"])
    assert parts is not None
    _dashboard_set_path(
        config,
        parts,
        "cover.some_other_entity" if conflict else reference["target_entity_id"],
    )
    # Simulate an independent dashboard edit made after the migration.
    first_view = config["views"][0]
    if isinstance(first_view, dict):
        first_view["title"] = str(first_view.get("title", "View")) + " - user edit"
    return json.dumps(envelope, ensure_ascii=False, separators=(",", ":"))


def _five_file_restore_inputs(fixture, transaction, config_dir, *, conflict_path=None):
    files = []
    automation_path = config_dir / "automations.yaml"
    automation_path.write_text(fixture["current_automations"], encoding="utf-8")
    files.append({
        "path": "automations.yaml",
        "original_text": transaction["original_text"],
        "migrated_text": transaction["migrated_text"],
        "original_sha256": transaction["original_sha256"],
        "migrated_sha256": transaction["migrated_sha256"],
        "mode": 0o644,
        "kind": "yaml_file",
    })
    storage_dir = config_dir / ".storage"
    storage_dir.mkdir(parents=True, exist_ok=True)
    for dashboard in fixture["dashboards"]:
        path = config_dir / dashboard["path"]
        reference = dashboard["rollback_references"][0]
        current_text = _prepare_dashboard_current(
            dashboard["original_text"],
            reference,
            conflict=dashboard["path"] == conflict_path,
        )
        path.write_text(current_text, encoding="utf-8")
        files.append({
            "path": dashboard["path"],
            "original_text": dashboard["original_text"],
            "original_sha256": dashboard["original_sha256"],
            "migrated_sha256": dashboard["migrated_sha256"],
            "migrated_config_sha256": dashboard["migrated_config_sha256"],
            "rollback_references": dashboard["rollback_references"],
            "mode": dashboard["mode"],
            "kind": dashboard["kind"],
            "url_path": dashboard["url_path"],
        })
    return files


def test_complete_five_file_restore_preserves_dashboard_and_automation_edits(tmp_path):
    fixture, transaction = _five_file_fixture()
    files = _five_file_restore_inputs(fixture, transaction, tmp_path)

    result = restore_yaml_backups(
        tmp_path, files, mappings=[MAPPING]
    )

    assert result["success"] is True
    assert set(result["restored_files"]) == {
        "automations.yaml",
        ".storage/lovelace.dashboard_alpha",
        ".storage/lovelace.dashboard_beta",
        ".storage/lovelace.dashboard_gamma",
        ".storage/lovelace.tablet_dashboard_test",
    }
    restored_automations = (tmp_path / "automations.yaml").read_text(encoding="utf-8")
    assert restored_automations == fixture["current_automations"].replace(
        "cover.sdm_test_cover", "cover.test_cover"
    )
    assert "cover.previous_device" in restored_automations
    assert "cover.sdm_previous_device" not in restored_automations
    for dashboard in fixture["dashboards"]:
        restored = json.loads(
            (tmp_path / dashboard["path"]).read_text(encoding="utf-8")
        )
        config = restored["data"]["config"]
        reference = dashboard["rollback_references"][0]
        assert _dashboard_path_parts(reference["location"]) is not None
        value = config
        for part in _dashboard_path_parts(reference["location"]):
            value = value[part]
        assert value == reference["entity_id"]
        assert config["views"][0]["title"].endswith(" - user edit")


def test_partial_restore_restores_safe_files_when_one_dashboard_conflicts(tmp_path):
    fixture, transaction = _five_file_fixture()
    conflict_path = ".storage/lovelace.dashboard_gamma"
    files = _five_file_restore_inputs(
        fixture, transaction, tmp_path, conflict_path=conflict_path
    )

    try:
        result = restore_yaml_backups(tmp_path, files, mappings=[MAPPING])
    except MigrationFileError as err:
        pytest.fail(
            "A conflict in one dashboard must not block safe files from being "
            f"restored; rollback aborted instead with {err}"
        )

    # Partial completion must never be reported as a full success.
    assert result["success"] is False
    assert result["partial"] is True
    assert len(result["failed_files"]) == 1
    assert result["failed_files"][0]["path"] == conflict_path
    assert result["failed_files"][0]["reason"] == "rollback_conflict_file_changed"
    assert {item["path"] for item in result["file_results"] if item["status"] == "failed"} == {conflict_path}
    restored_automations = (tmp_path / "automations.yaml").read_text(encoding="utf-8")
    assert restored_automations == fixture["current_automations"].replace(
        "cover.sdm_test_cover", "cover.test_cover"
    )
    for dashboard in fixture["dashboards"]:
        current = json.loads(
            (tmp_path / dashboard["path"]).read_text(encoding="utf-8")
        )
        reference = dashboard["rollback_references"][0]
        value = current["data"]["config"]
        for part in _dashboard_path_parts(reference["location"]):
            value = value[part]
        if dashboard["path"] == conflict_path:
            assert value == "cover.some_other_entity"
        else:
            assert value == reference["entity_id"]

    # Once the user resolves the one conflicting reference, retry only needs
    # to complete that file; the already-restored files remain untouched.
    safe_paths = [item["path"] for item in files if item["path"] != conflict_path]
    safe_snapshots = {
        relative_path: (tmp_path / relative_path).read_bytes()
        for relative_path in safe_paths
    }
    conflict_dashboard = next(
        item for item in fixture["dashboards"] if item["path"] == conflict_path
    )
    resolved_text = _prepare_dashboard_current(
        conflict_dashboard["original_text"],
        conflict_dashboard["rollback_references"][0],
    )
    (tmp_path / conflict_path).write_text(resolved_text, encoding="utf-8")
    retried = restore_yaml_backups(
        tmp_path,
        files,
        mappings=[MAPPING],
        previous_file_results=result["file_results"],
    )
    assert retried["success"] is True
    assert retried["failed_files"] == []
    assert conflict_path in retried["restored_files"]
    assert set(retried["already_restored"]) == set(safe_paths)
    assert not set(retried["restored_files"]).intersection(safe_paths)
    for relative_path, snapshot in safe_snapshots.items():
        assert (tmp_path / relative_path).read_bytes() == snapshot

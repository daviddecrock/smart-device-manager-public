"""Regression tests for already-SDM device targets in migration recovery."""

from __future__ import annotations

import hashlib

from custom_components.smart_device_manager.core.migration_execution import (
    _preexisting_sdm_reference_manifest,
)
from custom_components.smart_device_manager.core.migration_files import (
    restore_yaml_backups,
)


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def test_preexisting_sdm_device_targets_are_recorded_and_restored(tmp_path):
    """Existing SDM device actions stay unchanged during apply but remain rollbackable."""
    original = (
        "- id: garage-verlichting\n"
        "  actions:\n"
        "    - device_id: sdm-garage-washer\n"
        "    - device_id: sdm-garage-gate\n"
    )
    references = [
        {
            "path": "automations.yaml",
            "field": "[0].actions[0].device_id",
            "reference_type": "device_id",
            "entity_id": "physical-garage-washer",
            "target_entity_id": "sdm-garage-washer",
            "source_entity_name": "switch.garage_washer",
            "target_entity_name": "switch.sdm_garage_washer",
            "status": "ready",
        },
        {
            "path": "automations.yaml",
            "field": "[0].actions[1].device_id",
            "reference_type": "device_id",
            "entity_id": "physical-garage-gate",
            "target_entity_id": "sdm-garage-gate",
            "source_entity_name": "switch.garage_gate",
            "target_entity_name": "switch.sdm_garage_gate",
            "status": "ready",
        },
    ]

    manifest = _preexisting_sdm_reference_manifest(original, references)

    assert len(manifest) == 2
    assert {item["restore_entity_id"] for item in manifest} == {
        "physical-garage-washer",
        "physical-garage-gate",
    }
    assert all(item["preexisting"] is True for item in manifest)
    assert all(item["root_item_id"] == "garage-verlichting" for item in manifest)

    automation_path = tmp_path / "automations.yaml"
    automation_path.write_text(original, encoding="utf-8")

    # The migration transaction's original and migrated snapshots are
    # identical for this file: these SDM references are recorded, not rewritten.
    result = restore_yaml_backups(
        str(tmp_path),
        [
            {
                "path": "automations.yaml",
                "original_text": original,
                "migrated_text": original,
                "original_sha256": _digest(original),
                "migrated_sha256": _digest(original),
                "mode": 0o644,
                "kind": "yaml_file",
                "preexisting_sdm_references": manifest,
            }
        ],
        restore_preexisting_sdm_references=True,
    )

    restored = automation_path.read_text(encoding="utf-8")
    assert result["success"] is True
    assert result["failed_files"] == []
    assert "device_id: physical-garage-washer" in restored
    assert "device_id: physical-garage-gate" in restored
    assert "device_id: sdm-garage-washer" not in restored
    assert "device_id: sdm-garage-gate" not in restored
    reference_results = result["file_results"][0]["reference_results"]
    assert len(reference_results) == 2
    assert all(item["status"] == "restored" for item in reference_results)

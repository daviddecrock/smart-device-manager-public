from __future__ import annotations

from custom_components.smart_device_manager.core.migration_files import (
    _prepare_current_source_reference,
    _yaml_reference_root_item_exists,
    _reference_action_capabilities,
    restore_yaml_backups,
)
from custom_components.smart_device_manager.core.migration_rollback import (
    _merge_dashboard_storage_config,
    _merge_group_members_current_source,
    _merge_yaml_rollback_text_by_entity_mapping,
)
from custom_components.smart_device_manager.core.rollback_current_source import (
    assess_current_source_compatibility,
    required_capabilities_for_action,
    source_entity_capabilities,
)


def _snapshot(
    entity_id: str,
    *,
    domain: str = "cover",
    device_class: str | None = None,
    unit: str | None = None,
    capabilities: list[str] | None = None,
    complete: bool = True,
) -> dict:
    return {
        "status": "available" if complete else "incomplete",
        "complete": complete,
        "source_entity_id": entity_id,
        "device_id": f"device-{entity_id}",
        "entities": [{
            "entity_id": entity_id,
            "domain": domain,
            "device_class": device_class,
            "unit": unit,
            "capabilities": capabilities or [domain],
            "available": True,
            "enabled": True,
        }],
    }


def test_cover_position_action_requires_position_capability() -> None:
    assert required_capabilities_for_action({
        "action": "cover.set_cover_position",
        "target": {"entity_id": "cover.example"},
        "data": {"position": 50},
    }) == {"cover", "cover_position"}


def test_unknown_or_template_service_is_not_assumed_compatible() -> None:
    assert required_capabilities_for_action({
        "action": "{{ states('input_text.service') }}",
        "target": {"entity_id": "cover.example"},
    }) is None
    assert required_capabilities_for_action({
        "service": "homeassistant.toggle",
        "target": {"entity_id": "cover.example"},
    }) is None


def test_light_action_requires_only_features_used_by_action() -> None:
    assert required_capabilities_for_action({
        "service": "light.turn_on",
        "target": {"entity_id": "light.example"},
        "data": {"brightness_pct": 35, "color_temp_kelvin": 3000},
    }) == {"light", "brightness", "color_temp"}


def test_current_source_with_required_capabilities_is_compatible() -> None:
    result = assess_current_source_compatibility(
        _snapshot("cover.old", capabilities=["cover", "cover_position"]),
        _snapshot("cover.new", capabilities=["cover", "cover_position"]),
        required_capabilities={"cover", "cover_position"},
        reference_kind="action",
    )
    assert result["status"] == "compatible"


def test_current_source_missing_action_feature_is_incompatible() -> None:
    result = assess_current_source_compatibility(
        _snapshot("cover.old", capabilities=["cover", "cover_position"]),
        _snapshot("cover.new", capabilities=["cover"]),
        required_capabilities={"cover", "cover_position"},
        reference_kind="action",
    )
    assert result["status"] == "incompatible"
    assert result["missing_capabilities"] == ["cover_position"]


def test_current_source_domain_mismatch_is_incompatible() -> None:
    result = assess_current_source_compatibility(
        _snapshot("cover.old", capabilities=["cover"]),
        _snapshot("switch.new", domain="switch", capabilities=["switch"]),
        required_capabilities={"cover"},
    )
    assert result["status"] == "incompatible"
    assert result["reason"] == "rollback_source_domain_incompatible"


def test_current_source_class_or_unit_mismatch_is_incompatible() -> None:
    class_result = assess_current_source_compatibility(
        _snapshot("sensor.old", domain="sensor", device_class="temperature", unit="°C", capabilities=["temperature"]),
        _snapshot("sensor.new", domain="sensor", device_class="humidity", unit="%", capabilities=["humidity"]),
        required_capabilities={"temperature"},
    )
    assert class_result["status"] == "incompatible"
    assert class_result["reason"] == "rollback_source_device_class_incompatible"

    unit_result = assess_current_source_compatibility(
        _snapshot("sensor.old", domain="sensor", device_class=None, unit="°C", capabilities=["temperature"]),
        _snapshot("sensor.new", domain="sensor", device_class=None, unit="K", capabilities=["temperature"]),
        required_capabilities={"temperature"},
    )
    assert unit_result["status"] == "incompatible"
    assert unit_result["reason"] == "rollback_source_unit_incompatible"


def test_incomplete_or_missing_signature_requires_manual_review() -> None:
    result = assess_current_source_compatibility(
        _snapshot("cover.old"),
        _snapshot("cover.new", complete=False),
        required_capabilities={"cover"},
    )
    assert result["status"] == "unknown"
    assert result["reason"] == "rollback_current_source_unavailable"


def test_unknown_action_capability_requires_manual_review() -> None:
    result = assess_current_source_compatibility(
        _snapshot("cover.old"),
        _snapshot("cover.new"),
        required_capabilities=None,
        reference_kind="action",
    )
    assert result["status"] == "unknown"
    assert result["reason"] == "rollback_action_capability_unknown"



def test_source_entity_capability_signature_is_returned_without_sibling_leakage() -> None:
    snapshot = _snapshot(
        "cover.old",
        capabilities=["cover", "cover_position"],
    )
    snapshot["entities"].append({
        "entity_id": "sensor.sibling",
        "domain": "sensor",
        "device_class": "temperature",
        "unit": "°C",
        "capabilities": ["temperature"],
    })
    assert source_entity_capabilities(snapshot) == {"cover", "cover_position"}



def test_current_source_reference_uses_compatible_current_entity() -> None:
    original = _snapshot(
        "cover.old",
        capabilities=["cover", "cover_position"],
    )
    current = _snapshot(
        "cover.new",
        capabilities=["cover", "cover_position"],
    )
    reference = {
        "item_id": "ref-1",
        "field": "action[0].target.entity_id",
        "entity_id": "cover.old",
        "target_entity_id": "cover.sdm_window",
        "reference_type": "entity_id",
        "reference_kind": "action",
        "required_capabilities": ["cover", "cover_position"],
    }
    manual = _prepare_current_source_reference(
        reference,
        {
            "cover.sdm_window": {
                "status": "available",
                "entity_id": "cover.new",
                "device_id": "physical-device-new",
                "entity_registry_id": "registry-new",
                "snapshot": current,
            }
        },
        {"cover.old": original},
    )
    assert manual is None
    assert reference["restore_entity_id"] == "cover.new"
    assert reference["current_source_compatibility"] == "compatible"


def test_current_source_reference_marks_incompatible_target_for_manual_review() -> None:
    original = _snapshot(
        "cover.old",
        capabilities=["cover", "cover_position"],
    )
    current = _snapshot("cover.new", capabilities=["cover"])
    reference = {
        "item_id": "ref-2",
        "field": "action[0].target.entity_id",
        "entity_id": "cover.old",
        "target_entity_id": "cover.sdm_window",
        "reference_type": "entity_id",
        "reference_kind": "action",
        "required_capabilities": ["cover", "cover_position"],
    }
    manual = _prepare_current_source_reference(
        reference,
        {
            "cover.sdm_window": {
                "status": "available",
                "entity_id": "cover.new",
                "device_id": "physical-device-new",
                "entity_registry_id": "registry-new",
                "snapshot": current,
            }
        },
        {"cover.old": original},
    )
    assert manual is not None
    assert manual["status"] == "skipped"
    assert manual["reason"] == "rollback_source_missing_capabilities"
    assert reference["rollback_action"] == "skip"


def test_yaml_mapping_restores_to_current_source_without_changing_sdm_target_identity() -> None:
    original = "- id: automation-1\n  action:\n    - service: cover.open_cover\n      target:\n        entity_id: cover.old\n"
    migrated = original.replace("cover.old", "cover.sdm_window")
    current = migrated.replace("service: cover.open_cover", "service: cover.close_cover")
    restored = _merge_yaml_rollback_text_by_entity_mapping(
        original,
        migrated,
        current,
        [{
            "original_entity_id": "cover.old",
            "sdm_entity_id": "cover.sdm_window",
            "restore_entity_id": "cover.new",
        }],
    )
    assert restored is not None
    assert "entity_id: cover.new" in restored
    assert "service: cover.close_cover" in restored


def test_dashboard_storage_restores_compatible_reference_to_current_source() -> None:
    original = {"views": [{"cards": [{"entity": "cover.old"}]}]}
    current = {"views": [{"cards": [{"entity": "cover.sdm_window"}]}]}
    expected_migrated = {"views": [{"cards": [{"entity": "cover.sdm_window"}]}]}
    import hashlib
    import json

    digest = hashlib.sha256(
        json.dumps(expected_migrated, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    ).hexdigest()
    restored = _merge_dashboard_storage_config(
        original,
        current,
        [{
            "location": "views[0].cards[0].entity",
            "entity_id": "cover.old",
            "target_entity_id": "cover.sdm_window",
            "restore_entity_id": "cover.new",
        }],
        digest,
    )
    assert restored["views"][0]["cards"][0]["entity"] == "cover.new"



def test_yaml_reference_action_requires_only_features_used_by_current_action() -> None:
    text = (
        "- id: automation-1\n"
        "  action:\n"
        "    - service: cover.open_cover\n"
        "      target:\n"
        "        entity_id: cover.sdm_window\n"
    )
    required, kind = _reference_action_capabilities(
        text, "[0].action[0].target.entity_id"
    )
    assert kind == "action"
    assert required == {"cover"}


def test_dynamic_yaml_action_is_unknown_and_requires_manual_review() -> None:
    text = (
        "- id: automation-1\n"
        "  action:\n"
        "    - action: '{{ states(\"input_text.action\") }}'\n"
        "      target:\n"
        "        entity_id: cover.sdm_window\n"
    )
    required, kind = _reference_action_capabilities(
        text, "[0].action[0].target.entity_id"
    )
    assert kind == "action"
    assert required is None



def test_device_id_reference_maps_to_current_physical_device_id() -> None:
    original = _snapshot(
        "cover.old",
        capabilities=["cover", "cover_position"],
    )
    current = _snapshot(
        "cover.new",
        capabilities=["cover", "cover_position"],
    )
    reference = {
        "item_id": "device-ref",
        "field": "[0].action[0].device_id",
        "entity_id": "old-device-id",
        "target_entity_id": "sdm-device-id",
        "source_entity_name": "cover.old",
        "target_entity_name": "cover.sdm_window",
        "reference_type": "device_id",
        "required_capabilities": ["cover", "cover_position"],
        "reference_kind": "action",
    }
    manual = _prepare_current_source_reference(
        reference,
        {
            "cover.sdm_window": {
                "status": "available",
                "entity_id": "cover.new",
                "device_id": "new-device-id",
                "entity_registry_id": "new-registry-id",
                "snapshot": current,
            }
        },
        {"cover.old": original},
    )
    assert manual is None
    assert reference["restore_entity_id"] == "new-device-id"


def test_entity_registry_reference_maps_to_current_registry_entry_id() -> None:
    original = _snapshot("cover.old", capabilities=["cover"])
    current = _snapshot("cover.new", capabilities=["cover"])
    reference = {
        "item_id": "registry-ref",
        "field": "[0].action[0].entity_id",
        "entity_id": "old-registry-id",
        "target_entity_id": "sdm-registry-id",
        "source_entity_name": "cover.old",
        "target_entity_name": "cover.sdm_window",
        "reference_type": "entity_registry_id",
        "required_capabilities": ["cover"],
        "reference_kind": "action",
    }
    manual = _prepare_current_source_reference(
        reference,
        {
            "cover.sdm_window": {
                "status": "available",
                "entity_id": "cover.new",
                "device_id": "new-device-id",
                "entity_registry_id": "new-registry-id",
                "snapshot": current,
            }
        },
        {"cover.old": original},
    )
    assert manual is None
    assert reference["restore_entity_id"] == "new-registry-id"


def test_manual_action_can_become_compatible_after_action_is_changed() -> None:
    original = _snapshot(
        "cover.old",
        capabilities=["cover", "cover_position"],
    )
    current = _snapshot("cover.new", capabilities=["cover"])
    reference = {
        "item_id": "manual-action",
        "field": "[0].action[0].target.entity_id",
        "entity_id": "cover.old",
        "target_entity_id": "cover.sdm_window",
        "required_capabilities": ["cover"],
        "reference_kind": "action",
    }
    manual = _prepare_current_source_reference(
        reference,
        {
            "cover.sdm_window": {
                "status": "available",
                "entity_id": "cover.new",
                "device_id": "new-device-id",
                "entity_registry_id": "new-registry-id",
                "snapshot": current,
            }
        },
        {"cover.old": original},
    )
    assert manual is None
    assert reference["restore_entity_id"] == "cover.new"



def test_legacy_device_action_requires_specific_cover_feature() -> None:
    text = (
        "- id: automation-1\n"
        "  action:\n"
        "    - device_id: physical-device\n"
        "      domain: cover\n"
        "      type: set_position\n"
        "      position: 40\n"
    )
    required, kind = _reference_action_capabilities(
        text, "[0].action[0].device_id"
    )
    assert kind == "action"
    assert required == {"cover", "cover_position"}



def test_group_rollback_retargets_compatible_member_and_preserves_other_edits() -> None:
    current = {
        "entities": ["cover.sdm_window", "switch.added"],
        "name": "Renamed group",
    }
    restored, manual = _merge_group_members_current_source(
        current,
        [{
            "member_index": 0,
            "source_entity_id": "cover.old",
            "target_entity_id": "cover.sdm_window",
            "restore_entity_id": "cover.new",
        }],
        "group:entry-1",
    )
    assert restored["entities"] == ["cover.new", "switch.added"]
    assert restored["name"] == "Renamed group"
    assert manual == []


def test_group_rollback_keeps_incompatible_member_unchanged() -> None:
    current = {"entities": ["cover.sdm_window", "light.other"]}
    restored, manual = _merge_group_members_current_source(
        current,
        [{
            "member_index": 0,
            "source_entity_id": "cover.old",
            "target_entity_id": "cover.sdm_window",
            "rollback_action": "skip",
            "rollback_skip_reason": "rollback_source_missing_capabilities",
            "manual_review": True,
        }],
        "group:entry-1",
    )
    assert restored["entities"] == ["cover.sdm_window", "light.other"]
    assert len(manual) == 1
    assert manual[0]["reason"] == "rollback_source_missing_capabilities"



def test_deleted_automation_is_not_classified_as_manual_current_source_work() -> None:
    text = (
        "- id: another-automation\n"
        "  action:\n"
        "    - service: cover.open_cover\n"
    )
    reference = {
        "root_item_id": "deleted-automation",
        "field": "[0].action[0].target.entity_id",
    }
    assert _yaml_reference_root_item_exists(text, reference) is False


def test_existing_automation_root_item_is_detected() -> None:
    text = (
        "- id: automation-1\n"
        "  action:\n"
        "    - service: cover.open_cover\n"
    )
    reference = {"root_item_id": "automation-1"}
    assert _yaml_reference_root_item_exists(text, reference) is True



def test_entity_reference_can_use_complete_selected_source_when_sibling_inventory_is_partial() -> None:
    original = _snapshot("cover.old", capabilities=["cover"])
    current = _snapshot("cover.new", capabilities=["cover"])
    original["complete"] = False
    current["complete"] = False
    original["status"] = "available"
    current["status"] = "available"
    entity_result = assess_current_source_compatibility(
        original,
        current,
        required_capabilities={"cover"},
        reference_kind="entity",
    )
    device_result = assess_current_source_compatibility(
        original,
        current,
        required_capabilities={"cover"},
        reference_kind="action",
        require_complete=True,
    )
    assert entity_result["status"] == "compatible"
    assert device_result["status"] == "unknown"
    assert device_result["reason"] == "rollback_source_inventory_incomplete"



def test_yaml_dashboard_current_source_rollback_uses_reference_field_path(tmp_path):
    """YAML dashboard references use their scalar field path, not the file path."""
    import hashlib
    import stat

    original_text = (
        "views:\n"
        "  - title: Rolluiken\n"
        "    cards:\n"
        "      - type: tile\n"
        "        entity: cover.old\n"
    )
    migrated_text = original_text.replace("cover.old", "cover.sdm_window")
    dashboard_path = tmp_path / "dashboards" / "rolluiken.yaml"
    dashboard_path.parent.mkdir(parents=True)
    dashboard_path.write_text(migrated_text, encoding="utf-8")
    mode = stat.S_IMODE(dashboard_path.stat().st_mode)

    def digest(value: str) -> str:
        return hashlib.sha256(value.encode("utf-8")).hexdigest()

    result = restore_yaml_backups(
        tmp_path,
        [{
            "path": "dashboards/rolluiken.yaml",
            "kind": "yaml_dashboard",
            "original_text": original_text,
            "migrated_text": migrated_text,
            "original_sha256": digest(original_text),
            "migrated_sha256": digest(migrated_text),
            "mode": mode,
            "rollback_references": [{
                "item_id": "yaml-dashboard-reference",
                "field": "views[0].cards[0].entity",
                "entity_id": "cover.old",
                "target_entity_id": "cover.sdm_window",
                "reference_type": "entity_id",
            }],
        }],
        keep_current_source=True,
        current_source_inventory={
            "cover.sdm_window": {
                "status": "available",
                "entity_id": "cover.new",
                "device_id": None,
                "entity_registry_id": "registry-cover-new",
                "snapshot": _snapshot("cover.new", capabilities=["cover"]),
            }
        },
        source_capability_snapshots={
            "cover.old": _snapshot("cover.old", capabilities=["cover"])
        },
    )

    assert result["success"] is True, result
    assert result["failed_files"] == []
    assert dashboard_path.read_text(encoding="utf-8") == migrated_text.replace(
        "cover.sdm_window", "cover.new"
    )


def test_dashboard_storage_partial_rollback_keeps_manual_reference_and_restores_safe_one():
    """A manual-review card must not invalidate the migrated dashboard snapshot."""
    import hashlib
    import json

    original = {
        "views": [{
            "cards": [
                {"entity": "cover.old_safe"},
                {"entity": "cover.old_review"},
            ]
        }]
    }
    migrated = {
        "views": [{
            "cards": [
                {"entity": "cover.sdm_safe"},
                {"entity": "cover.sdm_review"},
            ]
        }]
    }
    digest = hashlib.sha256(
        json.dumps(
            migrated,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode("utf-8")
    ).hexdigest()
    manual_results = []

    restored = _merge_dashboard_storage_config(
        original,
        migrated,
        [
            {
                "item_id": "safe-dashboard-reference",
                "location": "views[0].cards[0].entity",
                "entity_id": "cover.old_safe",
                "target_entity_id": "cover.sdm_safe",
                "restore_entity_id": "cover.new_safe",
            },
            {
                "item_id": "review-dashboard-reference",
                "location": "views[0].cards[1].entity",
                "entity_id": "cover.old_review",
                "target_entity_id": "cover.sdm_review",
                "rollback_action": "skip",
                "rollback_skip_reason": "rollback_source_missing_capabilities",
                "rollback_missing_capabilities": ["cover_position"],
            },
        ],
        digest,
        manual_results,
    )

    assert restored["views"][0]["cards"][0]["entity"] == "cover.new_safe"
    assert restored["views"][0]["cards"][1]["entity"] == "cover.sdm_review"
    assert len(manual_results) == 1
    assert manual_results[0]["item_id"] == "review-dashboard-reference"
    assert manual_results[0]["reason"] == "rollback_source_missing_capabilities"

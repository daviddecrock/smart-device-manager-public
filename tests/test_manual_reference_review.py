"""Tests voor de inventaris en identificatie van manuele YAML-aandachtspunten."""

from custom_components.smart_device_manager.overview import (
    _apply_manual_reference_ignores,
    manual_yaml_reference_id,
)


def test_legacy_device_reference_id_is_stable_and_location_specific():
    reference = {
        "device_id": "physical-device",
        "path": "automations.yaml",
        "line": 12,
        "field": "automation[0].trigger[0].device_id",
    }

    first = manual_yaml_reference_id("legacy_device", reference)
    assert first == manual_yaml_reference_id("legacy_device", dict(reference))
    assert first != manual_yaml_reference_id(
        "legacy_device", {**reference, "line": 13}
    )
    assert first != manual_yaml_reference_id("unlinked_zigbee_entity", reference)


def test_manual_skip_state_is_attached_only_to_supported_review_items():
    legacy = {
        "device_id": "physical-device",
        "path": "automations.yaml",
        "line": 12,
        "field": "automation[0].trigger[0].device_id",
        "sdm_matches": [{"logical_device_id": "logical-cover"}],
    }
    unlinked = {
        "entity_id": "light.physical_lamp",
        "path": "scripts.yaml",
        "line": 8,
        "field": "sequence[0].target.entity_id",
        "sdm_link_status": "zigbee_device_not_linked",
    }
    linked = {
        "entity_id": "light.physical_linked",
        "path": "scripts.yaml",
        "line": 9,
        "field": "sequence[1].target.entity_id",
        "sdm_link_status": "linked_to_sdm_source",
    }
    legacy_id = manual_yaml_reference_id("legacy_device", legacy)
    unlinked_id = manual_yaml_reference_id("unlinked_zigbee_entity", unlinked)
    discovery = {
        "device_references": [legacy],
        "zigbee_entity_references": [unlinked, linked],
    }

    _apply_manual_reference_ignores(
        discovery,
        {
            legacy_id: {"kind": "legacy_device"},
            unlinked_id: {"kind": "unlinked_zigbee_entity"},
        },
    )

    assert legacy["reference_id"] == legacy_id
    assert legacy["ignored"] is True
    assert unlinked["reference_id"] == unlinked_id
    assert unlinked["ignored"] is True
    assert "reference_id" not in linked

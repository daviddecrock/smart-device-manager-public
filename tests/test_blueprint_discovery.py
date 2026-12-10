from custom_components.smart_device_manager.core.yaml_reference_discovery import (
    discover_blueprint_references,
)


def test_missing_blueprints_directory_is_not_present_after_complete_scan(tmp_path):
    result = discover_blueprint_references(
        tmp_path, {"files": [], "scan_status": "complete"}
    )

    assert result["scan_status"] == "not_present"
    assert result["files"] == []
    assert result["references"] == []
    assert result["classification"] == (
        "discovered_blueprint_yaml_not_proof_of_loaded_or_instantiated_blueprints"
    )


def test_missing_blueprints_are_partial_when_directory_scan_is_incomplete(tmp_path):
    result = discover_blueprint_references(
        tmp_path, {"files": [], "scan_status": "partial"}
    )

    assert result["scan_status"] == "partial"
    assert result["files"] == []
    assert result["references"] == []

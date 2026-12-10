import json
import pathlib
import re

BASE = pathlib.Path(__file__).parent.parent / "custom_components/smart_device_manager/translations"


def _walk(obj, path=""):
    if isinstance(obj, dict):
        for key, value in obj.items():
            yield from _walk(value, f"{path}/{key}")
    elif isinstance(obj, str):
        yield path, obj


def test_no_markup_characters():
    for file in BASE.glob("*.json"):
        for path, text in _walk(json.loads(file.read_text())):
            assert not re.search(r"[<>{}]", text), (file.name, path, text)


def test_options_flow_validation_errors_are_translated_in_both_languages():
    translations = {
        file.stem: json.loads(file.read_text())
        for file in BASE.glob("*.json")
    }
    expected = {
        "base_topic_not_text",
        "base_topic_empty",
        "base_topic_invalid_characters",
        "base_topic_invalid_unicode",
        "base_topic_too_long",
    }
    for language in ("en", "nl"):
        errors = translations[language]["options"]["error"]
        assert expected <= errors.keys(), (language, expected - errors.keys())


def test_brand_images_present():
    brand = BASE.parent / "brand"
    for name in ("icon.png", "icon@2x.png", "logo.png", "logo@2x.png"):
        assert (brand / name).is_file(), name


def test_manifest_and_runtime_version_match():
    integration = BASE.parent
    manifest = json.loads((integration / "manifest.json").read_text())
    constants = (integration / "const.py").read_text()
    match = re.search(r'^VERSION = "([^"]+)"$', constants, re.MULTILINE)
    assert match, "VERSION must be declared in const.py"
    assert manifest.get("version") == match.group(1), (
        manifest.get("version"),
        match.group(1),
    )

def test_logical_device_flow_errors_and_abort_reasons_are_translated():
    translations = {
        file.stem: json.loads(file.read_text())
        for file in BASE.glob("*.json")
    }
    expected_errors = {
        "own_entity",
        "same_source",
        "same_device",
        "bad_event_map",
        "unknown_action",
        "required",
    }
    expected_abort_reasons = {
        "reconfigure_successful",
        "no_buttons",
        "step_data_missing",
        "invalid_parent",
        "device_created",
        "no_compatible_devices",
        "invalid_device",
        "device_inventory_incomplete",
        "device_inventory_changed",
        "no_supported_capabilities",
        "device_sources_already_linked",
        "device_split_across_groups",
        "device_already_configured",
        "device_create_failed",
    }
    for language in ("en", "nl"):
        logical_device = translations[language]["config_subentries"]["logical_device"]
        assert expected_errors <= logical_device["error"].keys(), (
            language,
            expected_errors - logical_device["error"].keys(),
        )
        assert expected_abort_reasons <= logical_device["abort"].keys(), (
            language,
            expected_abort_reasons - logical_device["abort"].keys(),
        )


def test_websocket_errors_are_translated_in_both_languages():
    translations = {
        file.stem: json.loads(file.read_text())
        for file in BASE.glob("*.json")
    }
    expected = {
        "integration_not_loaded",
        "logical_device_not_found",
        "source_changed",
        "replacement_unavailable",
        "replacement_blocked",
        "missing_capabilities_choice",
        "missing_capabilities_changed",
        "migration_not_safe",
        "migration_failed",
        "rollback_blocked",
        "rollback_failed",
        "operation_failed",
    }
    for language in ("en", "nl"):
        errors = translations[language]["exceptions"]
        assert expected <= errors.keys(), (
            language,
            expected - errors.keys(),
        )
        assert all(errors[key].get("message") for key in expected), language

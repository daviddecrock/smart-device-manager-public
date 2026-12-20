"""Discovery tests for Home Assistant device-trigger mappings."""

from pathlib import Path

from tests.test_button import _create_button, _setup_with_fake_mqtt

from custom_components.smart_device_manager.core.yaml_include_discovery import (
    discover_yaml_include_graph,
)
from custom_components.smart_device_manager.core.yaml_reference_discovery import (
    discover_yaml_entity_references,
)


def test_discovers_modern_and_legacy_device_trigger_mappings(tmp_path: Path) -> None:
    device_one = "68a35220dbddc6da2e633ca2c4ffb74e"
    device_two = "f0eec2bf9f0272e10f27e0dd16e45d9f"
    (tmp_path / "configuration.yaml").write_text(
        "automation: !include automations.yaml\n",
        encoding="utf-8",
    )
    source = (
        "- id: modern\n"
        "  triggers:\n"
        "    - trigger: device\n"
        "      domain: mqtt\n"
        f"      device_id: {device_one}\n"
        "      type: action\n"
        "      subtype: single\n"
        "  actions: []\n"
        "- id: legacy\n"
        "  trigger:\n"
        "    - platform: device\n"
        "      domain: mqtt\n"
        f"      device_id: '{device_two}'\n"
        "      type: action\n"
        "      subtype: double\n"
        "  action: []\n"
    )
    (tmp_path / "automations.yaml").write_text(source, encoding="utf-8")

    graph = discover_yaml_include_graph(tmp_path)
    result = discover_yaml_entity_references(tmp_path, graph)

    references = result["device_trigger_references"]
    assert result["scan_status"] == "complete"
    assert len(references) == 2
    assert {item["device_id"] for item in references} == {device_one, device_two}
    assert all(item["complete"] is True for item in references)
    assert {
        item["fields"]["subtype"]["value"] for item in references
    } == {"single", "double"}
    quoted = next(item for item in references if item["device_id"] == device_two)
    span = quoted["fields"]["device_id"]
    assert source[span["start_index"]:span["end_index"]] == f"'{device_two}'"
    assert result["summary"]["device_trigger_references"] == 2


def test_incomplete_device_trigger_is_reported_without_partial_spans(tmp_path: Path) -> None:
    device_id = "68a35220dbddc6da2e633ca2c4ffb74e"
    (tmp_path / "configuration.yaml").write_text(
        "automation:\n"
        "  - triggers:\n"
        "      - trigger: device\n"
        "        domain: mqtt\n"
        f"        device_id: {device_id}\n"
        "        type: action\n",
        encoding="utf-8",
    )

    result = discover_yaml_entity_references(
        tmp_path, discover_yaml_include_graph(tmp_path)
    )

    assert len(result["device_trigger_references"]) == 1
    assert result["device_trigger_references"][0]["complete"] is False
    assert "subtype" not in result["device_trigger_references"][0]["fields"]


async def test_mqtt_button_trigger_plan_rewrites_all_fields_to_sdm(hass, tmp_path):
    """The preview maps one physical MQTT trigger to one stable SDM event trigger."""
    from homeassistant.helpers import device_registry as dr
    from homeassistant.helpers import entity_registry as er

    from custom_components.smart_device_manager.api_yaml_migration import (
        _button_trigger_migration_items,
    )
    from custom_components.smart_device_manager.core.migration_files import (
        prepare_yaml_file_changes,
    )
    from custom_components.smart_device_manager.core.migration_rollback import (
        _merge_yaml_rollback_text_by_reference_paths,
    )

    entry, _callbacks, patches = await _setup_with_fake_mqtt(hass)
    try:
        result = await _create_button(hass, entry, event_map="single=druk")
        assert result["type"] == "create_entry", result
        await hass.async_block_till_done()
        subentry = next(iter(entry.subentries.values()))

        physical_device = dr.async_get(hass).async_get_or_create(
            config_entry_id=entry.entry_id,
            identifiers={("mqtt", "zigbee2mqtt_0x01")},
            name="Knop gang test",
        )
        logical_entity = er.async_get(hass).async_get("event.sdm_knop_gang")
        assert logical_entity is not None and logical_entity.device_id is not None

        # Home Assistant UI-created automations use this same
        # automations.yaml structure (id, alias, description, triggers,
        # conditions, actions). Keep their non-trigger content unchanged.
        yaml_source = (
            "- id: button-trigger-test\n"
            "  alias: Garageknop via UI\n"
            "  description: Bestaande UI-automatisering\n"
            "  mode: single\n"
            "  triggers:\n"
            "    - trigger: device\n"
            "      domain: mqtt\n"
            f"      device_id: {physical_device.id}\n"
            "      type: action\n"
            "      subtype: single\n"
            "  conditions:\n"
            "    - condition: state\n"
            "      entity_id: input_boolean.test\n"
            "      state: \"on\"\n"
            "  actions:\n"
            "    - action: light.turn_on\n"
            "      target:\n"
            "        entity_id: light.garage\n"
        )
        (tmp_path / "configuration.yaml").write_text(
            "automation: !include automations.yaml\n", encoding="utf-8"
        )
        (tmp_path / "automations.yaml").write_text(yaml_source, encoding="utf-8")
        from custom_components.smart_device_manager.core.yaml_include_discovery import (
            discover_yaml_include_graph,
        )
        from custom_components.smart_device_manager.core.yaml_reference_discovery import (
            discover_yaml_entity_references,
        )

        discovery = discover_yaml_entity_references(
            tmp_path, discover_yaml_include_graph(tmp_path)
        )
        logical_devices = [{
            "id": subentry.subentry_id,
            "name": "Knop gang",
            "entity_id": "event.sdm_knop_gang",
            "sources": [{
                "role": "primary",
                "kind": "zigbee",
                "id": "Knop gang test",
                "name": "Knop gang test",
                "device_id": physical_device.id,
            }],
        }]
        items, remaining, pending = _button_trigger_migration_items(
            hass,
            discovery["device_trigger_references"],
            logical_devices,
            {subentry.subentry_id},
        )

        assert remaining == [], remaining
        assert pending == 0, (pending, remaining)
        assert len(items) == 4, (items, remaining, pending)
        assert len({item["trigger_group_id"] for item in items}) == 1
        assert {
            item["field"].rsplit(".", 1)[-1]: item["replacement"]
            for item in items
        } == {
            "device_id": logical_entity.device_id,
            "domain": "smart_device_manager",
            "type": "event",
            "subtype": "druk",
        }

        prepared = prepare_yaml_file_changes(str(tmp_path), items)
        migrated = prepared[0]["migrated_text"]
        assert "domain: smart_device_manager" in migrated
        assert "type: event" in migrated
        assert "subtype: druk" in migrated
        assert f"device_id: {logical_entity.device_id}" in migrated
        assert "domain: mqtt" not in migrated
        assert "id: button-trigger-test" in migrated
        assert "alias: Garageknop via UI" in migrated
        assert "description: Bestaande UI-automatisering" in migrated
        assert "mode: single" in migrated
        assert "entity_id: input_boolean.test" in migrated
        assert "entity_id: light.garage" in migrated

        rollback_references = [
            {
                "item_id": item["item_id"],
                "path": item["field"],
                "field": item["field"],
                "entity_id": item["entity_id"],
                "target_entity_id": item["target_entity_id"],
            }
            for item in items
        ]
        restored, rollback_results = _merge_yaml_rollback_text_by_reference_paths(
            yaml_source, migrated, migrated, rollback_references
        )
        assert restored == yaml_source
        assert all(item["status"] == "restored" for item in rollback_results)
    finally:
        for patcher in patches:
            patcher.stop()

async def test_button_device_actions_remain_blocked_in_trigger_phase(
    hass, tmp_path, monkeypatch
):
    """Button device actions are not rewritten as part of trigger migration."""
    from homeassistant.helpers import device_registry as dr
    from homeassistant.helpers import entity_registry as er

    from custom_components.smart_device_manager import api_yaml_migration

    entry, _callbacks, patches = await _setup_with_fake_mqtt(hass)
    try:
        result = await _create_button(hass, entry, event_map="single=druk")
        assert result["type"] == "create_entry", result
        await hass.async_block_till_done()
        subentry = next(iter(entry.subentries.values()))
        physical_device = dr.async_get(hass).async_get_or_create(
            config_entry_id=entry.entry_id,
            identifiers={("mqtt", "zigbee2mqtt_0x01")},
            name="Knop gang test",
        )
        logical_entity = er.async_get(hass).async_get("event.sdm_knop_gang")
        assert logical_entity is not None and logical_entity.device_id is not None

        yaml_source = (
            "- id: button-trigger-test\n"
            "  triggers:\n"
            "    - trigger: device\n"
            "      domain: mqtt\n"
            f"      device_id: {physical_device.id}\n"
            "      type: action\n"
            "      subtype: single\n"
            "  actions: []\n"
        )
        (tmp_path / "configuration.yaml").write_text(
            "automation: !include automations.yaml\n", encoding="utf-8"
        )
        (tmp_path / "automations.yaml").write_text(yaml_source, encoding="utf-8")
        discovery = discover_yaml_entity_references(
            tmp_path, discover_yaml_include_graph(tmp_path)
        )
        action_reference = {
            "device_id": physical_device.id,
            "path": "scripts.yaml",
            "line": 7,
            "field": "script[0].sequence[0].target.device_id",
        }
        yaml_references = {
            **discovery,
            "device_references": [
                *discovery["device_references"],
                action_reference,
            ],
        }
        logical_devices = [{
            "id": subentry.subentry_id,
            "name": "Knop gang",
            "entity_id": "event.sdm_knop_gang",
            "sources": [{
                "role": "primary",
                "kind": "zigbee",
                "id": "Knop gang test",
                "name": "Knop gang test",
                "device_id": physical_device.id,
            }],
        }]
        overview = {
            "logical_devices": logical_devices,
            "configuration_discovery": {
                "yaml_entity_references": yaml_references,
            },
            "dashboard_entity_references": {},
            "ui_group_helpers": {
                "scan_status": "complete",
                "excluded_config_entry_ids": [],
            },
        }
        monkeypatch.setattr(
            api_yaml_migration,
            "_device_yaml_migration_plan",
            lambda *args, **kwargs: {
                "items": [],
                "total": 0,
                "ready": 0,
                "blocked": 0,
                "scan_complete": True,
                "scan_errors": 0,
                "unresolved_dynamic_references": 0,
                "invalid_skip_dynamic_reference_ids": [],
            },
        )

        async def empty_dashboard(*args, **kwargs):
            return {
                "scan_status": "complete",
                "scan_issues": [],
                "items": [],
                "ready": 0,
                "total": 0,
                "blocked": 0,
                "selected_reference_ids": [],
                "skipped_references": [],
                "preexisting_sdm_references": [],
                "changes": [],
            }

        monkeypatch.setattr(
            api_yaml_migration, "async_prepare_dashboard_storage_changes", empty_dashboard
        )
        monkeypatch.setattr(
            api_yaml_migration, "_scan_preexisting_sdm_references", lambda *args: (0, True)
        )

        plan, _changes = await api_yaml_migration._async_device_migration_plan(
            hass, overview, subentry.subentry_id
        )

        assert plan["button_trigger_migration_ready"] == 1
        assert plan["button_action_migration_pending"] == 1
        assert plan["legacy_device_references_pending"] == 1
        assert plan["status"] == "review_required"
        assert len(plan["items"]) == 4
        assert plan["legacy_device_references"][0]["migration_reason"] == (
            "button_device_action_migration_not_supported"
        )
    finally:
        for patcher in patches:
            patcher.stop()

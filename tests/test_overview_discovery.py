from pathlib import Path

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr

from custom_components.smart_device_manager.const import DOMAIN
from custom_components.smart_device_manager.overview import async_build_overview
from .test_logical import _setup


async def test_overview_recognizes_two_existing_sdm_device_targets_in_modern_automation_yaml(
    hass: HomeAssistant,
) -> None:
    """Resolve real SDM device-registry IDs from a multi-target automation."""
    from homeassistant.helpers import entity_registry as er

    from custom_components.smart_device_manager.api_yaml_migration import (
        _device_id_migration_items,
    )
    from .test_logical import _sub

    hass.states.async_set("cover.test_source_1", "closed")
    hass.states.async_set("cover.test_source_2", "closed")
    entry = await _setup(
        hass,
        [
            _sub("Test Cover 1", "cover", "cover.test_source_1"),
            _sub("Test Cover 2", "cover", "cover.test_source_2"),
        ],
    )

    entity_registry = er.async_get(hass)
    logical_entity_ids = [
        "cover.sdm_test_cover_1",
        "cover.sdm_test_cover_2",
    ]
    logical_entries = [
        entity_registry.async_get(entity_id) for entity_id in logical_entity_ids
    ]
    assert all(item is not None and item.device_id for item in logical_entries)
    sdm_device_ids = [item.device_id for item in logical_entries]
    assert len(set(sdm_device_ids)) == 2

    config_dir = Path(hass.config.config_dir)
    (config_dir / "configuration.yaml").write_text(
        "automation: !include automations.yaml\n", encoding="utf-8"
    )
    (config_dir / "automations.yaml").write_text(
        "- id: test_sdm_delete\n"
        "  alias: test sdm delete\n"
        "  description: ''\n"
        "  triggers:\n"
        "    - trigger: time\n"
        "      at: '12:00:00'\n"
        "  conditions: []\n"
        "  actions:\n"
        "    - action: cover.set_cover_position\n"
        "      metadata: {}\n"
        "      target:\n"
        "        device_id:\n"
        f"          - {sdm_device_ids[0]}\n"
        f"          - {sdm_device_ids[1]}\n"
        "      data:\n"
        "        position: 60\n"
        "  mode: single\n",
        encoding="utf-8",
    )

    overview = await async_build_overview(hass, entry)
    discovery = overview["configuration_discovery"]["yaml_entity_references"]
    references = [
        item for item in discovery["device_references"]
        if item["path"] == "automations.yaml"
    ]
    assert {item["device_id"] for item in references} == set(sdm_device_ids)
    assert {item["field"] for item in references} == {
        "[0].actions[0].target.device_id[0]",
        "[0].actions[0].target.device_id[1]",
    }
    assert all(item["sdm_link_status"] == "linked_to_sdm_target" for item in references)
    assert {
        item["device_id"]: item["sdm_target_matches"][0]["logical_entity_id"]
        for item in references
    } == dict(zip(sdm_device_ids, logical_entity_ids, strict=True))

    items, remaining, pending, preexisting = _device_id_migration_items(
        hass,
        references,
        overview["logical_devices"],
        {item["id"] for item in overview["logical_devices"]},
        None,
    )
    assert items == []
    assert remaining == []
    assert pending == 0
    assert {item["device_id"] for item in preexisting} == set(sdm_device_ids)
    assert all(item["status"] == "already_sdm_target" for item in preexisting)


async def test_overview_skips_expensive_discovery_when_deferred(
    hass: HomeAssistant, monkeypatch
) -> None:
    """The first panel request must not scan YAML, dashboards, or UI groups."""
    from custom_components.smart_device_manager import overview as overview_module

    entry = await _setup(hass, [])

    async def unexpected(*_args, **_kwargs):
        raise AssertionError("Deferred discovery must not run in the fast overview")

    def unexpected_sync(*_args, **_kwargs):
        raise AssertionError("Deferred group discovery must not run in the fast overview")

    for name in (
        "async_discover_yaml_include_graph",
        "async_discover_yaml_files",
        "async_discover_yaml_entity_references",
        "async_discover_blueprint_references",
        "async_inventory_dashboards",
    ):
        monkeypatch.setattr(overview_module, name, unexpected)
    monkeypatch.setattr(overview_module, "discover_ui_group_helpers", unexpected_sync)
    monkeypatch.setattr(overview_module, "assess_ui_group_compatibility", unexpected_sync)

    result = await async_build_overview(
        hass, entry, include_discovery=False, include_logbook=False
    )

    assert result["discovery_loaded"] is False
    assert result["configuration_discovery"]["yaml_include_graph"]["scan_status"] == "not_loaded"
    assert result["configuration_discovery"]["yaml_entity_references"]["scan_status"] == "not_loaded"
    assert result["dashboard_entity_references"]["scan_status"] == "not_loaded"
    assert result["logbook_loaded"] is False
    assert result["sdm_log_events"] == []
    assert result["migration_recovery"] == []
    assert result["dashboards"]["scan_status"] == "not_loaded"
    assert result["ui_group_helpers"]["scan_status"] == "not_loaded"
    assert result["yaml_migration_plan"]["status"] == "not_loaded"



async def test_overview_exposes_separate_read_only_yaml_discovery(
    hass: HomeAssistant,
) -> None:
    config_dir = Path(hass.config.config_dir)
    (config_dir / "packages").mkdir(exist_ok=True)
    (config_dir / "configuration.yaml").write_text(
        "homeassistant:\n  packages: !include_dir_named packages\n",
        encoding="utf-8",
    )
    (config_dir / "packages" / "lights.yaml").write_text(
        "switch: !include switches.yaml\n"
        "automation:\n"
        "  - alias: YAML reference fixture\n"
        "    trigger:\n"
        "      - platform: device\n"
        "        device_id: 12345678-1234-5678-1234-567812345678\n"
        "    action:\n"
        "      - service: switch.turn_on\n"
        "        target:\n"
        "          entity_id: switch.yaml_fixture_load\n"
        "group:\n"
        "  downstairs:\n"
        "    entities:\n"
        "      - light.yaml_group_member\n",
        encoding="utf-8",
    )
    (config_dir / "packages" / "switches.yaml").write_text(
        "[]\n",
        encoding="utf-8",
    )
    (config_dir / "orphan.yaml").write_text("value: discovered_only\n", encoding="utf-8")
    blueprint_dir = config_dir / "blueprints" / "automation"
    blueprint_dir.mkdir(parents=True, exist_ok=True)
    (blueprint_dir / "fixture.yaml").write_text(
        "blueprint:\n"
        "  name: Blueprint fixture\n"
        "  domain: automation\n"
        "action:\n"
        "  - service: light.turn_on\n"
        "    target:\n"
        "      entity_id: light.blueprint_static\n"
        "  - service: light.turn_off\n"
        "    target:\n"
        "      entity_id: !input private_target\n",
        encoding="utf-8",
    )
    (config_dir / "secrets.yaml").write_text(
        "password: do-not-expose\n", encoding="utf-8"
    )

    entry = await _setup(hass, [])
    registered_device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, "yaml-fixture-device")},
        name="Private fixture device",
    )
    fixture_path = config_dir / "packages" / "lights.yaml"
    fixture_path.write_text(
        fixture_path.read_text(encoding="utf-8").replace(
            "12345678-1234-5678-1234-567812345678",
            registered_device.id,
        ),
        encoding="utf-8",
    )
    overview = await async_build_overview(hass, entry)
    discovery = overview["configuration_discovery"]

    reachable = {
        item["path"]
        for item in discovery["yaml_include_graph"]["reachable_files"]
    }
    discovered = {
        item["path"]
        for item in discovery["yaml_directory_scan"]["files"]
    }

    assert reachable == {
        "configuration.yaml",
        "packages/lights.yaml",
        "packages/switches.yaml",
    }, discovery["yaml_include_graph"]
    assert "orphan.yaml" not in reachable
    yaml_references = discovery["yaml_entity_references"]
    assert yaml_references["scan_status"] == "complete"
    assert yaml_references["references"] == [
        {
            "entity_id": "light.yaml_group_member",
            "path": "packages/lights.yaml",
            "line": 14,
            "field": "group.downstairs.entities[0]",
            "kind": "group_member",
            "runtime_usage": {
                "status": "not_found_in_loaded_resources",
                "automations": {"status": "available", "entity_ids": []},
                "scripts": {"status": "available", "entity_ids": []},
                "groups": {"status": "available", "entity_ids": []},
                "homeassistant_yaml_scenes": {"status": "available", "entity_ids": []},
            },
        },
        {
            "entity_id": "switch.yaml_fixture_load",
            "path": "packages/lights.yaml",
            "line": 10,
            "field": "automation[0].action[0].target.entity_id",
            "kind": "static",
            "runtime_usage": {
                "status": "not_found_in_loaded_resources",
                "automations": {"status": "available", "entity_ids": []},
                "scripts": {"status": "available", "entity_ids": []},
                "groups": {"status": "available", "entity_ids": []},
                "homeassistant_yaml_scenes": {"status": "available", "entity_ids": []},
            },
        },
    ]
    assert yaml_references["device_references"] == [
        {
            "device_id": registered_device.id,
            "path": "packages/lights.yaml",
            "line": 6,
            "field": "automation[0].trigger[0].device_id",
            "start_index": fixture_path.read_text(encoding="utf-8").index(registered_device.id),
            "end_index": fixture_path.read_text(encoding="utf-8").index(registered_device.id) + len(registered_device.id),
            "style": "",
            "tag": "tag:yaml.org,2002:str",
            "kind": "device_reference",
            "registry_status": "registered",
            "runtime_usage": {
                "status": "not_found_in_loaded_resources",
                "automations": {"status": "available", "entity_ids": []},
                "scripts": {"status": "available", "entity_ids": []},
            },
            "sdm_matches": [],
            "sdm_target_matches": [],
            "zigbee_device_name": None,
            "sdm_link_status": "not_identified_as_sdm_zigbee",
        }
    ]
    assert yaml_references["device_references_classification"] == (
        "current_device_registry_membership_not_runtime_usage_confirmation"
    )
    assert yaml_references["device_registry_lookup_status"] == "complete"
    assert yaml_references["summary"]["registered_device_references"] == 1
    assert yaml_references["summary"]["not_in_registry_device_references"] == 0
    assert "Private fixture device" not in str(discovery)
    assert "orphan.yaml" in discovered
    assert "secrets.yaml" not in discovered
    assert discovery["classification"] == {
        "yaml_include_graph": "reachable_from_configuration_root_not_runtime_confirmed",
        "yaml_directory_scan": "discovered_not_runtime_confirmed",
    }
    assert "do-not-expose" not in str(discovery)

    blueprint_references = discovery["blueprint_references"]
    assert blueprint_references["scan_status"] == discovery["yaml_directory_scan"]["scan_status"]
    fixture_blueprint = "blueprints/automation/fixture.yaml"
    assert {
        item["path"]: item["status"]
        for item in blueprint_references["files"]
    }[fixture_blueprint] == "discovered_unconfirmed"
    assert all(
        item["status"] == "discovered_unconfirmed"
        for item in blueprint_references["files"]
    )
    assert [
        item for item in blueprint_references["references"]
        if item["path"] == fixture_blueprint
    ] == [
        {
            "entity_id": "light.blueprint_static",
            "path": fixture_blueprint,
            "line": 7,
            "field": "action[0].target.entity_id",
            "kind": "static",
        }
    ]
    assert [
        item for item in blueprint_references["dynamic_fields"]
        if item["path"] == fixture_blueprint
    ] == [
        {
            "path": fixture_blueprint,
            "line": 10,
            "field": "action[1].target.entity_id",
            "reason": "blueprint_input_not_evaluated",
            "kind": "entity_reference",
        }
    ]
    assert blueprint_references["summary"]["blueprint_files"] == len(
        blueprint_references["files"]
    )
    assert blueprint_references["classification"] == (
        "discovered_blueprint_yaml_not_proof_of_loaded_or_instantiated_blueprints"
    )
    assert "private_target" not in str(blueprint_references)


async def test_overview_marks_unknown_yaml_device_reference(hass: HomeAssistant) -> None:
    config_dir = Path(hass.config.config_dir)
    (config_dir / "configuration.yaml").write_text(
        "automation:\n"
        "  - trigger:\n"
        "      - platform: device\n"
        "        device_id: 87654321-4321-8765-4321-876543218765\n",
        encoding="utf-8",
    )

    entry = await _setup(hass, [])
    overview = await async_build_overview(hass, entry)
    discovery = overview["configuration_discovery"]["yaml_entity_references"]

    assert discovery["device_references"] == [
        {
            "device_id": "87654321-4321-8765-4321-876543218765",
            "path": "configuration.yaml",
            "line": 4,
            "field": "automation[0].trigger[0].device_id",
            "start_index": (config_dir / "configuration.yaml").read_text(encoding="utf-8").index("87654321-4321-8765-4321-876543218765"),
            "end_index": (config_dir / "configuration.yaml").read_text(encoding="utf-8").index("87654321-4321-8765-4321-876543218765") + len("87654321-4321-8765-4321-876543218765"),
            "style": "",
            "tag": "tag:yaml.org,2002:str",
            "kind": "device_reference",
            "registry_status": "not_in_registry",
            "runtime_usage": {
                "status": "not_found_in_loaded_resources",
                "automations": {"status": "available", "entity_ids": []},
                "scripts": {"status": "available", "entity_ids": []},
            },
            "sdm_matches": [],
            "sdm_target_matches": [],
            "zigbee_device_name": None,
            "sdm_link_status": "not_identified_as_sdm_zigbee",
        }
    ]
    assert discovery["device_registry_lookup_status"] == "complete"
    assert discovery["summary"]["registered_device_references"] == 0
    assert discovery["summary"]["not_in_registry_device_references"] == 1

def test_overview_device_registry_lookup_failure_is_non_fatal(
    hass: HomeAssistant, monkeypatch
) -> None:
    from custom_components.smart_device_manager import overview as overview_module

    discovery = {
        "device_references": [
            {"device_id": "87654321-4321-8765-4321-876543218765"}
        ],
        "summary": {"device_references": 1},
    }

    class BrokenRegistry:
        def async_get(self, device_id: str):
            raise RuntimeError("registry temporarily unavailable")

    monkeypatch.setattr(
        overview_module.dr, "async_get", lambda _hass: BrokenRegistry()
    )

    overview_module._classify_yaml_device_references(hass, discovery)

    assert discovery["device_references"][0]["registry_status"] == "lookup_error"
    assert discovery["device_registry_lookup_status"] == "partial"
    assert discovery["summary"]["device_registry_lookup_errors"] == 1
    assert "registry temporarily unavailable" not in str(discovery)


def test_overview_device_registry_unavailable_is_non_fatal(
    hass: HomeAssistant, monkeypatch
) -> None:
    from custom_components.smart_device_manager import overview as overview_module

    discovery = {
        "device_references": [
            {"device_id": "87654321-4321-8765-4321-876543218765"}
        ],
        "summary": {"device_references": 1},
    }

    def unavailable_registry(_hass):
        raise RuntimeError("registry not initialized")

    monkeypatch.setattr(
        overview_module.dr, "async_get", unavailable_registry
    )

    overview_module._classify_yaml_device_references(hass, discovery)

    assert discovery["device_references"][0]["registry_status"] == "lookup_unavailable"
    assert discovery["device_registry_lookup_status"] == "unavailable"
    assert discovery["summary"]["device_registry_lookup_unavailable"] == 1
    assert "registry not initialized" not in str(discovery)


def test_overview_skips_registry_lookup_without_device_references(
    hass: HomeAssistant, monkeypatch
) -> None:
    from custom_components.smart_device_manager import overview as overview_module

    discovery = {"device_references": [], "summary": {"device_references": 0}}

    def unexpected_lookup(_hass):
        raise AssertionError("registry lookup should not be needed")

    monkeypatch.setattr(
        overview_module.dr, "async_get", unexpected_lookup
    )

    overview_module._classify_yaml_device_references(hass, discovery)

    assert discovery["device_registry_lookup_status"] == "not_required"
    assert discovery["summary"]["registered_device_references"] == 0
    assert discovery["summary"]["not_in_registry_device_references"] == 0

async def test_overview_exposes_loaded_runtime_device_usage(
    hass: HomeAssistant, monkeypatch
) -> None:
    from homeassistant.components import automation, script

    from custom_components.smart_device_manager import overview as overview_module

    device_id = "87654321-4321-8765-4321-876543218765"
    monkeypatch.setattr(
        automation, "automations_with_device",
        lambda _hass, found_id: ["automation.loaded_device_use"]
        if found_id == device_id else [],
    )
    monkeypatch.setattr(
        script, "scripts_with_device",
        lambda _hass, _device_id: ["script.loaded_device_script"],
    )

    discovery = {
        "device_references": [{"device_id": device_id}],
        "summary": {"device_references": 1},
    }
    overview_module._classify_yaml_device_runtime_usage(hass, discovery)

    usage = discovery["device_references"][0]["runtime_usage"]
    assert usage == {
        "status": "matched",
        "automations": {
            "status": "available",
            "entity_ids": ["automation.loaded_device_use"],
        },
        "scripts": {
            "status": "available",
            "entity_ids": ["script.loaded_device_script"],
        },
    }
    assert discovery["runtime_device_usage_lookup_status"] == "complete"
    assert discovery["summary"]["runtime_device_references_matched"] == 1
    assert discovery["runtime_device_usage_classification"] == (
        "loaded_automation_and_script_device_references_not_yaml_source_attribution"
    )


async def test_overview_runtime_device_usage_does_not_claim_yaml_attribution(
    hass: HomeAssistant, monkeypatch
) -> None:
    from homeassistant.components import automation, script

    from custom_components.smart_device_manager import overview as overview_module

    monkeypatch.setattr(automation, "automations_with_device", lambda *_args: [])
    monkeypatch.setattr(script, "scripts_with_device", lambda *_args: [])

    discovery = {
        "device_references": [{"device_id": "87654321-4321-8765-4321-876543218765"}],
        "summary": {"device_references": 1},
    }
    overview_module._classify_yaml_device_runtime_usage(hass, discovery)

    usage = discovery["device_references"][0]["runtime_usage"]
    assert usage["status"] == "not_found_in_loaded_resources"
    assert usage["automations"]["status"] == "available"
    assert usage["scripts"]["status"] == "available"
    assert discovery["summary"]["runtime_device_references_not_found"] == 1


async def test_overview_runtime_device_usage_handles_lookup_failure(
    hass: HomeAssistant, monkeypatch
) -> None:
    from homeassistant.components import automation, script

    from custom_components.smart_device_manager import overview as overview_module

    def broken_finder(*_args):
        raise RuntimeError("runtime index unavailable")

    monkeypatch.setattr(automation, "automations_with_device", broken_finder)
    monkeypatch.setattr(script, "scripts_with_device", lambda *_args: [])

    discovery = {
        "device_references": [{"device_id": "87654321-4321-8765-4321-876543218765"}],
        "summary": {"device_references": 1},
    }
    overview_module._classify_yaml_device_runtime_usage(hass, discovery)

    usage = discovery["device_references"][0]["runtime_usage"]
    assert usage["status"] == "partial"
    assert usage["automations"]["status"] == "lookup_error"
    assert usage["scripts"]["status"] == "available"
    assert discovery["runtime_device_usage_lookup_status"] == "partial"
    assert "runtime index unavailable" not in str(discovery)


def test_overview_runtime_device_usage_skips_empty_references(
    hass: HomeAssistant, monkeypatch
) -> None:
    from custom_components.smart_device_manager import overview as overview_module

    def unexpected_discovery(*_args):
        raise AssertionError("runtime discovery should not be needed")

    monkeypatch.setattr(
        overview_module, "_discover_runtime_device_usage", unexpected_discovery
    )
    discovery = {"device_references": [], "summary": {"device_references": 0}}

    overview_module._classify_yaml_device_runtime_usage(hass, discovery)

    assert discovery["runtime_device_usage_lookup_status"] == "not_required"
    assert discovery["summary"]["runtime_device_references_matched"] == 0

async def test_overview_exposes_loaded_runtime_entity_usage(
    hass: HomeAssistant, monkeypatch
) -> None:
    from homeassistant.components import automation, group, script
    from homeassistant.components.homeassistant import scene as ha_scene

    from custom_components.smart_device_manager import overview as overview_module

    entity_id = "light.yaml_fixture"
    monkeypatch.setattr(
        automation, "automations_with_entity",
        lambda _hass, found_id: ["automation.loaded_entity_use"]
        if found_id == entity_id else [],
    )
    monkeypatch.setattr(
        script, "scripts_with_entity",
        lambda _hass, _entity_id: ["script.loaded_entity_script"],
    )
    monkeypatch.setattr(
        group, "groups_with_entity",
        lambda _hass, _entity_id: ["group.loaded_entity_group"],
    )
    monkeypatch.setattr(
        ha_scene, "scenes_with_entity",
        lambda _hass, _entity_id: ["scene.loaded_yaml_scene"],
    )

    discovery = {
        "references": [{"entity_id": entity_id}],
        "summary": {"static_references": 1},
    }
    overview_module._classify_yaml_entity_runtime_usage(hass, discovery)

    usage = discovery["references"][0]["runtime_usage"]
    assert usage == {
        "status": "matched",
        "automations": {
            "status": "available",
            "entity_ids": ["automation.loaded_entity_use"],
        },
        "scripts": {
            "status": "available",
            "entity_ids": ["script.loaded_entity_script"],
        },
        "groups": {
            "status": "available",
            "entity_ids": ["group.loaded_entity_group"],
        },
        "homeassistant_yaml_scenes": {
            "status": "available",
            "entity_ids": ["scene.loaded_yaml_scene"],
        },
    }
    assert discovery["runtime_entity_usage_lookup_status"] == "complete"
    assert discovery["summary"]["runtime_entity_references_matched"] == 1
    assert discovery["runtime_entity_usage_classification"] == (
        "loaded_automation_script_group_and_homeassistant_yaml_scene_references_not_yaml_source_attribution"
    )


async def test_overview_runtime_entity_usage_does_not_claim_yaml_attribution(
    hass: HomeAssistant, monkeypatch
) -> None:
    from homeassistant.components import automation, group, script
    from homeassistant.components.homeassistant import scene as ha_scene

    from custom_components.smart_device_manager import overview as overview_module

    monkeypatch.setattr(automation, "automations_with_entity", lambda *_args: [])
    monkeypatch.setattr(script, "scripts_with_entity", lambda *_args: [])
    monkeypatch.setattr(group, "groups_with_entity", lambda *_args: [])
    monkeypatch.setattr(ha_scene, "scenes_with_entity", lambda *_args: [])

    discovery = {
        "references": [{"entity_id": "light.yaml_fixture"}],
        "summary": {"static_references": 1},
    }
    overview_module._classify_yaml_entity_runtime_usage(hass, discovery)

    usage = discovery["references"][0]["runtime_usage"]
    assert usage["status"] == "not_found_in_loaded_resources"
    assert usage["automations"]["status"] == "available"
    assert usage["scripts"]["status"] == "available"
    assert usage["groups"]["status"] == "available"
    assert usage["homeassistant_yaml_scenes"]["status"] == "available"
    assert discovery["summary"]["runtime_entity_references_not_found"] == 1


async def test_overview_runtime_entity_usage_handles_lookup_failure(
    hass: HomeAssistant, monkeypatch
) -> None:
    from homeassistant.components import automation, group, script
    from homeassistant.components.homeassistant import scene as ha_scene

    from custom_components.smart_device_manager import overview as overview_module

    def broken_finder(*_args):
        raise RuntimeError("runtime entity index unavailable")

    monkeypatch.setattr(automation, "automations_with_entity", broken_finder)
    monkeypatch.setattr(script, "scripts_with_entity", lambda *_args: [])
    monkeypatch.setattr(group, "groups_with_entity", lambda *_args: [])
    monkeypatch.setattr(ha_scene, "scenes_with_entity", lambda *_args: [])

    discovery = {
        "references": [{"entity_id": "light.yaml_fixture"}],
        "summary": {"static_references": 1},
    }
    overview_module._classify_yaml_entity_runtime_usage(hass, discovery)

    usage = discovery["references"][0]["runtime_usage"]
    assert usage["status"] == "partial"
    assert usage["automations"]["status"] == "lookup_error"
    assert usage["scripts"]["status"] == "available"
    assert usage["groups"]["status"] == "available"
    assert usage["homeassistant_yaml_scenes"]["status"] == "available"
    assert discovery["runtime_entity_usage_lookup_status"] == "partial"
    assert "runtime entity index unavailable" not in str(discovery)


def test_overview_runtime_entity_usage_skips_empty_references(
    hass: HomeAssistant, monkeypatch
) -> None:
    from custom_components.smart_device_manager import overview as overview_module

    def unexpected_discovery(*_args):
        raise AssertionError("runtime entity discovery should not be needed")

    monkeypatch.setattr(
        overview_module, "_discover_runtime_entity_usage", unexpected_discovery
    )
    discovery = {"references": [], "summary": {"static_references": 0}}

    overview_module._classify_yaml_entity_runtime_usage(hass, discovery)

    assert discovery["runtime_entity_usage_lookup_status"] == "not_required"
    assert discovery["summary"]["runtime_entity_references_matched"] == 0




def test_dashboard_runtime_usage_is_cached_and_kept_separate_from_source(
    hass: HomeAssistant, monkeypatch
) -> None:
    from custom_components.smart_device_manager import overview as overview_module

    calls: list[str] = []

    def fake_runtime_usage(_hass: HomeAssistant, entity_id: str):
        calls.append(entity_id)
        if entity_id == "light.active":
            return {
                "status": "matched",
                "automations": {"status": "available", "entity_ids": ["automation.test"]},
                "scripts": {"status": "available", "entity_ids": []},
                "groups": {"status": "available", "entity_ids": []},
                "homeassistant_yaml_scenes": {"status": "available", "entity_ids": []},
            }
        return {
            "status": "not_found_in_loaded_resources",
            "automations": {"status": "available", "entity_ids": []},
            "scripts": {"status": "available", "entity_ids": []},
            "groups": {"status": "available", "entity_ids": []},
            "homeassistant_yaml_scenes": {"status": "available", "entity_ids": []},
        }

    monkeypatch.setattr(
        overview_module, "_discover_runtime_entity_usage", fake_runtime_usage
    )
    discovery = {
        "references": [
            {"entity_id": "light.active", "location": "views[0].cards[0]"},
            {"entity_id": "light.active", "location": "views[1].cards[0]"},
            {"entity_id": "sensor.example", "location": "views[0].cards[1]"},
        ],
        "summary": {"entity_id_candidates": 3},
    }

    overview_module._classify_dashboard_entity_runtime_usage(hass, discovery)

    assert calls == ["light.active", "sensor.example"]
    assert [item["runtime_usage"]["status"] for item in discovery["references"]] == [
        "matched",
        "matched",
        "not_found_in_loaded_resources",
    ]
    assert discovery["runtime_usage_lookup_status"] == "complete"
    assert discovery["runtime_usage_classification"] == (
        "loaded_automation_script_group_and_homeassistant_yaml_scene_references_not_dashboard_source_attribution"
    )
    assert discovery["summary"]["runtime_references_matched"] == 2
    assert discovery["summary"]["runtime_references_not_found"] == 1
    assert "automation.test" in str(discovery)


def test_dashboard_runtime_usage_reports_unavailable_when_runtime_index_fails(
    hass: HomeAssistant, monkeypatch
) -> None:
    from custom_components.smart_device_manager import overview as overview_module

    monkeypatch.setattr(
        overview_module,
        "_discover_runtime_entity_usage",
        lambda _hass, _entity_id: {
            "status": "unavailable",
            "automations": {"status": "unavailable", "entity_ids": []},
            "scripts": {"status": "unavailable", "entity_ids": []},
            "groups": {"status": "unavailable", "entity_ids": []},
            "homeassistant_yaml_scenes": {"status": "unavailable", "entity_ids": []},
        },
    )
    discovery = {"references": [{"entity_id": "sensor.example"}], "summary": {}}

    overview_module._classify_dashboard_entity_runtime_usage(hass, discovery)

    assert discovery["runtime_usage_lookup_status"] == "unavailable"
    assert discovery["summary"]["runtime_reference_lookup_unavailable"] == 1



def test_dashboard_runtime_usage_has_a_bounded_unique_entity_budget(
    hass: HomeAssistant, monkeypatch
) -> None:
    from custom_components.smart_device_manager import overview as overview_module

    calls: list[str] = []

    def fake_runtime_usage(_hass: HomeAssistant, entity_id: str):
        calls.append(entity_id)
        return {
            "status": "not_found_in_loaded_resources",
            "automations": {"status": "available", "entity_ids": []},
            "scripts": {"status": "available", "entity_ids": []},
            "groups": {"status": "available", "entity_ids": []},
            "homeassistant_yaml_scenes": {"status": "available", "entity_ids": []},
        }

    monkeypatch.setattr(
        overview_module, "_discover_runtime_entity_usage", fake_runtime_usage
    )
    discovery = {
        "references": [
            {"entity_id": f"sensor.candidate_{index}"}
            for index in range(overview_module._MAX_DASHBOARD_RUNTIME_LOOKUPS + 1)
        ],
        "summary": {},
    }

    overview_module._classify_dashboard_entity_runtime_usage(hass, discovery)

    assert len(calls) == overview_module._MAX_DASHBOARD_RUNTIME_LOOKUPS
    assert discovery["references"][-1]["runtime_usage"] == {
        "status": "not_checked_limit",
        "reason": "unique_entity_lookup_limit",
    }
    assert discovery["runtime_usage_lookup_status"] == "partial"
    assert discovery["summary"]["runtime_reference_lookup_not_checked_limit"] == 1



async def test_overview_includes_dashboard_runtime_classification(
    hass: HomeAssistant, monkeypatch
) -> None:
    from custom_components.smart_device_manager import overview as overview_module

    entry = await _setup(hass, [])
    calls: list[str] = []
    dashboard_calls: list[bool] = []

    async def fake_dashboard_inventory(_hass, _wanted):
        dashboard_calls.append(True)
        return (
            {},
            {"scanned": [], "skipped": []},
            {
                "scan_status": "complete",
                "references": [
                    {
                        "entity_id": "light.dashboard_fixture",
                        "location": "views[0].cards[0]",
                        "context": "entity",
                    }
                ],
                "summary": {"entity_id_candidates": 1},
            },
        )

    def fake_runtime_usage(_hass, entity_id: str):
        calls.append(entity_id)
        return {
            "status": "matched",
            "automations": {"status": "available", "entity_ids": ["automation.fixture"]},
            "scripts": {"status": "available", "entity_ids": []},
            "groups": {"status": "available", "entity_ids": []},
            "homeassistant_yaml_scenes": {"status": "available", "entity_ids": []},
        }

    monkeypatch.setattr(
        overview_module, "async_inventory_dashboards", fake_dashboard_inventory
    )
    monkeypatch.setattr(
        overview_module, "_discover_runtime_entity_usage", fake_runtime_usage
    )

    overview = await async_build_overview(
        hass, entry, include_discovery=True, include_logical_details=True
    )
    dashboard_inventory = overview["dashboard_entity_references"]

    assert not any(
        key.startswith("_")
        for key in overview["configuration_discovery"]["yaml_include_graph"]
    )
    assert calls == ["light.dashboard_fixture"]
    assert dashboard_calls == [True]
    assert dashboard_inventory["references"][0]["runtime_usage"]["status"] == "matched"
    assert dashboard_inventory["runtime_usage_lookup_status"] == "complete"
    assert dashboard_inventory["summary"]["runtime_references_matched"] == 1
    assert dashboard_inventory["references"][0]["runtime_usage"]["automations"][
        "entity_ids"
    ] == ["automation.fixture"]


def test_dashboard_runtime_entity_usage_reports_partial_lookup_error(
    hass: HomeAssistant, monkeypatch
) -> None:
    from homeassistant.components import automation, group, script
    from homeassistant.components.homeassistant import scene as ha_scene

    from custom_components.smart_device_manager import overview as overview_module

    def broken_finder(*_args):
        raise RuntimeError("private runtime failure")

    monkeypatch.setattr(automation, "automations_with_entity", broken_finder)
    monkeypatch.setattr(script, "scripts_with_entity", lambda *_args: [])
    monkeypatch.setattr(group, "groups_with_entity", lambda *_args: [])
    monkeypatch.setattr(ha_scene, "scenes_with_entity", lambda *_args: [])

    usage = overview_module._discover_runtime_entity_usage(
        hass, "sensor.dashboard_candidate"
    )

    assert usage["status"] == "partial"
    assert usage["automations"] == {
        "status": "lookup_error",
        "entity_ids": [],
    }
    assert usage["scripts"]["status"] == "available"
    assert usage["groups"]["status"] == "available"
    assert usage["homeassistant_yaml_scenes"]["status"] == "available"
    assert "private runtime failure" not in str(usage)


def test_dashboard_runtime_entity_usage_reports_missing_api(
    hass: HomeAssistant, monkeypatch
) -> None:
    from homeassistant.components import automation, group, script
    from homeassistant.components.homeassistant import scene as ha_scene

    from custom_components.smart_device_manager import overview as overview_module

    monkeypatch.delattr(automation, "automations_with_entity", raising=False)
    monkeypatch.setattr(script, "scripts_with_entity", lambda *_args: [])
    monkeypatch.setattr(group, "groups_with_entity", lambda *_args: [])
    monkeypatch.setattr(ha_scene, "scenes_with_entity", lambda *_args: [])

    usage = overview_module._discover_runtime_entity_usage(
        hass, "sensor.dashboard_candidate"
    )

    assert usage["status"] == "partial"
    assert usage["automations"] == {
        "status": "unavailable",
        "entity_ids": [],
    }
    assert usage["scripts"]["status"] == "available"
    assert usage["groups"]["status"] == "available"
    assert usage["homeassistant_yaml_scenes"]["status"] == "available"


def test_dashboard_runtime_classification_counts_partial_lookup_errors(
    hass: HomeAssistant, monkeypatch
) -> None:
    from custom_components.smart_device_manager import overview as overview_module

    def partial_usage(_hass: HomeAssistant, entity_id: str):
        return {
            "status": "partial" if entity_id == "sensor.partial" else "matched",
            "automations": {
                "status": "lookup_error" if entity_id in ("sensor.partial", "sensor.matched_with_finder_error") else "available",
                "entity_ids": [],
            },
            "scripts": {"status": "available", "entity_ids": []},
            "groups": {"status": "available", "entity_ids": []},
            "homeassistant_yaml_scenes": {"status": "available", "entity_ids": []},
        }

    monkeypatch.setattr(
        overview_module, "_discover_runtime_entity_usage", partial_usage
    )
    discovery = {
        "references": [
            {"entity_id": "sensor.partial"},
            {"entity_id": "sensor.matched"},
            {"entity_id": "sensor.matched_with_finder_error"},
        ],
        "summary": {},
    }

    overview_module._classify_dashboard_entity_runtime_usage(hass, discovery)

    assert discovery["references"][0]["runtime_usage"]["status"] == "partial"
    assert discovery["references"][1]["runtime_usage"]["status"] == "matched"
    assert discovery["runtime_usage_lookup_status"] == "partial"
    assert discovery["summary"]["runtime_reference_lookup_partial"] == 1
    assert discovery["summary"]["runtime_references_matched"] == 2
    assert discovery["summary"]["runtime_reference_lookup_errors"] == 0
    assert discovery["summary"]["runtime_reference_finder_lookup_errors"] == 2


async def test_overview_preserves_partial_dashboard_runtime_status(
    hass: HomeAssistant, monkeypatch
) -> None:
    from custom_components.smart_device_manager import overview as overview_module

    entry = await _setup(hass, [])

    async def fake_dashboard_inventory(_hass, _wanted):
        return (
            {},
            {"scanned": [], "skipped": []},
            {
                "scan_status": "complete",
                "references": [
                    {
                        "entity_id": "sensor.partial_dashboard_candidate",
                        "location": "views[0].cards[0]",
                        "context": "entity",
                    }
                ],
                "summary": {"entity_id_candidates": 1},
            },
        )

    def partial_runtime_usage(_hass, _entity_id: str):
        return {
            "status": "partial",
            "automations": {"status": "lookup_error", "entity_ids": []},
            "scripts": {"status": "available", "entity_ids": []},
            "groups": {"status": "available", "entity_ids": []},
            "homeassistant_yaml_scenes": {
                "status": "available",
                "entity_ids": [],
            },
        }

    monkeypatch.setattr(
        overview_module, "async_inventory_dashboards", fake_dashboard_inventory
    )
    monkeypatch.setattr(
        overview_module, "_discover_runtime_entity_usage", partial_runtime_usage
    )

    overview = await async_build_overview(hass, entry)
    dashboard_inventory = overview["dashboard_entity_references"]

    assert dashboard_inventory["scan_status"] == "complete"
    assert dashboard_inventory["runtime_usage_lookup_status"] == "partial"
    assert dashboard_inventory["references"][0]["runtime_usage"]["status"] == "partial"
    assert dashboard_inventory["summary"]["runtime_reference_lookup_partial"] == 1
    assert dashboard_inventory["summary"]["runtime_reference_lookup_errors"] == 0



def test_dashboard_runtime_entity_usage_keeps_match_when_another_finder_fails(
    hass: HomeAssistant, monkeypatch
) -> None:
    from homeassistant.components import automation, group, script
    from homeassistant.components.homeassistant import scene as ha_scene

    from custom_components.smart_device_manager import overview as overview_module

    def broken_finder(*_args):
        raise RuntimeError("private runtime failure")

    monkeypatch.setattr(
        automation,
        "automations_with_entity",
        lambda *_args: ["automation.confirmed_match"],
    )
    monkeypatch.setattr(script, "scripts_with_entity", broken_finder)
    monkeypatch.setattr(group, "groups_with_entity", lambda *_args: [])
    monkeypatch.setattr(ha_scene, "scenes_with_entity", lambda *_args: [])

    usage = overview_module._discover_runtime_entity_usage(
        hass, "sensor.dashboard_candidate"
    )

    assert usage["status"] == "matched"
    assert usage["automations"]["entity_ids"] == ["automation.confirmed_match"]
    assert usage["scripts"]["status"] == "lookup_error"


def test_dashboard_runtime_entity_usage_reports_lookup_error_when_all_finders_fail(
    hass: HomeAssistant, monkeypatch
) -> None:
    from homeassistant.components import automation, group, script
    from homeassistant.components.homeassistant import scene as ha_scene

    from custom_components.smart_device_manager import overview as overview_module

    def broken_finder(*_args):
        raise RuntimeError("private runtime failure")

    monkeypatch.setattr(automation, "automations_with_entity", broken_finder)
    monkeypatch.setattr(script, "scripts_with_entity", broken_finder)
    monkeypatch.setattr(group, "groups_with_entity", broken_finder)
    monkeypatch.setattr(ha_scene, "scenes_with_entity", broken_finder)

    usage = overview_module._discover_runtime_entity_usage(
        hass, "sensor.dashboard_candidate"
    )

    assert usage["status"] == "lookup_error"
    assert all(
        usage[kind]["status"] == "lookup_error"
        for kind in (
            "automations",
            "scripts",
            "groups",
            "homeassistant_yaml_scenes",
        )
    )
    assert "private runtime failure" not in str(usage)


def test_yaml_entity_runtime_lookup_limit_is_explicit(
    hass: HomeAssistant, monkeypatch
) -> None:
    from custom_components.smart_device_manager import overview as overview_module

    calls: list[str] = []

    def lookup(_hass, entity_id: str):
        calls.append(entity_id)
        return {
            "status": "matched",
            "automations": {"status": "available", "entity_ids": []},
            "scripts": {"status": "available", "entity_ids": []},
            "groups": {"status": "available", "entity_ids": []},
            "homeassistant_yaml_scenes": {"status": "available", "entity_ids": []},
        }

    monkeypatch.setattr(overview_module, "_MAX_YAML_RUNTIME_LOOKUPS", 1)
    monkeypatch.setattr(overview_module, "_discover_runtime_entity_usage", lookup)
    discovery = {
        "references": [
            {"entity_id": "light.one"},
            {"entity_id": "light.two"},
            {"entity_id": "light.two"},
        ],
        "summary": {},
    }

    overview_module._classify_yaml_entity_runtime_usage(hass, discovery)

    assert calls == ["light.one"]
    assert discovery["references"][0]["runtime_usage"]["status"] == "matched"
    assert all(
        item["runtime_usage"]["status"] == "not_checked_limit"
        for item in discovery["references"][1:]
    )
    assert discovery["runtime_entity_usage_lookup_status"] == "partial"
    assert discovery["summary"]["runtime_entity_reference_lookup_not_checked_limit"] == 2


def test_yaml_device_runtime_lookup_limit_is_explicit(
    hass: HomeAssistant, monkeypatch
) -> None:
    from custom_components.smart_device_manager import overview as overview_module

    calls: list[str] = []

    def lookup(_hass, device_id: str):
        calls.append(device_id)
        return {
            "status": "matched",
            "automations": {"status": "available", "entity_ids": []},
            "scripts": {"status": "available", "entity_ids": []},
        }

    monkeypatch.setattr(overview_module, "_MAX_YAML_RUNTIME_LOOKUPS", 1)
    monkeypatch.setattr(overview_module, "_discover_runtime_device_usage", lookup)
    discovery = {
        "device_references": [
            {"device_id": "12345678-1234-5678-1234-567812345678"},
            {"device_id": "87654321-4321-8765-4321-876543218765"},
        ],
        "summary": {},
    }

    overview_module._classify_yaml_device_runtime_usage(hass, discovery)

    assert calls == ["12345678-1234-5678-1234-567812345678"]
    assert discovery["device_references"][0]["runtime_usage"]["status"] == "matched"
    assert discovery["device_references"][1]["runtime_usage"] == {
        "status": "not_checked_limit",
        "reason": "unique_device_lookup_limit",
    }
    assert discovery["runtime_device_usage_lookup_status"] == "partial"
    assert discovery["summary"]["runtime_device_reference_lookup_not_checked_limit"] == 1


def test_yaml_device_registry_lookup_limit_is_explicit(
    hass: HomeAssistant, monkeypatch
) -> None:
    from custom_components.smart_device_manager import overview as overview_module

    calls: list[str] = []

    class Registry:
        def async_get(self, device_id: str):
            calls.append(device_id)
            return object()

    monkeypatch.setattr(overview_module, "_MAX_YAML_RUNTIME_LOOKUPS", 1)
    monkeypatch.setattr(
        overview_module.dr, "async_get", lambda _hass: Registry()
    )
    discovery = {
        "device_references": [
            {"device_id": "12345678-1234-5678-1234-567812345678"},
            {"device_id": "87654321-4321-8765-4321-876543218765"},
        ],
        "summary": {"device_references": 2},
    }

    overview_module._classify_yaml_device_references(hass, discovery)

    assert calls == ["12345678-1234-5678-1234-567812345678"]
    assert discovery["device_references"][0]["registry_status"] == "registered"
    assert discovery["device_references"][1]["registry_status"] == "not_checked_limit"
    assert discovery["device_registry_lookup_status"] == "partial"
    assert discovery["summary"]["device_registry_lookup_not_checked_limit"] == 1



def test_recovery_overview_keeps_old_unresolved_transactions_visible() -> None:
    from custom_components.smart_device_manager.overview import (
        _recovery_transactions_for_overview,
    )

    transactions = [
        {"id": f"tx-{index}", "status": "rolled_back"}
        for index in range(25)
    ]
    transactions.append({"id": "old-pending", "status": "rollback_pending"})
    transactions.append({"id": "old-verified", "status": "verified"})

    class Storage:
        def list_recovery_transactions(self):
            return transactions

    visible = _recovery_transactions_for_overview(Storage())

    assert len(visible) == 22
    assert [item["id"] for item in visible[:20]] == [
        f"tx-{index}" for index in range(20)
    ]
    assert [item["id"] for item in visible[20:]] == [
        "old-pending",
        "old-verified",
    ]


def test_recovery_overview_does_not_duplicate_recent_unresolved_transactions() -> None:
    from custom_components.smart_device_manager.overview import (
        _recovery_transactions_for_overview,
    )

    transactions = [
        {"id": f"tx-{index}", "status": "rolled_back"}
        for index in range(19)
    ]
    transactions.append({"id": "recent-pending", "status": "rollback_pending"})
    transactions.append({"id": "old-pending", "status": "rollback_pending"})

    class Storage:
        def list_recovery_transactions(self):
            return transactions

    visible = _recovery_transactions_for_overview(Storage())

    assert [item["id"] for item in visible].count("recent-pending") == 1
    assert visible[-1]["id"] == "old-pending"


def test_recovery_overview_indexes_shared_scopes_without_false_blockers() -> None:
    from custom_components.smart_device_manager.overview import (
        _recovery_transactions_for_overview,
    )

    transactions = [
        {
            "id": f"unrelated-{index}",
            "status": "rolled_back",
            "scope": [f"/config/other-{index}.yaml"],
            "mappings": [],
        }
        for index in range(1000)
    ]
    transactions.extend([
        {
            "id": "newer-same-device",
            "status": "verified",
            "scope": ["/config/automations.yaml"],
            "mappings": [{
                "original_entity_id": "cover.physical",
                "sdm_entity_id": "cover.sdm",
            }],
            "metadata": {"logical_device_name": "Rolluik"},
        },
        {
            "id": "older-same-device",
            "status": "verified",
            "scope": ["/config/automations.yaml"],
            "mappings": [{
                "original_entity_id": "cover.physical",
                "sdm_entity_id": "cover.sdm",
            }],
        },
        {
            "id": "older-other-device",
            "status": "verified",
            "scope": ["/config/automations.yaml"],
            "mappings": [{
                "original_entity_id": "light.physical",
                "sdm_entity_id": "light.sdm",
            }],
        },
    ])

    class Storage:
        def list_recovery_transactions(self):
            return transactions

    visible = _recovery_transactions_for_overview(Storage())
    by_id = {item["id"]: item for item in visible}

    assert by_id["older-same-device"]["rollback_blocked_by_later"] is True
    assert by_id["older-same-device"]["rollback_blocked_by"] == ["Rolluik"]
    assert by_id["older-other-device"]["rollback_blocked_by_later"] is False



def test_zigbee_registry_lookup_uses_unique_identifier_api(hass: HomeAssistant, monkeypatch) -> None:
    from custom_components.smart_device_manager import overview as overview_module

    expected = object()
    calls: list[tuple[str, str]] = []

    class Registry:
        def async_get_devices(self, *, identifiers: set[tuple[str, str]]):
            calls.append(next(iter(identifiers)))
            return [expected]

        def async_get_device(self, **_kwargs):
            raise AssertionError("deprecated device lookup must not be used")

    monkeypatch.setattr(
        overview_module.dr, "async_get", lambda _hass: Registry()
    )

    result = overview_module._get_zigbee_registry_device(
        hass, "00:11:22:33:44:55:66:77"
    )

    assert result is expected
    assert calls == [("mqtt", "zigbee2mqtt_00:11:22:33:44:55:66:77")]


async def test_logical_details_skip_full_configuration_inventory(
    hass: HomeAssistant, monkeypatch
) -> None:
    """Logical cards get dashboard hits without shipping unrelated inventories."""
    from custom_components.smart_device_manager import overview as overview_module
    from .test_logical import _sub

    hass.states.async_set("switch.physical_lamp", "on")
    entry = await _setup(
        hass, [_sub("Testlamp", "switch", "switch.physical_lamp")]
    )

    async def unexpected(*_args, **_kwargs):
        raise AssertionError("Full configuration discovery must remain deferred")

    def unexpected_sync(*_args, **_kwargs):
        raise AssertionError("Group discovery must remain deferred")

    for name in (
        "async_discover_yaml_include_graph",
        "async_discover_yaml_files",
        "async_discover_yaml_entity_references",
        "async_discover_blueprint_references",
    ):
        monkeypatch.setattr(overview_module, name, unexpected)
    monkeypatch.setattr(overview_module, "discover_ui_group_helpers", unexpected_sync)
    monkeypatch.setattr(overview_module, "assess_ui_group_compatibility", unexpected_sync)

    hit = {
        "dashboard": "test",
        "dashboard_title": "Test",
        "view_index": 0,
        "view_title": "Overzicht",
        "location": "views[0].cards[0].entity",
        "card_type": "entity",
        "card_name": "",
        "in_code": False,
        "edit": "/test/0?edit=1",
    }
    large_reference_inventory = {
        "scan_status": "complete",
        "references": [{"entity_id": "sensor.unrelated", "payload": "must_not_be_sent"}],
        "dynamic_references": [],
    }

    async def fake_dashboard_inventory(_hass, wanted):
        assert "switch.physical_lamp" in wanted
        assert "switch.sdm_testlamp" in wanted
        return (
            {
                "switch.physical_lamp": [hit],
                "switch.sdm_testlamp": [hit],
            },
            {"scanned": [{"url_path": "test", "title": "Test"}], "skipped": []},
            large_reference_inventory,
        )

    monkeypatch.setattr(
        overview_module, "async_inventory_dashboards", fake_dashboard_inventory
    )

    result = await async_build_overview(
        hass,
        entry,
        include_discovery=False,
        include_logical_details=True,
        include_logbook=False,
    )

    device = result["logical_devices"][0]
    assert result["logical_details_loaded"] is True
    assert result["discovery_loaded"] is False
    assert device["dashboards"] == [hit]
    assert device["sources"][0]["dashboards"] == [hit]
    assert result["dashboard_entity_references"]["scan_status"] == "not_loaded"
    assert result["configuration_discovery"]["yaml_entity_references"]["scan_status"] == "not_loaded"
    assert result["ui_group_helpers"]["scan_status"] == "not_loaded"
    assert result["yaml_migration_plan"]["status"] == "not_loaded"
    assert "must_not_be_sent" not in str(result)


def test_yaml_device_references_link_only_to_exact_sdm_and_zigbee_device_ids() -> None:
    from custom_components.smart_device_manager.overview import (
        _classify_yaml_device_sdm_links,
    )

    logical_devices = [
        {
            "id": "logical-1",
            "name": "Test Cover 1",
            "entity_id": "cover.sdm_rolluik_synthetic_device_1",
            "sources": [
                {
                    "kind": "entity",
                    "id": "cover.rolluik_synthetic_device_1",
                    "device_id": "physical-zigbee-1",
                    "role": "primary",
                }
            ],
        }
    ]
    zigbee_devices = [
        {
            "device_id": "physical-zigbee-1",
            "name": "rolluik_synthetic_device_1",
        },
        {
            "device_id": "physical-zigbee-2",
            "name": "niet-gekoppeld-apparaat",
        },
    ]
    discovery = {
        "device_references": [
            {"device_id": "physical-zigbee-1"},
            {"device_id": "physical-zigbee-2"},
            {"device_id": "unknown-device"},
        ]
    }

    _classify_yaml_device_sdm_links(discovery, logical_devices, zigbee_devices)

    linked, unlinked, unknown = discovery["device_references"]
    assert linked["sdm_link_status"] == "linked_to_sdm_source"
    assert linked["zigbee_device_name"] == "rolluik_synthetic_device_1"
    assert linked["sdm_matches"] == [
        {
            "logical_device_id": "logical-1",
            "logical_name": "Test Cover 1",
            "logical_entity_id": "cover.sdm_rolluik_synthetic_device_1",
            "source_entity_id": "cover.rolluik_synthetic_device_1",
            "source_kind": "entity",
            "source_role": "primary",
            "source_ignored": False,
        }
    ]
    assert unlinked["sdm_link_status"] == "zigbee_device_not_linked"
    assert unlinked["zigbee_device_name"] == "niet-gekoppeld-apparaat"
    assert unlinked["sdm_matches"] == []
    assert unknown["sdm_link_status"] == "not_identified_as_sdm_zigbee"
    assert unknown["zigbee_device_name"] is None
    assert unknown["sdm_matches"] == []




def test_yaml_references_recognize_existing_sdm_device_and_entity_targets():
    from types import SimpleNamespace

    from custom_components.smart_device_manager import overview as overview_module
    from custom_components.smart_device_manager.const import DOMAIN

    registry = SimpleNamespace(entities={
        "cover.physical": SimpleNamespace(
            id="physical-entity-registry-id",
            entity_id="cover.physical",
            device_id="physical-device-id",
            platform="zha",
        ),
        "cover.sdm_cover": SimpleNamespace(
            id="sdm-entity-registry-id",
            entity_id="cover.sdm_cover",
            device_id="sdm-device-id",
            platform=DOMAIN,
        ),
    })
    logical_devices = [{
        "id": "logical-cover",
        "name": "Test Device 1",
        "entity_id": "cover.sdm_cover",
        "sources": [{
            "kind": "entity",
            "id": "cover.physical",
            "device_id": "physical-device-id",
            "ignored": False,
        }],
    }]
    discovery = {
        "device_references": [
            {"device_id": "physical-device-id"},
            {"device_id": "sdm-device-id"},
        ],
        "entity_registry_references": [
            {"entity_registry_id": "physical-entity-registry-id"},
            {"entity_registry_id": "sdm-entity-registry-id"},
        ],
    }

    overview_module._classify_yaml_device_sdm_links(
        discovery, logical_devices, [], registry
    )
    overview_module._classify_yaml_entity_registry_sdm_links(
        discovery, logical_devices, registry
    )

    physical_device, sdm_device = discovery["device_references"]
    assert physical_device["sdm_link_status"] == "linked_to_sdm_source"
    assert physical_device["sdm_matches"][0]["logical_device_id"] == "logical-cover"
    assert physical_device["sdm_target_matches"] == []
    assert sdm_device["sdm_link_status"] == "linked_to_sdm_target"
    assert sdm_device["sdm_matches"] == []
    assert sdm_device["sdm_target_matches"][0]["logical_device_id"] == "logical-cover"

    physical_entity, sdm_entity = discovery["entity_registry_references"]
    assert physical_entity["sdm_link_status"] == "linked_to_sdm_source"
    assert physical_entity["sdm_matches"][0]["logical_device_id"] == "logical-cover"
    assert physical_entity["sdm_target_matches"] == []
    assert sdm_entity["sdm_link_status"] == "linked_to_sdm_target"
    assert sdm_entity["sdm_matches"] == []
    assert sdm_entity["sdm_target_matches"][0]["logical_device_id"] == "logical-cover"

def test_yaml_entity_references_identify_unlinked_zigbee_devices(
    hass: HomeAssistant, monkeypatch
) -> None:
    from types import SimpleNamespace

    from custom_components.smart_device_manager import overview as overview_module

    registry_entries = {
        "cover.rolluik_synthetic_device_1": SimpleNamespace(device_id="zigbee-1"),
        "cover.rolluik_synthetic_device_2": SimpleNamespace(device_id="zigbee-2"),
        "light.non_zigbee": SimpleNamespace(device_id="other-device"),
    }

    class EntityRegistry:
        def async_get(self, entity_id):
            return registry_entries.get(entity_id)

    monkeypatch.setattr(
        overview_module.er, "async_get", lambda _hass: EntityRegistry()
    )
    discovery = {
        "references": [
            {"entity_id": "cover.rolluik_synthetic_device_1", "path": "automations.yaml", "line": 1},
            {"entity_id": "cover.rolluik_synthetic_device_2", "path": "automations.yaml", "line": 2},
            {"entity_id": "light.non_zigbee", "path": "automations.yaml", "line": 3},
        ]
    }
    logical_devices = [{
        "id": "logical-1",
        "name": "Test Cover 1",
        "entity_id": "cover.sdm_rolluik_synthetic_device_1",
        "sources": [{
            "kind": "entity",
            "id": "cover.rolluik_synthetic_device_1",
        }],
    }]
    zigbee_devices = [
        {"device_id": "zigbee-1", "name": "rolluik_synthetic_device_1"},
        {"device_id": "zigbee-2", "name": "rolluik_synthetic_device_2"},
    ]

    overview_module._classify_yaml_zigbee_entity_references(
        hass, discovery, logical_devices, zigbee_devices
    )

    assert discovery["zigbee_entity_references"] == [
        {
            "entity_id": "cover.rolluik_synthetic_device_1",
            "path": "automations.yaml",
            "line": 1,
            "zigbee_device_name": "rolluik_synthetic_device_1",
            "sdm_matches": [{
                "logical_device_id": "logical-1",
                "logical_name": "Test Cover 1",
                "logical_entity_id": "cover.sdm_rolluik_synthetic_device_1",
            }],
            "sdm_link_status": "linked_to_sdm_source",
        },
        {
            "entity_id": "cover.rolluik_synthetic_device_2",
            "path": "automations.yaml",
            "line": 2,
            "zigbee_device_name": "rolluik_synthetic_device_2",
            "sdm_matches": [],
            "sdm_link_status": "zigbee_device_not_linked",
        },
    ]


async def test_overview_yaml_reference_analysis_reflects_file_changes_immediately(
    hass: HomeAssistant,
) -> None:
    config_dir = Path(hass.config.config_dir)
    packages = config_dir / "packages"
    packages.mkdir(exist_ok=True)
    (config_dir / "configuration.yaml").write_text(
        "homeassistant:\n  packages: !include_dir_named packages\n",
        encoding="utf-8",
    )
    package = packages / "migration_freshness.yaml"
    package.write_text(
        "automation:\n"
        "  - action:\n"
        "      - service: light.turn_on\n"
        "        target:\n"
        "          entity_id: light.first_snapshot\n",
        encoding="utf-8",
    )

    entry = await _setup(hass, [])
    first = await async_build_overview(hass, entry)
    first_refs = first["configuration_discovery"]["yaml_entity_references"]["references"]
    first_ids = {item["entity_id"] for item in first_refs}
    assert "light.first_snapshot" in first_ids

    package.write_text(
        "automation:\n"
        "  - action:\n"
        "      - service: light.turn_on\n"
        "        target:\n"
        "          entity_id: light.second_snapshot\n",
        encoding="utf-8",
    )
    second = await async_build_overview(hass, entry)
    second_refs = second["configuration_discovery"]["yaml_entity_references"]["references"]

    second_ids = {item["entity_id"] for item in second_refs}
    assert "light.second_snapshot" in second_ids
    assert "light.first_snapshot" not in second_ids
    assert first_ids - {"light.first_snapshot"} <= second_ids



def test_yaml_device_registry_lookup_caches_duplicate_ids_and_limits_unique_lookups(
    hass: HomeAssistant, monkeypatch
) -> None:
    from custom_components.smart_device_manager import overview as overview_module

    calls: list[str] = []

    class Registry:
        def async_get(self, device_id: str):
            calls.append(device_id)
            return object() if device_id == "known-device" else None

    monkeypatch.setattr(overview_module, "_MAX_YAML_RUNTIME_LOOKUPS", 1)
    monkeypatch.setattr(
        overview_module.dr, "async_get", lambda _hass: Registry()
    )
    discovery = {
        "device_references": [
            {"device_id": "known-device"},
            {"device_id": "known-device"},
            {"device_id": "other-device"},
        ],
        "summary": {},
    }

    overview_module._classify_yaml_device_references(hass, discovery)

    assert calls == ["known-device"]
    assert [item["registry_status"] for item in discovery["device_references"]] == [
        "registered",
        "registered",
        "not_checked_limit",
    ]
    assert discovery["summary"]["registered_device_references"] == 2
    assert discovery["summary"]["device_registry_lookup_not_checked_limit"] == 1
    assert discovery["device_registry_lookup_status"] == "partial"


def test_yaml_zigbee_entity_registry_lookup_caches_duplicate_entity_ids(
    hass: HomeAssistant, monkeypatch
) -> None:
    from types import SimpleNamespace

    from custom_components.smart_device_manager import overview as overview_module

    calls: list[str] = []
    registry_entries = {
        "cover.repeated": SimpleNamespace(device_id="zigbee-1"),
        "light.not_zigbee": SimpleNamespace(device_id="other-device"),
    }

    class Registry:
        def async_get(self, entity_id: str):
            calls.append(entity_id)
            return registry_entries.get(entity_id)

    monkeypatch.setattr(
        overview_module.er, "async_get", lambda _hass: Registry()
    )
    discovery = {
        "references": [
            {"entity_id": "cover.repeated", "path": "a.yaml", "line": 1},
            {"entity_id": "cover.repeated", "path": "b.yaml", "line": 2},
            {"entity_id": "light.not_zigbee", "path": "a.yaml", "line": 3},
            {"entity_id": "light.not_zigbee", "path": "b.yaml", "line": 4},
        ]
    }
    logical_devices = [
        {
            "id": "logical-1",
            "name": "Rolluik",
            "entity_id": "cover.sdm_rolluik",
            "sources": [{"kind": "entity", "id": "cover.repeated"}],
        }
    ]
    zigbee_devices = [{"device_id": "zigbee-1", "name": "rolluik"}]

    overview_module._classify_yaml_zigbee_entity_references(
        hass, discovery, logical_devices, zigbee_devices
    )

    assert calls == ["cover.repeated", "light.not_zigbee"]
    assert len(discovery["zigbee_entity_references"]) == 2
    assert all(
        item["sdm_link_status"] == "linked_to_sdm_source"
        for item in discovery["zigbee_entity_references"]
    )
    assert discovery["zigbee_entity_reference_lookup_status"] == "complete"



def test_zigbee_registry_devices_are_indexed_once_and_ambiguous_matches_stay_unresolved(
    hass: HomeAssistant,
) -> None:
    from types import SimpleNamespace

    from custom_components.smart_device_manager.overview import (
        _get_zigbee_registry_device,
        _zigbee_registry_devices_by_ieee,
    )

    unique = SimpleNamespace(
        identifiers={("mqtt", "zigbee2mqtt_00:11:22:33:44:55:66:77")}
    )
    duplicate = SimpleNamespace(
        identifiers={("mqtt", "zigbee2mqtt_00:11:22:33:44:55:66:88")}
    )
    duplicate_other_config = SimpleNamespace(
        identifiers={("mqtt", "zigbee2mqtt_00:11:22:33:44:55:66:88")}
    )

    class DeviceCollection(dict):
        """Match Home Assistant's iterable device collection (values, not keys)."""

        def __iter__(self):
            return iter(self.values())

    class Registry:
        devices = DeviceCollection(
            {
                "unique": unique,
                "duplicate-a": duplicate,
                "duplicate-b": duplicate_other_config,
            }
        )

        def async_get_devices(self, **_kwargs):
            raise AssertionError("Indexed lookups must not query the registry repeatedly")

    registry = Registry()
    index = _zigbee_registry_devices_by_ieee(registry)

    assert _get_zigbee_registry_device(
        hass, "00:11:22:33:44:55:66:77", registry, index
    ) is unique
    assert _get_zigbee_registry_device(
        hass, "00:11:22:33:44:55:66:88", registry, index
    ) is None
    assert _get_zigbee_registry_device(
        hass, "00:11:22:33:44:55:66:99", registry, index
    ) is None



def test_zigbee_friendly_name_indexes_preserve_lookup_semantics_in_one_pass() -> None:
    from types import SimpleNamespace

    from custom_components.smart_device_manager.overview import (
        _zigbee_devices_by_friendly_name,
    )

    class CountingDevices(dict):
        iterations = 0

        def values(self):
            self.iterations += 1
            return super().values()

    first = {"friendly_name": "button", "ieee_address": "first", "type": "EndDevice"}
    duplicate = {
        "friendly_name": "button",
        "ieee_address": "duplicate",
        "type": "Router",
    }
    real = {"friendly_name": "button", "ieee_address": "real", "type": "EndDevice"}
    coordinator = {
        "friendly_name": "coordinator",
        "ieee_address": "coordinator",
        "type": "Coordinator",
    }
    devices = CountingDevices(
        first=first,
        duplicate=duplicate,
        real=real,
        coordinator=coordinator,
        other={"friendly_name": "lamp", "type": "EndDevice"},
    )

    class Zigbee:
        def __init__(self):
            self.devices = devices

        @property
        def real_devices(self):
            raise AssertionError("The derived real_devices property causes a second scan")

    devices_by_name, real_devices_by_name = _zigbee_devices_by_friendly_name(Zigbee())

    # _button_source preserves first-match lookup behavior.
    assert devices_by_name["button"] is first
    # _fallback_shares_device preserves last-match behavior among real devices.
    assert real_devices_by_name["button"] is real
    assert "coordinator" not in real_devices_by_name
    assert devices_by_name["lamp"]["friendly_name"] == "lamp"
    assert devices.iterations == 1

    # Partial adapter fixtures may expose only the derived collection.
    partial_real = {"friendly_name": "partial", "ieee_address": "partial-ieee"}
    _, partial_real_by_name = _zigbee_devices_by_friendly_name(
        SimpleNamespace(devices={}, real_devices=[partial_real])
    )
    assert partial_real_by_name == {"partial": partial_real}



def test_fallback_same_device_reuses_entity_registry_cache() -> None:
    from types import SimpleNamespace

    from custom_components.smart_device_manager.overview import (
        _fallback_shares_device,
    )

    class Registry:
        def __init__(self) -> None:
            self.calls: dict[str, int] = {}

        def async_get(self, entity_id: str):
            self.calls[entity_id] = self.calls.get(entity_id, 0) + 1
            return SimpleNamespace(device_id="physical-device")

    registry = Registry()
    cache = {}

    assert _fallback_shares_device(
        None,
        "temperature",
        {"source_primary": "sensor.primary", "source_fallback": "sensor.backup"},
        None,
        entity_registry=registry,
        entity_entries_cache=cache,
    )
    assert registry.calls == {"sensor.primary": 1, "sensor.backup": 1}

    # Repeating the same resolution in this overview request must reuse both entries.
    assert _fallback_shares_device(
        None,
        "temperature",
        {"source_primary": "sensor.primary", "source_fallback": "sensor.backup"},
        None,
        entity_registry=registry,
        entity_entries_cache=cache,
    )
    assert registry.calls == {"sensor.primary": 1, "sensor.backup": 1}


def test_registry_get_cache_reuses_hits_and_misses_within_request() -> None:
    from custom_components.smart_device_manager.overview import _registry_get_cached

    class Registry:
        def __init__(self) -> None:
            self.calls: dict[str, int] = {}

        def async_get(self, key: str) -> dict[str, str] | None:
            self.calls[key] = self.calls.get(key, 0) + 1
            return {"id": key} if key == "known" else None

    registry = Registry()
    cache = {}

    first_hit = _registry_get_cached(registry, "known", cache)
    second_hit = _registry_get_cached(registry, "known", cache)
    first_miss = _registry_get_cached(registry, "missing", cache)
    second_miss = _registry_get_cached(registry, "missing", cache)

    assert first_hit == second_hit == {"id": "known"}
    assert first_miss is second_miss is None
    assert registry.calls == {"known": 1, "missing": 1}

    # Without a request cache, callers retain the original live lookup behavior.
    _registry_get_cached(registry, "known", None)
    assert registry.calls["known"] == 2




def test_yaml_device_reference_classification_reuses_supplied_registry(
    hass: HomeAssistant, monkeypatch
) -> None:
    from custom_components.smart_device_manager import overview as overview_module

    device_id = "known-device"

    class Registry:
        def async_get(self, requested_device_id: str) -> object | None:
            return object() if requested_device_id == device_id else None

    registry = Registry()

    def unexpected_lookup(_hass):
        raise AssertionError("The overview device registry must be reused")

    monkeypatch.setattr(overview_module.dr, "async_get", unexpected_lookup)
    discovery = {
        "device_references": [{"device_id": device_id}],
        "summary": {},
    }

    overview_module._classify_yaml_device_references(hass, discovery, registry)

    assert discovery["device_references"][0]["registry_status"] == "registered"
    assert discovery["device_registry_lookup_status"] == "complete"


def test_yaml_zigbee_entity_classification_reuses_supplied_registry(
    hass: HomeAssistant, monkeypatch
) -> None:
    from types import SimpleNamespace

    from custom_components.smart_device_manager import overview as overview_module

    registry = type(
        "Registry",
        (),
        {"entities": {"cover.repeated": SimpleNamespace(device_id="zigbee-1")}},
    )()

    def unexpected_lookup(_hass):
        raise AssertionError("The overview entity registry must be reused")

    monkeypatch.setattr(overview_module.er, "async_get", unexpected_lookup)
    discovery = {
        "references": [{"entity_id": "cover.repeated", "path": "a.yaml", "line": 1}]
    }
    logical_devices = [
        {
            "id": "logical-1",
            "name": "Rolluik",
            "entity_id": "cover.sdm_rolluik",
            "sources": [{"kind": "entity", "id": "cover.repeated"}],
        }
    ]
    zigbee_devices = [{"device_id": "zigbee-1", "name": "rolluik"}]

    overview_module._classify_yaml_zigbee_entity_references(
        hass, discovery, logical_devices, zigbee_devices, registry
    )

    assert discovery["zigbee_entity_references"][0]["sdm_link_status"] == (
        "linked_to_sdm_source"
    )



def test_entity_registry_device_action_ids_link_to_exact_sdm_source():
    from types import SimpleNamespace

    from custom_components.smart_device_manager import overview as overview_module

    discovery = {
        "entity_registry_references": [{
            "entity_registry_id": "physical-entity-registry-id",
            "path": "automations.yaml",
            "field": "automation[0].actions[0].entity_id",
        }],
    }
    registry = SimpleNamespace(
        entities={
            "cover.physical": SimpleNamespace(
                id="physical-entity-registry-id",
                entity_id="cover.physical",
            ),
        }
    )
    logical_devices = [{
        "id": "logical-cover",
        "name": "Test Device 1",
        "entity_id": "cover.sdm_cover",
        "sources": [{
            "kind": "entity",
            "id": "cover.physical",
            "device_id": "physical-device-id",
            "ignored": False,
        }],
    }]

    overview_module._classify_yaml_entity_registry_sdm_links(
        discovery, logical_devices, registry
    )

    reference = discovery["entity_registry_references"][0]
    assert reference["source_entity_id"] == "cover.physical"
    assert reference["sdm_link_status"] == "linked_to_sdm_source"
    assert reference["sdm_matches"] == [{
        "logical_device_id": "logical-cover",
        "logical_name": "Test Device 1",
        "logical_entity_id": "cover.sdm_cover",
        "source_entity_id": "cover.physical",
        "source_device_id": "physical-device-id",
        "source_ignored": False,
    }]



def test_recovery_overview_keeps_legacy_partial_rollback_visible() -> None:
    from custom_components.smart_device_manager.overview import (
        _recovery_transactions_for_overview,
    )

    transactions = [
        {"id": f"tx-{index}", "status": "rolled_back"}
        for index in range(25)
    ]
    transactions.append({
        "id": "old-partial",
        "status": "rolled_back",
        "rollback_verification": {
            "success": True,
            "partial": True,
            "failed_files": [{"path": "automations.yaml", "reason": "partial"}],
        },
    })

    class Storage:
        def list_recovery_transactions(self):
            return transactions

    visible = _recovery_transactions_for_overview(Storage())
    assert len(visible) == 21
    assert visible[-1]["id"] == "old-partial"
    assert all(item["id"] != "tx-24" for item in visible)

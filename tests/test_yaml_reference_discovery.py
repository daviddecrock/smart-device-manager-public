from pathlib import Path
import hashlib

from custom_components.smart_device_manager.core.yaml_include_discovery import (
    discover_yaml_include_graph,
)
from custom_components.smart_device_manager.core.yaml_reference_discovery import (
    discover_blueprint_references,
    discover_yaml_entity_references,
)


def test_finds_only_explicit_static_entity_id_fields(tmp_path: Path) -> None:
    (tmp_path / "configuration.yaml").write_text(
        "automation:\n"
        "  - action:\n"
        "      - service: switch.turn_on\n"
        "        target:\n"
        "          entity_id: switch.kitchen\n"
        "      - service: light.turn_off\n"
        "        target:\n"
        "          entity_id:\n"
        "            - light.hall\n"
        "            - light.living_room\n"
        "      - note: 'switch.not_a_reference'\n",
        encoding="utf-8",
    )

    graph = discover_yaml_include_graph(tmp_path)
    result = discover_yaml_entity_references(tmp_path, graph)

    assert result["scan_status"] == "complete"
    assert {
        item["entity_id"] for item in result["references"]
    } == {"switch.kitchen", "light.hall", "light.living_room"}
    assert all(item["kind"] == "static" for item in result["references"])
    assert result["summary"]["static_references"] == 3


def test_reports_templates_without_evaluating_or_guessing(tmp_path: Path) -> None:
    (tmp_path / "configuration.yaml").write_text(
        "automation:\n"
        "  - action:\n"
        "      - service: switch.turn_on\n"
        "        target:\n"
        "          entity_id: \"{{ states('switch.secret_name') }}\"\n",
        encoding="utf-8",
    )

    graph = discover_yaml_include_graph(tmp_path)
    result = discover_yaml_entity_references(tmp_path, graph)

    assert result["references"] == []
    assert result["dynamic_fields"] == [
        {
            "path": "configuration.yaml",
            "line": 5,
            "field": "automation[0].action[0].target.entity_id",
            "reason": "template_not_evaluated",
            "literal_entity_id_hashes": [
                hashlib.sha256("switch.secret_name".encode("utf-8")).hexdigest()
            ],
            "kind": "entity_reference",
        }
    ]
    assert "switch.secret_name" not in str(result)


def test_secret_values_and_unreachable_files_are_not_scanned(tmp_path: Path) -> None:
    sentinel = "SDM_PRIVATE_ENTITY_SENTINEL"
    (tmp_path / "configuration.yaml").write_text(
        "password: !secret private_value\n"
        "entity_id: !secret private_value\n",
        encoding="utf-8",
    )
    (tmp_path / "secrets.yaml").write_text(
        f"private_value: {sentinel}\n", encoding="utf-8"
    )
    (tmp_path / "orphan.yaml").write_text(
        "entity_id: switch.orphan\n", encoding="utf-8"
    )

    graph = discover_yaml_include_graph(tmp_path)
    result = discover_yaml_entity_references(tmp_path, graph)

    assert result["references"] == []
    assert result["dynamic_fields"] == []
    assert sentinel not in str(result)
    assert "switch.orphan" not in str(result)


def test_malformed_reachable_yaml_is_reported_without_source_text(tmp_path: Path) -> None:
    sentinel = "SDM_MALFORMED_PRIVATE_SENTINEL"
    (tmp_path / "configuration.yaml").write_text(
        f"entity_id: [\n  {sentinel}\n", encoding="utf-8"
    )

    graph = discover_yaml_include_graph(tmp_path)
    result = discover_yaml_entity_references(tmp_path, graph)

    assert result["scan_status"] == "partial"
    assert result["references"] == []
    assert result["errors"] == [
        {
            "path": "configuration.yaml",
            "reason": "yaml_parse_error",
            "line": 3,
        }
    ]
    assert sentinel not in str(result)


def test_finds_group_members_but_ignores_unrelated_entities_fields(
    tmp_path: Path,
) -> None:
    (tmp_path / "configuration.yaml").write_text(
        "group:\n"
        "  downstairs:\n"
        "    entities:\n"
        "      - light.kitchen\n"
        "      - switch.hall\n"
        "unrelated:\n"
        "  entities:\n"
        "    - light.must_not_match\n",
        encoding="utf-8",
    )

    graph = discover_yaml_include_graph(tmp_path)
    result = discover_yaml_entity_references(tmp_path, graph)

    assert result["scan_status"] == "complete"
    assert result["references"] == [
        {
            "entity_id": "light.kitchen",
            "path": "configuration.yaml",
            "line": 4,
            "field": "group.downstairs.entities[0]",
            "kind": "group_member",
        },
        {
            "entity_id": "switch.hall",
            "path": "configuration.yaml",
            "line": 5,
            "field": "group.downstairs.entities[1]",
            "kind": "group_member",
        },
    ]


def test_reports_dynamic_group_members_without_evaluating_templates(
    tmp_path: Path,
) -> None:
    (tmp_path / "configuration.yaml").write_text(
        "group:\n"
        "  dynamic_group:\n"
        "    entities:\n"
        "      - \"{{ states('light.private_name') }}\"\n",
        encoding="utf-8",
    )

    graph = discover_yaml_include_graph(tmp_path)
    result = discover_yaml_entity_references(tmp_path, graph)

    assert result["references"] == []
    assert result["dynamic_fields"] == [
        {
            "path": "configuration.yaml",
            "line": 4,
            "field": "group.dynamic_group.entities[0]",
            "reason": "template_not_evaluated",
            "literal_entity_id_hashes": [
                hashlib.sha256("light.private_name".encode("utf-8")).hexdigest()
            ],
            "kind": "group_member",
        }
    ]
    assert "light.private_name" not in str(result)


def test_finds_device_ids_separately_from_entity_references(tmp_path: Path) -> None:
    device_one = "12345678-1234-5678-1234-567812345678"
    device_two = "87654321-4321-8765-4321-876543218765"
    source = (
        "automation:\n"
        "  - trigger:\n"
        "      - platform: device\n"
        "        device_id: " + device_one + "\n"
        "    action:\n"
        "      - service: light.turn_on\n"
        "        target:\n"
        "          device_id:\n"
        "            - " + device_two + "\n"
        "            - not-a-device-id\n"
        "      - note: " + device_one + "\n"
    )
    (tmp_path / "configuration.yaml").write_text(source, encoding="utf-8")

    graph = discover_yaml_include_graph(tmp_path)
    result = discover_yaml_entity_references(tmp_path, graph)

    assert result["references"] == []
    assert result["device_references"] == [
        {
            "device_id": device_one,
            "path": "configuration.yaml",
            "line": 4,
            "field": "automation[0].trigger[0].device_id",
            "start_index": source.index(device_one),
            "end_index": source.index(device_one) + len(device_one),
            "style": None,
            "tag": "tag:yaml.org,2002:str",
            "kind": "device_reference",
        },
        {
            "device_id": device_two,
            "path": "configuration.yaml",
            "line": 9,
            "field": "automation[0].action[0].target.device_id[0]",
            "start_index": source.index(device_two),
            "end_index": source.index(device_two) + len(device_two),
            "style": None,
            "tag": "tag:yaml.org,2002:str",
            "kind": "device_reference",
        },
    ]
    assert result["summary"]["device_references"] == 2
    assert result["device_references_classification"] == (
        "device_registry_ids_not_entity_references_or_runtime_confirmed"
    )


def test_finds_device_action_target_list_in_modern_automation_yaml(
    tmp_path: Path,
) -> None:
    device_one = "68a35220dbddc6da2e633ca2c4ffb74e"
    device_two = "f0eec2bf9f0272e10f27e0dd16e45d9f"
    source = (
        "- id: '1796308198275'\n"
        "  alias: test sdm delete\n"
        "  description: ''\n"
        "  triggers:\n"
        "  - trigger: event\n"
        "    event_type: ''\n"
        "  conditions: []\n"
        "  actions:\n"
        "  - action: cover.set_cover_position\n"
        "    metadata: {}\n"
        "    target:\n"
        "      device_id:\n"
        "      - " + device_one + "\n"
        "      - " + device_two + "\n"
        "    data:\n"
        "      position: 60\n"
        "  mode: single\n"
    )
    (tmp_path / "configuration.yaml").write_text(
        "automation: !include automations.yaml\n", encoding="utf-8"
    )
    (tmp_path / "automations.yaml").write_text(source, encoding="utf-8")

    result = discover_yaml_entity_references(
        tmp_path, discover_yaml_include_graph(tmp_path)
    )

    references = result["device_references"]
    assert [item["device_id"] for item in references] == [device_one, device_two]
    assert [item["field"] for item in references] == [
        "[0].actions[0].target.device_id[0]",
        "[0].actions[0].target.device_id[1]",
    ]
    assert [item["line"] for item in references] == [13, 14]
    assert all(item["path"] == "automations.yaml" for item in references)
    assert all(item["kind"] == "device_reference" for item in references)


def test_finds_entity_registry_ids_in_device_action_entity_fields(tmp_path: Path) -> None:
    registry_entity_id = "12345678-1234-5678-1234-567812345678"
    physical_device_id = "87654321-4321-8765-4321-876543218765"
    source = (
        "automation:\n"
        "  - actions:\n"
        "      - device_id: " + physical_device_id + "\n"
        "        domain: cover\n"
        "        entity_id: " + registry_entity_id + "\n"
        "        type: open\n"
    )
    (tmp_path / "configuration.yaml").write_text(source, encoding="utf-8")

    result = discover_yaml_entity_references(
        tmp_path, discover_yaml_include_graph(tmp_path)
    )

    assert result["entity_registry_references"] == [{
        "entity_registry_id": registry_entity_id,
        "path": "configuration.yaml",
        "line": 5,
        "field": "automation[0].actions[0].entity_id",
        "start_index": source.index(registry_entity_id),
        "end_index": source.index(registry_entity_id) + len(registry_entity_id),
        "style": None,
        "tag": "tag:yaml.org,2002:str",
        "kind": "entity_registry_reference",
    }]
    assert result["summary"]["entity_registry_references"] == 1
    assert result["references"] == []


def test_reports_dynamic_device_ids_without_evaluating_templates(tmp_path: Path) -> None:
    (tmp_path / "configuration.yaml").write_text(
        "automation:\n"
        "  - trigger:\n"
        "      - platform: device\n"
        "        device_id: \"{{ states('sensor.private_value') }}\"\n",
        encoding="utf-8",
    )

    graph = discover_yaml_include_graph(tmp_path)
    result = discover_yaml_entity_references(tmp_path, graph)

    assert result["device_references"] == []
    assert result["dynamic_fields"] == [
        {
            "path": "configuration.yaml",
            "line": 4,
            "field": "automation[0].trigger[0].device_id",
            "reason": "template_not_evaluated",
            "kind": "device_reference",
        }
    ]
    assert "sensor.private_value" not in str(result)



def test_inventories_template_fields_without_exposing_template_contents(
    tmp_path: Path,
) -> None:
    (tmp_path / "configuration.yaml").write_text(
        "template:\n"
        "  - sensor:\n"
        "      - name: Calculated value\n"
        "        state: \"{{ states('sensor.private_temperature') }}\"\n"
        "automation:\n"
        "  - condition:\n"
        "      - condition: template\n"
        "        value_template: \"{{ is_state('binary_sensor.private_contact', 'on') }}\"\n",
        encoding="utf-8",
    )

    graph = discover_yaml_include_graph(tmp_path)
    result = discover_yaml_entity_references(tmp_path, graph)

    assert result["template_fields"] == [
        {
            "path": "configuration.yaml",
            "line": 4,
            "field": "template[0].sensor[0].state",
            "reason": "template_not_evaluated",
        },
        {
            "path": "configuration.yaml",
            "line": 8,
            "field": "automation[0].condition[0].value_template",
            "reason": "template_not_evaluated",
        },
    ]
    assert result["summary"]["template_fields"] == 2
    assert "sensor.private_temperature" not in str(result)
    assert "binary_sensor.private_contact" not in str(result)



def test_yaml_compose_recursion_failure_discards_partial_results_and_continues(
    tmp_path: Path, monkeypatch
) -> None:
    import yaml
    from custom_components.smart_device_manager.core import yaml_reference_discovery as module

    (tmp_path / "deep.yaml").write_text("placeholder: true\n", encoding="utf-8")
    (tmp_path / "later.yaml").write_text(
        "entity_id: light.after_deep_file\n", encoding="utf-8"
    )
    original_compose = yaml.compose

    def compose_with_recursion_error(stream, Loader=None):
        if stream == "placeholder: true\n":
            raise RecursionError
        return original_compose(stream, Loader=Loader)

    monkeypatch.setattr(module.yaml, "compose", compose_with_recursion_error)
    result = module.discover_yaml_entity_references(
        tmp_path,
        {
            "reachable_files": [{"path": "deep.yaml"}, {"path": "later.yaml"}],
            "scan_status": "complete",
        },
    )

    assert result["scan_status"] == "partial"
    assert result["references"] == [
        {
            "entity_id": "light.after_deep_file",
            "path": "later.yaml",
            "line": 1,
            "field": "entity_id",
            "kind": "static",
        }
    ]
    assert result["errors"] == [
        {"path": "deep.yaml", "reason": "yaml_nesting_limit_exceeded"}
    ]


def test_recursive_yaml_alias_is_cycle_safe_and_keeps_alias_paths(tmp_path: Path) -> None:
    (tmp_path / "configuration.yaml").write_text(
        "entity_id: switch.root\n"
        "loop: &loop\n"
        "  entity_id: light.alias\n"
        "  self: *loop\n",
        encoding="utf-8",
    )

    result = discover_yaml_entity_references(
        tmp_path, discover_yaml_include_graph(tmp_path)
    )

    assert result["scan_status"] == "complete"
    assert {
        (item["entity_id"], item["field"])
        for item in result["references"]
    } == {
        ("switch.root", "entity_id"),
        ("light.alias", "loop.entity_id"),
    }


def test_yaml_node_limit_discards_file_results_and_continues(
    tmp_path: Path, monkeypatch
) -> None:
    from custom_components.smart_device_manager.core import yaml_reference_discovery as module

    (tmp_path / "large.yaml").write_text(
        "entity_id: switch.partial\n"
        "one: 1\n"
        "two: 2\n"
        "three: 3\n",
        encoding="utf-8",
    )
    (tmp_path / "later.yaml").write_text(
        "entity_id: light.after_limit\n", encoding="utf-8"
    )
    monkeypatch.setattr(module, "_MAX_YAML_NODES_PER_FILE", 5)

    result = module.discover_yaml_entity_references(
        tmp_path,
        {
            "reachable_files": [{"path": "large.yaml"}, {"path": "later.yaml"}],
            "scan_status": "complete",
        },
    )

    assert result["scan_status"] == "partial"
    assert result["references"] == [
        {
            "entity_id": "light.after_limit",
            "path": "later.yaml",
            "line": 1,
            "field": "entity_id",
            "kind": "static",
        }
    ]
    assert result["errors"] == [
        {"path": "large.yaml", "reason": "yaml_complexity_limit_exceeded"}
    ]


def test_alias_expansion_traversal_limit_is_bounded(tmp_path: Path, monkeypatch) -> None:
    from custom_components.smart_device_manager.core import yaml_reference_discovery as module

    (tmp_path / "aliases.yaml").write_text(
        "base: &base\n"
        "  entity_id: light.shared\n"
        "copies:\n"
        "  - *base\n"
        "  - *base\n"
        "  - *base\n"
        "  - *base\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(module, "_MAX_YAML_NODES_PER_FILE", 8)

    result = module.discover_yaml_entity_references(
        tmp_path,
        {
            "reachable_files": [{"path": "aliases.yaml"}],
            "scan_status": "complete",
        },
    )

    assert result["scan_status"] == "partial"
    assert result["references"] == []
    assert result["errors"] == [
        {"path": "aliases.yaml", "reason": "yaml_complexity_limit_exceeded"}
    ]


def test_reference_reader_rejects_hardlinked_file(tmp_path: Path) -> None:
    import os

    source = tmp_path / "configuration.yaml"
    source.write_text("entity_id: switch.private\n", encoding="utf-8")
    linked = tmp_path / "linked.yaml"
    try:
        os.link(source, linked)
    except OSError as err:
        import pytest
        pytest.skip(f"hard links unavailable: {type(err).__name__}")

    graph = {
        "reachable_files": [
            {"path": "configuration.yaml"},
            {"path": "linked.yaml"},
        ],
        "scan_status": "complete",
    }
    result = discover_yaml_entity_references(tmp_path, graph)

    assert result["references"] == []
    assert result["scan_status"] == "partial"
    assert result["errors"] == [
        {"path": "configuration.yaml", "reason": "include_file_hardlink_excluded"},
        {"path": "linked.yaml", "reason": "include_file_hardlink_excluded"},
    ]


def test_reference_reader_rejects_symlink_replaced_before_open(
    tmp_path: Path, monkeypatch
) -> None:
    import os

    source = tmp_path / "configuration.yaml"
    source.write_text("entity_id: switch.safe\n", encoding="utf-8")
    outside = tmp_path.parent / f"{tmp_path.name}-outside.yaml"
    outside.write_text("entity_id: switch.private\n", encoding="utf-8")
    real_open = os.open
    replaced = False

    def replace_before_open(path, flags, *args, **kwargs):
        nonlocal replaced
        if Path(path) == source and not replaced:
            source.unlink()
            source.symlink_to(outside)
            replaced = True
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", replace_before_open)
    try:
        result = discover_yaml_entity_references(
            tmp_path,
            {
                "reachable_files": [{"path": "configuration.yaml"}],
                "scan_status": "complete",
            },
        )
    finally:
        source.unlink(missing_ok=True)
        outside.unlink(missing_ok=True)

    assert replaced is True
    assert result["references"] == []
    assert result["scan_status"] == "partial"
    assert result["errors"] == [
        {"path": "configuration.yaml", "reason": "yaml_file_read_error"}
    ]


def test_reference_reader_enforces_actual_bytes_read_budget(tmp_path: Path) -> None:
    source = tmp_path / "configuration.yaml"
    source.write_text("x" * (2 * 1024 * 1024 + 1), encoding="utf-8")
    result = discover_yaml_entity_references(
        tmp_path,
        {
            "reachable_files": [{"path": "configuration.yaml"}],
            "scan_status": "complete",
        },
    )

    assert result["references"] == []
    assert result["scan_status"] == "partial"
    assert result["errors"] == [
        {"path": "configuration.yaml", "reason": "maximum_file_size_exceeded"}
    ]
    assert result["summary"]["total_bytes_read"] == 0


def test_reference_reader_does_not_accept_file_changed_during_read(
    tmp_path: Path, monkeypatch
) -> None:
    import os

    from custom_components.smart_device_manager.core import yaml_reference_discovery as module

    source = tmp_path / "configuration.yaml"
    source.write_text("entity_id: switch.safe\n", encoding="utf-8")
    real_read = os.read
    changed = False

    def mutate_after_read(fd: int, size: int) -> bytes:
        nonlocal changed
        data = real_read(fd, size)
        if data and not changed:
            changed = True
            source.write_text("entity_id: switch.replaced\n", encoding="utf-8")
        return data

    monkeypatch.setattr(module.os, "read", mutate_after_read)
    result = discover_yaml_entity_references(
        tmp_path,
        {
            "reachable_files": [{"path": "configuration.yaml"}],
            "scan_status": "complete",
        },
    )

    assert changed is True
    assert result["references"] == []
    assert result["scan_status"] == "partial"
    assert result["errors"] == [
        {"path": "configuration.yaml", "reason": "yaml_file_changed_during_read"}
    ]
    assert result["summary"]["total_bytes_read"] == 0


def test_records_exact_scalar_spans_for_future_safe_replacement(tmp_path: Path) -> None:
    source = (
        "automation:\n"
        "  - action:\n"
        "      - service: light.turn_on\n"
        '        target: {entity_id: "light.old_lamp"}\n'
    )
    (tmp_path / "configuration.yaml").write_text(source, encoding="utf-8")

    graph = discover_yaml_include_graph(tmp_path)
    result = discover_yaml_entity_references(tmp_path, graph)

    assert len(result["source_spans"]) == 1
    span = result["source_spans"][0]
    assert source[span["start_index"]:span["end_index"]] == '"light.old_lamp"'
    assert span["entity_id"] == "light.old_lamp"
    assert span["path"] == "configuration.yaml"
    assert span["line"] == 4
    assert span["style"] == '"'



def test_reuses_include_graph_yaml_snapshot_without_reading_file_twice(
    tmp_path: Path, monkeypatch
) -> None:
    import custom_components.smart_device_manager.core.yaml_reference_discovery as refs

    config = tmp_path / "configuration.yaml"
    config.write_text("entity_id: light.first_lamp\n", encoding="utf-8")

    graph = discover_yaml_include_graph(tmp_path, retain_parsed_documents=True)
    assert "configuration.yaml" in graph["_parsed_documents"]

    def unexpected_read(*_args, **_kwargs):
        raise AssertionError("YAML file should be reused from the include graph")

    monkeypatch.setattr(refs, "_read_yaml_file_safely", unexpected_read)
    result = refs.discover_yaml_entity_references(tmp_path, graph)

    assert [item["entity_id"] for item in result["references"]] == [
        "light.first_lamp"
    ]
    assert result["summary"]["total_bytes_read"] == len(
        "entity_id: light.first_lamp\n".encode("utf-8")
    )


def test_changed_yaml_reference_is_visible_on_next_discovery(
    tmp_path: Path,
) -> None:
    config = tmp_path / "configuration.yaml"
    config.write_text("entity_id: light.before_edit\n", encoding="utf-8")

    first_graph = discover_yaml_include_graph(tmp_path)
    first = discover_yaml_entity_references(tmp_path, first_graph)
    assert [item["entity_id"] for item in first["references"]] == [
        "light.before_edit"
    ]

    config.write_text("entity_id: light.after_edit\n", encoding="utf-8")
    second_graph = discover_yaml_include_graph(tmp_path)
    second = discover_yaml_entity_references(tmp_path, second_graph)

    assert [item["entity_id"] for item in second["references"]] == [
        "light.after_edit"
    ]
    assert "light.before_edit" not in str(second)



def test_blueprint_scan_reuses_active_yaml_snapshot(
    tmp_path: Path, monkeypatch
) -> None:
    import custom_components.smart_device_manager.core.yaml_reference_discovery as refs

    blueprint = tmp_path / "blueprints" / "automation" / "test.yaml"
    blueprint.parent.mkdir(parents=True)
    blueprint.write_text("entity_id: light.blueprint_lamp\n", encoding="utf-8")
    (tmp_path / "configuration.yaml").write_text(
        "blueprint_file: !include blueprints/automation/test.yaml\n",
        encoding="utf-8",
    )

    graph = discover_yaml_include_graph(tmp_path, retain_parsed_documents=True)
    directory_scan = {
        "files": [{"path": "blueprints/automation/test.yaml"}],
        "scan_status": "complete",
    }

    def unexpected_read(*_args, **_kwargs):
        raise AssertionError("active blueprint should reuse the include-graph AST")

    monkeypatch.setattr(refs, "_read_yaml_file_safely", unexpected_read)
    result = discover_blueprint_references(tmp_path, directory_scan, graph)

    assert [item["entity_id"] for item in result["references"]] == [
        "light.blueprint_lamp"
    ]


def test_blueprint_yaml_edit_is_visible_on_next_discovery(tmp_path: Path) -> None:
    blueprint = tmp_path / "blueprints" / "automation" / "test.yaml"
    blueprint.parent.mkdir(parents=True)
    blueprint.write_text("entity_id: light.old_blueprint_lamp\n", encoding="utf-8")
    directory_scan = {
        "files": [{"path": "blueprints/automation/test.yaml"}],
        "scan_status": "complete",
    }

    first = discover_blueprint_references(tmp_path, directory_scan)
    assert [item["entity_id"] for item in first["references"]] == [
        "light.old_blueprint_lamp"
    ]

    blueprint.write_text("entity_id: light.new_blueprint_lamp\n", encoding="utf-8")
    second = discover_blueprint_references(tmp_path, directory_scan)

    assert [item["entity_id"] for item in second["references"]] == [
        "light.new_blueprint_lamp"
    ]

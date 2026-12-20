"""Regressietests voor de veilige migratie-API."""

import hashlib

import pytest

from custom_components.smart_device_manager import api
from custom_components.smart_device_manager import api_yaml_migration as yaml_api
from custom_components.smart_device_manager import api_replacement as replacement_api


def test_preexisting_reference_scan_batches_paths_and_keeps_safe_file_checks(
    tmp_path, monkeypatch
):
    first = tmp_path / "first.yaml"
    second = tmp_path / "second.yaml"
    first.write_text("entity_id: light.first\n", encoding="utf-8")
    second.write_text("entity_id: light.second\n", encoding="utf-8")
    monkeypatch.setattr(
        yaml_api,
        "_preexisting_sdm_reference_manifest",
        lambda _text, references: references,
    )

    count, complete = yaml_api._scan_preexisting_sdm_references(
        str(tmp_path),
        {
            "first.yaml": [{"id": "first"}],
            "second.yaml": [{"id": "second"}, {"id": "third"}],
        },
    )

    assert count == 3
    assert complete is True

    count, complete = yaml_api._scan_preexisting_sdm_references(
        str(tmp_path),
        {"missing.yaml": [{"id": "missing"}]},
    )

    assert count == 0
    assert complete is False


def test_only_per_device_migration_execution_is_registered(hass, monkeypatch) -> None:
    """The legacy global apply route must not bypass device-level transactions."""
    registered: list[str] = []
    monkeypatch.setattr(
        api.websocket_api,
        "async_register_command",
        lambda _hass, command: registered.append(command.__name__),
    )

    api.async_register_api(hass)

    assert "ws_replacement_preview" in registered
    assert "ws_replacement_apply" in registered
    assert "ws_replacement_rollback" in registered
    assert "ws_yaml_migration_apply_device" in registered
    assert "ws_yaml_migration_create_partial_device" in registered
    assert "ws_manual_reference_ignore" in registered
    assert registered.count("ws_recovery_delete") == 1
    assert "ws_yaml_migration_apply" not in registered
    assert "ws_yaml_migration_rollback_source_status" in registered



async def test_partial_migration_creates_one_child_parent_and_reuses_it_for_more_sources(
    hass, monkeypatch
):
    """Separate source partitions share one child parent but retain distinct capabilities."""
    import asyncio
    from types import MappingProxyType, SimpleNamespace

    from homeassistant.config_entries import ConfigEntryState, ConfigSubentry

    from custom_components.smart_device_manager.const import (
        CONF_LOGICAL_DEVICE_ORIGIN_ID,
        CONF_LOGICAL_DEVICE_ORIGIN_SOURCE_ID,
        CONF_LOGICAL_DEVICE_PARENT_ID,
        CONF_LOGICAL_TYPE,
        CONF_PARTIAL_MIGRATION_DEVICE,
        CONF_SOURCE_FALLBACK,
        CONF_SOURCE_PRIMARY,
        SUBENTRY_LOGICAL_DEVICE,
    )

    origin_root = ConfigSubentry(
        data=MappingProxyType({"name": "Test Covers"}),
        subentry_id="origin-root",
        subentry_type=SUBENTRY_LOGICAL_DEVICE,
        title="Test Covers",
        unique_id=None,
    )
    first_source = ConfigSubentry(
        data=MappingProxyType({
            "name": "Test Cover 1",
            CONF_LOGICAL_TYPE: "cover",
            CONF_SOURCE_PRIMARY: "cover.physical_1",
            CONF_SOURCE_FALLBACK: "cover.backup",
            CONF_LOGICAL_DEVICE_PARENT_ID: "origin-root",
        }),
        subentry_id="origin-source-1",
        subentry_type=SUBENTRY_LOGICAL_DEVICE,
        title="Test Cover 1",
        unique_id=None,
    )
    second_source = ConfigSubentry(
        data=MappingProxyType({
            "name": "Test Cover 2",
            CONF_LOGICAL_TYPE: "cover",
            CONF_SOURCE_PRIMARY: "cover.physical_2",
            CONF_LOGICAL_DEVICE_PARENT_ID: "origin-root",
        }),
        subentry_id="origin-source-2",
        subentry_type=SUBENTRY_LOGICAL_DEVICE,
        title="Test Cover 2",
        unique_id=None,
    )
    entry = SimpleNamespace(
        state=ConfigEntryState.LOADED,
        subentries={
            origin_root.subentry_id: origin_root,
            first_source.subentry_id: first_source,
            second_source.subentry_id: second_source,
        },
        runtime_data=SimpleNamespace(
            storage=SimpleNamespace(migration_lock=asyncio.Lock())
        ),
    )
    monkeypatch.setattr(
        hass.config_entries,
        "async_entries",
        lambda domain=None: [entry] if domain else [],
    )

    def add_subentry(config_entry, subentry):
        config_entry.subentries[subentry.subentry_id] = subentry
        return True

    monkeypatch.setattr(hass.config_entries, "async_add_subentry", add_subentry)
    monkeypatch.setattr(
        hass.config_entries,
        "async_update_subentry",
        lambda _entry, subentry, *, data: (
            object.__setattr__(subentry, "data", MappingProxyType(data)) or True
        ),
    )
    responses = []
    connection = SimpleNamespace(
        user=SimpleNamespace(is_admin=True),
        send_result=lambda _message_id, result: responses.append(result),
        send_error=lambda *args: pytest.fail(f"Unexpected WebSocket error: {args}"),
    )

    yaml_api.ws_yaml_migration_create_partial_device(
        hass, connection, {"id": 1, "logical_id": first_source.subentry_id}
    )
    await hass.async_block_till_done()
    first_result = responses[-1]
    child_root_id = first_result["child_logical_id"]
    first_child_id = first_result["capability_logical_id"]
    first_child = entry.subentries[first_child_id]

    assert first_result["success"] is True
    assert first_result["created"] is True
    assert child_root_id == first_child_id
    assert first_child.data[CONF_PARTIAL_MIGRATION_DEVICE] is True
    assert first_child.data[CONF_LOGICAL_DEVICE_ORIGIN_ID] == "origin-root"
    assert first_child.data[CONF_LOGICAL_DEVICE_ORIGIN_SOURCE_ID] == "origin-source-1"
    assert CONF_SOURCE_FALLBACK not in first_child.data
    assert CONF_LOGICAL_DEVICE_PARENT_ID not in first_child.data

    yaml_api.ws_yaml_migration_create_partial_device(
        hass, connection, {"id": 2, "logical_id": second_source.subentry_id}
    )
    await hass.async_block_till_done()
    second_result = responses[-1]
    second_child = entry.subentries[second_result["capability_logical_id"]]

    assert second_result["created"] is True
    assert second_result["child_logical_id"] == child_root_id
    assert second_result["capability_logical_id"] != first_child_id
    assert second_child.data[CONF_LOGICAL_DEVICE_PARENT_ID] == child_root_id
    assert second_child.data[CONF_LOGICAL_DEVICE_ORIGIN_ID] == "origin-root"
    assert second_child.data[CONF_LOGICAL_DEVICE_ORIGIN_SOURCE_ID] == "origin-source-2"

    manual_child_source = ConfigSubentry(
        data=MappingProxyType({
            "name": "Test Temperature Sensor",
            CONF_LOGICAL_TYPE: "sensor",
            CONF_SOURCE_PRIMARY: "sensor.physical_temperature",
            CONF_LOGICAL_DEVICE_PARENT_ID: child_root_id,
        }),
        subentry_id="manual-child-source",
        subentry_type=SUBENTRY_LOGICAL_DEVICE,
        title="Test Temperature Sensor",
        unique_id=None,
    )
    entry.subentries[manual_child_source.subentry_id] = manual_child_source
    before_manual_count = len(entry.subentries)
    yaml_api.ws_yaml_migration_create_partial_device(
        hass, connection, {"id": 3, "logical_id": manual_child_source.subentry_id}
    )
    await hass.async_block_till_done()
    manual_result = responses[-1]

    assert manual_result["created"] is False
    assert manual_result["child_logical_id"] == child_root_id
    assert manual_result["capability_logical_id"] == manual_child_source.subentry_id
    assert manual_child_source.data[CONF_PARTIAL_MIGRATION_DEVICE] is True
    assert manual_child_source.data[CONF_LOGICAL_DEVICE_ORIGIN_ID] == "origin-root"
    assert len(entry.subentries) == before_manual_count

    before_count = len(entry.subentries)
    yaml_api.ws_yaml_migration_create_partial_device(
        hass, connection, {"id": 4, "logical_id": first_source.subentry_id}
    )
    await hass.async_block_till_done()
    reused_result = responses[-1]

    assert reused_result["created"] is False
    assert reused_result["child_logical_id"] == child_root_id
    assert reused_result["capability_logical_id"] == first_child_id
    assert len(entry.subentries) == before_count


async def test_device_action_reference_is_included_in_full_migration_plan(
    hass, monkeypatch
):
    from types import SimpleNamespace

    from custom_components.smart_device_manager import api_yaml_migration as yaml_api
    from custom_components.smart_device_manager.const import DOMAIN

    async def fake_dashboard_preflight(*_args, **_kwargs):
        return {
            "scan_status": "complete",
            "scan_issues": [],
            "items": [],
            "ready": 0,
            "blocked": 0,
            "changes": [],
        }

    monkeypatch.setattr(
        yaml_api,
        "_device_yaml_migration_plan",
        lambda *_args, **_kwargs: {
            "status": "ready_for_review",
            "ready": 0,
            "blocked": 0,
            "total": 0,
            "items": [],
            "scan_complete": True,
            "unresolved_dynamic_references": 0,
            "scan_errors": 0,
        },
    )
    monkeypatch.setattr(
        yaml_api,
        "async_prepare_dashboard_storage_changes",
        fake_dashboard_preflight,
    )
    monkeypatch.setattr(
        yaml_api.er,
        "async_get",
        lambda _hass: SimpleNamespace(
            async_get=lambda entity_id: SimpleNamespace(
                platform=DOMAIN,
                device_id="sdm-device-registry-id",
                id="sdm-entity-registry-id",
            )
            if entity_id == "cover.sdm_cover"
            else None
        ),
    )
    overview = {
        "logical_devices": [{
            "id": "logical-cover",
            "parent_id": "logical-cover",
            "name": "Test Device 1",
            "entity_id": "cover.sdm_cover",
            "sources": [{
                "kind": "entity",
                "id": "cover.physical",
                "device_id": "physical-device-id",
                "ignored": False,
            }],
        }, {
            "id": "logical-cover-2",
            "parent_id": "logical-cover-2",
            "name": "Test Device 2",
            "entity_id": "cover.sdm_cover_2",
            "sources": [{
                "kind": "entity",
                "id": "cover.physical_2",
                "device_id": "physical-device-id-2",
                "ignored": False,
            }],
        }],
        "configuration_discovery": {
            "yaml_entity_references": {
                "device_references": [{
                    "device_id": "physical-device-id",
                    "path": "automations.yaml",
                    "line": 12,
                    "field": "[0].actions[0].target.device_id[0]",
                    "start_index": 100,
                    "end_index": 118,
                    "style": None,
                    "tag": "tag:yaml.org,2002:str",
                }, {
                    "device_id": "physical-device-id-2",
                    "path": "automations.yaml",
                    "line": 13,
                    "field": "[0].actions[0].target.device_id[1]",
                    "start_index": 120,
                    "end_index": 138,
                    "style": None,
                    "tag": "tag:yaml.org,2002:str",
                }],
                "entity_registry_references": [{
                    "entity_registry_id": "physical-entity-registry-id",
                    "source_entity_id": "cover.physical",
                    "path": "automations.yaml",
                    "line": 13,
                    "field": "automation[0].actions[0].entity_id",
                    "start_index": 120,
                    "end_index": 147,
                    "style": None,
                    "tag": "tag:yaml.org,2002:str",
                    "sdm_matches": [{
                        "logical_device_id": "logical-cover",
                        "source_device_id": "physical-device-id",
                    }],
                }],
            },
        },
        "dashboard_entity_references": {},
        "ui_group_helpers": {
            "scan_status": "complete",
            "items": [],
            "excluded_config_entry_ids": [],
        },
    }

    plan, changes = await yaml_api._async_device_migration_plan(
        hass, overview, "logical-cover"
    )

    assert changes == []
    assert plan["legacy_device_references_pending"] == 0
    assert plan["legacy_device_references"] == []
    assert plan["ready"] == 2
    assert plan["blocked"] == 0
    assert plan["status"] == "ready_for_review"
    assert {item["reference_type"] for item in plan["items"]} == {
        "device_id", "entity_registry_id",
    }
    assert {
        item["reference_type"]: item["target_entity_id"]
        for item in plan["items"]
    } == {
        "device_id": "sdm-device-registry-id",
        "entity_registry_id": "sdm-entity-registry-id",
    }


def test_device_id_action_reference_maps_to_registered_sdm_device(hass, monkeypatch):
    from types import SimpleNamespace

    from custom_components.smart_device_manager import api_yaml_migration as yaml_api
    from custom_components.smart_device_manager.const import DOMAIN

    registry = SimpleNamespace(
        async_get=lambda entity_id: SimpleNamespace(
            platform=DOMAIN,
            device_id="sdm-device-registry-id",
            id="sdm-entity-registry-id",
        )
        if entity_id == "cover.sdm_cover"
        else None
    )
    monkeypatch.setattr(yaml_api.er, "async_get", lambda _hass: registry)

    references = [
        {
            "device_id": "physical-device-id",
            "path": "automations.yaml",
            "line": 12,
            "field": "automation[0].actions[0].device_id",
            "start_index": 100,
            "end_index": 118,
            "style": None,
            "tag": "tag:yaml.org,2002:str",
            "sdm_matches": [{"logical_device_id": "logical-cover"}],
        },
        {
            "device_id": "physical-device-id",
            "path": "automations.yaml",
            "line": 3,
            "field": "automation[0].triggers[0].device_id",
            "start_index": 20,
            "end_index": 38,
            "style": None,
            "tag": "tag:yaml.org,2002:str",
            "sdm_matches": [{"logical_device_id": "logical-cover"}],
        },
        {
            "device_id": "physical-device-id",
            "path": "scripts.yaml",
            "line": 4,
            "field": "script.test.sequence[0].device_id",
            "start_index": 50,
            "end_index": 68,
            "style": None,
            "tag": "tag:yaml.org,2002:str",
            "sdm_matches": [{"logical_device_id": "logical-cover"}],
        },
    ]

    items, remaining, pending, preexisting = yaml_api._device_id_migration_items(
        hass,
        references,
        [{
            "id": "logical-cover",
            "name": "Test Cover 1",
            "entity_id": "cover.sdm_cover",
        }],
        {"logical-cover"},
        "physical-device-id",
        entity_registry_references=[{
            "entity_registry_id": "physical-entity-registry-id",
            "source_entity_id": "cover.physical",
            "path": "automations.yaml",
            "line": 13,
            "field": "automation[0].actions[0].entity_id",
            "start_index": 120,
            "end_index": 147,
            "style": None,
            "tag": "tag:yaml.org,2002:str",
            "sdm_matches": [{
                "logical_device_id": "logical-cover",
                "source_device_id": "physical-device-id",
            }],
        }],
    )

    assert len(items) == 2
    device_item = next(item for item in items if item["reference_type"] == "device_id")
    entity_item = next(
        item for item in items if item["reference_type"] == "entity_registry_id"
    )
    assert device_item["entity_id"] == "physical-device-id"
    assert device_item["target_entity_id"] == "sdm-device-registry-id"
    assert device_item["replacement"] == "sdm-device-registry-id"
    assert entity_item["entity_id"] == "physical-entity-registry-id"
    assert entity_item["target_entity_id"] == "sdm-entity-registry-id"
    assert entity_item["replacement"] == "sdm-entity-registry-id"
    assert [item["field"] for item in remaining] == [
        "automation[0].triggers[0].device_id",
        "script.test.sequence[0].device_id",
    ]
    assert all(
        item["migration_reason"] == "device_reference_not_action"
        for item in remaining
    )
    assert pending == 2
    assert preexisting == []


def test_device_id_action_reference_blocks_ambiguous_sdm_device_targets(
    hass, monkeypatch
):
    from types import SimpleNamespace

    from custom_components.smart_device_manager import api_yaml_migration as yaml_api
    from custom_components.smart_device_manager.const import DOMAIN

    device_ids = {
        "cover.sdm_one": "sdm-device-one",
        "cover.sdm_two": "sdm-device-two",
    }
    registry = SimpleNamespace(
        async_get=lambda entity_id: (
            SimpleNamespace(platform=DOMAIN, device_id=device_ids[entity_id])
            if entity_id in device_ids else None
        )
    )
    monkeypatch.setattr(yaml_api.er, "async_get", lambda _hass: registry)
    reference = {
        "device_id": "physical-device-id",
        "path": "automations.yaml",
        "line": 12,
        "field": "automation[0].actions[0].device_id",
        "start_index": 100,
        "end_index": 118,
        "style": None,
        "tag": "tag:yaml.org,2002:str",
        "sdm_matches": [
            {"logical_device_id": "logical-one"},
            {"logical_device_id": "logical-two"},
        ],
    }

    items, remaining, pending, preexisting = yaml_api._device_id_migration_items(
        hass,
        [reference],
        [
            {"id": "logical-one", "entity_id": "cover.sdm_one"},
            {"id": "logical-two", "entity_id": "cover.sdm_two"},
        ],
        {"logical-one", "logical-two"},
        "physical-device-id",
    )

    assert items == []
    assert pending == 1
    assert preexisting == []
    assert remaining[0]["migration_reason"] == "sdm_device_target_ambiguous"


async def test_device_migration_plan_blocks_unresolved_legacy_device_references(hass, monkeypatch):
    async def fake_dashboard_preflight(*_args, **_kwargs):
        return {
            "scan_status": "complete", "scan_issues": [], "items": [],
            "ready": 0, "blocked": 0, "changes": [],
        }

    monkeypatch.setattr(
        yaml_api, "_device_yaml_migration_plan",
        lambda *_args, **_kwargs: {
            "ready": 1, "blocked": 0, "total": 1,
            "scan_complete": True, "unresolved_dynamic_references": 0,
            "scan_errors": 0,
        },
    )
    monkeypatch.setattr(yaml_api, "async_prepare_dashboard_storage_changes", fake_dashboard_preflight)
    overview = {
        "logical_devices": [{
            "id": "logical-cover", "entity_id": "cover.sdm_cover",
            "sources": [],
        }],
        "configuration_discovery": {"yaml_entity_references": {
            "device_references": [
                {
                    "reference_id": "legacy-active",
                    "ignored": False,
                    "sdm_matches": [{"logical_device_id": "logical-cover"}],
                },
                {
                    "reference_id": "legacy-skipped",
                    "ignored": True,
                    "sdm_matches": [{"logical_device_id": "logical-cover"}],
                },
                {
                    "reference_id": "other-device",
                    "ignored": False,
                    "sdm_matches": [{"logical_device_id": "another-device"}],
                },
            ],
        }},
        "dashboard_entity_references": {},
        "ui_group_helpers": {
            "scan_status": "complete", "items": [], "excluded_config_entry_ids": [],
        },
    }

    plan, _changes = await api._async_device_migration_plan(
        hass, overview, "logical-cover"
    )

    assert plan["legacy_device_references_pending"] == 1
    assert [item["reference_id"] for item in plan["legacy_device_references"]] == [
        "legacy-active", "legacy-skipped",
    ]
    assert plan["status"] == "review_required"


async def test_partial_group_migration_ignores_only_origin_and_keeps_other_ambiguity_blocked(
    hass, monkeypatch
):
    async def fake_dashboard_preflight(*_args, **_kwargs):
        return {
            "scan_status": "complete",
            "scan_issues": [],
            "items": [],
            "ready": 0,
            "blocked": 0,
            "changes": [],
        }

    monkeypatch.setattr(
        yaml_api,
        "_device_yaml_migration_plan",
        lambda *_args, **_kwargs: {
            "ready": 1,
            "blocked": 0,
            "total": 1,
            "scan_complete": True,
            "unresolved_dynamic_references": 0,
            "scan_errors": 0,
            "items": [],
        },
    )
    monkeypatch.setattr(
        yaml_api, "async_prepare_dashboard_storage_changes", fake_dashboard_preflight
    )
    overview = {
        "logical_devices": [
            {
                "id": "origin-capability",
                "parent_id": "origin-parent",
                "entity_id": "cover.sdm_original",
                "sources": [{"kind": "entity", "id": "cover.physical"}],
            },
            {
                "id": "partial-child-capability",
                "parent_id": "partial-child",
                "entity_id": "cover.sdm_partial",
                "sources": [{"kind": "entity", "id": "cover.physical"}],
            },
            {
                "id": "unrelated-capability",
                "parent_id": "unrelated-parent",
                "entity_id": "cover.sdm_other",
                "sources": [{"kind": "entity", "id": "cover.physical"}],
            },
        ],
        "configuration_discovery": {
            "yaml_entity_references": {"device_references": []}
        },
        "dashboard_entity_references": {},
        "ui_group_helpers": {
            "scan_status": "complete",
            "items": [],
            "excluded_config_entry_ids": [],
        },
    }

    plan, _changes = await yaml_api._async_device_migration_plan(
        hass,
        overview,
        "partial-child-capability",
        capability_only=True,
        partial_migration=True,
        partial_origin_parent_id="origin-parent",
        partial_origin_source_id="origin-capability",
    )

    assert plan["group_blocked"] == 1
    assert plan["group_scan_complete"] is True
    assert plan["partial_migration"] is True
    assert plan["status"] == "ready_for_review"


async def test_isolated_source_migration_keeps_known_safe_refs_available_on_incomplete_global_scan(hass, monkeypatch):
    async def fake_dashboard_preflight(*_args, **_kwargs):
        return {
            "scan_status": "complete",
            "scan_issues": [],
            "items": [],
            "ready": 0,
            "blocked": 0,
            "changes": [],
        }

    monkeypatch.setattr(
        yaml_api,
        "_device_yaml_migration_plan",
        lambda *_args, **_kwargs: {
            "ready": 1,
            "blocked": 0,
            "total": 1,
            "scan_complete": False,
            "unresolved_dynamic_references": 0,
            "scan_errors": 1,
            "items": [],
        },
    )
    monkeypatch.setattr(
        yaml_api, "async_prepare_dashboard_storage_changes", fake_dashboard_preflight
    )
    overview = {
        "logical_devices": [
            {
                "id": "origin-capability",
                "parent_id": "origin-parent",
                "entity_id": "cover.sdm_original",
                "sources": [{"kind": "entity", "id": "cover.physical"}],
            },
            {
                "id": "partial-child-capability",
                "parent_id": "partial-child",
                "entity_id": "cover.sdm_partial",
                "sources": [{"kind": "entity", "id": "cover.physical"}],
            },
        ],
        "configuration_discovery": {
            "yaml_entity_references": {"device_references": []}
        },
        "dashboard_entity_references": {},
        "ui_group_helpers": {
            "scan_status": "complete",
            "items": [],
            "excluded_config_entry_ids": [],
        },
    }

    plan, _changes = await yaml_api._async_device_migration_plan(
        hass,
        overview,
        "partial-child-capability",
        capability_only=True,
        partial_migration=True,
        partial_origin_parent_id="origin-parent",
        partial_origin_source_id="origin-capability",
    )

    assert plan["partial_migration"] is True
    assert plan["scan_complete"] is False
    assert plan["scan_errors"] == 1
    assert plan["status"] == "ready_for_review"


async def test_capability_only_migration_plan_scopes_to_one_function(hass, monkeypatch):
    captured = {}

    def fake_yaml_plan(_overview, **kwargs):
        captured["logical_device_ids"] = set(kwargs["logical_device_ids"])
        return {
            "ready": 1,
            "blocked": 0,
            "total": 1,
            "scan_complete": True,
            "unresolved_dynamic_references": 0,
            "scan_errors": 0,
        }

    async def fake_dashboard_preflight(
        _hass, _inventory, _devices, *, logical_device_ids,
        inventory_is_fresh=False,
    ):
        captured["dashboard_ids"] = set(logical_device_ids)
        return {
            "scan_status": "complete",
            "scan_issues": [],
            "items": [],
            "ready": 0,
            "blocked": 0,
            "changes": [],
        }

    monkeypatch.setattr(yaml_api, "_device_yaml_migration_plan", fake_yaml_plan)
    monkeypatch.setattr(
        yaml_api, "async_prepare_dashboard_storage_changes", fake_dashboard_preflight
    )
    overview = {
        "logical_devices": [
            {
                "id": "cover-position",
                "parent_id": "parent-cover",
                "parent_name": "Rolluik",
                "name": "Positie",
                "entity_id": "cover.sdm_position",
                "sources": [],
            },
            {
                "id": "cover-tilt",
                "parent_id": "parent-cover",
                "parent_name": "Rolluik",
                "name": "Kanteling",
                "entity_id": "cover.sdm_tilt",
                "sources": [],
            },
        ],
        "configuration_discovery": {"yaml_entity_references": {"device_references": []}},
        "dashboard_entity_references": {},
        "ui_group_helpers": {
            "scan_status": "complete", "items": [], "excluded_config_entry_ids": [],
        },
    }

    plan, _changes = await yaml_api._async_device_migration_plan(
        hass, overview, "cover-position", capability_only=True
    )

    assert captured == {
        "logical_device_ids": {"cover-position"},
        "dashboard_ids": {"cover-position"},
    }
    assert plan["logical_device_id"] == "cover-position"
    assert plan["logical_device_ids"] == ["cover-position"]
    assert plan["logical_device_capabilities"] == [{
        "id": "cover-position",
        "name": "Positie",
        "entity_id": "cover.sdm_position",
        "sources": [],
    }]
    assert plan["status"] == "ready_for_review"


async def test_device_migration_plan_exposes_dashboard_scan_issues(hass, monkeypatch):
    """The WebSocket preview must pass detailed dashboard scan issues to the UI."""
    async def fake_dashboard_preflight(*_args, **_kwargs):
        return {
            "scan_status": "partial",
            "scan_issues": [{
                "title": "Weergave",
                "scan_reason": "load_error",
                "error_type": "RuntimeError",
            }],
            "items": [{"status": "blocked", "reason": "dashboard_scan_incomplete"}],
            "ready": 0,
            "blocked": 1,
            "changes": [],
        }

    monkeypatch.setattr(
        yaml_api,
        "_device_yaml_migration_plan",
        lambda *_args, **_kwargs: {
            "ready": 2,
            "blocked": 0,
            "total": 2,
            "scan_complete": True,
            "unresolved_dynamic_references": 0,
            "scan_errors": 0,
        },
    )
    monkeypatch.setattr(
        yaml_api, "async_prepare_dashboard_storage_changes", fake_dashboard_preflight
    )

    plan, changes = await api._async_device_migration_plan(
        hass,
        {
            "dashboard_entity_references": {},
            "logical_devices": [{
                "id": "logical-cover",
                "entity_id": "cover.sdm_cover",
                "sources": [],
            }],
            "ui_group_helpers": {
                "scan_status": "complete",
                "items": [],
                "excluded_config_entry_ids": [],
            },
        },
        "logical-cover",
    )

    assert plan["status"] == "review_required"
    assert plan["dashboard_scan_issues"][0]["scan_reason"] == "load_error"
    assert plan["dashboard_scan_issues"][0]["error_type"] == "RuntimeError"
    assert changes == []



def test_device_migration_plan_passes_only_explicit_dynamic_skip_ids(monkeypatch):
    captured = {}

    def fake_build(
        discovery, logical_devices, *, logical_device_id, skip_dynamic_reference_ids,
        logical_device_ids=None, logical_device_name=None,
    ):
        captured["logical_device_id"] = logical_device_id
        captured["skip_dynamic_reference_ids"] = skip_dynamic_reference_ids
        captured["logical_device_ids"] = logical_device_ids
        captured["logical_device_name"] = logical_device_name
        return {"ready": 1, "blocked": 0}

    monkeypatch.setattr(yaml_api, "build_yaml_migration_plan", fake_build)
    plan = api._device_yaml_migration_plan(
        {
            "configuration_discovery": {"yaml_entity_references": {"scan_status": "complete"}},
            "logical_devices": [],
        },
        "logical-cover",
        ["dynamic-reference-1", "dynamic-reference-2"],
    )

    assert captured["logical_device_id"] == "logical-cover"
    assert captured["logical_device_ids"] is None
    assert captured["logical_device_name"] is None
    assert captured["skip_dynamic_reference_ids"] == {
        "dynamic-reference-1",
        "dynamic-reference-2",
    }
    assert plan["ready"] == 1

async def test_yaml_migration_holds_shared_lock_from_scan_through_apply(
    hass, hass_ws_client, monkeypatch
):
    from .test_logical import _setup

    entry = await _setup(hass, [])
    storage = entry.runtime_data.storage
    observed = {}

    async def fake_overview(_hass, _entry, **_kwargs):
        observed["scan_locked"] = storage.migration_lock.locked()
        observed["refresh_dashboard_yaml"] = _kwargs.get("refresh_dashboard_yaml")
        return {}

    async def fake_plan(*_args, **kwargs):
        observed["capability_only"] = kwargs.get("capability_only", False)
        observed["dashboard_inventory_is_fresh"] = kwargs.get("dashboard_inventory_is_fresh")
        return (
            {
                "status": "ready_for_review",
                "ready": 1,
                "blocked": 0,
                "scan_complete": True,
                "unresolved_dynamic_references": 0,
                "invalid_skip_dynamic_reference_ids": [],
                "scan_errors": 0,
                "dashboard_scan_status": "complete",
                "dashboard_blocked": 0,
                "group_scan_complete": True,
                "preexisting_sdm_reference_scan_complete": True,
            },
            [],
        )

    async def fake_apply(_hass, passed_storage, *_args, **_kwargs):
        observed["apply_locked"] = passed_storage.migration_lock.locked()
        return {"id": "transaction-test", "status": "verified", "changed_items": 1}

    monkeypatch.setattr(yaml_api, "async_build_overview", fake_overview)
    monkeypatch.setattr(yaml_api, "_async_device_migration_plan", fake_plan)
    monkeypatch.setattr(yaml_api, "_async_apply_yaml_migration_locked", fake_apply)

    client = await hass_ws_client(hass)
    await client.send_json(
        {
            "id": 1,
            "type": "smart_device_manager/yaml_migration_apply_device",
            "logical_id": "logical-cover",
            "capability_only": True,
        }
    )
    result = await client.receive_json()

    assert result["success"] is True
    assert observed == {
        "scan_locked": True,
        "apply_locked": True,
        "capability_only": True,
        "refresh_dashboard_yaml": True,
        "dashboard_inventory_is_fresh": True,
    }


async def test_zero_reference_migration_creates_and_rolls_back_identity_snapshot(
    hass,
):
    """A full scan with no references still gets a checksummed recovery transaction."""
    import json
    from pathlib import Path

    from homeassistant.helpers import entity_registry as er

    from .test_logical import _setup, _sub
    from custom_components.smart_device_manager.core.migration_execution import (
        _async_apply_yaml_migration_locked,
        async_rollback_yaml_migration,
    )

    registry = er.async_get(hass)
    registry.async_get_or_create(
        "light", "test", "unused_lamp",
        suggested_object_id="unused_lamp",
    )
    hass.states.async_set("light.unused_lamp", "off")
    entry = await _setup(hass, [_sub("Unused lamp", "light", "light.unused_lamp")])
    logical_id = next(iter(entry.subentries))
    registry = er.async_get(hass)
    logical_entity_entry = next(
        item for item in registry.entities.values()
        if item.platform == "smart_device_manager"
        and item.config_entry_id == entry.entry_id
        and item.unique_id == logical_id
    )
    logical_entity = logical_entity_entry.entity_id
    config_path = Path(hass.config.config_dir) / "automations.yaml"
    original_config = "- id: unrelated\n  action: []\n"
    config_path.write_text(original_config, encoding="utf-8")
    plan = {
        "status": "nothing_to_migrate",
        "logical_device_id": logical_id,
        "logical_device_name": "Unused lamp",
        "logical_device_capabilities": [{
            "id": logical_id,
            "name": "Unused lamp",
            "entity_id": logical_entity,
            "sources": [{
                "id": "light.unused_lamp",
                "kind": "entity",
                "role": "primary",
                "device_id": None,
                "ignored": False,
            }],
        }],
        "dashboard_preexisting_sdm_references": [{
            "entity_id": logical_entity,
            "dashboard": "lovelace",
            "location": "views[0].cards[0].entity",
        }],
        "ready": 0,
        "total": 0,
        "blocked": 0,
        "scan_complete": True,
        "unresolved_dynamic_references": 0,
        "scan_errors": 0,
        "writes_performed": 0,
        "items": [],
    }
    storage = entry.runtime_data.storage
    async with storage.migration_lock:
        transaction = await _async_apply_yaml_migration_locked(hass, storage, plan)

    assert transaction["status"] == "verified"
    assert transaction["verification"]["success"] is True
    assert transaction["verification"]["verification_scope"] == "logical_device_identity_snapshot_only"
    assert transaction["verification"]["automations_reloaded"] is False
    assert transaction["verification"]["written_files"] == []
    assert transaction["scope"] == [f"@sdm-logical-device:{logical_id}"]
    assert transaction["mappings"] == [{
        "original_entity_id": "light.unused_lamp",
        "sdm_entity_id": logical_entity,
    }]
    assert transaction["metadata"]["logical_device_snapshot_only"] is True
    assert transaction["metadata"]["preexisting_sdm_dashboard_reference_count"] == 1
    assert transaction["metadata"]["source_capability_snapshots"]["light.unused_lamp"]
    snapshot_item = transaction["items"][0]
    assert snapshot_item["kind"] == "logical_device_snapshot"
    backup = storage.get_recovery_backup(snapshot_item["backup_id"])
    assert backup and backup["integrity_valid"] is True
    snapshot = json.loads(backup["payload"]["text"])
    assert snapshot["logical_device_id"] == logical_id
    assert snapshot["capabilities"][0]["entity_id"] == logical_entity
    assert snapshot["preexisting_sdm_dashboard_references"] == [{
        "entity_id": logical_entity,
        "dashboard": "lovelace",
        "location": "views[0].cards[0].entity",
    }]
    assert snapshot["capabilities"][0]["sources"][0]["entity_id"] == "light.unused_lamp"
    assert snapshot["source_mappings"] == [{
        "original_entity_id": "light.unused_lamp",
        "sdm_entity_id": logical_entity,
    }]
    assert snapshot["source_capability_snapshots"]["light.unused_lamp"]["status"] == "available"
    assert config_path.read_text(encoding="utf-8") == original_config

    rolled_back = await async_rollback_yaml_migration(hass, storage, transaction["id"])
    assert rolled_back["status"] == "rolled_back"
    assert rolled_back["rollback_verification"]["success"] is True
    assert rolled_back["rollback_verification"]["component_results"][0]["component"] == "logical_device_snapshot"
    assert rolled_back["rollback_verification"]["component_results"][0]["status"] == "unchanged"
    assert config_path.read_text(encoding="utf-8") == original_config


async def test_apply_creates_recovery_transaction_for_complete_zero_reference_scan(
    hass, hass_ws_client, monkeypatch
):
    """A zero-reference device is migrated through a durable identity snapshot."""
    from .test_logical import _setup, _sub

    entry = await _setup(hass, [_sub("Unused lamp", "light", "light.unused_lamp")])
    applied = False

    async def fake_overview(_hass, _entry, **_kwargs):
        return {}

    async def fake_plan(*_args, **_kwargs):
        return ({
            "status": "nothing_to_migrate",
            "ready": 0,
            "total": 0,
            "blocked": 0,
            "scan_complete": True,
            "unresolved_dynamic_references": 0,
            "invalid_skip_dynamic_reference_ids": [],
            "scan_errors": 0,
            "legacy_device_references_pending": 0,
            "dashboard_scan_status": "complete",
            "dashboard_blocked": 0,
            "group_scan_complete": True,
            "preexisting_sdm_reference_scan_complete": True,
            "logical_device_name": "Unused lamp",
            "logical_device_id": next(iter(entry.subentries)),
            "logical_device_capabilities": [{
                "id": next(iter(entry.subentries)),
                "name": "Unused lamp",
                "entity_id": "light.sdm_unused_lamp",
                "sources": [{
                    "id": "light.unused_lamp",
                    "kind": "entity",
                    "role": "primary",
                    "device_id": None,
                    "ignored": False,
                }],
            }],
        }, [])

    async def fake_apply(_hass, passed_storage, plan, **_kwargs):
        nonlocal applied
        applied = True
        assert passed_storage.migration_lock.locked()
        assert plan["logical_device_capabilities"]
        return {
            "id": "zero-reference-transaction",
            "status": "verified",
            "changed_items": 0,
        }

    monkeypatch.setattr(yaml_api, "async_build_overview", fake_overview)
    monkeypatch.setattr(yaml_api, "_async_device_migration_plan", fake_plan)
    monkeypatch.setattr(yaml_api, "_async_apply_yaml_migration_locked", fake_apply)

    client = await hass_ws_client(hass)
    await client.send_json({
        "id": 1,
        "type": "smart_device_manager/yaml_migration_apply_device",
        "logical_id": next(iter(entry.subentries)),
    })
    response = await client.receive_json()
    result = response["result"]

    assert result["success"] is True
    assert result["status"] == "verified"
    assert result["no_op"] is True
    assert result["changed_items"] == 0
    assert result["transaction_id"] == "zero-reference-transaction"
    assert applied is True


async def test_apply_creates_recovery_transaction_for_preexisting_sdm_only_references(
    hass, hass_ws_client, monkeypatch
):
    """Existing SDM device targets are not a zero-reference no-op."""
    from .test_logical import _setup, _sub

    entry = await _setup(hass, [_sub("Garage light", "light", "light.garage")])
    observed = {}

    async def fake_overview(_hass, _entry, **_kwargs):
        return {}

    async def fake_plan(*_args, **_kwargs):
        return ({
            "status": "nothing_to_migrate",
            "ready": 0,
            "total": 0,
            "blocked": 0,
            "scan_complete": True,
            "unresolved_dynamic_references": 0,
            "invalid_skip_dynamic_reference_ids": [],
            "scan_errors": 0,
            "legacy_device_references_pending": 0,
            "dashboard_scan_status": "complete",
            "dashboard_blocked": 0,
            "group_scan_complete": True,
            "preexisting_sdm_reference_scan_complete": True,
            "preexisting_sdm_reference_count": 1,
            "preexisting_sdm_device_references": [{
                "path": "automations.yaml",
                "field": "[0].actions[0].device_id",
                "device_id": "sdm-device-garage-switches",
                "restore_device_id": "physical-garage-switches",
                "status": "already_sdm_target",
            }],
            "logical_device_name": "Garage light",
        }, [])

    async def fake_apply(_hass, passed_storage, plan, **_kwargs):
        observed["apply_called"] = True
        observed["lock_held"] = passed_storage.migration_lock.locked()
        observed["preexisting"] = plan["preexisting_sdm_device_references"]
        return {"id": "preexisting-transaction", "status": "verified", "changed_items": 0}

    monkeypatch.setattr(yaml_api, "async_build_overview", fake_overview)
    monkeypatch.setattr(yaml_api, "_async_device_migration_plan", fake_plan)
    monkeypatch.setattr(yaml_api, "_async_apply_yaml_migration_locked", fake_apply)

    client = await hass_ws_client(hass)
    await client.send_json({
        "id": 1,
        "type": "smart_device_manager/yaml_migration_apply_device",
        "logical_id": next(iter(entry.subentries)),
    })
    response = await client.receive_json()
    result = response["result"]

    assert result["success"] is True
    assert result["no_op"] is True
    assert result["transaction_id"] == "preexisting-transaction"
    assert observed["apply_called"] is True
    assert observed["lock_held"] is True
    assert observed["preexisting"][0]["restore_device_id"] == "physical-garage-switches"


def test_preexisting_sdm_only_snapshot_is_recovery_only_and_unchanged(tmp_path):
    from custom_components.smart_device_manager.core.migration_execution import (
        _prepare_preexisting_sdm_reference_snapshots,
    )

    original = (
        "- id: garage-light\n"
        "  actions:\n"
        "    - device_id: sdm-device-garage-switches\n"
    )
    path = tmp_path / "automations.yaml"
    path.write_text(original, encoding="utf-8")

    snapshots = _prepare_preexisting_sdm_reference_snapshots(
        str(tmp_path),
        [{
            "path": "automations.yaml",
            "status": "already_sdm_target",
        }],
        set(),
    )

    assert len(snapshots) == 1
    assert snapshots[0]["recovery_only"] is True
    assert snapshots[0]["original_text"] == original
    assert snapshots[0]["migrated_text"] == original
    assert snapshots[0]["original_sha256"] == snapshots[0]["migrated_sha256"]
    assert path.read_text(encoding="utf-8") == original


async def test_apply_rejects_unresolved_legacy_device_references(
    hass, hass_ws_client, monkeypatch
):
    from .test_logical import _setup

    await _setup(hass, [])
    applied = False

    async def fake_overview(_hass, _entry, **_kwargs):
        return {}

    async def fake_plan(*_args, **_kwargs):
        return ({
            "status": "review_required",
            "ready": 1,
            "blocked": 0,
            "scan_complete": True,
            "unresolved_dynamic_references": 0,
            "invalid_skip_dynamic_reference_ids": [],
            "scan_errors": 0,
            "legacy_device_references_pending": 1,
        }, [])

    async def fake_apply(*_args, **_kwargs):
        nonlocal applied
        applied = True
        return {"id": "must-not-run", "status": "verified", "changed_items": 1}

    monkeypatch.setattr(yaml_api, "async_build_overview", fake_overview)
    monkeypatch.setattr(yaml_api, "_async_device_migration_plan", fake_plan)
    monkeypatch.setattr(yaml_api, "_async_apply_yaml_migration_locked", fake_apply)

    client = await hass_ws_client(hass)
    await client.send_json({
        "id": 1,
        "type": "smart_device_manager/yaml_migration_apply_device",
        "logical_id": "logical-cover",
    })
    result = await client.receive_json()

    assert result["success"] is False
    assert result["error"]["code"] == "migration_not_safe"
    assert applied is False


async def test_ignore_websocket_waits_for_active_migration_lock(
    hass, hass_ws_client
):
    import asyncio

    from homeassistant.helpers import device_registry as dr
    from pytest_homeassistant.common import MockConfigEntry

    from .test_logical import _setup

    entry = await _setup(hass, [])
    mqtt_entry = MockConfigEntry(domain="mqtt", title="MQTT")
    mqtt_entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=mqtt_entry.entry_id,
        identifiers={("example", "lock-protected-device")},
        manufacturer="Example",
        model="Lamp",
    )
    client = await hass_ws_client(hass)

    await entry.runtime_data.storage.migration_lock.acquire()
    try:
        await client.send_json(
            {
                "id": 1,
                "type": "smart_device_manager/device_ignore",
                "device_id": device.id,
                "name": "Lamp",
                "ignored": True,
            }
        )
        response_task = asyncio.create_task(client.receive_json())
        await asyncio.sleep(0)
        assert not response_task.done()
    finally:
        entry.runtime_data.storage.migration_lock.release()

    result = await response_task
    assert result["success"] is True
    assert device.id in entry.runtime_data.storage.list_ignored_devices()

async def test_replacement_apply_waits_for_shared_migration_lock(
    hass, hass_ws_client, monkeypatch
):
    """Replacement validation and mapping update must run under the shared lock."""
    import asyncio

    from .test_logical import _setup, _sub

    entry = await _setup(
        hass, [_sub("Lamp", "switch", "switch.old_lamp")]
    )
    storage = entry.runtime_data.storage
    observed = {}

    def fake_candidates(_hass, _entry, ignored_device_ids):
        observed["candidate_check_locked"] = storage.migration_lock.locked()
        observed["ignored_ids"] = ignored_device_ids
        return [{
            "logical_id": next(iter(entry.subentries)),
            "source_role": "primary",
            "source_entity": "switch.old_lamp",
            "candidates": [{"entity_id": "switch.new_lamp"}],
        }]

    def fake_update(_entry, _subentry, *, data):
        observed["mapping_update_locked"] = storage.migration_lock.locked()
        observed["new_source"] = data["source_primary"]

    monkeypatch.setattr(replacement_api, "find_replacement_candidates", fake_candidates)
    monkeypatch.setattr(
        hass.config_entries, "async_update_subentry", fake_update
    )

    client = await hass_ws_client(hass)
    await storage.migration_lock.acquire()
    try:
        await client.send_json({
            "id": 1,
            "type": "smart_device_manager/replacement_apply",
            "logical_id": next(iter(entry.subentries)),
            "source_role": "primary",
            "source_entity": "switch.old_lamp",
            "candidate_entity": "switch.new_lamp",
        })
        response_task = asyncio.create_task(client.receive_json())
        await asyncio.sleep(0)
        assert not response_task.done()
    finally:
        storage.migration_lock.release()

    result = await response_task
    assert result["success"] is True
    assert observed == {
        "candidate_check_locked": True,
        "ignored_ids": set(),
        "mapping_update_locked": True,
        "new_source": "switch.new_lamp",
    }


@pytest.mark.parametrize(
    "unsafe_change",
    [
        {"status": "review_required"},
        {"ready": 0, "total": 1},
        {"blocked": 1},
        {"scan_complete": False},
        {"unresolved_dynamic_references": 1},
        {"invalid_skip_dynamic_reference_ids": ["unknown-reference"]},
        {"scan_errors": 1},
    ],
)
async def test_yaml_migration_apply_rejects_unsafe_device_plan(
    hass, hass_ws_client, monkeypatch, unsafe_change
):
    """Every unsafe preflight condition must stop the migration before file writes."""
    from .test_logical import _setup, _sub

    entry = await _setup(hass, [_sub("Lamp", "switch", "switch.old_lamp")])
    plan = {
        "status": "ready_for_review",
        "ready": 1,
        "blocked": 0,
        "scan_complete": True,
        "unresolved_dynamic_references": 0,
        "invalid_skip_dynamic_reference_ids": [],
        "scan_errors": 0,
    }
    plan.update(unsafe_change)
    applied = False

    async def fake_overview(_hass, _entry, **_kwargs):
        return {}

    async def fake_plan(*_args, **_kwargs):
        return plan, []

    async def fake_apply(*_args, **_kwargs):
        nonlocal applied
        applied = True
        raise AssertionError("Unsafe migration must never reach file writes")

    monkeypatch.setattr(yaml_api, "async_build_overview", fake_overview)
    monkeypatch.setattr(yaml_api, "_async_device_migration_plan", fake_plan)
    monkeypatch.setattr(yaml_api, "_async_apply_yaml_migration_locked", fake_apply)

    client = await hass_ws_client(hass)
    await client.send_json(
        {
            "id": 1,
            "type": "smart_device_manager/yaml_migration_apply_device",
            "logical_id": next(iter(entry.subentries)),
        }
    )
    result = await client.receive_json()

    assert result["success"] is False
    assert result["error"]["code"] == "migration_not_safe"
    assert applied is False


async def test_capability_acknowledgement_waits_for_shared_migration_lock(
    hass, hass_ws_client, monkeypatch
):
    """Capability review must not race with source replacement or migration."""
    import asyncio

    from .test_logical import _setup, _sub

    entry = await _setup(hass, [_sub("Lamp", "switch", "switch.old_lamp")])
    storage = entry.runtime_data.storage
    observed = {}

    snapshot = {
        "status": "available",
        "complete": True,
        "source_entity_id": "switch.old_lamp",
        "capabilities": ["switch"],
        "entities": [{"entity_id": "switch.old_lamp", "capabilities": ["switch"]}],
    }

    def fake_snapshot(_hass, source_entity_id):
        observed["source_entity_id"] = source_entity_id
        observed["snapshot_locked"] = storage.migration_lock.locked()
        return snapshot

    async def fake_reconcile(logical_id, current_snapshot):
        observed["reconcile_locked"] = storage.migration_lock.locked()
        assert logical_id in entry.subentries
        assert current_snapshot == snapshot
        return {"pending": {"review_token": "review-token"}}

    async def fake_acknowledge(logical_id, *, expected_snapshot):
        observed["acknowledge_locked"] = storage.migration_lock.locked()
        assert logical_id in entry.subentries
        assert expected_snapshot == snapshot
        return True

    monkeypatch.setattr(api, "build_device_capability_snapshot", fake_snapshot)
    monkeypatch.setattr(storage, "async_reconcile_capability_snapshot", fake_reconcile)
    monkeypatch.setattr(storage, "async_acknowledge_capability_changes", fake_acknowledge)

    client = await hass_ws_client(hass)
    await storage.migration_lock.acquire()
    try:
        await client.send_json({
            "id": 1,
            "type": "smart_device_manager/capability_acknowledge",
            "logical_id": next(iter(entry.subentries)),
            "review_token": "review-token",
        })
        response_task = asyncio.create_task(client.receive_json())
        await asyncio.sleep(0)
        assert not response_task.done()
    finally:
        storage.migration_lock.release()

    result = await response_task
    assert result["success"] is True
    assert observed == {
        "source_entity_id": "switch.old_lamp",
        "snapshot_locked": True,
        "reconcile_locked": True,
        "acknowledge_locked": True,
    }


async def test_parent_migration_plan_includes_all_capability_sources(hass, monkeypatch):
    """One logical parent migrates every capability mapping as one transaction."""
    captured = {}

    async def fake_dashboard_preflight(
        _hass, _inventory, logical_devices, *, logical_device_ids,
        inventory_is_fresh=False,
    ):
        captured["dashboard_ids"] = set(logical_device_ids)
        return {
            "scan_status": "complete", "ready": 0, "blocked": 0,
            "items": [], "changes": [],
        }

    monkeypatch.setattr(
        yaml_api, "async_prepare_dashboard_storage_changes", fake_dashboard_preflight
    )
    parent_id = "parent-werkbank"
    devices = [
        {
            "id": parent_id, "parent_id": parent_id,
            "parent_name": "Werkbank", "name": "Werkbank",
            "entity_id": "switch.sdm_werkbank",
            "sources": [{"kind": "entity", "id": "switch.physical_relay", "ignored": False}],
        },
        {
            "id": "temperature-capability", "parent_id": parent_id,
            "parent_name": "Werkbank", "name": "Werkbank temperatuur",
            "entity_id": "sensor.sdm_werkbank_temperatuur",
            "sources": [{"kind": "entity", "id": "sensor.physical_temperature", "ignored": False}],
        },
        {
            "id": "unrelated-parent", "parent_id": "unrelated-parent",
            "parent_name": "Andere lamp", "name": "Andere lamp",
            "entity_id": "light.sdm_andere_lamp",
            "sources": [{"kind": "entity", "id": "light.physical_other", "ignored": False}],
        },
    ]
    discovery = {
        "scan_status": "complete",
        "source_spans": [
            {
                "entity_id": "switch.physical_relay", "path": "automations.yaml",
                "line": 1, "field": "automation.target.entity_id", "start_index": 0,
                "end_index": len("switch.physical_relay"), "style": None,
                "tag": "tag:yaml.org,2002:str",
            },
            {
                "entity_id": "sensor.physical_temperature", "path": "scripts.yaml",
                "line": 2, "field": "script.target.entity_id", "start_index": 20,
                "end_index": 20 + len("sensor.physical_temperature"), "style": None,
                "tag": "tag:yaml.org,2002:str",
            },
        ],
        "dynamic_fields": [], "template_fields": [], "errors": [],
    }
    overview = {
        "logical_devices": devices,
        "configuration_discovery": {"yaml_entity_references": discovery},
        "dashboard_entity_references": {},
        "ui_group_helpers": {
            "scan_status": "complete", "items": [], "excluded_config_entry_ids": [],
        },
    }

    plan, changes = await api._async_device_migration_plan(
        hass, overview, "temperature-capability"
    )

    assert plan["logical_device_id"] == parent_id
    assert plan["logical_device_name"] == "Werkbank"
    assert {item["id"] for item in plan["logical_device_capabilities"]} == {
        parent_id, "temperature-capability",
    }
    assert captured["dashboard_ids"] == {parent_id, "temperature-capability"}
    assert plan["ready"] == 2
    assert {
        item["entity_id"]: item["target_entity_id"] for item in plan["items"]
    } == {
        "switch.physical_relay": "switch.sdm_werkbank",
        "sensor.physical_temperature": "sensor.sdm_werkbank_temperatuur",
    }
    assert changes == []


async def test_parent_replacement_updates_every_capability_on_the_same_physical_device(
    hass, hass_ws_client, monkeypatch
):
    """Replacing one source maps all sibling capabilities to the selected HA device."""
    from datetime import timedelta

    from homeassistant.helpers import device_registry as dr
    from homeassistant.helpers import entity_registry as er
    from homeassistant.util import dt as dt_util
    from pytest_homeassistant.common import MockConfigEntry

    from .test_logical import _setup, _sub

    old_config = MockConfigEntry(domain="modbus", title="Old device")
    old_config.add_to_hass(hass)
    new_config = MockConfigEntry(domain="mqtt", title="Replacement device")
    new_config.add_to_hass(hass)
    devices = dr.async_get(hass)
    old_device = devices.async_get_or_create(
        config_entry_id=old_config.entry_id,
        identifiers={("modbus", "old-roller")},
        manufacturer="Example",
        model="Smart roller",
    )
    new_device = devices.async_get_or_create(
        config_entry_id=new_config.entry_id,
        identifiers={("mqtt", "new-roller")},
        manufacturer="Example",
        model="Smart roller",
    )
    registry = er.async_get(hass)
    old_cover = registry.async_get_or_create(
        "cover", "modbus", "old_cover", suggested_object_id="old_cover",
        device_id=old_device.id,
    )
    old_temperature = registry.async_get_or_create(
        "sensor", "modbus", "old_temperature", suggested_object_id="old_temperature",
        device_id=old_device.id,
    )
    new_cover = registry.async_get_or_create(
        "cover", "mqtt", "new_cover", suggested_object_id="new_cover",
        device_id=new_device.id,
    )
    new_temperature = registry.async_get_or_create(
        "sensor", "mqtt", "new_temperature", suggested_object_id="new_temperature",
        device_id=new_device.id,
    )
    new_temperature_alt = registry.async_get_or_create(
        "sensor", "mqtt", "new_temperature_alt", suggested_object_id="new_temperature_alt",
        device_id=new_device.id,
    )
    hass.states.async_set(old_cover.entity_id, "unavailable", {"device_class": "shutter"})
    hass.states.async_set(
        old_temperature.entity_id, "unavailable",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )
    hass.states.async_set(new_cover.entity_id, "open", {"device_class": "shutter"})
    hass.states.async_set(
        new_temperature.entity_id, "21.5",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )
    hass.states.async_set(
        new_temperature_alt.entity_id, "22.0",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )
    future = hass.states.get(old_temperature.entity_id).last_changed + timedelta(minutes=6)
    monkeypatch.setattr(dt_util, "utcnow", lambda: future)

    entry = await _setup(
        hass, [_sub("Rolluik", "cover", old_cover.entity_id)]
    )
    parent_id = next(iter(entry.subentries))
    flow = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "logical_device"), context={"source": "user"}
    )
    await hass.config_entries.subentries.async_configure(
        flow["flow_id"], {"creation_mode": "manual"}
    )
    flow = await hass.config_entries.subentries.async_configure(
        flow["flow_id"],
        {"name": "Rolluik temperatuur", "type": "temperature", "logical_device_parent_id": parent_id},
    )
    result = await hass.config_entries.subentries.async_configure(
        flow["flow_id"], {"source_primary": old_temperature.entity_id}
    )
    assert result["type"] == "create_entry", result
    await hass.async_block_till_done()
    temperature_id = next(
        subentry_id for subentry_id, subentry in entry.subentries.items()
        if subentry_id != parent_id
    )

    # A manually supplied candidate must still pass capability compatibility.
    proposals = replacement_api.find_replacement_candidates(hass, entry)
    with pytest.raises(ValueError, match="parent_capability_candidate_not_valid"):
        replacement_api._parent_replacement_plan(
            hass, entry, entry.subentries[parent_id], "primary",
            old_cover.entity_id, new_cover.entity_id, proposals,
            {temperature_id: new_cover.entity_id},
        )
    assert entry.subentries[parent_id].data["source_primary"] == old_cover.entity_id
    assert entry.subentries[temperature_id].data["source_primary"] == old_temperature.entity_id

    client = await hass_ws_client(hass)
    await client.send_json({
        "id": 1,
        "type": "smart_device_manager/replacement_preview",
        "logical_id": parent_id,
        "source_role": "primary",
        "source_entity": old_cover.entity_id,
        "candidate_entity": new_cover.entity_id,
    })
    preview = await client.receive_json()
    assert preview["success"] is True, preview
    preview_result = preview["result"]
    temperature_options = next(
        item for item in preview_result["capabilities"]
        if item["logical_id"] == temperature_id
    )["candidates"]
    assert {item["entity_id"] for item in temperature_options} == {
        new_temperature.entity_id, new_temperature_alt.entity_id,
    }
    assert preview_result["missing_capabilities"] == []

    await client.send_json({
        "id": 2,
        "type": "smart_device_manager/replacement_apply",
        "logical_id": parent_id,
        "source_role": "primary",
        "source_entity": old_cover.entity_id,
        "candidate_entity": new_cover.entity_id,
        "candidate_entities": {temperature_id: new_temperature_alt.entity_id},
        "missing_capability_ids": [],
    })
    response = await client.receive_json()

    assert response["success"] is True, response
    assert {item["logical_id"] for item in response["result"]["updated_capabilities"]} == {
        parent_id, temperature_id,
    }
    await hass.async_block_till_done()
    assert entry.subentries[parent_id].data["source_primary"] == new_cover.entity_id
    assert entry.subentries[temperature_id].data["source_primary"] == new_temperature_alt.entity_id
    parent_history = entry.subentries[parent_id].data["source_replacement_history"]
    child_history = entry.subentries[temperature_id].data["source_replacement_history"]
    assert parent_history[-1]["transaction_id"] == child_history[-1]["transaction_id"]
    assert parent_history[-1]["transaction_size"] == 2

    # Once the previous hardware is available again, one rollback restores
    # every capability from the same grouped replacement transaction.
    hass.states.async_set(old_cover.entity_id, "closed", {"device_class": "shutter"})
    hass.states.async_set(
        old_temperature.entity_id, "20.0",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )
    await client.send_json({
        "id": 3,
        "type": "smart_device_manager/replacement_rollback",
        "logical_id": parent_id,
        "transaction_id": parent_history[-1]["transaction_id"],
    })
    rollback = await client.receive_json()
    assert rollback["success"] is True, rollback
    assert len(rollback["result"]["restored_capabilities"]) == 2
    await hass.async_block_till_done()
    assert entry.subentries[parent_id].data["source_primary"] == old_cover.entity_id
    assert entry.subentries[temperature_id].data["source_primary"] == old_temperature.entity_id


async def test_parent_replacement_preserves_and_later_restores_missing_capability(
    hass, hass_ws_client, monkeypatch
):
    """A kept capability remains unavailable and is reused by a later richer device."""
    from datetime import timedelta

    from homeassistant.helpers import device_registry as dr
    from homeassistant.helpers import entity_registry as er
    from homeassistant.util import dt as dt_util
    from pytest_homeassistant.common import MockConfigEntry

    from .test_logical import _setup, _sub

    old_config = MockConfigEntry(domain="modbus", title="Old device")
    old_config.add_to_hass(hass)
    new_config = MockConfigEntry(domain="mqtt", title="First replacement")
    new_config.add_to_hass(hass)
    other_config = MockConfigEntry(domain="mqtt", title="Other replacement")
    other_config.add_to_hass(hass)
    devices = dr.async_get(hass)
    old_device = devices.async_get_or_create(
        config_entry_id=old_config.entry_id,
        identifiers={("modbus", "old-roller")}, manufacturer="Example", model="Smart roller",
    )
    new_device = devices.async_get_or_create(
        config_entry_id=new_config.entry_id,
        identifiers={("mqtt", "new-roller")}, manufacturer="Example", model="Smart roller",
    )
    other_device = devices.async_get_or_create(
        config_entry_id=other_config.entry_id,
        identifiers={("mqtt", "other-roller")}, manufacturer="Example", model="Smart roller",
    )
    registry = er.async_get(hass)
    old_cover = registry.async_get_or_create(
        "cover", "modbus", "old_cover", suggested_object_id="old_cover", device_id=old_device.id,
    )
    old_temperature = registry.async_get_or_create(
        "sensor", "modbus", "old_temperature", suggested_object_id="old_temperature", device_id=old_device.id,
    )
    new_cover = registry.async_get_or_create(
        "cover", "mqtt", "new_cover", suggested_object_id="new_cover", device_id=new_device.id,
    )
    other_temperature = registry.async_get_or_create(
        "sensor", "mqtt", "other_temperature", suggested_object_id="other_temperature", device_id=other_device.id,
    )
    hass.states.async_set(old_cover.entity_id, "unavailable", {"device_class": "shutter"})
    hass.states.async_set(
        old_temperature.entity_id, "unavailable",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )
    hass.states.async_set(new_cover.entity_id, "open", {"device_class": "shutter"})
    hass.states.async_set(
        other_temperature.entity_id, "21.5",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )
    future = hass.states.get(old_temperature.entity_id).last_changed + timedelta(minutes=6)
    monkeypatch.setattr(dt_util, "utcnow", lambda: future)

    entry = await _setup(hass, [_sub("Rolluik", "cover", old_cover.entity_id)])
    parent_id = next(iter(entry.subentries))
    flow = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "logical_device"), context={"source": "user"}
    )
    await hass.config_entries.subentries.async_configure(
        flow["flow_id"], {"creation_mode": "manual"}
    )
    await hass.config_entries.subentries.async_configure(
        flow["flow_id"],
        {"name": "Rolluik temperatuur", "type": "temperature", "logical_device_parent_id": parent_id},
    )
    result = await hass.config_entries.subentries.async_configure(
        flow["flow_id"], {"source_primary": old_temperature.entity_id}
    )
    assert result["type"] == "create_entry", result
    await hass.async_block_till_done()
    temperature_id = next(
        subentry_id for subentry_id, subentry in entry.subentries.items()
        if subentry_id != parent_id
    )
    logical_temperature = "sensor.sdm_rolluik_temperatuur"
    original_entity = registry.async_get(logical_temperature)
    assert original_entity is not None
    original_unique_id = original_entity.unique_id

    client = await hass_ws_client(hass)
    request = {
        "logical_id": parent_id,
        "source_role": "primary",
        "source_entity": old_cover.entity_id,
        "candidate_entity": new_cover.entity_id,
    }
    await client.send_json({"id": 1, "type": "smart_device_manager/replacement_preview", **request})
    preview = await client.receive_json()
    assert preview["success"] is True, preview
    missing = preview["result"]["missing_capabilities"]
    assert [item["logical_id"] for item in missing] == [temperature_id]
    assert entry.subentries[parent_id].data["source_primary"] == old_cover.entity_id
    assert entry.subentries[temperature_id].data["source_primary"] == old_temperature.entity_id

    # The apply endpoint refuses to guess when the grouped decision is omitted.
    await client.send_json({"id": 2, "type": "smart_device_manager/replacement_apply", **request})
    no_choice = await client.receive_json()
    assert no_choice["success"] is False
    assert no_choice["error"]["code"] == "missing_capabilities_require_choice"
    assert entry.subentries[parent_id].data["source_primary"] == old_cover.entity_id

    # A capability appearing after preview invalidates the reviewed missing list.
    transient_temperature = registry.async_get_or_create(
        "sensor", "mqtt", "transient_temperature",
        suggested_object_id="transient_temperature", device_id=new_device.id,
    )
    hass.states.async_set(
        transient_temperature.entity_id, "22.0",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )
    await client.send_json({
        "id": 3, "type": "smart_device_manager/replacement_apply",
        **request, "missing_action": "keep",
        "missing_capability_ids": [temperature_id],
    })
    stale = await client.receive_json()
    assert stale["success"] is False
    assert stale["error"]["code"] == "missing_capabilities_changed"
    assert entry.subentries[parent_id].data["source_primary"] == old_cover.entity_id
    registry.async_remove(transient_temperature.entity_id)

    await client.send_json({
        "id": 4, "type": "smart_device_manager/replacement_apply",
        **request, "missing_action": "keep",
        "missing_capability_ids": [temperature_id],
    })
    kept = await client.receive_json()
    assert kept["success"] is True, kept
    await hass.async_block_till_done()
    assert entry.subentries[parent_id].data["source_primary"] == new_cover.entity_id
    kept_data = entry.subentries[temperature_id].data
    assert kept_data["source_primary"] == old_temperature.entity_id
    assert kept_data["source_suspended"] is True
    assert kept_data["source_signature"]["device"] == ["example", "smart roller"]
    assert hass.states.get(logical_temperature).state == "unavailable"
    assert registry.async_get(logical_temperature).unique_id == original_unique_id

    # The old physical entity can disappear from HA's registry entirely; the
    # saved signature, not the stale source registry row, must drive recovery.
    registry.async_remove(old_temperature.entity_id)
    await hass.async_block_till_done()
    assert hass.states.get(logical_temperature).state == "unavailable"

    # A later physical device has both capabilities. The suspended capability
    # must be detected from its saved signature even if the old source is gone.
    richer_config = MockConfigEntry(domain="mqtt", title="Richer replacement")
    richer_config.add_to_hass(hass)
    richer_device = devices.async_get_or_create(
        config_entry_id=richer_config.entry_id,
        identifiers={("mqtt", "richer-roller")}, manufacturer="Example", model="Smart roller",
    )
    richer_cover = registry.async_get_or_create(
        "cover", "mqtt", "richer_cover", suggested_object_id="richer_cover", device_id=richer_device.id,
    )
    richer_temperature = registry.async_get_or_create(
        "sensor", "mqtt", "richer_temperature", suggested_object_id="richer_temperature", device_id=richer_device.id,
    )
    hass.states.async_set(new_cover.entity_id, "unavailable", {"device_class": "shutter"})
    hass.states.async_set(richer_cover.entity_id, "open", {"device_class": "shutter"})
    hass.states.async_set(
        richer_temperature.entity_id, "22.0",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )
    future = hass.states.get(new_cover.entity_id).last_changed + timedelta(minutes=6)
    monkeypatch.setattr(dt_util, "utcnow", lambda: future)

    from custom_components.smart_device_manager.core.replacement_detection import find_replacement_candidates
    proposals = find_replacement_candidates(hass, entry, set())
    temperature_proposal = next(
        item for item in proposals
        if item["logical_id"] == temperature_id and item["source_role"] == "primary"
    )
    assert any(item["entity_id"] == richer_temperature.entity_id for item in temperature_proposal["candidates"])

    await client.send_json({
        "id": 5, "type": "smart_device_manager/replacement_apply",
        "logical_id": parent_id, "source_role": "primary",
        "source_entity": new_cover.entity_id, "candidate_entity": richer_cover.entity_id,
    })
    restored = await client.receive_json()
    assert restored["success"] is True, restored
    await hass.async_block_till_done()
    assert entry.subentries[parent_id].data["source_primary"] == richer_cover.entity_id
    restored_data = entry.subentries[temperature_id].data
    assert restored_data["source_primary"] == richer_temperature.entity_id
    assert "source_suspended" not in restored_data
    assert restored_data["source_signature"]["device"] == ["example", "smart roller"]
    state = hass.states.get(logical_temperature)
    assert state is not None and float(state.state) == 22.0
    assert registry.async_get(logical_temperature).unique_id == original_unique_id


async def test_parent_replacement_blocks_unsafe_capability_deletion(hass):
    """Deletion is blocked while entity-registry restoration cannot be guaranteed."""
    from homeassistant.helpers import entity_registry as er
    from .test_logical import _setup, _sub

    entry = await _setup(hass, [_sub("Rolluik", "cover", "cover.old")])
    parent_id = next(iter(entry.subentries))
    flow = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "logical_device"), context={"source": "user"}
    )
    await hass.config_entries.subentries.async_configure(
        flow["flow_id"], {"creation_mode": "manual"}
    )
    await hass.config_entries.subentries.async_configure(
        flow["flow_id"],
        {"name": "Rolluik temperatuur", "type": "temperature", "logical_device_parent_id": parent_id},
    )
    result = await hass.config_entries.subentries.async_configure(
        flow["flow_id"], {"source_primary": "sensor.old"}
    )
    assert result["type"] == "create_entry", result
    await hass.async_block_till_done()
    child_id = next(key for key in entry.subentries if key != parent_id)
    entity_id = "sensor.sdm_rolluik_temperatuur"
    registry = er.async_get(hass)
    original_data = dict(entry.subentries[child_id].data)
    assert registry.async_get(entity_id) is not None

    with pytest.raises(ValueError, match="parent_replacement_delete_unsafe"):
        api._apply_subentry_source_updates(
            hass, entry, [], [{"logical_id": child_id, "entity_id": entity_id}], "delete"
        )

    assert entry.subentries[child_id].data == original_data
    assert registry.async_get(entity_id) is not None


async def test_parent_replacement_restores_all_sources_if_one_subentry_update_fails(
    hass, monkeypatch
):
    """A failed write after the first capability restores the complete parent."""
    import pytest

    from .test_logical import _setup, _sub

    entry = await _setup(hass, [_sub("Rolluik", "cover", "cover.old")])
    parent_id = next(iter(entry.subentries))
    flow = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "logical_device"), context={"source": "user"}
    )
    await hass.config_entries.subentries.async_configure(
        flow["flow_id"], {"creation_mode": "manual"}
    )
    flow = await hass.config_entries.subentries.async_configure(
        flow["flow_id"],
        {"name": "Rolluik temperatuur", "type": "temperature", "logical_device_parent_id": parent_id},
    )
    result = await hass.config_entries.subentries.async_configure(
        flow["flow_id"], {"source_primary": "sensor.old"}
    )
    assert result["type"] == "create_entry", result
    await hass.async_block_till_done()
    child_id = next(
        subentry_id for subentry_id in entry.subentries if subentry_id != parent_id
    )

    original_update = hass.config_entries.async_update_subentry
    update_count = 0

    def fail_second_update(config_entry, subentry, *, data):
        nonlocal update_count
        update_count += 1
        if update_count == 2:
            raise RuntimeError("controlled update failure")
        return original_update(config_entry, subentry, data=data)

    monkeypatch.setattr(
        hass.config_entries, "async_update_subentry", fail_second_update
    )
    mappings = [
        {
            "subentry": entry.subentries[parent_id],
            "source_role": "primary",
            "candidate_entity": "cover.new",
        },
        {
            "subentry": entry.subentries[child_id],
            "source_role": "primary",
            "candidate_entity": "sensor.new",
        },
    ]

    with pytest.raises(ValueError, match="parent_replacement_update_failed"):
        api._apply_subentry_source_updates(hass, entry, mappings)

    assert entry.subentries[parent_id].data["source_primary"] == "cover.old"
    assert entry.subentries[child_id].data["source_primary"] == "sensor.old"
    await hass.async_block_till_done()
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_manual_reference_skip_api_revalidates_and_persists_unlinked_zigbee_reference(
    hass, hass_ws_client, monkeypatch
):
    """A skip is accepted only for a current unlinked Zigbee YAML reference."""
    from .test_logical import _setup

    entry = await _setup(hass, [])
    reference = {
        "entity_id": "light.unlinked_lamp",
        "path": "automations.yaml",
        "line": 23,
        "field": "automation[0].action[0].target.entity_id",
        "sdm_link_status": "zigbee_device_not_linked",
    }
    monkeypatch.setattr(
        api,
        "async_build_overview",
        lambda *_args, **_kwargs: _async_overview(reference),
    )
    reference_id = api.manual_yaml_reference_id(
        "unlinked_zigbee_entity", reference
    )
    client = await hass_ws_client(hass)
    await client.send_json({
        "id": 1,
        "type": "smart_device_manager/manual_reference_ignore",
        "reference_id": reference_id,
        "kind": "unlinked_zigbee_entity",
        "ignored": True,
    })
    response = await client.receive_json()

    assert response["success"] is True
    ignored = entry.runtime_data.storage.list_manual_reference_ignores()
    assert ignored[reference_id]["path"] == "automations.yaml"
    assert ignored[reference_id]["entity_id"] == "light.unlinked_lamp"


async def _async_overview(reference):
    return {
        "configuration_discovery": {
            "yaml_entity_references": {
                "zigbee_entity_references": [reference],
                "device_references": [],
            }
        }
    }


async def test_legacy_reference_skip_accepts_sibling_capability_of_selected_device(
    hass, hass_ws_client, monkeypatch
):
    """A parent-device review includes legacy references for every capability."""
    from .test_logical import _setup, _sub

    entry = await _setup(hass, [
        _sub("Rolluik", "cover", "cover.physical", parent_id="parent-cover"),
        _sub("Positie", "sensor", "sensor.physical_position", parent_id="parent-cover"),
    ])
    logical_ids = list(entry.subentries)
    reference = {
        "device_id": "physical-device-id",
        "path": "automations.yaml",
        "line": 31,
        "field": "automation[0].trigger[0].device_id",
        "sdm_matches": [{"logical_device_id": logical_ids[1]}],
    }

    async def fake_overview(*_args, **_kwargs):
        return {
            "logical_devices": [
                {"id": logical_ids[0], "parent_id": "parent-cover"},
                {"id": logical_ids[1], "parent_id": "parent-cover"},
            ],
            "configuration_discovery": {
                "yaml_entity_references": {
                    "device_references": [reference],
                    "zigbee_entity_references": [],
                }
            },
        }

    monkeypatch.setattr(api, "async_build_overview", fake_overview)
    reference_id = api.manual_yaml_reference_id("legacy_device", reference)
    client = await hass_ws_client(hass)
    await client.send_json({
        "id": 1,
        "type": "smart_device_manager/manual_reference_ignore",
        "reference_id": reference_id,
        "kind": "legacy_device",
        "logical_id": logical_ids[0],
        "ignored": True,
    })
    response = await client.receive_json()

    assert response["success"] is True
    assert reference_id in entry.runtime_data.storage.list_manual_reference_ignores()


async def test_physical_device_migration_collects_only_exact_device_sources_across_parents(
    hass, monkeypatch
):
    """One HA device spans multiple SDM parents without pulling in sibling hardware."""
    captured = {}

    async def fake_dashboard_preflight(
        _hass, _inventory, logical_devices, *, logical_device_ids,
        physical_device_id=None, inventory_is_fresh=False,
    ):
        captured["dashboard_ids"] = set(logical_device_ids)
        captured["physical_device_id"] = physical_device_id
        return {
            "scan_status": "complete",
            "scan_issues": [],
            "items": [],
            "ready": 0,
            "blocked": 0,
            "changes": [],
        }

    monkeypatch.setattr(
        yaml_api, "async_prepare_dashboard_storage_changes", fake_dashboard_preflight
    )
    devices = [
        {
            "id": "logical-light",
            "parent_id": "parent-light",
            "parent_name": "Lamp",
            "name": "Lamp",
            "entity_id": "light.sdm_lamp",
            "sources": [
                {
                    "kind": "entity", "id": "light.physical_light",
                    "device_id": "ha-device-hue", "device_name": "Hue Outdoor Sensor",
                    "ignored": False,
                },
                {
                    "kind": "entity", "id": "sensor.other_hardware",
                    "device_id": "ha-device-other", "device_name": "Other hardware",
                    "ignored": False,
                },
            ],
        },
        {
            "id": "logical-temperature",
            "parent_id": "parent-temperature",
            "parent_name": "Temperatuur",
            "name": "Temperatuur",
            "entity_id": "sensor.sdm_temperature",
            "sources": [{
                "kind": "entity", "id": "sensor.physical_temperature",
                "device_id": "ha-device-hue", "device_name": "Hue Outdoor Sensor",
                "ignored": False,
            }],
        },
        {
            "id": "logical-zigbee",
            "parent_id": "parent-zigbee",
            "parent_name": "Hue remote",
            "name": "Hue remote",
            "entity_id": "event.sdm_hue_remote",
            "sources": [{
                "kind": "zigbee", "id": "hue_remote",
                "device_id": "ha-device-hue", "device_name": "Hue Outdoor Sensor",
                "ignored": False,
            }],
        },
        {
            "id": "logical-other",
            "parent_id": "parent-other",
            "parent_name": "Andere hardware",
            "name": "Andere hardware",
            "entity_id": "switch.sdm_other",
            "sources": [{
                "kind": "entity", "id": "switch.physical_other",
                "device_id": "ha-device-other", "device_name": "Other hardware",
                "ignored": False,
            }],
        },
    ]

    def span(entity_id, path, line, start):
        return {
            "entity_id": entity_id,
            "path": path,
            "line": line,
            "field": "target.entity_id",
            "start_index": start,
            "end_index": start + len(entity_id),
            "style": None,
            "tag": "tag:yaml.org,2002:str",
        }

    overview = {
        "logical_devices": devices,
        "configuration_discovery": {
            "yaml_entity_references": {
                "scan_status": "complete",
                "source_spans": [
                    span("light.physical_light", "automations.yaml", 1, 0),
                    span("sensor.physical_temperature", "scripts.yaml", 2, 20),
                    span("sensor.other_hardware", "automations.yaml", 3, 40),
                    span("switch.physical_other", "scripts.yaml", 4, 60),
                ],
                "device_references": [{
                    "reference_id": "legacy-hue-device",
                    "device_id": "ha-device-hue",
                    "ignored": True,
                    "sdm_matches": [{"logical_device_id": "logical-zigbee"}],
                }],
                "dynamic_fields": [],
                "template_fields": [],
                "errors": [],
            },
        },
        "dashboard_entity_references": {},
        "ui_group_helpers": {
            "scan_status": "complete",
            "items": [],
            "excluded_config_entry_ids": [],
        },
    }

    plan, changes = await api._async_device_migration_plan(
        hass, overview, None, physical_device_id="ha-device-hue"
    )

    assert plan["physical_device_id"] == "ha-device-hue"
    assert plan["logical_device_name"] == "Hue Outdoor Sensor"
    assert set(plan["logical_device_ids"]) == {"logical-light", "logical-temperature", "logical-zigbee"}
    assert {item["id"] for item in plan["logical_device_capabilities"]} == {
        "logical-light", "logical-temperature", "logical-zigbee",
    }
    assert plan["legacy_device_references_pending"] == 0
    assert [item["reference_id"] for item in plan["legacy_device_references"]] == ["legacy-hue-device"]
    assert captured == {
        "dashboard_ids": {"logical-light", "logical-temperature", "logical-zigbee"},
        "physical_device_id": "ha-device-hue",
    }
    assert {
        item["entity_id"]: item["target_entity_id"] for item in plan["items"]
    } == {
        "light.physical_light": "light.sdm_lamp",
        "sensor.physical_temperature": "sensor.sdm_temperature",
    }
    assert plan["status"] == "ready_for_review"
    assert plan["blocked"] == 0
    assert changes == []


async def test_physical_device_migration_keeps_shared_source_ambiguity_blocked(
    hass, monkeypatch
):
    async def fake_dashboard_preflight(*_args, **_kwargs):
        return {
            "scan_status": "complete", "scan_issues": [], "items": [],
            "ready": 0, "blocked": 0, "changes": [],
        }

    monkeypatch.setattr(
        yaml_api, "async_prepare_dashboard_storage_changes", fake_dashboard_preflight
    )
    shared_source = {
        "kind": "entity",
        "id": "light.shared_physical",
        "device_id": "ha-device-shared",
        "device_name": "Shared hardware",
        "ignored": False,
    }
    overview = {
        "logical_devices": [
            {
                "id": "logical-one", "parent_id": "logical-one",
                "name": "One", "entity_id": "light.sdm_one",
                "sources": [dict(shared_source)],
            },
            {
                "id": "logical-two", "parent_id": "logical-two",
                "name": "Two", "entity_id": "light.sdm_two",
                "sources": [dict(shared_source)],
            },
        ],
        "configuration_discovery": {
            "yaml_entity_references": {
                "scan_status": "complete",
                "source_spans": [{
                    "entity_id": "light.shared_physical",
                    "path": "automations.yaml",
                    "line": 1,
                    "field": "target.entity_id",
                    "start_index": 0,
                    "end_index": len("light.shared_physical"),
                    "style": None,
                    "tag": "tag:yaml.org,2002:str",
                }],
                "device_references": [],
                "dynamic_fields": [{
                    "kind": "entity_reference",
                    "path": "scripts.yaml",
                    "line": 8,
                    "field": "variables.device",
                    "reason": "dynamic_value",
                    "literal_entity_id_hashes": [
                        hashlib.sha256(
                            "sensor.other_hardware".encode("utf-8")
                        ).hexdigest(),
                    ],
                }],
                "template_fields": [],
                "errors": [],
            },
        },
        "dashboard_entity_references": {},
        "ui_group_helpers": {
            "scan_status": "complete", "items": [], "excluded_config_entry_ids": [],
        },
    }

    plan, _changes = await api._async_device_migration_plan(
        hass, overview, None, physical_device_id="ha-device-shared"
    )

    assert plan["blocked"] >= 1
    assert plan["items"][0]["reason"] == "ambiguous_logical_target"
    assert plan["status"] == "review_required"


async def test_physical_device_apply_uses_shared_migration_lock_and_selector(
    hass, hass_ws_client, monkeypatch
):
    from .test_logical import _setup

    entry = await _setup(hass, [])
    storage = entry.runtime_data.storage
    observed = {}

    async def fake_overview(_hass, _entry, **_kwargs):
        observed["scan_locked"] = storage.migration_lock.locked()
        return {}

    async def fake_plan(
        _hass, _overview, logical_id, skip_dynamic_reference_ids=None,
        *, physical_device_id=None, dashboard_inventory_is_fresh=False,
    ):
        observed["logical_id"] = logical_id
        observed["physical_device_id"] = physical_device_id
        return (
            {
                "status": "ready_for_review",
                "ready": 1,
                "blocked": 0,
                "scan_complete": True,
                "unresolved_dynamic_references": 0,
                "invalid_skip_dynamic_reference_ids": [],
                "scan_errors": 0,
                "legacy_device_references_pending": 0,
                "dashboard_scan_status": "complete",
                "dashboard_blocked": 0,
                "group_scan_complete": True,
                "preexisting_sdm_reference_scan_complete": True,
                "logical_device_id": "logical-light",
                "logical_device_name": "Hue Outdoor Sensor",
                "physical_device_id": physical_device_id,
                "logical_device_capabilities": [{"id": "logical-light"}],
            },
            [],
        )

    async def fake_apply(_hass, passed_storage, plan, **_kwargs):
        observed["apply_locked"] = passed_storage.migration_lock.locked()
        observed["applied_physical_device_id"] = plan["physical_device_id"]
        return {"id": "physical-transaction", "status": "verified", "changed_items": 1}

    monkeypatch.setattr(yaml_api, "async_build_overview", fake_overview)
    monkeypatch.setattr(yaml_api, "_async_device_migration_plan", fake_plan)
    monkeypatch.setattr(yaml_api, "_async_apply_yaml_migration_locked", fake_apply)

    client = await hass_ws_client(hass)
    await client.send_json({
        "id": 1,
        "type": "smart_device_manager/yaml_migration_apply_device",
        "physical_device_id": "ha-device-hue",
    })
    result = await client.receive_json()

    assert result["success"] is True
    assert observed == {
        "scan_locked": True,
        "logical_id": None,
        "physical_device_id": "ha-device-hue",
        "apply_locked": True,
        "applied_physical_device_id": "ha-device-hue",
    }


def test_physical_device_migration_blocks_dynamic_reference_to_selected_source():
    import hashlib

    from custom_components.smart_device_manager.core.migration import build_yaml_migration_plan

    selected = {
        "id": "logical-selected",
        "name": "Selected",
        "entity_id": "light.sdm_selected",
        "sources": [{
            "kind": "entity", "id": "light.physical_selected",
            "device_id": "ha-device-selected", "ignored": False,
        }],
    }
    unrelated = {
        "id": "logical-unrelated",
        "name": "Unrelated",
        "entity_id": "switch.sdm_unrelated",
        "sources": [{
            "kind": "entity", "id": "switch.physical_unrelated",
            "device_id": "ha-device-unrelated", "ignored": False,
        }],
    }
    discovery = {
        "scan_status": "complete",
        "source_spans": [],
        "dynamic_fields": [{
            "kind": "entity_reference",
            "path": "automations.yaml",
            "line": 4,
            "field": "variables.target",
            "reason": "dynamic_value",
            "literal_entity_id_hashes": [
                hashlib.sha256("light.physical_selected".encode("utf-8")).hexdigest(),
            ],
        }],
        "template_fields": [],
        "errors": [],
    }

    plan = build_yaml_migration_plan(
        discovery,
        [selected, unrelated],
        logical_device_ids={"logical-selected"},
        physical_device_id="ha-device-selected",
        logical_device_name="Selected hardware",
    )

    assert plan["unresolved_dynamic_references"] == 1
    assert plan["status"] == "review_required"
    assert len(plan["dynamic_references"]) == 1



async def test_replacement_history_rolls_back_multiple_generations_in_reverse_order(
    hass, hass_ws_client, monkeypatch
):
    """Three successive replacements remain individually reversible."""
    from homeassistant.helpers import entity_registry as er
    from pytest_homeassistant.common import MockConfigEntry
    from .test_logical import _setup, _sub
    from custom_components.smart_device_manager.adapters.zigbee2mqtt import (
        Zigbee2MqttAdapter,
    )

    # MQTT is intentionally absent in this test. Prevent the adapter's
    # periodic connection retry; retry scheduling is unrelated to rollback
    # history and would otherwise leave a timer behind in the HA test loop.
    monkeypatch.setattr(Zigbee2MqttAdapter, "_schedule_retry", lambda _self: None)

    config = MockConfigEntry(domain="mqtt", title="Physical devices")
    config.add_to_hass(hass)
    registry = er.async_get(hass)
    sources = []
    for index in range(3):
        item = registry.async_get_or_create(
            "switch", "mqtt", f"replacement_{index}",
            suggested_object_id=f"replacement_{index}",
        )
        hass.states.async_set(item.entity_id, "off")
        sources.append(item.entity_id)

    entry = await _setup(hass, [_sub("Werkbank", "switch", sources[0])])
    logical_id = next(iter(entry.subentries))
    client = await hass_ws_client(hass)

    for previous, candidate in zip(sources, sources[1:]):
        subentry = entry.subentries[logical_id]
        replacement_api._apply_subentry_source_updates(
            hass, entry, [{
                "subentry": subentry,
                "source_entity": previous,
                "candidate_entity": candidate,
                "source_role": "primary",
            }],
        )
        await hass.async_block_till_done()
        assert entry.subentries[logical_id].data["source_primary"] == candidate

    history = entry.subentries[logical_id].data["source_replacement_history"]
    assert len(history) == 2
    newest, oldest = history[-1], history[0]

    await client.send_json({
        "id": 1,
        "type": "smart_device_manager/replacement_rollback",
        "logical_id": logical_id,
        "transaction_id": newest["transaction_id"],
    })
    response = await client.receive_json()
    assert response["success"] is True, response
    assert entry.subentries[logical_id].data["source_primary"] == sources[1]
    retained_history = entry.subentries[logical_id].data["source_replacement_history"]
    assert len(retained_history) == 2
    rolled_back_newest = next(
        item for item in retained_history
        if item["transaction_id"] == newest["transaction_id"]
    )
    assert rolled_back_newest["status"] == "rolled_back"
    assert isinstance(rolled_back_newest.get("rolled_back_at"), str)
    assert oldest["transaction_id"] in {
        item["transaction_id"] for item in retained_history
        if item.get("status") != "rolled_back"
    }
    # Updating config subentries can schedule an integration reload; wait until
    # the next rollback request can safely acquire the loaded entry again.
    await hass.async_block_till_done()
    assert entry.state.name == "LOADED"

    await client.send_json({
        "id": 2,
        "type": "smart_device_manager/replacement_rollback",
        "logical_id": logical_id,
        "transaction_id": oldest["transaction_id"],
    })
    response = await client.receive_json()
    assert response["success"] is True, response
    assert entry.subentries[logical_id].data["source_primary"] == sources[0]
    retained_history = entry.subentries[logical_id].data["source_replacement_history"]
    assert len(retained_history) == 2
    assert {
        item["transaction_id"] for item in retained_history
    } == {newest["transaction_id"], oldest["transaction_id"]}
    assert all(item.get("status") == "rolled_back" for item in retained_history)
    assert all(isinstance(item.get("rolled_back_at"), str) for item in retained_history)



async def test_replacement_rollback_blocks_unavailable_previous_source(
    hass, hass_ws_client
):
    """A rollback must never reactivate a missing or unavailable old device."""
    from homeassistant.helpers import entity_registry as er
    from pytest_homeassistant.common import MockConfigEntry
    from .test_logical import _setup, _sub

    config = MockConfigEntry(domain="mqtt", title="Physical devices")
    config.add_to_hass(hass)
    registry = er.async_get(hass)
    old = registry.async_get_or_create(
        "switch", "mqtt", "old_switch", suggested_object_id="old_switch"
    )
    new = registry.async_get_or_create(
        "switch", "mqtt", "new_switch", suggested_object_id="new_switch"
    )
    hass.states.async_set(old.entity_id, "unavailable")
    hass.states.async_set(new.entity_id, "off")
    entry = await _setup(hass, [_sub("Werkbank", "switch", old.entity_id)])
    logical_id = next(iter(entry.subentries))
    replacement_api._apply_subentry_source_updates(
        hass, entry, [{
            "subentry": entry.subentries[logical_id],
            "source_entity": old.entity_id,
            "candidate_entity": new.entity_id,
            "source_role": "primary",
        }],
    )
    await hass.async_block_till_done()
    transaction_id = entry.subentries[logical_id].data["source_replacement_history"][-1]["transaction_id"]

    client = await hass_ws_client(hass)
    await client.send_json({
        "id": 1,
        "type": "smart_device_manager/replacement_rollback",
        "logical_id": logical_id,
        "transaction_id": transaction_id,
    })
    response = await client.receive_json()
    assert response["success"] is False
    assert response["error"]["code"] == "replacement_rollback_source_unavailable"
    assert entry.subentries[logical_id].data["source_primary"] == new.entity_id


def test_device_id_action_recognizes_existing_sdm_device_targets_without_remigrating(
    hass, monkeypatch
):
    from types import SimpleNamespace

    from custom_components.smart_device_manager import api_yaml_migration as yaml_api
    from custom_components.smart_device_manager.const import DOMAIN

    registry = SimpleNamespace(
        async_get=lambda entity_id: (
            SimpleNamespace(
                platform=DOMAIN,
                device_id={
                    "cover.sdm_synthetic_device_1": "sdm-device-synthetic_device-1",
                    "cover.sdm_synthetic_device_2": "sdm-device-synthetic_device-2",
                }[entity_id]
            )
        )
    )
    monkeypatch.setattr(yaml_api.er, "async_get", lambda _hass: registry)

    references = [
        {
            "device_id": device_id,
            "path": "automations.yaml",
            "line": line,
            "field": f"automation[0].actions[0].target.device_id[{index}]",
            "start_index": 100 + index * 40,
            "end_index": 136 + index * 40,
            "style": None,
            "tag": "tag:yaml.org,2002:str",
            "sdm_matches": [],
            "sdm_target_matches": [{
                "logical_device_id": logical_id,
                "logical_name": logical_name,
                "logical_entity_id": entity_id,
                "target_device_id": device_id,
            }],
        }
        for index, (device_id, logical_id, logical_name, entity_id, line) in enumerate([
            (
                "sdm-device-synthetic_device-1",
                "logical-synthetic_device-1",
                "Test Cover 1",
                "cover.sdm_synthetic_device_1",
                12,
            ),
            (
                "sdm-device-synthetic_device-2",
                "logical-synthetic_device-2",
                "Test Cover 2",
                "cover.sdm_synthetic_device_2",
                13,
            ),
        ])
    ]
    logical_devices = [
        {
            "id": "logical-synthetic_device-1",
            "name": "Test Cover 1",
            "entity_id": "cover.sdm_synthetic_device_1",
            "sources": [{"kind": "entity", "id": "cover.synthetic_device_1", "device_id": "physical-1"}],
        },
        {
            "id": "logical-synthetic_device-2",
            "name": "Test Cover 2",
            "entity_id": "cover.sdm_synthetic_device_2",
            "sources": [{"kind": "entity", "id": "cover.synthetic_device_2", "device_id": "physical-2"}],
        },
    ]

    items, remaining, pending, preexisting = yaml_api._device_id_migration_items(
        hass,
        references,
        logical_devices,
        {"logical-synthetic_device-1", "logical-synthetic_device-2"},
        None,
    )

    assert items == []
    assert remaining == []
    assert pending == 0
    assert [item["device_id"] for item in preexisting] == [
        "sdm-device-synthetic_device-1",
        "sdm-device-synthetic_device-2",
    ]
    assert all(item["status"] == "already_sdm_target" for item in preexisting)
    assert [item["restore_device_id"] for item in preexisting] == [
        "physical-1", "physical-2"
    ]



@pytest.mark.parametrize(
    ("mappings", "inventory", "expected"),
    [
        (
            [{"sdm_entity_id": "light.sdm_test", "original_entity_id": "light.test"}],
            {"light.sdm_test": {"status": "available", "entity_id": "light.test"}},
            "unchanged",
        ),
        (
            [{"sdm_entity_id": "light.sdm_test", "original_entity_id": "light.test"}],
            {"light.sdm_test": {"status": "available", "entity_id": "light.replacement"}},
            "changed",
        ),
        (
            [{"sdm_entity_id": "light.sdm_test", "original_entity_id": "light.test"}],
            {"light.sdm_test": {"status": "source_unknown"}},
            "unknown",
        ),
        ([], {}, "unknown"),
    ],
)
def test_rollback_source_change_status(mappings, inventory, expected):
    """Only a complete live match to the original source suppresses the mode choice."""
    assert yaml_api._rollback_source_change_status(mappings, inventory) == expected


async def test_preexisting_sdm_device_targets_are_resolved_without_overview_annotations(
    hass, monkeypatch,
):
    """Two distinct existing SDM switch devices are captured without overview metadata."""
    from homeassistant.helpers import entity_registry as er

    from .test_logical import _setup, _sub

    hass.states.async_set("switch.garage_physical_washer", "on")
    hass.states.async_set("switch.garage_physical_gate", "off")
    entry = await _setup(
        hass,
        [
            _sub("Garage switch washer", "switch", "switch.garage_physical_washer"),
            _sub("Garage switch gate", "switch", "switch.garage_physical_gate"),
        ],
    )
    registry = er.async_get(hass)
    entity_entries = {
        item.unique_id: item
        for item in registry.entities.values()
        if item.platform == yaml_api.DOMAIN
        and item.config_entry_id == entry.entry_id
    }
    logical_ids = list(entry.subentries)
    assert len(logical_ids) == 2
    logical_devices = []
    references = []
    for index, (logical_id, source_entity_id, physical_device_id) in enumerate((
        (logical_ids[0], "switch.garage_physical_washer", "physical-garage-washer"),
        (logical_ids[1], "switch.garage_physical_gate", "physical-garage-gate"),
    )):
        entity_entry = entity_entries[logical_id]
        assert entity_entry.device_id
        logical_devices.append({
            "id": logical_id,
            "name": f"Garage switch {index + 1}",
            "entity_id": entity_entry.entity_id,
            "sources": [{
                "id": source_entity_id,
                "kind": "entity",
                "role": "primary",
                "device_id": physical_device_id,
            }],
        })
        references.append({
            "device_id": entity_entry.device_id,
            "path": "automations.yaml",
            "line": index + 1,
            "field": f"automations[{index}].actions[0].device_id",
            "start_index": index * 100,
            "end_index": index * 100 + 36,
            "style": None,
            "tag": None,
        })

    items, remaining, pending, preexisting = yaml_api._device_id_migration_items(
        hass,
        references,
        logical_devices,
        set(logical_ids),
        None,
    )

    assert items == []
    assert remaining == []
    assert pending == 0
    assert len(preexisting) == 2
    assert all(item["status"] == "already_sdm_target" for item in preexisting)
    assert [item["restore_device_id"] for item in preexisting] == [
        "physical-garage-washer",
        "physical-garage-gate",
    ]
    assert [item["device_id"] for item in preexisting] == [
        references[0]["device_id"],
        references[1]["device_id"],
    ]

    # Exercise the complete planner path as well: neither reference carries
    # the optional overview sdm_target_matches annotation.
    async def fake_dashboard(*_args, **_kwargs):
        return {
            "scan_status": "complete",
            "items": [],
            "ready": 0,
            "total": 0,
            "selected_reference_ids": [],
            "skipped_references": [],
            "blocked": 0,
            "scan_issues": [],
            "changes": [],
        }

    monkeypatch.setattr(
        yaml_api, "async_prepare_dashboard_storage_changes", fake_dashboard
    )
    monkeypatch.setattr(
        yaml_api,
        "build_ui_group_migration_plan_for_sources",
        lambda *_args, **_kwargs: {
            "items": [],
            "ready": 0,
            "blocked": 0,
            "excluded": 0,
            "scan_complete": True,
            "total": 0,
            "selected_reference_ids": [],
            "selected_reference_count": 0,
            "skipped_references": [],
        },
    )
    logical_devices[0]["parent_id"] = logical_ids[0]
    logical_devices[0]["parent_name"] = "Garage lighting"
    logical_devices[1]["parent_id"] = logical_ids[0]
    logical_devices[1]["parent_name"] = "Garage lighting"
    overview = {
        "logical_devices": logical_devices,
        "configuration_discovery": {
            "yaml_entity_references": {
                "scan_status": "complete",
                "references": [],
                "source_spans": [],
                "device_references": references,
                "entity_registry_references": [],
                "dynamic_fields": [],
                "template_fields": [],
                "errors": [],
            },
        },
        "dashboard_entity_references": {
            "scan_status": "complete",
            "references": [],
            "dynamic_references": [],
            "skipped": [],
        },
        "ui_group_helpers": {
            "scan_status": "complete",
            "items": [],
            "excluded_config_entry_ids": [],
        },
    }

    plan, dashboard_changes = await yaml_api._async_device_migration_plan(
        hass,
        overview,
        logical_ids[0],
        dashboard_inventory_is_fresh=True,
    )

    assert dashboard_changes == []
    assert plan["status"] == "nothing_to_migrate"
    assert plan["ready"] == 0
    assert plan["total"] == 0
    assert plan["preexisting_sdm_reference_count"] == 2
    assert len(plan["preexisting_sdm_device_references"]) == 2

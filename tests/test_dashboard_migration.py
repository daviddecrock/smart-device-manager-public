"""Tests for conservative Lovelace dashboard migration planning."""

from custom_components.smart_device_manager.core import dashboard_migration
from custom_components.smart_device_manager.core.dashboard_migration import (
    async_prepare_dashboard_storage_changes,
    build_dashboard_config_migration,
)


def _reference(entity_id, location, **extra):
    return {
        "entity_id": entity_id,
        "location": location,
        "in_code": False,
        "dashboard": "lovelace",
        "dashboard_title": "Home",
        "view_index": 0,
        "view_title": "Rolluiken",
        **extra,
    }


async def test_fresh_dashboard_inventory_is_reused_without_a_second_scan(
    hass, monkeypatch
):
    from types import SimpleNamespace

    from homeassistant.components.lovelace.const import LOVELACE_DATA
    from custom_components.smart_device_manager import dashboards

    hass.data[LOVELACE_DATA] = SimpleNamespace(dashboards={})

    async def unexpected_rescan(_hass):
        raise AssertionError("fresh request-local dashboard inventory was rescanned")

    monkeypatch.setattr(
        dashboards,
        "async_discover_dashboard_entity_references",
        unexpected_rescan,
    )
    result = await async_prepare_dashboard_storage_changes(
        hass,
        {
            "scan_status": "complete",
            "references": [],
            "dynamic_references": [],
            "skipped": [],
        },
        [{
            "id": "logical-cover",
            "entity_id": "cover.sdm_cover",
            "sources": [{
                "kind": "entity",
                "id": "cover.physical",
                "ignored": False,
            }],
        }],
        logical_device_ids={"logical-cover"},
        inventory_is_fresh=True,
    )

    assert result["scan_status"] == "complete"
    assert result["status"] == "nothing_to_migrate"
    assert result["items"] == []


def test_rewrites_only_exact_supported_entity_fields():
    config = {
        "views": [{
            "cards": [
                {"type": "tile", "entity": "cover.physical"},
                {"type": "entities", "entities": ["cover.physical"]},
                {"type": "custom:button-card", "tap_action": {
                    "action": "call-service",
                    "target": {"entity_id": "cover.physical"},
                }},
            ],
        }],
    }
    references = [
        _reference("cover.physical", "views[0].cards[0].entity"),
        _reference("cover.physical", "views[0].cards[1].entities[0]"),
        _reference("cover.physical", "views[0].cards[2].tap_action.target.entity_id"),
    ]

    result = build_dashboard_config_migration(
        config, references, {"cover.physical": "cover.sdm_rolluik"}
    )

    assert result["status"] == "ready_for_review"
    assert result["ready"] == 3
    assert result["blocked"] == 0
    assert result["migrated_config"]["views"][0]["cards"][0]["entity"] == (
        "cover.sdm_rolluik"
    )
    assert result["migrated_config"]["views"][0]["cards"][1]["entities"] == [
        "cover.sdm_rolluik"
    ]
    assert result["migrated_config"]["views"][0]["cards"][2]["tap_action"]["target"][
        "entity_id"
    ] == "cover.sdm_rolluik"
    assert config["views"][0]["cards"][0]["entity"] == "cover.physical"


def test_embedded_template_reference_blocks_entire_dashboard():
    config = {
        "views": [{
            "cards": [
                {"type": "tile", "entity": "cover.physical"},
                {"type": "markdown", "content": "{{ states('cover.physical') }}"},
            ],
        }],
    }
    references = [
        _reference("cover.physical", "views[0].cards[0].entity"),
        _reference(
            "cover.physical",
            "views[0].cards[1].content",
            in_code=True,
        ),
    ]

    result = build_dashboard_config_migration(
        config, references, {"cover.physical": "cover.sdm_rolluik"}
    )

    assert result["status"] == "review_required"
    assert result["ready"] == 0
    assert result["blocked"] == 1
    assert result["migrated_config"] is None
    assert config["views"][0]["cards"][0]["entity"] == "cover.physical"


def test_unknown_dashboard_field_blocks_instead_of_text_replacement():
    config = {
        "views": [{
            "cards": [{"type": "markdown", "content": "cover.physical"}],
        }],
    }
    result = build_dashboard_config_migration(
        config,
        [_reference("cover.physical", "views[0].cards[0].content")],
        {"cover.physical": "cover.sdm_rolluik"},
    )
    assert result["status"] == "review_required"
    assert result["items"][0]["reason"] == "dashboard_field_not_supported"
    assert result["migrated_config"] is None


def test_ambiguous_mapping_blocks_dashboard():
    config = {"views": [{"cards": [{"type": "tile", "entity": "cover.physical"}]}]}
    result = build_dashboard_config_migration(
        config,
        [_reference("cover.physical", "views[0].cards[0].entity")],
        {"cover.physical": ["cover.sdm_one", "cover.sdm_two"]},
    )
    assert result["status"] == "review_required"
    assert result["items"][0]["reason"] == "ambiguous_or_missing_logical_target"
    assert result["migrated_config"] is None


def test_missing_exact_dashboard_location_blocks_partial_dashboard_update():
    config = {"views": [{"cards": [{"type": "tile", "entity": "cover.physical"}]}]}
    result = build_dashboard_config_migration(
        config,
        [
            _reference("cover.physical", "views[0].cards[0].entity"),
            _reference("cover.physical", "views[0].cards[1].entity"),
        ],
        {"cover.physical": "cover.sdm_rolluik"},
    )
    assert result["status"] == "review_required"
    assert result["items"][1]["reason"] == "dashboard_reference_location_missing"
    assert result["migrated_config"] is None




def test_partial_partition_ignores_origin_mapping_when_building_dashboard_targets():
    from custom_components.smart_device_manager.core.dashboard_migration import (
        _build_dashboard_source_mappings,
    )

    logical_devices = [
        {
            "id": "origin-capability",
            "entity_id": "cover.sdm_original",
            "sources": [{"kind": "entity", "id": "cover.physical"}],
        },
        {
            "id": "partial-child-capability",
            "entity_id": "cover.sdm_partial",
            "sources": [{"kind": "entity", "id": "cover.physical"}],
        },
    ]

    mappings = _build_dashboard_source_mappings(
        logical_devices,
        ignore_logical_device_ids={"origin-capability"},
    )

    assert mappings == {"cover.physical": ["cover.sdm_partial"]}


def test_partial_partition_keeps_unrelated_dashboard_target_ambiguity():
    from custom_components.smart_device_manager.core.dashboard_migration import (
        _build_dashboard_source_mappings,
    )

    logical_devices = [
        {
            "id": "origin-capability",
            "entity_id": "cover.sdm_original",
            "sources": [{"kind": "entity", "id": "cover.physical"}],
        },
        {
            "id": "partial-child-capability",
            "entity_id": "cover.sdm_partial",
            "sources": [{"kind": "entity", "id": "cover.physical"}],
        },
        {
            "id": "unrelated-capability",
            "entity_id": "cover.sdm_other",
            "sources": [{"kind": "entity", "id": "cover.physical"}],
        },
    ]

    mappings = _build_dashboard_source_mappings(
        logical_devices,
        ignore_logical_device_ids={"origin-capability"},
    )

    assert mappings == {
        "cover.physical": ["cover.sdm_partial", "cover.sdm_other"]
    }



def test_selecting_one_of_two_identical_dashboard_references_changes_only_that_location():
    config = {
        "views": [{
            "cards": [
                {"type": "tile", "entity": "cover.physical"},
                {"type": "tile", "entity": "cover.physical"},
            ],
        }],
    }
    references = [
        _reference("cover.physical", "views[0].cards[0].entity"),
        _reference("cover.physical", "views[0].cards[1].entity"),
    ]

    result = build_dashboard_config_migration(
        config, references[:1], {"cover.physical": "cover.sdm_rolluik"}
    )

    assert result["status"] == "ready_for_review"
    assert result["ready"] == 1
    assert result["migrated_config"]["views"][0]["cards"] == [
        {"type": "tile", "entity": "cover.sdm_rolluik"},
        {"type": "tile", "entity": "cover.physical"},
    ]
    assert config["views"][0]["cards"][0]["entity"] == "cover.physical"
    assert config["views"][0]["cards"][1]["entity"] == "cover.physical"


def test_duplicate_dashboard_location_is_blocked_as_ambiguous():
    config = {"views": [{"cards": [{"type": "tile", "entity": "cover.physical"}]}]}
    references = [
        _reference("cover.physical", "views[0].cards[0].entity"),
        _reference("cover.physical", "views[0].cards[0].entity"),
    ]

    result = build_dashboard_config_migration(
        config, references, {"cover.physical": "cover.sdm_rolluik"}
    )

    assert result["status"] == "review_required"
    assert result["blocked"] == 1
    assert result["migrated_config"] is None
    assert result["items"][1]["reason"] == "dashboard_reference_location_ambiguous"

async def test_storage_dashboard_migrates_and_rolls_back_with_yaml_transaction(hass):
    import json
    from pathlib import Path
    from types import SimpleNamespace

    from homeassistant.components.lovelace.const import LOVELACE_DATA
    from homeassistant.components.lovelace.dashboard import LovelaceStorage

    from custom_components.smart_device_manager.core.dashboard_migration import (
        _prepare_storage_envelope,
        async_prepare_dashboard_storage_changes,
    )
    from custom_components.smart_device_manager.core.migration_execution import (
        async_apply_yaml_migration,
        async_rollback_yaml_migration,
    )
    from custom_components.smart_device_manager.core.storage import SDMStorage

    config = {
        "views": [{
            "title": "Rolluiken",
            "cards": [
                {"type": "tile", "entity": "cover.physical"},
                {"type": "tile", "entity": "cover.physical"},
            ],
        }],
    }
    dashboard = LovelaceStorage(hass, None)
    store = dashboard._store
    envelope = {
        "version": store.version,
        "minor_version": store.minor_version,
        "key": store.key,
        "data": {"config": config},
    }
    _save_mode, serialized = _prepare_storage_envelope(store, envelope)
    storage_path = Path(store.path)
    storage_path.parent.mkdir(parents=True, exist_ok=True)
    storage_path.write_text(
        serialized if isinstance(serialized, str) else serialized.decode("utf-8"),
        encoding="utf-8",
    )
    dashboard._data = {"config": config}
    hass.data[LOVELACE_DATA] = SimpleNamespace(dashboards={None: dashboard})

    inventory = {
        "scan_status": "complete",
        "references": [{
            "entity_id": "cover.physical",
            "dashboard": None,
            "dashboard_title": "Overzicht",
            "view_index": 0,
            "view_title": "Rolluiken",
            "location": "views[0].cards[0].entity",
            "card_type": "tile",
            "card_name": "",
            "in_code": False,
            "edit": "/lovelace/0?edit=1",
        }],
    }
    devices = [{
        "id": "logical-cover",
        "name": "Rolluik",
        "entity_id": "cover.sdm_rolluik",
        "sources": [{
            "kind": "entity",
            "id": "cover.physical",
            "ignored": False,
        }],
    }]

    preview = await async_prepare_dashboard_storage_changes(
        hass, inventory, devices, "logical-cover"
    )
    assert preview["status"] == "ready_for_review"
    assert preview["ready"] == 2
    assert len(preview["items"]) == 2
    selected_item = next(
        item for item in preview["items"]
        if item["location"] == "views[0].cards[0].entity"
    )
    prepared = await async_prepare_dashboard_storage_changes(
        hass, inventory, devices, "logical-cover",
        selected_reference_ids=[selected_item["item_id"]],
    )
    assert prepared["status"] == "ready_for_review"
    assert prepared["ready"] == 1
    assert prepared["total"] == 2
    assert len(prepared["skipped_references"]) == 1
    assert len(prepared["changes"]) == 1

    plan = {
        "status": "ready_for_review",
        "scan_complete": True,
        "blocked": 0,
        "unresolved_dynamic_references": 0,
        "scan_errors": 0,
        "ready": 1,
        "writes_performed": 0,
        "logical_device_id": "logical-cover",
        "logical_device_name": "Rolluik",
        "items": [],
        "dashboard_references": prepared["items"],
        "dashboard_selected_reference_ids": prepared["selected_reference_ids"],
    }
    storage = SDMStorage(hass)
    await storage.async_load()

    transaction = await async_apply_yaml_migration(
        hass,
        storage,
        plan,
        include_dashboards=True,
        dashboard_changes=prepared["changes"],
    )
    assert transaction["status"] == "verified"
    decisions = transaction["metadata"]["dashboard_reference_decisions"]
    assert sum(item["decision"] == "selected" for item in decisions) == 1
    assert sum(item["decision"] == "skipped" for item in decisions) == 1
    migrated = await dashboard.async_load(False)
    assert migrated["views"][0]["cards"][0]["entity"] == "cover.sdm_rolluik"
    assert migrated["views"][0]["cards"][1]["entity"] == "cover.physical"

    # A user edits the migrated card and adds another card after SDM's write.
    current_envelope = json.loads(storage_path.read_text(encoding="utf-8"))
    current_config = current_envelope["data"]["config"]
    current_config["views"][0]["cards"][0]["name"] = "Handmatig aangepast"
    current_config["views"][0]["cards"].append({
        "type": "entities", "entities": ["light.new"]
    })
    storage_path.write_text(
        json.dumps(current_envelope, ensure_ascii=False),
        encoding="utf-8",
    )

    restored = await async_rollback_yaml_migration(
        hass, storage, transaction["id"]
    )
    assert restored["status"] == "rolled_back"
    assert restored["rollback_verification"]["success"] is True
    final_config = await dashboard.async_load(False)
    assert final_config["views"][0]["cards"][0]["entity"] == "cover.physical"
    assert final_config["views"][0]["cards"][0]["name"] == "Handmatig aangepast"
    assert final_config["views"][0]["cards"][1]["entity"] == "cover.physical"
    assert final_config["views"][0]["cards"][2] == {
        "type": "entities", "entities": ["light.new"]
    }


async def test_yaml_dashboard_migrates_and_rolls_back_with_yaml_transaction(hass):
    from pathlib import Path
    from types import SimpleNamespace

    from homeassistant.components.lovelace.const import LOVELACE_DATA
    from homeassistant.components.lovelace.dashboard import LovelaceYAML

    from custom_components.smart_device_manager.core.dashboard_migration import (
        async_prepare_dashboard_storage_changes,
    )
    from custom_components.smart_device_manager.core.migration_execution import (
        async_apply_yaml_migration,
        async_rollback_yaml_migration,
    )
    from custom_components.smart_device_manager.core.storage import SDMStorage

    dashboard_file = Path(hass.config.config_dir) / "dashboards" / "rolluiken.yaml"
    dashboard_file.parent.mkdir(parents=True, exist_ok=True)
    original_text = (
        "views:\n"
        "  - title: Rolluiken\n"
        "    cards:\n"
        "      - type: tile\n"
        "        entity: cover.physical\n"
    )
    dashboard_file.write_text(original_text, encoding="utf-8")
    dashboard_config = {
        "url_path": "rolluiken",
        "title": "Rolluiken",
        "mode": "yaml",
        "filename": "dashboards/rolluiken.yaml",
        "require_admin": False,
        "show_in_sidebar": True,
    }
    dashboard = LovelaceYAML(hass, "rolluiken", dashboard_config)
    hass.data[LOVELACE_DATA] = SimpleNamespace(
        dashboards={"rolluiken": dashboard}
    )

    inventory = {
        "scan_status": "complete",
        "references": [{
            "entity_id": "cover.physical",
            "dashboard": "rolluiken",
            "dashboard_title": "Rolluiken",
            "view_index": 0,
            "view_title": "Rolluiken",
            "location": "cards[0].entity",
            "card_type": "tile",
            "card_name": "",
            "in_code": False,
            "edit": "/rolluiken/0?edit=1",
        }],
    }
    devices = [{
        "id": "logical-cover-yaml",
        "name": "Rolluik YAML",
        "entity_id": "cover.sdm_rolluik",
        "sources": [{
            "kind": "entity",
            "id": "cover.physical",
            "ignored": False,
        }],
    }]

    prepared = await async_prepare_dashboard_storage_changes(
        hass, inventory, devices, "logical-cover-yaml"
    )
    assert prepared["status"] == "ready_for_review"
    assert prepared["ready"] == 1
    assert prepared["blocked"] == 0
    assert prepared["changes"][0]["kind"] == "yaml_dashboard"

    plan = {
        "status": "ready_for_review",
        "scan_complete": True,
        "blocked": 0,
        "unresolved_dynamic_references": 0,
        "scan_errors": 0,
        "ready": 1,
        "writes_performed": 0,
        "logical_device_id": "logical-cover-yaml",
        "logical_device_name": "Rolluik YAML",
        "items": [],
        "dashboard_references": prepared["items"],
        "dashboard_selected_reference_ids": prepared["selected_reference_ids"],
    }
    storage = SDMStorage(hass)
    await storage.async_load()

    transaction = await async_apply_yaml_migration(
        hass,
        storage,
        plan,
        include_dashboards=True,
        dashboard_changes=prepared["changes"],
    )
    assert transaction["status"] == "verified"
    assert "cover.sdm_rolluik" in dashboard_file.read_text(encoding="utf-8")
    migrated = await dashboard.async_load(True)
    assert migrated["views"][0]["cards"][0]["entity"] == "cover.sdm_rolluik"
    dashboard_file.write_text(
        original_text.replace(
            "entity: cover.physical",
            "entity: cover.sdm_rolluik\n        name: Handmatig aangepast",
        ),
        encoding="utf-8",
    )

    restored = await async_rollback_yaml_migration(
        hass, storage, transaction["id"]
    )
    assert restored["status"] == "rolled_back"
    assert restored["rollback_verification"]["success"] is True
    final_text = dashboard_file.read_text(encoding="utf-8")
    assert "entity: cover.physical" in final_text
    assert "name: Handmatig aangepast" in final_text
    original = await dashboard.async_load(True)
    assert original["views"][0]["cards"][0]["entity"] == "cover.physical"
    assert original["views"][0]["cards"][0]["name"] == "Handmatig aangepast"


async def test_empty_storage_dashboard_is_treated_as_home_assistant_auto_generated(hass):
    from types import SimpleNamespace

    from homeassistant.components.lovelace.const import (
        LOVELACE_DATA,
        ConfigNotFound,
    )

    from custom_components.smart_device_manager.dashboards import (
        async_discover_dashboard_entity_references,
    )

    class EmptyStorageDashboard:
        mode = "storage"
        config = {"title": "Overzicht"}

        async def async_load(self, force):
            raise ConfigNotFound

    hass.config.recovery_mode = False
    hass.data[LOVELACE_DATA] = SimpleNamespace(
        dashboards={None: EmptyStorageDashboard()}
    )

    inventory = await async_discover_dashboard_entity_references(hass)

    assert inventory["scan_status"] == "complete"
    assert inventory["references"] == []
    assert inventory["dynamic_references"] == []
    assert inventory["skipped"] == []
    assert inventory["auto_generated"] == [{
        "url_path": None,
        "title": "Overzicht",
        "mode": "storage",
    }]


async def test_storage_dashboard_config_not_found_in_recovery_mode_still_blocks(hass):
    from types import SimpleNamespace

    from homeassistant.components.lovelace.const import (
        LOVELACE_DATA,
        ConfigNotFound,
    )

    from custom_components.smart_device_manager.dashboards import (
        async_discover_dashboard_entity_references,
    )

    class EmptyStorageDashboard:
        mode = "storage"
        config = {"title": "Overzicht"}

        async def async_load(self, force):
            raise ConfigNotFound

    hass.config.recovery_mode = True
    hass.data[LOVELACE_DATA] = SimpleNamespace(
        dashboards={None: EmptyStorageDashboard()}
    )

    inventory = await async_discover_dashboard_entity_references(hass)

    assert inventory["scan_status"] == "partial"
    assert inventory["skipped"][0]["reason"] == "load_error"
    assert inventory["skipped"][0]["error_type"] == "ConfigNotFound"


async def test_unresolved_dashboard_template_blocks_device_migration(hass):
    from types import SimpleNamespace

    from homeassistant.components.lovelace.const import LOVELACE_DATA

    from custom_components.smart_device_manager.core.dashboard_migration import (
        async_prepare_dashboard_storage_changes,
    )
    from custom_components.smart_device_manager.dashboards import (
        async_discover_dashboard_entity_references,
    )

    class Dashboard:
        mode = "storage"
        config = {"title": "Dashboard"}

        async def async_load(self, force):
            return {
                "views": [{
                    "title": "Overzicht",
                    "cards": [{
                        "type": "markdown",
                        "content": "{{ states('cover.physical') }}",
                    }],
                }],
            }

    hass.data[LOVELACE_DATA] = SimpleNamespace(
        dashboards={None: Dashboard()}
    )
    inventory = await async_discover_dashboard_entity_references(hass)
    assert len(inventory["dynamic_references"]) == 1

    devices = [{
        "id": "logical-cover-dynamic",
        "name": "Rolluik",
        "entity_id": "cover.sdm_rolluik",
        "sources": [{
            "kind": "entity",
            "id": "cover.physical",
            "ignored": False,
        }],
    }]
    prepared = await async_prepare_dashboard_storage_changes(
        hass, inventory, devices, "logical-cover-dynamic"
    )

    assert prepared["status"] == "review_required"
    assert prepared["blocked"] == 1
    assert prepared["changes"] == []
    assert prepared["items"][0]["reason"] == (
        "dashboard_dynamic_reference_not_reviewed"
    )



async def test_partial_combined_yaml_and_dashboard_write_is_fully_rolled_back(
    hass, monkeypatch
):
    """A failure after both disk writes must restore files and active dashboard state."""
    from pathlib import Path
    from types import SimpleNamespace

    import pytest

    from homeassistant.components.lovelace.const import LOVELACE_DATA
    from homeassistant.components.lovelace.dashboard import LovelaceStorage

    from custom_components.smart_device_manager.core import migration_execution
    from custom_components.smart_device_manager.core.dashboard_migration import (
        _prepare_storage_envelope,
        async_prepare_dashboard_storage_changes,
    )
    from custom_components.smart_device_manager.core.migration_execution import (
        async_apply_yaml_migration,
    )
    from custom_components.smart_device_manager.core.storage import SDMStorage

    hass.services.async_register("automation", "reload", lambda _call: None)

    original_yaml = 'entity_id: "cover.physical"\n'
    yaml_path = Path(hass.config.config_dir) / "automations.yaml"
    yaml_path.write_text(original_yaml, encoding="utf-8")

    dashboard_config = {
        "views": [{
            "title": "Rolluiken",
            "cards": [{"type": "tile", "entity": "cover.physical"}],
        }],
    }
    dashboard = LovelaceStorage(hass, None)
    store = dashboard._store
    envelope = {
        "version": store.version,
        "minor_version": store.minor_version,
        "key": store.key,
        "data": {"config": dashboard_config},
    }
    _save_mode, serialized = _prepare_storage_envelope(store, envelope)
    dashboard_path = Path(store.path)
    dashboard_path.parent.mkdir(parents=True, exist_ok=True)
    dashboard_path.write_text(
        serialized if isinstance(serialized, str) else serialized.decode("utf-8"),
        encoding="utf-8",
    )
    dashboard._data = {"config": dashboard_config}
    hass.data[LOVELACE_DATA] = SimpleNamespace(dashboards={None: dashboard})

    inventory = {
        "scan_status": "complete",
        "references": [{
            "entity_id": "cover.physical",
            "dashboard": None,
            "dashboard_title": "Overzicht",
            "view_index": 0,
            "view_title": "Rolluiken",
            "location": "views[0].cards[0].entity",
            "card_type": "tile",
            "card_name": "",
            "in_code": False,
            "edit": "/lovelace/0?edit=1",
        }],
    }
    devices = [{
        "id": "logical-cover-combined",
        "name": "Rolluik gecombineerd",
        "entity_id": "cover.sdm_rolluik",
        "sources": [{
            "kind": "entity",
            "id": "cover.physical",
            "ignored": False,
        }],
    }]
    dashboard_plan = await async_prepare_dashboard_storage_changes(
        hass, inventory, devices, "logical-cover-combined"
    )
    assert dashboard_plan["status"] == "ready_for_review"

    start = original_yaml.index('"cover.physical"')
    yaml_plan = {
        "status": "ready_for_review",
        "scan_complete": True,
        "blocked": 0,
        "unresolved_dynamic_references": 0,
        "scan_errors": 0,
        "ready": 1,
        "writes_performed": 0,
        "logical_device_id": "logical-cover-combined",
        "logical_device_name": "Rolluik gecombineerd",
        "items": [{
            "path": "automations.yaml",
            "line": 1,
            "field": "action.entity_id",
            "entity_id": "cover.physical",
            "target_entity_id": "cover.sdm_rolluik",
            "replacement": '"cover.sdm_rolluik"',
            "start_index": start,
            "end_index": start + len('"cover.physical"'),
            "status": "ready",
        }],
    }
    storage = SDMStorage(hass)
    await storage.async_load()

    real_apply = migration_execution.apply_prepared_yaml_changes

    def fail_after_disk_writes(config_dir, prepared):
        # Simulate a failure after both the YAML file and dashboard storage
        # have changed on disk, but before the transaction is marked verified.
        real_apply(config_dir, prepared)
        raise OSError("injected_post_write_failure")

    monkeypatch.setattr(
        migration_execution, "apply_prepared_yaml_changes", fail_after_disk_writes
    )

    with pytest.raises(OSError, match="injected_post_write_failure"):
        await async_apply_yaml_migration(
            hass,
            storage,
            yaml_plan,
            include_dashboards=True,
            dashboard_changes=dashboard_plan["changes"],
        )

    assert yaml_path.read_text(encoding="utf-8") == original_yaml
    assert await dashboard.async_load(False) == dashboard_config
    transactions = storage.list_recovery_transactions()
    assert len(transactions) == 1
    assert transactions[0]["status"] == "rolled_back"
    assert transactions[0]["rollback_verification"]["success"] is True


async def test_unrelated_dynamic_dashboard_reference_does_not_block_device(hass):
    """Explicit dynamic references to another entity must not block this device."""
    from types import SimpleNamespace

    from homeassistant.components.lovelace.const import LOVELACE_DATA

    from custom_components.smart_device_manager.core.dashboard_migration import (
        async_prepare_dashboard_storage_changes,
    )
    from custom_components.smart_device_manager.dashboards import (
        async_discover_dashboard_entity_references,
    )

    class Dashboard:
        mode = "storage"
        config = {"title": "Dashboard"}

        async def async_load(self, force):
            return {
                "views": [{
                    "title": "Overzicht",
                    "cards": [{
                        "type": "markdown",
                        "content": "{{ states('light.other_room') }}",
                    }],
                }],
            }

    hass.data[LOVELACE_DATA] = SimpleNamespace(
        dashboards={None: Dashboard()}
    )
    inventory = await async_discover_dashboard_entity_references(hass)
    assert len(inventory["dynamic_references"]) == 1
    assert inventory["dynamic_references"][0]["entity_ids"] == [
        "light.other_room"
    ]

    devices = [{
        "id": "logical-cover-unrelated-dynamic",
        "name": "Rolluik",
        "entity_id": "cover.sdm_rolluik",
        "sources": [{
            "kind": "entity",
            "id": "cover.physical",
            "ignored": False,
        }],
    }]
    prepared = await async_prepare_dashboard_storage_changes(
        hass, inventory, devices, "logical-cover-unrelated-dynamic"
    )

    assert prepared["status"] == "nothing_to_migrate"
    assert prepared["blocked"] == 0
    assert prepared["changes"] == []



async def test_storage_dashboard_runtime_is_restored_after_verified_stage_failure(
    hass, monkeypatch
):
    """A failure after dashboard runtime update must roll back disk and memory."""
    from pathlib import Path
    from types import SimpleNamespace

    import pytest

    from homeassistant.components.lovelace.const import LOVELACE_DATA
    from homeassistant.components.lovelace.dashboard import LovelaceStorage

    from custom_components.smart_device_manager.core.dashboard_migration import (
        _prepare_storage_envelope,
        async_prepare_dashboard_storage_changes,
    )
    from custom_components.smart_device_manager.core.migration_execution import (
        async_apply_yaml_migration,
    )
    from custom_components.smart_device_manager.core.storage import SDMStorage

    config = {
        "views": [{
            "title": "Rolluiken",
            "cards": [{"type": "tile", "entity": "cover.physical"}],
        }],
    }
    dashboard = LovelaceStorage(hass, None)
    store = dashboard._store
    envelope = {
        "version": store.version,
        "minor_version": store.minor_version,
        "key": store.key,
        "data": {"config": config},
    }
    _save_mode, serialized = _prepare_storage_envelope(store, envelope)
    dashboard_path = Path(store.path)
    dashboard_path.parent.mkdir(parents=True, exist_ok=True)
    dashboard_path.write_text(
        serialized if isinstance(serialized, str) else serialized.decode("utf-8"),
        encoding="utf-8",
    )
    dashboard._data = {"config": config}
    hass.data[LOVELACE_DATA] = SimpleNamespace(dashboards={None: dashboard})

    inventory = {
        "scan_status": "complete",
        "references": [{
            "entity_id": "cover.physical",
            "dashboard": None,
            "dashboard_title": "Overzicht",
            "view_index": 0,
            "view_title": "Rolluiken",
            "location": "views[0].cards[0].entity",
            "card_type": "tile",
            "card_name": "",
            "in_code": False,
            "edit": "/lovelace/0?edit=1",
        }],
    }
    devices = [{
        "id": "logical-cover-runtime-failure",
        "name": "Rolluik runtime rollback",
        "entity_id": "cover.sdm_rolluik",
        "sources": [{
            "kind": "entity",
            "id": "cover.physical",
            "ignored": False,
        }],
    }]
    dashboard_plan = await async_prepare_dashboard_storage_changes(
        hass, inventory, devices, "logical-cover-runtime-failure"
    )
    assert dashboard_plan["status"] == "ready_for_review"

    storage = SDMStorage(hass)
    await storage.async_load()
    real_update = storage.async_update_recovery_transaction

    async def fail_verified_status(transaction_id, **kwargs):
        if kwargs.get("status") == "verified":
            raise OSError("injected_verified_status_failure")
        return await real_update(transaction_id, **kwargs)

    monkeypatch.setattr(
        storage, "async_update_recovery_transaction", fail_verified_status
    )
    plan = {
        "status": "ready_for_review",
        "scan_complete": True,
        "blocked": 0,
        "unresolved_dynamic_references": 0,
        "scan_errors": 0,
        "ready": 1,
        "writes_performed": 0,
        "logical_device_id": "logical-cover-runtime-failure",
        "logical_device_name": "Rolluik runtime rollback",
        "items": [],
    }

    with pytest.raises(OSError, match="injected_verified_status_failure"):
        await async_apply_yaml_migration(
            hass,
            storage,
            plan,
            include_dashboards=True,
            dashboard_changes=dashboard_plan["changes"],
        )

    transaction = storage.list_recovery_transactions()[0]
    assert transaction["status"] == "rolled_back"
    assert transaction["rollback_verification"]["success"] is True
    assert transaction["rollback_verification"]["dashboard_runtime_restored"] == 1
    assert dashboard_path.read_text(encoding="utf-8") == (
        serialized if isinstance(serialized, str) else serialized.decode("utf-8")
    )
    assert await dashboard.async_load(False) == config



async def test_dashboard_scan_failure_reason_is_preserved_for_migration_preview(hass):
    """A skipped dashboard must expose its actual scan reason and exception type."""
    from types import SimpleNamespace

    from homeassistant.components.lovelace.const import LOVELACE_DATA

    from custom_components.smart_device_manager.core.dashboard_migration import (
        async_prepare_dashboard_storage_changes,
    )

    class BrokenDashboard:
        mode = "storage"
        config = {"title": "Weergave"}

        async def async_load(self, force):
            raise RuntimeError("private exception details must not be exposed")

    hass.data[LOVELACE_DATA] = SimpleNamespace(
        dashboards={None: BrokenDashboard()}
    )
    devices = [{
        "id": "logical-cover-diagnostic",
        "name": "Rolluik",
        "entity_id": "cover.sdm_rolluik",
        "sources": [{
            "kind": "entity",
            "id": "cover.physical",
            "ignored": False,
        }],
    }]

    prepared = await async_prepare_dashboard_storage_changes(
        hass, {"scan_status": "complete", "references": []}, devices,
        "logical-cover-diagnostic",
    )

    assert prepared["status"] == "review_required"
    assert prepared["scan_status"] == "partial"
    assert prepared["blocked"] == 1
    assert prepared["scan_issues"] == [{
        "url_path": None,
        "title": "Weergave",
        "mode": "storage",
        "reason": "load_error",
        "scan_reason": "load_error",
        "error_type": "RuntimeError",
        "status": "blocked",
    }]
    assert "private exception details" not in str(prepared)



async def test_ignored_dashboard_source_is_excluded_and_restored(hass):
    """Ignoring a source excludes dashboard migration; restoring it re-enables it."""
    from pathlib import Path
    from types import SimpleNamespace

    from homeassistant.components.lovelace.const import LOVELACE_DATA
    from homeassistant.components.lovelace.dashboard import LovelaceStorage

    from custom_components.smart_device_manager.core.dashboard_migration import (
        _prepare_storage_envelope,
        async_prepare_dashboard_storage_changes,
    )

    config = {
        "views": [{
            "title": "Rolluiken",
            "cards": [{"type": "tile", "entity": "cover.physical"}],
        }],
    }
    dashboard = LovelaceStorage(hass, None)
    store = dashboard._store
    envelope = {
        "version": store.version,
        "minor_version": store.minor_version,
        "key": store.key,
        "data": {"config": config},
    }
    _save_mode, serialized = _prepare_storage_envelope(store, envelope)
    storage_path = Path(store.path)
    storage_path.parent.mkdir(parents=True, exist_ok=True)
    storage_path.write_text(
        serialized if isinstance(serialized, str) else serialized.decode("utf-8"),
        encoding="utf-8",
    )
    dashboard._data = {"config": config}
    hass.data[LOVELACE_DATA] = SimpleNamespace(dashboards={None: dashboard})

    inventory = {"scan_status": "complete"}
    devices = [{
        "id": "logical-cover-ignore-restore",
        "name": "Rolluik",
        "entity_id": "cover.sdm_rolluik",
        "sources": [{
            "kind": "entity",
            "id": "cover.physical",
            "ignored": True,
        }],
    }]

    ignored = await async_prepare_dashboard_storage_changes(
        hass, inventory, devices, "logical-cover-ignore-restore"
    )
    assert ignored["status"] == "nothing_to_migrate"
    assert ignored["ready"] == 0
    assert ignored["blocked"] == 0
    assert ignored["changes"] == []

    # Restoring the physical source must make the same dashboard reference
    # eligible for a fresh migration preview.
    devices[0]["sources"][0]["ignored"] = False
    restored = await async_prepare_dashboard_storage_changes(
        hass, inventory, devices, "logical-cover-ignore-restore"
    )
    assert restored["status"] == "ready_for_review"
    assert restored["ready"] == 1
    assert restored["blocked"] == 0
    assert len(restored["changes"]) == 1
    assert restored["items"][0]["entity_id"] == "cover.physical"


async def test_parent_dashboard_migration_includes_all_capability_sources(hass):
    """A parent-scoped dashboard plan maps every child capability to its own SDM entity."""
    from pathlib import Path
    from types import SimpleNamespace

    from homeassistant.components.lovelace.const import LOVELACE_DATA
    from homeassistant.components.lovelace.dashboard import LovelaceStorage

    from custom_components.smart_device_manager.core.dashboard_migration import (
        _prepare_storage_envelope,
        async_prepare_dashboard_storage_changes,
    )

    config = {
        "views": [{
            "title": "Werkbank",
            "cards": [
                {"type": "tile", "entity": "switch.physical_relay"},
                {"type": "entity", "entity": "sensor.physical_temperature"},
                {"type": "tile", "entity": "light.physical_other"},
            ],
        }],
    }
    dashboard = LovelaceStorage(hass, None)
    store = dashboard._store
    envelope = {
        "version": store.version,
        "minor_version": store.minor_version,
        "key": store.key,
        "data": {"config": config},
    }
    _save_mode, serialized = _prepare_storage_envelope(store, envelope)
    storage_path = Path(store.path)
    storage_path.parent.mkdir(parents=True, exist_ok=True)
    storage_path.write_text(
        serialized if isinstance(serialized, str) else serialized.decode("utf-8"),
        encoding="utf-8",
    )
    dashboard._data = {"config": config}
    hass.data[LOVELACE_DATA] = SimpleNamespace(dashboards={None: dashboard})

    parent_id = "logical-werkbank"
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

    prepared = await async_prepare_dashboard_storage_changes(
        hass,
        {"scan_status": "complete"},
        devices,
        logical_device_ids={parent_id, "temperature-capability"},
    )

    assert prepared["status"] == "ready_for_review"
    assert prepared["ready"] == 2
    assert prepared["blocked"] == 0
    migrated = prepared["changes"][0]["migrated_config"]
    cards = migrated["views"][0]["cards"]
    assert cards[0]["entity"] == "switch.sdm_werkbank"
    assert cards[1]["entity"] == "sensor.sdm_werkbank_temperatuur"
    assert cards[2]["entity"] == "light.physical_other"


async def test_physical_device_dashboard_migration_excludes_other_sources_in_same_parent(hass):
    """Dashboard preflight uses the physical source ID, not every source in its parent."""
    from pathlib import Path
    from types import SimpleNamespace

    from homeassistant.components.lovelace.const import LOVELACE_DATA
    from homeassistant.components.lovelace.dashboard import LovelaceStorage

    from custom_components.smart_device_manager.core.dashboard_migration import (
        _prepare_storage_envelope,
        async_prepare_dashboard_storage_changes,
    )

    config = {
        "views": [{
            "title": "Hue",
            "cards": [
                {"type": "tile", "entity": "light.physical_light"},
                {"type": "entity", "entity": "sensor.physical_temperature"},
                {"type": "tile", "entity": "sensor.other_hardware"},
                {"type": "tile", "entity": "switch.physical_other"},
            ],
        }],
    }
    dashboard = LovelaceStorage(hass, None)
    store = dashboard._store
    envelope = {
        "version": store.version,
        "minor_version": store.minor_version,
        "key": store.key,
        "data": {"config": config},
    }
    _save_mode, serialized = _prepare_storage_envelope(store, envelope)
    storage_path = Path(store.path)
    storage_path.parent.mkdir(parents=True, exist_ok=True)
    storage_path.write_text(
        serialized if isinstance(serialized, str) else serialized.decode("utf-8"),
        encoding="utf-8",
    )
    dashboard._data = {"config": config}
    hass.data[LOVELACE_DATA] = SimpleNamespace(dashboards={None: dashboard})

    devices = [
        {
            "id": "logical-light",
            "parent_id": "parent-light",
            "name": "Lamp",
            "entity_id": "light.sdm_lamp",
            "sources": [
                {
                    "kind": "entity", "id": "light.physical_light",
                    "device_id": "ha-device-hue", "ignored": False,
                },
                {
                    "kind": "entity", "id": "sensor.other_hardware",
                    "device_id": "ha-device-other", "ignored": False,
                },
            ],
        },
        {
            "id": "logical-temperature",
            "parent_id": "parent-temperature",
            "name": "Temperatuur",
            "entity_id": "sensor.sdm_temperature",
            "sources": [{
                "kind": "entity", "id": "sensor.physical_temperature",
                "device_id": "ha-device-hue", "ignored": False,
            }],
        },
        {
            "id": "logical-other",
            "parent_id": "parent-other",
            "name": "Andere hardware",
            "entity_id": "switch.sdm_other",
            "sources": [{
                "kind": "entity", "id": "switch.physical_other",
                "device_id": "ha-device-other", "ignored": False,
            }],
        },
    ]

    prepared = await async_prepare_dashboard_storage_changes(
        hass,
        {"scan_status": "complete"},
        devices,
        logical_device_ids={"logical-light", "logical-temperature"},
        physical_device_id="ha-device-hue",
    )

    assert prepared["status"] == "ready_for_review"
    assert prepared["ready"] == 2
    assert prepared["blocked"] == 0
    cards = prepared["changes"][0]["migrated_config"]["views"][0]["cards"]
    assert cards[0]["entity"] == "light.sdm_lamp"
    assert cards[1]["entity"] == "sensor.sdm_temperature"
    assert cards[2]["entity"] == "sensor.other_hardware"
    assert cards[3]["entity"] == "switch.physical_other"

async def test_partial_dashboard_scan_keeps_verified_dashboard_references_selectable(
    hass, monkeypatch
):
    import json
    from pathlib import Path
    from types import SimpleNamespace

    from homeassistant.components.lovelace.const import LOVELACE_DATA

    from custom_components.smart_device_manager import dashboards

    config = {
        "views": [{
            "title": "Home",
            "cards": [{"type": "tile", "entity": "cover.physical"}],
        }],
    }
    store_path = Path(hass.config.config_dir) / ".storage" / "lovelace"
    store_path.parent.mkdir(parents=True, exist_ok=True)
    store_path.write_text(
        json.dumps({
            "version": 1,
            "minor_version": 0,
            "key": "lovelace",
            "data": {"config": config},
        }),
        encoding="utf-8",
    )

    class Dashboard:
        mode = "storage"
        config = {"title": "Home"}
        _store = SimpleNamespace(
            path=str(store_path), version=1, minor_version=0, key="lovelace"
        )

        async def async_load(self, _force=False):
            return config

    hass.data[LOVELACE_DATA] = SimpleNamespace(dashboards={"lovelace": Dashboard()})

    async def discover(_hass):
        return {
            "scan_status": "partial",
            "skipped": [{
                "url_path": "other",
                "title": "Other dashboard",
                "mode": "storage",
                "reason": "dashboard_read_error",
            }],
            "references": [{
                "entity_id": "cover.physical",
                "dashboard": "lovelace",
                "dashboard_title": "Home",
                "mode": "storage",
                "view_index": 0,
                "view_title": "Home",
                "card_type": "tile",
                "location": "views[0].cards[0].entity",
                "in_code": False,
            }],
            "dynamic_references": [],
        }

    monkeypatch.setattr(
        dashboards, "async_discover_dashboard_entity_references", discover
    )
    logical_devices = [
        {
            "id": "origin-capability",
            "entity_id": "cover.sdm_original",
            "sources": [{"kind": "entity", "id": "cover.physical"}],
        },
        {
            "id": "partial-child-capability",
            "entity_id": "cover.sdm_partial",
            "sources": [{"kind": "entity", "id": "cover.physical"}],
        },
    ]

    result = await dashboard_migration.async_prepare_dashboard_storage_changes(
        hass,
        {"scan_status": "complete"},
        logical_devices,
        logical_device_ids={"partial-child-capability"},
        ignore_logical_device_ids={"origin-capability"},
    )

    assert result["scan_status"] == "partial"
    assert result["ready"] == 1
    assert result["blocked"] == 0
    assert len(result["scan_issues"]) == 1
    assert len(result["changes"]) == 1
    assert result["changes"][0]["references"][0]["target_entity_id"] == (
        "cover.sdm_partial"
    )
    store_path.unlink(missing_ok=True)


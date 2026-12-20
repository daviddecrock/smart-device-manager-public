"""End-to-end tests for rollback while retaining the current physical source."""

from __future__ import annotations

from pathlib import Path
import json

from homeassistant.components.cover import CoverEntityFeature
from homeassistant.helpers import entity_registry as er

from custom_components.smart_device_manager.const import CONF_SOURCE_PRIMARY, DOMAIN
from custom_components.smart_device_manager.core.migration_execution import (
    async_apply_yaml_migration,
)
from custom_components.smart_device_manager.core.migration_files import (
    _reference_action_capabilities,
)
from .test_logical import _setup, _sub


def test_indexed_yaml_action_path_resolves_required_capabilities():
    """Bracketed YAML sequence indexes must be parsed as integers."""
    text = (
        "- id: current-source-test\n"
        "  action:\n"
        "    - service: cover.set_cover_position\n"
        "      target:\n"
        "        entity_id: cover.old\n"
        "      data:\n"
        "        position: 50\n"
    )
    required, kind = _reference_action_capabilities(
        text, "[0].action[0].target.entity_id"
    )
    assert kind == "action"
    assert required == {"cover", "cover_position"}


def _physical_cover(hass, unique_id: str, *, position: bool = True) -> str:
    """Register an available physical cover with a known feature signature."""
    registry = er.async_get(hass)
    entity = registry.async_get_or_create(
        "cover",
        "test",
        unique_id,
        suggested_object_id=unique_id,
    )
    features = int(CoverEntityFeature.SET_POSITION) if position else 0
    hass.states.async_set(
        entity.entity_id,
        "closed",
        {"device_class": "shutter", "supported_features": features},
    )
    return entity.entity_id


def _logical_entities(hass, entry) -> dict[str, str]:
    """Map SDM subentry IDs to their stable logical entity IDs."""
    return {
        item.unique_id: item.entity_id
        for item in er.async_get(hass).entities.values()
        if item.platform == DOMAIN and item.config_entry_id == entry.entry_id
    }


def _migration_item(path: str, text: str, source: str, target: str) -> dict:
    start = text.index(source)
    return {
        "path": path,
        "line": 1,
        "field": "[0].action[0].target.entity_id",
        "entity_id": source,
        "target_entity_id": target,
        "replacement": target,
        "start_index": start,
        "end_index": start + len(source),
        "status": "ready",
        "reference_type": "entity_id",
        "source_entity_name": source,
        "target_entity_name": target,
    }


def _plan(items: list[dict]) -> dict:
    return {
        "status": "ready_for_review",
        "scan_complete": True,
        "blocked": 0,
        "unresolved_dynamic_references": 0,
        "scan_errors": 0,
        "ready": len(items),
        "writes_performed": 0,
        "items": items,
    }


def _automation(entity_id: str) -> str:
    return (
        "- id: current-source-test\n"
        "  action:\n"
        "    - service: cover.set_cover_position\n"
        "      target:\n"
        f"        entity_id: {entity_id}\n"
        "      data:\n"
        "        position: 50\n"
    )


async def _replace_logical_source(hass, entry, logical_id: str, entity_id: str) -> None:
    subentry = entry.subentries[logical_id]
    hass.config_entries.async_update_subentry(
        entry,
        subentry,
        data={**dict(subentry.data), CONF_SOURCE_PRIMARY: entity_id},
    )
    await hass.async_block_till_done()


async def test_current_source_rollback_runs_through_websocket_and_keeps_source(
    hass, hass_ws_client
):
    """The preview and rollback API restore references to the replacement source."""
    old_source = _physical_cover(hass, "current_source_old")
    new_source = _physical_cover(hass, "current_source_new")
    entry = await _setup(hass, [_sub("Test rolluik", "cover", old_source)])
    logical_id = next(iter(entry.subentries))
    logical_entity_id = _logical_entities(hass, entry)[logical_id]
    logical_unique_id = er.async_get(hass).async_get(logical_entity_id).unique_id

    path = Path(hass.config.config_dir) / "sdm_current_source_full.yaml"
    original = _automation(old_source)
    path.write_text(original, encoding="utf-8")
    transaction = await async_apply_yaml_migration(
        hass,
        entry.runtime_data.storage,
        _plan([
            _migration_item(path.name, original, old_source, logical_entity_id)
        ]),
    )
    assert transaction["status"] == "verified"
    migrated_yaml = path.read_text(encoding="utf-8")
    required, reference_kind = _reference_action_capabilities(
        migrated_yaml, "[0].action[0].target.entity_id"
    )
    assert reference_kind == "action", migrated_yaml
    assert required == {"cover", "cover_position"}, migrated_yaml
    assert logical_entity_id in migrated_yaml

    await _replace_logical_source(hass, entry, logical_id, new_source)
    client = await hass_ws_client(hass)

    # Preview must detect an edit to the exact reference path, not only
    # compare the physical source capabilities.
    user_edited_yaml = migrated_yaml.replace(logical_entity_id, "cover.user_edited")
    path.write_text(user_edited_yaml, encoding="utf-8")
    await client.send_json({
        "id": 1,
        "type": "smart_device_manager/yaml_migration_rollback_current_source_preview",
        "transaction_id": transaction["id"],
    })
    edited_preview = await client.receive_json()
    assert edited_preview["success"] is True, edited_preview
    assert edited_preview["result"]["compatible_count"] == 0, edited_preview
    assert edited_preview["result"]["manual_review_count"] == 1, edited_preview
    assert edited_preview["result"]["manual_review_items"][0]["reason"] == (
        "rollback_reference_conflict_changed"
    ), edited_preview
    assert path.read_text(encoding="utf-8") == user_edited_yaml

    # Restore the migrated value for the successful current-source rollback.
    path.write_text(migrated_yaml, encoding="utf-8")
    await client.send_json({
        "id": 2,
        "type": "smart_device_manager/yaml_migration_rollback_current_source_preview",
        "transaction_id": transaction["id"],
    })
    preview = await client.receive_json()
    assert preview["success"] is True, preview
    assert preview["result"]["compatible_count"] == 1
    assert preview["result"]["manual_review_count"] == 0
    assert preview["result"]["compatible_items"][0]["restore_entity_id"] == new_source

    await client.send_json({
        "id": 3,
        "type": "smart_device_manager/yaml_migration_rollback",
        "transaction_id": transaction["id"],
        "keep_current_source": True,
    })
    response = await client.receive_json()
    print("CURRENT_SOURCE_FULL_ROLLBACK_RESULT=" + json.dumps(response.get("result"), sort_keys=True, default=str))
    assert response["success"] is True, response
    assert response["result"]["status"] == "rolled_back", response["result"]
    assert response["result"]["rollback_verification"]["success"] is True
    assert path.read_text(encoding="utf-8") == original.replace(old_source, new_source)

    # Rollback changes configuration references, never the selected SDM source
    # or the stable logical entity identity.
    assert entry.subentries[logical_id].data[CONF_SOURCE_PRIMARY] == new_source
    assert _logical_entities(hass, entry)[logical_id] == logical_entity_id
    assert er.async_get(hass).async_get(logical_entity_id).unique_id == logical_unique_id


async def test_current_source_rollback_partial_result_persists_and_retries_only_remaining_file(
    hass, hass_ws_client
):
    """A compatible file is restored first; an incompatible source can be retried later."""
    old_safe = _physical_cover(hass, "current_source_old_safe")
    old_review = _physical_cover(hass, "current_source_old_review")
    new_safe = _physical_cover(hass, "current_source_new_safe")
    new_review = _physical_cover(
        hass, "current_source_new_review", position=False
    )
    entry = await _setup(
        hass,
        [
            _sub("Test rolluik veilig", "cover", old_safe),
            _sub("Test rolluik controle", "cover", old_review),
        ],
    )
    logical_ids_by_name = {
        subentry.data["name"]: subentry_id
        for subentry_id, subentry in entry.subentries.items()
    }
    safe_logical_id = logical_ids_by_name["Test rolluik veilig"]
    review_logical_id = logical_ids_by_name["Test rolluik controle"]
    logical_entities = _logical_entities(hass, entry)
    safe_logical_entity = logical_entities[safe_logical_id]
    review_logical_entity = logical_entities[review_logical_id]

    safe_path = Path(hass.config.config_dir) / "sdm_current_source_safe.yaml"
    review_path = Path(hass.config.config_dir) / "sdm_current_source_review.yaml"
    safe_original = _automation(old_safe)
    review_original = _automation(old_review)
    safe_path.write_text(safe_original, encoding="utf-8")
    review_path.write_text(review_original, encoding="utf-8")
    transaction = await async_apply_yaml_migration(
        hass,
        entry.runtime_data.storage,
        _plan([
            _migration_item(
                safe_path.name, safe_original, old_safe, safe_logical_entity
            ),
            _migration_item(
                review_path.name, review_original, old_review, review_logical_entity
            ),
        ]),
    )
    assert transaction["status"] == "verified"

    await _replace_logical_source(hass, entry, safe_logical_id, new_safe)
    await _replace_logical_source(hass, entry, review_logical_id, new_review)
    client = await hass_ws_client(hass)

    await client.send_json({
        "id": 1,
        "type": "smart_device_manager/yaml_migration_rollback_current_source_preview",
        "transaction_id": transaction["id"],
    })
    preview = await client.receive_json()
    assert preview["success"] is True, preview
    assert preview["result"]["compatible_count"] == 1
    assert preview["result"]["manual_review_count"] == 1

    await client.send_json({
        "id": 2,
        "type": "smart_device_manager/yaml_migration_rollback",
        "transaction_id": transaction["id"],
        "keep_current_source": True,
    })
    partial = await client.receive_json()
    print("CURRENT_SOURCE_PARTIAL_ROLLBACK_RESULT=" + json.dumps(partial.get("result"), sort_keys=True, default=str))
    assert partial["success"] is True, partial
    assert partial["result"]["status"] == "rollback_pending"
    verification = partial["result"]["rollback_verification"]
    assert verification["success"] is False, partial["result"]
    assert verification["partial"] is True, partial["result"]
    assert safe_path.read_text(encoding="utf-8") == safe_original.replace(
        old_safe, new_safe
    )
    assert review_logical_entity in review_path.read_text(encoding="utf-8")
    assert {
        item["path"]: item["status"] for item in verification["file_results"]
    } == {
        safe_path.name: "restored",
        review_path.name: "failed",
    }

    # The replacement gains the exact feature required by the existing action.
    # A retry must leave the already-restored file alone and restore only the
    # remaining reference.
    hass.states.async_set(
        new_review,
        "closed",
        {
            "device_class": "shutter",
            "supported_features": int(CoverEntityFeature.SET_POSITION),
        },
    )
    await hass.async_block_till_done()
    await client.send_json({
        "id": 3,
        "type": "smart_device_manager/yaml_migration_rollback",
        "transaction_id": transaction["id"],
        "keep_current_source": True,
    })
    completed = await client.receive_json()
    assert completed["success"] is True, completed
    assert completed["result"]["status"] == "rolled_back"
    assert completed["result"]["rollback_verification"]["success"] is True
    assert safe_path.read_text(encoding="utf-8") == safe_original.replace(
        old_safe, new_safe
    )
    assert review_path.read_text(encoding="utf-8") == review_original.replace(
        old_review, new_review
    )
    assert entry.subentries[safe_logical_id].data[CONF_SOURCE_PRIMARY] == new_safe
    assert entry.subentries[review_logical_id].data[CONF_SOURCE_PRIMARY] == new_review


async def test_current_source_rollback_restores_device_target_to_replacement_device(
    hass, hass_ws_client
):
    """A device-action target follows the current physical device, not the old ID."""
    from homeassistant.helpers import device_registry as dr

    old_source_id = "cover.current_source_device_old"
    entry = await _setup(
        hass, [_sub("Test device rolluik", "cover", old_source_id)]
    )
    logical_id = next(iter(entry.subentries))
    logical_entity_id = _logical_entities(hass, entry)[logical_id]

    devices = dr.async_get(hass)
    entities = er.async_get(hass)

    def physical_cover_with_device(unique_id: str) -> tuple[str, str]:
        device = devices.async_get_or_create(
            config_entry_id=entry.entry_id,
            identifiers={("test", unique_id)},
            name=unique_id,
        )
        entity = entities.async_get_or_create(
            "cover",
            "test",
            unique_id,
            suggested_object_id=unique_id,
            device_id=device.id,
        )
        hass.states.async_set(
            entity.entity_id,
            "closed",
            {
                "device_class": "shutter",
                "supported_features": int(CoverEntityFeature.SET_POSITION),
            },
        )
        return entity.entity_id, device.id

    old_source, old_device_id = physical_cover_with_device(
        "current_source_device_old"
    )
    new_source, new_device_id = physical_cover_with_device(
        "current_source_device_new"
    )
    assert old_source == old_source_id

    logical_entity = entities.async_get(logical_entity_id)
    assert logical_entity is not None and logical_entity.device_id
    logical_device_id = logical_entity.device_id
    assert logical_device_id != old_device_id
    assert logical_device_id != new_device_id
    await _replace_logical_source(hass, entry, logical_id, old_source)

    original = (
        "- id: current-source-device-test\n"
        "  action:\n"
        "    - device_id: " + old_device_id + "\n"
        "      domain: cover\n"
        "      type: set_position\n"
        "      position: 50\n"
    )
    path = Path(hass.config.config_dir) / "sdm_current_source_device.yaml"
    path.write_text(original, encoding="utf-8")
    start = original.index(old_device_id)
    transaction = await async_apply_yaml_migration(
        hass,
        entry.runtime_data.storage,
        _plan([{
            "path": path.name,
            "line": 3,
            "field": "[0].action[0].device_id",
            "entity_id": old_device_id,
            "target_entity_id": logical_device_id,
            "replacement": logical_device_id,
            "start_index": start,
            "end_index": start + len(old_device_id),
            "status": "ready",
            "reference_type": "device_id",
            "source_entity_name": old_source,
            "target_entity_name": logical_entity_id,
            "root_item_id": "current-source-device-test",
        }]),
    )
    assert transaction["status"] == "verified"

    await _replace_logical_source(hass, entry, logical_id, new_source)
    client = await hass_ws_client(hass)
    await client.send_json({
        "id": 1,
        "type": "smart_device_manager/yaml_migration_rollback_current_source_preview",
        "transaction_id": transaction["id"],
    })
    preview = await client.receive_json()
    assert preview["success"] is True, preview
    assert preview["result"]["compatible_count"] == 1, preview
    assert preview["result"]["manual_review_count"] == 0, preview
    assert preview["result"]["compatible_items"][0]["restore_entity_id"] == new_device_id

    await client.send_json({
        "id": 2,
        "type": "smart_device_manager/yaml_migration_rollback",
        "transaction_id": transaction["id"],
        "keep_current_source": True,
    })
    response = await client.receive_json()
    assert response["success"] is True, response
    assert response["result"]["status"] == "rolled_back", response
    assert response["result"]["rollback_verification"]["success"] is True
    assert path.read_text(encoding="utf-8") == original.replace(
        old_device_id, new_device_id
    )
    assert entry.subentries[logical_id].data[CONF_SOURCE_PRIMARY] == new_source
    assert _logical_entities(hass, entry)[logical_id] == logical_entity_id


async def test_current_source_rollback_restores_yaml_dashboard_and_group_together(
    hass, hass_ws_client, monkeypatch
):
    """One current-source rollback keeps YAML, dashboard and group references consistent."""
    from types import SimpleNamespace

    from homeassistant.components.lovelace.const import LOVELACE_DATA
    from homeassistant.components.lovelace.dashboard import LovelaceStorage
    from homeassistant.config_entries import ConfigEntryState
    from pytest_homeassistant.common import MockConfigEntry

    from custom_components.smart_device_manager.core.dashboard_migration import (
        _prepare_storage_envelope,
        async_prepare_dashboard_storage_changes,
    )

    old_source = _physical_cover(hass, "current_source_combined_old")
    new_source = _physical_cover(hass, "current_source_combined_new")
    entry = await _setup(hass, [_sub("Gecombineerd rolluik", "cover", old_source)])
    logical_id = next(iter(entry.subentries))
    logical_entity_id = _logical_entities(hass, entry)[logical_id]
    logical_unique_id = er.async_get(hass).async_get(logical_entity_id).unique_id

    # Prepare a real Lovelace storage file so dashboard migration and rollback
    # exercise the same durable envelope used by Home Assistant.
    dashboard = LovelaceStorage(hass, None)
    original_dashboard = {
        "views": [{
            "title": "Rolluiken",
            "cards": [{"type": "tile", "entity": old_source}],
        }],
    }
    store = dashboard._store
    envelope = {
        "version": store.version,
        "minor_version": store.minor_version,
        "key": store.key,
        "data": {"config": original_dashboard},
    }
    _save_mode, serialized = _prepare_storage_envelope(store, envelope)
    dashboard_path = Path(store.path)
    dashboard_path.parent.mkdir(parents=True, exist_ok=True)
    dashboard_path.write_text(
        serialized if isinstance(serialized, str) else serialized.decode("utf-8"),
        encoding="utf-8",
    )
    dashboard._data = {"config": original_dashboard}
    hass.data[LOVELACE_DATA] = SimpleNamespace(dashboards={None: dashboard})

    dashboard_inventory = {
        "scan_status": "complete",
        "references": [{
            "entity_id": old_source,
            "dashboard": None,
            "dashboard_title": "Overzicht",
            "dashboard_mode": "storage",
            "view_index": 0,
            "view_title": "Rolluiken",
            "location": "views[0].cards[0].entity",
            "card_type": "tile",
            "in_code": False,
            "edit": "/lovelace/0?edit=1",
        }],
    }
    logical_devices = [{
        "id": logical_id,
        "name": "Gecombineerd rolluik",
        "entity_id": logical_entity_id,
        "sources": [{"kind": "entity", "id": old_source, "ignored": False}],
    }]
    dashboard_plan = await async_prepare_dashboard_storage_changes(
        hass, dashboard_inventory, logical_devices, logical_id
    )
    assert dashboard_plan["status"] == "ready_for_review", dashboard_plan
    assert dashboard_plan["ready"] == 1
    dashboard_changes = dashboard_plan["changes"]
    dashboard_reference_id = dashboard_changes[0]["references"][0]["item_id"]

    # Prepare a loaded UI group with the same physical member.
    original_group_options = {
        "group_type": "cover",
        "entities": [old_source],
        "custom_option": "preserve",
    }
    migrated_group_options = {
        **original_group_options,
        "entities": [logical_entity_id],
    }
    group = MockConfigEntry(
        domain="group",
        title="Rolluiken gecombineerd",
        options=original_group_options,
    )
    group.add_to_hass(hass)
    object.__setattr__(group, "state", ConfigEntryState.LOADED)
    group_reload_calls = []

    async def fake_group_reload(entry_id):
        group_reload_calls.append(entry_id)
        return True

    # This MockConfigEntry is marked LOADED for orchestration, but it has not
    # actually been set up by HA's group platform. Simulate the scoped reload
    # while still verifying that apply and rollback request the correct entry.
    monkeypatch.setattr(
        hass.config_entries, "async_reload", fake_group_reload
    )
    group_reference_id = "current-source-combined-group-member"
    group_references = [{
        "item_id": group_reference_id,
        "member_index": 0,
        "original_member_entity_id": old_source,
        "source_entity_id": old_source,
        "target_entity_id": logical_entity_id,
        "status": "ready",
        "selected": True,
    }]

    yaml_path = Path(hass.config.config_dir) / "sdm_current_source_combined.yaml"
    original_yaml = _automation(old_source)
    yaml_path.write_text(original_yaml, encoding="utf-8")
    plan = _plan([
        _migration_item(
            yaml_path.name, original_yaml, old_source, logical_entity_id
        )
    ])
    plan.update({
        "logical_device_id": logical_id,
        "logical_device_name": "Gecombineerd rolluik",
        "dashboard_selected_reference_ids": [dashboard_reference_id],
        "group_selected_reference_ids": [group_reference_id],
    })

    transaction = await async_apply_yaml_migration(
        hass,
        entry.runtime_data.storage,
        plan,
        include_dashboards=True,
        dashboard_changes=dashboard_changes,
        group_changes=[{
            "status": "ready",
            "config_entry_id": group.entry_id,
            "name": "Rolluiken gecombineerd",
            "original_options": original_group_options,
            "migrated_options": migrated_group_options,
            "member_references": group_references,
        }],
    )
    assert transaction["status"] == "verified"
    assert logical_entity_id in yaml_path.read_text(encoding="utf-8")
    assert (await dashboard.async_load(False))["views"][0]["cards"][0]["entity"] == (
        logical_entity_id
    )
    assert dict(group.options) == migrated_group_options

    # Replace the physical source after migration. The rollback must restore
    # each configuration surface to the replacement, not the removed source.
    await _replace_logical_source(hass, entry, logical_id, new_source)
    client = await hass_ws_client(hass)
    await client.send_json({
        "id": 1,
        "type": "smart_device_manager/yaml_migration_rollback_current_source_preview",
        "transaction_id": transaction["id"],
    })
    preview = await client.receive_json()
    assert preview["success"] is True, preview
    assert preview["result"]["compatible_count"] == 3, preview
    assert preview["result"]["manual_review_count"] == 0, preview

    await client.send_json({
        "id": 2,
        "type": "smart_device_manager/yaml_migration_rollback",
        "transaction_id": transaction["id"],
        "keep_current_source": True,
    })
    response = await client.receive_json()
    assert response["success"] is True, response
    assert response["result"]["status"] == "rolled_back", response["result"]
    assert response["result"]["rollback_verification"]["success"] is True
    # Source replacement may also reload the SDM entry; assert the group
    # entry itself is reloaded once during apply and once during rollback.
    assert group_reload_calls.count(group.entry_id) == 2

    assert yaml_path.read_text(encoding="utf-8") == original_yaml.replace(
        old_source, new_source
    )
    assert (await dashboard.async_load(False)) == {
        "views": [{
            "title": "Rolluiken",
            "cards": [{"type": "tile", "entity": new_source}],
        }],
    }
    assert dict(group.options) == {
        "group_type": "cover",
        "entities": [new_source],
        "custom_option": "preserve",
    }
    assert entry.subentries[logical_id].data[CONF_SOURCE_PRIMARY] == new_source
    assert _logical_entities(hass, entry)[logical_id] == logical_entity_id
    assert er.async_get(hass).async_get(logical_entity_id).unique_id == logical_unique_id

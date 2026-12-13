"""Identity-preservation lifecycle regressions for migration, rollback and re-migration."""

from __future__ import annotations

from pathlib import Path

from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from custom_components.smart_device_manager.const import CONF_SOURCE_PRIMARY
from custom_components.smart_device_manager.core.migration_execution import (
    async_apply_yaml_migration,
    async_rollback_yaml_migration,
)
from tests.test_current_source_rollback_integration import (
    _automation,
    _logical_entities,
    _migration_item,
    _physical_cover,
    _plan,
    _replace_logical_source,
)
from tests.test_logical import _setup, _sub


async def test_migration_current_source_rollback_and_remigration_preserve_identity(
    hass, hass_ws_client
):
    """A full source lifecycle must retain the exact SDM entity and device identity."""
    old_source = _physical_cover(hass, "identity_lifecycle_old_source")
    replacement_source = _physical_cover(hass, "identity_lifecycle_replacement")
    entry = await _setup(
        hass, [_sub("Identiteit levenscyclus", "cover", old_source)]
    )

    logical_id = next(iter(entry.subentries))
    logical_entity_id = _logical_entities(hass, entry)[logical_id]
    entity_registry = er.async_get(hass)
    device_registry = dr.async_get(hass)

    original_entity = entity_registry.async_get(logical_entity_id)
    assert original_entity is not None
    original_unique_id = original_entity.unique_id
    original_device_id = original_entity.device_id
    assert original_device_id is not None
    original_device = device_registry.async_get(original_device_id)
    assert original_device is not None
    original_device_identifiers = set(original_device.identifiers)
    original_subentry_ids = set(entry.subentries)

    yaml_path = Path(hass.config.path("sdm_identity_lifecycle.yaml"))
    original_yaml = _automation(old_source)
    yaml_path.write_text(original_yaml, encoding="utf-8")

    # Phase 1: migrate the original physical source to the stable SDM entity.
    first_transaction = await async_apply_yaml_migration(
        hass,
        entry.runtime_data.storage,
        _plan([
            _migration_item(
                yaml_path.name, original_yaml, old_source, logical_entity_id
            )
        ]),
    )
    assert first_transaction["status"] == "verified"
    first_migrated_yaml = yaml_path.read_text(encoding="utf-8")
    assert logical_entity_id in first_migrated_yaml
    assert old_source not in first_migrated_yaml

    # Phase 2: replace the physical source, then roll back references to the
    # currently selected replacement rather than resurrecting the old source.
    await _replace_logical_source(
        hass, entry, logical_id, replacement_source
    )
    client = await hass_ws_client(hass)
    await client.send_json({
        "id": 1,
        "type": "smart_device_manager/yaml_migration_rollback_current_source_preview",
        "transaction_id": first_transaction["id"],
    })
    preview = await client.receive_json()
    assert preview["success"] is True, preview
    assert preview["result"]["compatible_count"] == 1, preview
    assert preview["result"]["manual_review_count"] == 0, preview
    assert (
        preview["result"]["compatible_items"][0]["restore_entity_id"]
        == replacement_source
    )

    await client.send_json({
        "id": 2,
        "type": "smart_device_manager/yaml_migration_rollback",
        "transaction_id": first_transaction["id"],
        "keep_current_source": True,
    })
    rollback = await client.receive_json()
    assert rollback["success"] is True, rollback
    assert rollback["result"]["status"] == "rolled_back", rollback
    assert rollback["result"]["rollback_verification"]["success"] is True
    assert yaml_path.read_text(encoding="utf-8") == original_yaml.replace(
        old_source, replacement_source
    )

    # The rollback must not recreate, rename, or detach the SDM identity.
    assert entry.subentries[logical_id].data[CONF_SOURCE_PRIMARY] == replacement_source
    assert set(entry.subentries) == original_subentry_ids
    rolled_back_entity = entity_registry.async_get(logical_entity_id)
    assert rolled_back_entity is not None
    assert rolled_back_entity.unique_id == original_unique_id
    assert rolled_back_entity.device_id == original_device_id
    assert _logical_entities(hass, entry)[logical_id] == logical_entity_id

    # Phase 3: re-migrate from the replacement source using the same logical
    # entity. This catches accidental identity regeneration after rollback.
    replacement_yaml = yaml_path.read_text(encoding="utf-8")
    second_transaction = await async_apply_yaml_migration(
        hass,
        entry.runtime_data.storage,
        _plan([
            _migration_item(
                yaml_path.name,
                replacement_yaml,
                replacement_source,
                logical_entity_id,
            )
        ]),
    )
    assert second_transaction["status"] == "verified"
    second_migrated_yaml = yaml_path.read_text(encoding="utf-8")
    assert logical_entity_id in second_migrated_yaml
    assert replacement_source not in second_migrated_yaml

    remigrated_entity = entity_registry.async_get(logical_entity_id)
    assert remigrated_entity is not None
    assert remigrated_entity.unique_id == original_unique_id
    assert remigrated_entity.device_id == original_device_id
    assert set(entry.subentries) == original_subentry_ids
    assert len([
        item
        for item in entity_registry.entities.values()
        if item.platform == "smart_device_manager"
        and item.config_entry_id == entry.entry_id
        and item.unique_id == original_unique_id
    ]) == 1

    # Phase 4: a real config-entry reload must keep the same registry identity
    # and the currently configured physical source.
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    reloaded_entity = entity_registry.async_get(logical_entity_id)
    assert reloaded_entity is not None
    assert reloaded_entity.unique_id == original_unique_id
    assert reloaded_entity.device_id == original_device_id
    reloaded_device = device_registry.async_get(original_device_id)
    assert reloaded_device is not None
    assert set(reloaded_device.identifiers) == original_device_identifiers
    assert entry.subentries[logical_id].data[CONF_SOURCE_PRIMARY] == replacement_source
    assert hass.states.get(logical_entity_id) is not None
    assert hass.states.get(logical_entity_id).attributes["bron_actief"] == (
        replacement_source
    )
    assert yaml_path.read_text(encoding="utf-8") == second_migrated_yaml



async def test_full_rollback_then_remigration_preserves_original_logical_identity(
    hass,
):
    """The normal rollback path must also permit re-migration without new IDs."""
    physical_source = _physical_cover(hass, "identity_full_rollback_source")
    entry = await _setup(
        hass, [_sub("Volledige rollback identiteit", "cover", physical_source)]
    )
    logical_id = next(iter(entry.subentries))
    logical_entity_id = _logical_entities(hass, entry)[logical_id]
    entity_registry = er.async_get(hass)
    device_registry = dr.async_get(hass)

    before = entity_registry.async_get(logical_entity_id)
    assert before is not None
    original_unique_id = before.unique_id
    original_device_id = before.device_id
    assert original_device_id is not None
    original_device = device_registry.async_get(original_device_id)
    assert original_device is not None
    original_device_identifiers = set(original_device.identifiers)

    yaml_path = Path(hass.config.path("sdm_identity_full_rollback.yaml"))
    original_yaml = _automation(physical_source)
    yaml_path.write_text(original_yaml, encoding="utf-8")

    first_transaction = await async_apply_yaml_migration(
        hass,
        entry.runtime_data.storage,
        _plan([
            _migration_item(
                yaml_path.name, original_yaml, physical_source, logical_entity_id
            )
        ]),
    )
    assert first_transaction["status"] == "verified"
    assert logical_entity_id in yaml_path.read_text(encoding="utf-8")

    if not hass.services.has_service("automation", "reload"):
        hass.services.async_register("automation", "reload", lambda _call: None)

    rollback = await async_rollback_yaml_migration(
        hass, entry.runtime_data.storage, first_transaction["id"]
    )
    assert rollback["status"] == "rolled_back"
    assert rollback["rollback_verification"]["success"] is True
    assert yaml_path.read_text(encoding="utf-8") == original_yaml

    after_rollback = entity_registry.async_get(logical_entity_id)
    assert after_rollback is not None
    assert after_rollback.unique_id == original_unique_id
    assert after_rollback.device_id == original_device_id
    assert entry.subentries[logical_id].data[CONF_SOURCE_PRIMARY] == physical_source

    second_transaction = await async_apply_yaml_migration(
        hass,
        entry.runtime_data.storage,
        _plan([
            _migration_item(
                yaml_path.name, original_yaml, physical_source, logical_entity_id
            )
        ]),
    )
    assert second_transaction["status"] == "verified"
    assert logical_entity_id in yaml_path.read_text(encoding="utf-8")
    assert physical_source not in yaml_path.read_text(encoding="utf-8")

    after_remigration = entity_registry.async_get(logical_entity_id)
    assert after_remigration is not None
    assert after_remigration.unique_id == original_unique_id
    assert after_remigration.device_id == original_device_id
    assert set(entry.subentries) == {logical_id}
    assert set(device_registry.async_get(original_device_id).identifiers) == (
        original_device_identifiers
    )
    assert len([
        item
        for item in entity_registry.entities.values()
        if item.platform == "smart_device_manager"
        and item.config_entry_id == entry.entry_id
        and item.unique_id == original_unique_id
    ]) == 1

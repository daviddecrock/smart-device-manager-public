from homeassistant.config_entries import ConfigEntryState

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry

from custom_components.smart_device_manager.core.group_migration import (
    build_ui_group_migration_plan,
    build_ui_group_migration_plan_for_sources,
)


def _inventory(entry: MockConfigEntry, group_type: str, source: str):
    return {
        "scan_complete": True,
        "items": [
            {
                "config_entry_id": entry.entry_id,
                "name": "Testgroep",
                "entity_ids": [f"{group_type}.testgroep"],
                "group_type": group_type,
                "members": [source],
                "compatibility": {
                    "status": "compatible",
                    "allowed_member_domains": [group_type],
                    "reason": None,
                },
            }
        ],
    }


async def _loaded_group(hass: HomeAssistant, source: str, group_type: str = "cover"):
    entry = MockConfigEntry(
        domain="group",
        title="Testgroep",
        options={
            "group_type": group_type,
            "entities": [source],
            "custom_option": "keep-me",
        },
    )
    entry.add_to_hass(hass)
    object.__setattr__(entry, "state", ConfigEntryState.LOADED)
    er.async_get(hass).async_get_or_create(
        source.split(".", 1)[0],
        "mqtt",
        source.split(".", 1)[1],
        suggested_object_id=source.split(".", 1)[1],
    )
    return entry


async def test_compatible_group_is_selected_and_other_options_are_preserved(
    hass: HomeAssistant,
) -> None:
    source = "cover.physical_shutter"
    entry = await _loaded_group(hass, source)
    plan = build_ui_group_migration_plan(
        hass, _inventory(entry, "cover", source), source, "cover.sdm_shutter"
    )

    assert plan["ready"] == 1
    assert plan["blocked"] == 0
    item = plan["items"][0]
    assert item["status"] == "ready"
    assert item["selected_by_default"] is True
    assert item["original_options"]["entities"] == [source]
    assert item["migrated_options"]["entities"] == ["cover.sdm_shutter"]
    assert item["migrated_options"]["custom_option"] == "keep-me"


async def test_incompatible_sdm_target_domain_blocks_group_migration(
    hass: HomeAssistant,
) -> None:
    source = "light.physical_lamp"
    entry = await _loaded_group(hass, source, "light")
    plan = build_ui_group_migration_plan(
        hass, _inventory(entry, "light", source), source, "switch.sdm_lamp"
    )
    assert plan["ready"] == 0
    assert plan["blocked"] == 1
    assert plan["items"][0]["reason"] == "sdm_target_domain_not_allowed_for_group_type"


async def test_excluded_group_is_not_selected_for_migration(hass: HomeAssistant) -> None:
    source = "cover.physical_shutter"
    entry = await _loaded_group(hass, source)
    plan = build_ui_group_migration_plan(
        hass,
        _inventory(entry, "cover", source),
        source,
        "cover.sdm_shutter",
        {entry.entry_id},
    )
    assert plan["ready"] == 0
    assert plan["excluded"] == 1
    assert plan["items"][0]["status"] == "excluded"
    assert "migrated_options" not in plan["items"][0]


async def test_group_options_changed_after_discovery_block_plan(hass: HomeAssistant) -> None:
    source = "cover.physical_shutter"
    entry = await _loaded_group(hass, source)
    hass.config_entries.async_update_entry(
        entry,
        options={
            "group_type": "cover",
            "entities": ["cover.some_other_cover"],
            "custom_option": "keep-me",
        },
    )
    plan = build_ui_group_migration_plan(
        hass, _inventory(entry, "cover", source), source, "cover.sdm_shutter"
    )
    assert plan["ready"] == 0
    assert plan["blocked"] == 1
    assert plan["items"][0]["reason"] == "group_members_changed_after_discovery"


async def test_complete_discovery_scan_is_accepted_by_group_migration_plan(
    hass: HomeAssistant,
) -> None:
    source = "cover.physical_shutter"
    entry = await _loaded_group(hass, source)
    inventory = _inventory(entry, "cover", source)
    inventory.pop("scan_complete")
    inventory["scan_status"] = "complete"

    plan = build_ui_group_migration_plan(
        hass, inventory, source, "cover.sdm_shutter"
    )

    assert plan["scan_complete"] is True



async def test_multi_source_group_plan_replaces_all_members_and_preserves_options(
    hass: HomeAssistant,
) -> None:
    first = "cover.physical_first"
    second = "cover.physical_second"
    entry = MockConfigEntry(
        domain="group",
        title="Dubbele groep",
        options={
            "group_type": "cover",
            "entities": [first, second],
            "custom_option": "keep-me",
        },
    )
    entry.add_to_hass(hass)
    object.__setattr__(entry, "state", ConfigEntryState.LOADED)
    for source in (first, second):
        er.async_get(hass).async_get_or_create(
            "cover", "mqtt", source.split(".", 1)[1],
            suggested_object_id=source.split(".", 1)[1],
        )
    inventory = {
        "scan_status": "complete",
        "items": [{
            "config_entry_id": entry.entry_id,
            "name": "Dubbele groep",
            "entity_ids": ["cover.dubbele_groep"],
            "group_type": "cover",
            "members": [first, second],
            "compatibility": {
                "status": "compatible",
                "allowed_member_domains": ["cover"],
                "reason": None,
            },
        }],
    }

    plan = build_ui_group_migration_plan_for_sources(
        hass,
        inventory,
        {
            first: "cover.sdm_first",
            second: "cover.sdm_second",
        },
    )

    assert plan["scan_complete"] is True
    assert plan["ready"] == 1
    assert plan["blocked"] == 0
    assert plan["items"][0]["migrated_options"]["entities"] == [
        "cover.sdm_first", "cover.sdm_second"
    ]
    assert plan["items"][0]["migrated_options"]["custom_option"] == "keep-me"
    assert entry.options["entities"] == [first, second]


async def test_multi_source_group_plan_keeps_excluded_group_visible(
    hass: HomeAssistant,
) -> None:
    source = "cover.physical_shutter"
    entry = await _loaded_group(hass, source)
    plan = build_ui_group_migration_plan_for_sources(
        hass,
        _inventory(entry, "cover", source),
        {source: "cover.sdm_shutter"},
        {entry.entry_id},
    )

    assert plan["ready"] == 0
    assert plan["excluded"] == 1
    assert plan["items"][0]["status"] == "excluded"



async def test_multi_source_group_plan_ignores_scan_issues_for_excluded_groups(
    hass: HomeAssistant,
) -> None:
    source = "cover.physical_shutter"
    entry = await _loaded_group(hass, source)
    inventory = _inventory(entry, "cover", source)
    inventory["scan_status"] = "partial"
    inventory["issues"] = [{
        "config_entry_id": entry.entry_id,
        "reason": "invalid_group_members",
    }]

    plan = build_ui_group_migration_plan_for_sources(
        hass,
        inventory,
        {source: "cover.sdm_shutter"},
        {entry.entry_id},
    )

    assert plan["scan_complete"] is True
    assert plan["ready"] == 0
    assert plan["blocked"] == 0
    assert plan["excluded"] == 1
    assert plan["items"][0]["status"] == "excluded"


async def test_multi_source_group_plan_blocks_incompatible_target_and_partial_scan(
    hass: HomeAssistant,
) -> None:
    source = "cover.physical_shutter"
    entry = await _loaded_group(hass, source)
    inventory = _inventory(entry, "cover", source)
    inventory["scan_status"] = "partial"

    plan = build_ui_group_migration_plan_for_sources(
        hass,
        inventory,
        {source: "switch.sdm_shutter"},
    )

    assert plan["scan_complete"] is False
    assert plan["ready"] == 0
    assert plan["blocked"] == 1
    assert plan["items"][0]["reason"] == "sdm_target_domain_not_allowed_for_group_type"


async def test_multi_source_group_selection_replaces_only_selected_member(
    hass: HomeAssistant,
) -> None:
    first = "cover.physical_first"
    second = "cover.physical_second"
    entry = MockConfigEntry(
        domain="group",
        title="Dubbele groep",
        options={
            "group_type": "cover",
            "entities": [first, second],
            "custom_option": "keep-me",
        },
    )
    entry.add_to_hass(hass)
    object.__setattr__(entry, "state", ConfigEntryState.LOADED)
    for source in (first, second):
        er.async_get(hass).async_get_or_create(
            "cover", "mqtt", source.split(".", 1)[1],
            suggested_object_id=source.split(".", 1)[1],
        )
    inventory = {
        "scan_status": "complete",
        "items": [{
            "config_entry_id": entry.entry_id,
            "name": "Dubbele groep",
            "entity_ids": ["cover.dubbele_groep"],
            "group_type": "cover",
            "members": [first, second],
            "compatibility": {
                "status": "compatible",
                "allowed_member_domains": ["cover"],
                "reason": None,
            },
        }],
    }
    mappings = {
        first: "cover.sdm_first",
        second: "cover.sdm_second",
    }
    preview = build_ui_group_migration_plan_for_sources(hass, inventory, mappings)
    first_reference = preview["items"][0]["member_references"][0]
    selected = build_ui_group_migration_plan_for_sources(
        hass, inventory, mappings,
        selected_reference_ids=[first_reference["item_id"]],
    )

    item = selected["items"][0]
    assert selected["ready"] == 1
    assert selected["selected_reference_ids"] == [first_reference["item_id"]]
    assert item["migrated_options"]["entities"] == [
        "cover.sdm_first", second
    ]
    assert item["member_references"][0]["selected"] is True
    assert item["member_references"][1]["selected"] is False
    assert selected["skipped_references"][0]["original_member_entity_id"] == second
    assert entry.options["entities"] == [first, second]


async def test_multi_source_group_empty_selection_keeps_group_unchanged(
    hass: HomeAssistant,
) -> None:
    source = "cover.physical_shutter"
    entry = await _loaded_group(hass, source)
    plan = build_ui_group_migration_plan_for_sources(
        hass,
        _inventory(entry, "cover", source),
        {source: "cover.sdm_shutter"},
        selected_reference_ids=[],
    )

    assert plan["ready"] == 0
    assert plan["selected_reference_ids"] == []
    assert plan["items"][0]["status"] == "skipped"
    assert "migrated_options" not in plan["items"][0]
    assert len(plan["skipped_references"]) == 1


async def test_multi_source_group_selection_rejects_stale_and_duplicate_ids(
    hass: HomeAssistant,
) -> None:
    source = "cover.physical_shutter"
    entry = await _loaded_group(hass, source)
    inventory = _inventory(entry, "cover", source)
    mappings = {source: "cover.sdm_shutter"}
    preview = build_ui_group_migration_plan_for_sources(hass, inventory, mappings)
    item_id = preview["items"][0]["member_references"][0]["item_id"]

    with pytest.raises(ValueError, match="group_reference_selection_stale"):
        build_ui_group_migration_plan_for_sources(
            hass, inventory, mappings, selected_reference_ids=["stale-reference"]
        )
    with pytest.raises(ValueError, match="group_reference_selection_duplicate"):
        build_ui_group_migration_plan_for_sources(
            hass, inventory, mappings, selected_reference_ids=[item_id, item_id]
        )


async def test_multi_source_group_duplicate_member_occurrences_are_blocked(
    hass: HomeAssistant,
) -> None:
    source = "cover.physical_shutter"
    entry = MockConfigEntry(
        domain="group",
        title="Dubbele groep",
        options={"group_type": "cover", "entities": [source, source]},
    )
    entry.add_to_hass(hass)
    object.__setattr__(entry, "state", ConfigEntryState.LOADED)
    er.async_get(hass).async_get_or_create(
        "cover", "mqtt", "physical_shutter",
        suggested_object_id="physical_shutter",
    )
    # Discovery normalizes the member inventory to unique entity IDs,
    # while the authoritative group options retain both exact occurrences.
    inventory = _inventory(entry, "cover", source)

    plan = build_ui_group_migration_plan_for_sources(
        hass, inventory, {source: "cover.sdm_shutter"}
    )

    assert plan["ready"] == 0
    assert plan["blocked"] == 1
    assert plan["items"][0]["reason"] == "group_member_reference_ambiguous"
    assert all(
        reference["status"] == "blocked"
        for reference in plan["items"][0]["member_references"]
    )

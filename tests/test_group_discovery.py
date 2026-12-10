"""Tests for read-only discovery of UI-created Home Assistant groups."""

from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry

from custom_components.smart_device_manager.core.group_discovery import (
    discover_ui_group_helpers,
)

def _group_entry(hass, *, title="Garage verlichting", group_type="light", members=None):
    entry = MockConfigEntry(
        domain="group",
        title=title,
        options={
            "group_type": group_type,
            "entities": members if members is not None else ["light.physical"],
        },
    )
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    registry.async_get_or_create(
        group_type,
        "group",
        entry.entry_id,
        suggested_object_id=title.lower().replace(" ", "_"),
        config_entry=entry,
    )
    return entry

def test_discovers_ui_group_and_matches_selected_physical_sources(hass):
    entry = _group_entry(
        hass, members=["light.physical", "light.other", "light.physical"]
    )

    result = discover_ui_group_helpers(hass, {"light.physical"})

    assert result["scan_status"] == "complete"
    assert result["total"] == result["valid"] == 1
    item = result["items"][0]
    assert item["config_entry_id"] == entry.entry_id
    assert item["name"] == "Garage verlichting"
    assert item["group_type"] == "light"
    assert item["members"] == ["light.physical", "light.other"]
    assert item["contains_sources"] == ["light.physical"]
    assert item["status"] == "inventory_only"

def test_discovers_all_core_ui_group_types(hass):
    group_types = (
        "binary_sensor", "button", "calendar", "cover", "event", "fan", "light",
        "lock", "media_player", "notify", "sensor", "switch", "valve",
    )
    for group_type in group_types:
        _group_entry(hass, title=f"Group {group_type}", group_type=group_type)

    result = discover_ui_group_helpers(hass)

    assert result["scan_status"] == "complete"
    assert result["total"] == len(group_types)
    assert result["valid"] == len(group_types)
    assert {item["group_type"] for item in result["items"]} == set(group_types)

def test_malformed_group_entry_is_reported_without_aborting_scan(hass):
    _group_entry(hass)
    malformed = MockConfigEntry(
        domain="group",
        title="Ongeldige groep",
        options={"group_type": "unknown", "entities": ["light.physical"]},
    )
    malformed.add_to_hass(hass)

    result = discover_ui_group_helpers(hass)

    assert result["scan_status"] == "partial"
    assert result["total"] == 2
    assert result["valid"] == 1
    assert result["blocked"] == 1
    blocked = next(item for item in result["items"] if item["name"] == "Ongeldige groep")
    assert blocked["status"] == "blocked"
    assert blocked["reason"] == "unsupported_or_missing_group_type"

def test_missing_group_entity_is_blocked(hass):
    entry = MockConfigEntry(
        domain="group",
        title="Zonder entiteit",
        options={"group_type": "light", "entities": ["light.physical"]},
    )
    entry.add_to_hass(hass)

    result = discover_ui_group_helpers(hass)

    assert result["blocked"] == 1
    assert result["items"][0]["config_entry_id"] == entry.entry_id
    assert result["items"][0]["reason"] == "group_entity_not_registered"

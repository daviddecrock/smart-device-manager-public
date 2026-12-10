"""Tests for read-only UI group compatibility assessment."""
from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry

from custom_components.smart_device_manager.core.group_compatibility import (
    assess_ui_group_compatibility,
)
from custom_components.smart_device_manager.core.group_discovery import (
    discover_ui_group_helpers,
)


def _group_entry(hass, group_type, members):
    entry = MockConfigEntry(
        domain="group",
        title=f"Group {group_type}",
        options={"group_type": group_type, "entities": members},
    )
    entry.add_to_hass(hass)
    # The fixture represents a group helper that Home Assistant has loaded.
    object.__setattr__(entry, "state", ConfigEntryState.LOADED)  # Mock a loaded integration entry.
    registry = er.async_get(hass)
    registry.async_get_or_create(
        group_type,
        "group",
        entry.entry_id,
        suggested_object_id=f"group_{group_type}",
        config_entry=entry,
    )
    return entry


def test_compatible_groups_follow_home_assistant_core_member_domains(hass):
    group_types = {
        "binary_sensor": "binary_sensor.member",
        "button": "button.member",
        "calendar": "calendar.member",
        "cover": "cover.member",
        "event": "event.member",
        "fan": "fan.member",
        "light": "light.member",
        "lock": "lock.member",
        "media_player": "media_player.member",
        "notify": "notify.member",
        "sensor": "sensor.member",
        "switch": "switch.member",
        "valve": "valve.member",
    }
    for group_type, member in group_types.items():
        hass.states.async_set(member, "on")
        _group_entry(hass, group_type, [member])

    result = assess_ui_group_compatibility(
        hass, discover_ui_group_helpers(hass)
    )

    assert result["compatible"] == len(group_types)
    assert result["compatibility_blocked"] == 0
    assert all(
        item["compatibility"]["status"] == "compatible"
        for item in result["items"]
    )


def test_sensor_groups_accept_sensor_number_and_input_number(hass):
    members = ["sensor.temperature", "number.target", "input_number.offset"]
    for member in members:
        hass.states.async_set(member, "1")
    _group_entry(hass, "sensor", members)

    result = assess_ui_group_compatibility(
        hass, discover_ui_group_helpers(hass)
    )

    assert result["compatible"] == 1
    assert result["items"][0]["compatibility"]["allowed_member_domains"] == [
        "input_number", "number", "sensor"
    ]


def test_incompatible_member_domain_blocks_group_with_diagnostic(hass):
    hass.states.async_set("switch.member", "on")
    _group_entry(hass, "light", ["switch.member"])

    result = assess_ui_group_compatibility(
        hass, discover_ui_group_helpers(hass)
    )

    item = result["items"][0]
    assert result["compatible"] == 0
    assert result["compatibility_blocked"] == 1
    assert item["compatibility"]["status"] == "blocked"
    assert item["compatibility"]["reason"] == "incompatible_member_domain"
    assert item["compatibility"]["incompatible_members"] == [{
        "entity_id": "switch.member",
        "reason": "member_domain_not_allowed",
    }]


def test_missing_member_blocks_group_without_mutating_inventory(hass):
    _group_entry(hass, "light", ["light.deleted_member"])

    result = assess_ui_group_compatibility(
        hass, discover_ui_group_helpers(hass)
    )

    item = result["items"][0]
    assert item["compatibility"]["status"] == "blocked"
    assert item["compatibility"]["reason"] == "group_member_not_found"
    assert item["compatibility"]["incompatible_members"][0]["reason"] == (
        "member_entity_not_found"
    )
    assert item["members"] == ["light.deleted_member"]


def test_inventory_blockers_remain_blocked(hass):
    entry = MockConfigEntry(
        domain="group",
        title="Malformed group",
        options={"group_type": "not_a_group_type", "entities": ["light.member"]},
    )
    entry.add_to_hass(hass)

    result = assess_ui_group_compatibility(
        hass, discover_ui_group_helpers(hass)
    )

    assert result["compatibility_blocked"] == 1
    assert result["items"][0]["compatibility"]["reason"] == (
        "unsupported_or_missing_group_type"
    )

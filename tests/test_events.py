"""Regression tests for logical button event mappings."""

from custom_components.smart_device_manager.core.events import (
    event_types_for,
    parse_event_map,
)


def test_parse_event_map_accepts_missing_value():
    assert parse_event_map(None) == ({}, True)


def test_parse_event_map_rejects_non_string_persisted_values():
    for value in ([], {}, 1, True, b"single=press"):
        assert parse_event_map(value) == ({}, False)


def test_parse_event_map_keeps_valid_lines_and_marks_invalid_lines():
    mapping, valid = parse_event_map(
        "single=press\ndouble=double_press\ninvalid\n=empty_source\nlong=\n"
    )

    assert mapping == {
        "single": "press",
        "double": "double_press",
    }
    assert valid is False


def test_event_types_for_maps_actions_and_removes_duplicates():
    assert event_types_for(
        [["single", "double"], ["single", "hold"]],
        {"single": "press", "hold": "press"},
    ) == ["press", "double"]

"""Regression tests for malformed Zigbee2MQTT inventory payloads."""

from custom_components.smart_device_manager.adapters.zigbee2mqtt.parser import (
    parse_devices,
)


def test_parse_devices_skips_records_without_string_identifiers():
    devices = parse_devices(
        [
            {
                "ieee_address": ["not", "hashable"],
                "friendly_name": "bad-address",
            },
            {
                "ieee_address": "0x00124b0000000001",
                "friendly_name": None,
            },
            {
                "ieee_address": "0x00124b0000000002",
                "friendly_name": "valid-device",
                "definition": {},
            },
        ]
    )

    assert list(devices) == ["0x00124b0000000002"]
    assert devices["0x00124b0000000002"]["friendly_name"] == "valid-device"


def test_parse_devices_tolerates_malformed_definition_and_exposes():
    devices = parse_devices(
        [
            {
                "ieee_address": "0x00124b0000000001",
                "friendly_name": "malformed-definition",
                "definition": "not-an-object",
            },
            {
                "ieee_address": "0x00124b0000000002",
                "friendly_name": "malformed-exposes",
                "definition": {
                    "exposes": [
                        {
                            "type": [],
                            "property": ["not", "a", "string"],
                            "name": {},
                            "features": {"unexpected": "object"},
                        }
                    ]
                },
            },
        ]
    )

    assert set(devices) == {
        "0x00124b0000000001",
        "0x00124b0000000002",
    }
    assert devices["0x00124b0000000001"]["capabilities"] == []
    assert devices["0x00124b0000000002"]["capabilities"] == []


def test_parse_devices_skips_one_deeply_nested_bad_record_without_losing_others():
    nested = {"type": "composite", "features": []}
    current = nested
    for _ in range(1_100):
        child = {"type": "composite", "features": []}
        current["features"].append(child)
        current = child

    devices = parse_devices(
        [
            {
                "ieee_address": "0x00124b0000000001",
                "friendly_name": "deeply-nested",
                "definition": {"exposes": [nested]},
            },
            {
                "ieee_address": "0x00124b0000000002",
                "friendly_name": "valid-device",
                "definition": {},
            },
        ]
    )

    assert list(devices) == ["0x00124b0000000002"]

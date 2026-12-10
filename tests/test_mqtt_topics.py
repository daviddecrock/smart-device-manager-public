"""Tests for MQTT topic root validation."""

import pytest

from custom_components.smart_device_manager.adapters.zigbee2mqtt.topics import (
    build_device_topic,
    normalize_base_topic,
)
from custom_components.smart_device_manager.config_flow import _validate_base_topic
from custom_components.smart_device_manager.adapters.zigbee2mqtt.topics import MQTTTopicValidationError


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("zigbee2mqtt", "zigbee2mqtt"),
        ("  david_en_anja/thuis/  ", "david_en_anja/thuis"),
        ("gebouw/verdieping 1", "gebouw/verdieping 1"),
    ],
)
def test_normalize_base_topic_accepts_valid_roots(value, expected):
    assert normalize_base_topic(value) == expected
    assert _validate_base_topic(value) == expected


@pytest.mark.parametrize(
    "value",
    [
        "",
        "   ",
        "/",
        "zigbee2mqtt/#",
        "zigbee2mqtt/+/bridge",
        "#",
        "zigbee2mqtt/\x00bridge",
        "a" * 65_536,
        None,
    ],
)
def test_normalize_base_topic_rejects_invalid_roots(value):
    with pytest.raises(ValueError):
        normalize_base_topic(value)


@pytest.mark.parametrize("value", ["zigbee2mqtt/#", "zigbee2mqtt/+", ""])
def test_options_flow_reports_invalid_base_topic(value):
    with pytest.raises(MQTTTopicValidationError):
        _validate_base_topic(value)



@pytest.mark.parametrize(
    ("friendly_name", "expected"),
    [
        ("lamp woonkamer", "zigbee2mqtt/lamp woonkamer"),
        ("david_en_anja-thuis", "zigbee2mqtt/david_en_anja-thuis"),
        ("sensor-温度", "zigbee2mqtt/sensor-温度"),
    ],
)
def test_build_device_topic_accepts_single_level_names(friendly_name, expected):
    assert build_device_topic("zigbee2mqtt", friendly_name) == expected


@pytest.mark.parametrize(
    "friendly_name",
    [
        "",
        "woonkamer/lamp",
        "woonkamer/+",
        "woonkamer/#",
        "woonkamer/\x00sensor",
        "a" * 65_530,
        None,
    ],
)
def test_build_device_topic_rejects_unsafe_device_names(friendly_name):
    with pytest.raises(ValueError):
        build_device_topic("zigbee2mqtt", friendly_name)


def test_build_device_topic_checks_combined_mqtt_topic_length():
    with pytest.raises(ValueError):
        build_device_topic("a" * 32_768, "b" * 32_768)


def test_build_device_topic_rejects_invalid_unicode():
    with pytest.raises(ValueError):
        build_device_topic("zigbee2mqtt", "\ud800")

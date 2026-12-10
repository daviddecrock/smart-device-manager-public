"""Regression tests for exact MQTT device subscription topics."""

import pytest

from custom_components.smart_device_manager.adapters.zigbee2mqtt import (
    Zigbee2MqttAdapter,
)


@pytest.mark.parametrize(
    "friendly_name",
    ["room/button", "room+", "room#", "room/availability", "bad\x00name"],
)
async def test_invalid_device_names_never_create_subscriptions(hass, friendly_name):
    adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", lambda: None)

    unsubscribe = await adapter.async_subscribe_device(
        friendly_name, lambda _msg: None
    )

    assert adapter._device_subscriptions == {}
    unsubscribe()
    adapter.async_stop()


async def test_valid_device_name_can_be_queued_before_mqtt_is_ready(hass):
    adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", lambda: None)

    unsubscribe = await adapter.async_subscribe_device(
        "button in woonkamer", lambda _msg: None
    )

    assert len(adapter._device_subscriptions) == 1
    assert adapter._device_subscriptions[1][0] == "button in woonkamer"
    assert adapter._device_subscriptions[1][2] is None

    unsubscribe()
    assert adapter._device_subscriptions == {}
    adapter.async_stop()

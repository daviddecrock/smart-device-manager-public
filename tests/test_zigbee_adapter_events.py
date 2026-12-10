"""Regression tests for duplicate Zigbee2MQTT state notifications."""

from __future__ import annotations

import json
from types import SimpleNamespace

from homeassistant.core import HomeAssistant

from custom_components.smart_device_manager.adapters.zigbee2mqtt import (
    Zigbee2MqttAdapter,
)


def _message(topic: str, payload: object) -> SimpleNamespace:
    return SimpleNamespace(
        topic=topic,
        payload=(
            json.dumps(payload).encode("utf-8")
            if not isinstance(payload, bytes)
            else payload
        ),
    )


async def test_duplicate_availability_messages_do_not_request_rebuild(
    hass: HomeAssistant,
) -> None:
    updates = []
    adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", lambda: updates.append(True))

    adapter._handle_availability(
        _message("zigbee2mqtt/lamp/availability", "online")
    )
    adapter._handle_availability(
        _message("zigbee2mqtt/lamp/availability", "online")
    )
    assert updates == [True]
    assert adapter.availability == {"lamp": "online"}

    adapter._handle_availability(
        _message("zigbee2mqtt/lamp/availability", "offline")
    )
    adapter._handle_availability(
        _message("zigbee2mqtt/lamp/availability", "offline")
    )
    assert updates == [True, True]
    assert adapter.availability == {"lamp": "offline"}


async def test_duplicate_bridge_state_messages_do_not_request_rebuild(
    hass: HomeAssistant,
) -> None:
    updates = []
    adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", lambda: updates.append(True))

    adapter._handle_bridge_state(_message("zigbee2mqtt/bridge/state", "online"))
    adapter._handle_bridge_state(_message("zigbee2mqtt/bridge/state", "online"))
    assert updates == [True]
    assert adapter.bridge_state == "online"

    adapter.devices_received = True
    adapter._handle_bridge_state(_message("zigbee2mqtt/bridge/state", "offline"))
    adapter._handle_bridge_state(_message("zigbee2mqtt/bridge/state", "offline"))
    assert updates == [True, True]
    assert adapter.bridge_state == "offline"
    assert adapter.devices_received is False
    assert adapter.inventory_refresh_required is True


async def test_duplicate_bridge_info_does_not_request_rebuild(
    hass: HomeAssistant,
) -> None:
    updates = []
    adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", lambda: updates.append(True))
    payload = {"version": "2.8.0", "coordinator": {"type": "zStack3x0"}}

    adapter._handle_bridge_info(_message("zigbee2mqtt/bridge/info", payload))
    adapter._handle_bridge_info(_message("zigbee2mqtt/bridge/info", payload))
    assert updates == [True]
    assert adapter.version == "2.8.0"
    assert adapter.coordinator_type == "zStack3x0"

    adapter._handle_bridge_info(
        _message(
            "zigbee2mqtt/bridge/info",
            {"version": "2.9.0", "coordinator": {"type": "zStack3x0"}},
        )
    )
    assert updates == [True, True]


async def test_duplicate_device_inventory_is_ignored_but_reconnect_snapshot_is_accepted(
    hass: HomeAssistant,
) -> None:
    updates = []
    adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", lambda: updates.append(True))
    payload = [
        {
            "ieee_address": "0x00124b0000000001",
            "friendly_name": "lamp",
            "type": "Router",
            "definition": {"exposes": []},
        }
    ]

    adapter._handle_bridge_devices(_message("zigbee2mqtt/bridge/devices", payload))
    adapter._handle_bridge_devices(_message("zigbee2mqtt/bridge/devices", payload))
    assert updates == [True]
    assert adapter.devices_received is True
    assert adapter.inventory_refresh_required is False

    # A fresh retained snapshot is still required after reconnect, even when
    # its contents are identical to the last known inventory.
    adapter.devices_received = False
    adapter.inventory_refresh_required = True
    adapter._handle_bridge_devices(_message("zigbee2mqtt/bridge/devices", payload))
    assert updates == [True, True]
    assert adapter.devices_received is True
    assert adapter.inventory_refresh_required is False

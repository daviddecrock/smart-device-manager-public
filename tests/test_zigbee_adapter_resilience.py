"""Lifecycle and fault-injection tests for the Zigbee2MQTT adapter."""

from __future__ import annotations

from unittest.mock import AsyncMock, Mock, patch

import pytest

from custom_components.smart_device_manager.adapters.zigbee2mqtt import (
    Zigbee2MqttAdapter,
)


@pytest.fixture
def mqtt_mocks():
    """Provide deterministic MQTT client and subscription mocks."""
    subscriptions = []

    async def subscribe(_hass, topic, _handler, _qos):
        unsubscribe = Mock(name=f"unsubscribe:{topic}")
        subscriptions.append((topic, unsubscribe))
        return unsubscribe

    with (
        patch(
            "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_wait_for_mqtt_client",
            new=AsyncMock(return_value=True),
        ),
        patch(
            "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe",
            new=AsyncMock(side_effect=subscribe),
        ) as subscribe_mock,
        patch(
            "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe_connection_status",
            return_value=Mock(name="unsubscribe_connection_status"),
        ),
        patch(
            "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.is_connected",
            return_value=True,
        ),
        patch(
            "custom_components.smart_device_manager.adapters.zigbee2mqtt.async_track_time_interval",
            return_value=Mock(name="unsubscribe_retry"),
        ),
    ):
        yield subscriptions, subscribe_mock


async def test_mqtt_available_after_startup_starts_adapter_immediately(hass):
    """A connection callback must start subscriptions without waiting 30 seconds."""
    adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", Mock())

    with (
        patch(
            "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_wait_for_mqtt_client",
            new=AsyncMock(side_effect=[False, True]),
        ),
        patch(
            "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe",
            new=AsyncMock(return_value=Mock()),
        ) as subscribe,
        patch(
            "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe_connection_status",
            return_value=Mock(),
        ),
        patch(
            "custom_components.smart_device_manager.adapters.zigbee2mqtt.async_track_time_interval",
            return_value=Mock(),
        ),
    ):
        await adapter.async_start()
        assert adapter._subscriptions_ready is False

        adapter._handle_mqtt_connection(True)
        await hass.async_block_till_done()

        assert adapter._subscriptions_ready is True
        assert subscribe.await_count == 4

    adapter.async_stop()


async def test_partial_base_subscription_failure_cleans_up_and_retries(hass):
    """A failed base-topic subscription must not leave partial listeners behind."""
    adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", Mock())
    first_unsubscribe = Mock()
    subscribe = AsyncMock(
        side_effect=[
            first_unsubscribe,
            RuntimeError("controlled subscription failure"),
            Mock(),
            Mock(),
            Mock(),
            Mock(),
        ]
    )

    with (
        patch(
            "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_wait_for_mqtt_client",
            new=AsyncMock(return_value=True),
        ),
        patch(
            "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe",
            new=subscribe,
        ),
        patch(
            "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe_connection_status",
            return_value=Mock(),
        ),
        patch(
            "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.is_connected",
            return_value=True,
        ),
        patch(
            "custom_components.smart_device_manager.adapters.zigbee2mqtt.async_track_time_interval",
            return_value=Mock(),
        ),
    ):
        await adapter.async_start()

        assert adapter._subscriptions_ready is False
        assert adapter._unsubscribers == []
        first_unsubscribe.assert_called_once()

        await adapter.async_start()

        assert adapter._subscriptions_ready is True
        assert len(adapter._unsubscribers) == 4

    adapter.async_stop()


async def test_failed_device_subscription_is_retried(hass, mqtt_mocks):
    """A button subscription failure must not become a permanently lost listener."""
    _subscriptions, subscribe = mqtt_mocks
    subscribe.side_effect = [
        *(Mock() for _ in range(4)),
        RuntimeError("controlled device subscription failure"),
        Mock(),
    ]
    adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", Mock())

    await adapter.async_start()
    unsubscribe = await adapter.async_subscribe_device(
        "button in woonkamer", Mock()
    )

    assert adapter._device_subscriptions[1][2] is None
    assert adapter._retry_unsub is not None

    await adapter._async_retry_device_subscriptions()

    assert adapter._device_subscriptions[1][2] is not None
    assert subscribe.await_count == 6

    unsubscribe()
    adapter.async_stop()


async def test_unsubscribe_during_inflight_device_subscription_cleans_up(hass):
    """Removing a device while MQTT subscribe awaits must cancel the late result."""
    adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", Mock())
    started = hass.loop.create_future()
    release = hass.loop.create_future()
    late_unsubscribe = Mock()

    async def subscribe(_hass, _topic, _handler, _qos):
        started.set_result(True)
        await release
        return late_unsubscribe

    with (
        patch(
            "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_wait_for_mqtt_client",
            new=AsyncMock(return_value=True),
        ),
        patch(
            "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe",
            new=AsyncMock(return_value=Mock()),
        ),
        patch(
            "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe_connection_status",
            return_value=Mock(),
        ),
        patch(
            "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.is_connected",
            return_value=True,
        ),
    ):
        await adapter.async_start()

    with patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe",
        new=subscribe,
    ):
        adapter.mqtt_available = True
        subscribe_task = hass.async_create_task(
            adapter.async_subscribe_device("button in woonkamer", Mock())
        )
        await started
        adapter.async_stop()
        release.set_result(True)
        await subscribe_task

    late_unsubscribe.assert_called_once()
    assert adapter._device_subscriptions == {}


async def test_disconnect_invalidates_inventory_until_reconnect_snapshot(hass):
    """A broker disconnect must hide stale devices until a new snapshot arrives."""
    from types import SimpleNamespace
    import json

    updates = []
    adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", lambda: updates.append(True))
    adapter._mqtt_connection_state = True
    adapter._subscriptions_ready = True
    adapter.mqtt_available = True
    adapter.bridge_state = "online"
    adapter.devices = {"lamp": {"friendly_name": "lamp", "type": "Router", "capabilities": []}}
    adapter.devices_received = True
    adapter.availability = {"lamp": "online"}

    adapter._handle_mqtt_connection(False)

    assert adapter.mqtt_available is False
    assert adapter.inventory_current is False
    assert adapter.devices_overview() == []
    assert adapter.devices_received is False
    assert adapter.inventory_refresh_required is True
    assert adapter.bridge_state is None
    assert adapter.availability == {}

    # Delayed messages from the old broker session must not revive stale state.
    message = SimpleNamespace(
        topic="zigbee2mqtt/bridge/devices",
        payload=json.dumps([{
            "ieee_address": "0x00124b0000000001",
            "friendly_name": "stale-lamp",
            "type": "Router",
            "definition": {"exposes": []},
        }]).encode(),
    )
    adapter._handle_bridge_devices(message)
    assert adapter.inventory_current is False
    assert adapter.devices_received is False

    adapter._handle_mqtt_connection(True)
    await hass.async_block_till_done()
    assert adapter.mqtt_available is True
    assert adapter.inventory_current is False

    # Only the new retained bridge/devices snapshot makes inventory current.
    message.payload = json.dumps([{
        "ieee_address": "0x00124b0000000002",
        "friendly_name": "fresh-lamp",
        "type": "Router",
        "definition": {"exposes": []},
    }]).encode()
    adapter._handle_bridge_devices(message)
    assert adapter.inventory_current is True
    assert [item["friendly_name"] for item in adapter.devices_overview()] == ["fresh-lamp"]
    adapter.async_stop()


async def test_bridge_offline_rejects_retained_inventory_until_online(hass):
    """A retained snapshot cannot override an explicit offline bridge state."""
    import json
    from types import SimpleNamespace

    adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", Mock())
    adapter._mqtt_connection_state = True
    adapter._subscriptions_ready = True
    adapter.mqtt_available = True
    adapter.bridge_state = "offline"
    adapter.inventory_refresh_required = True
    message = SimpleNamespace(
        topic="zigbee2mqtt/bridge/devices",
        payload=json.dumps([{
            "ieee_address": "0x00124b0000000001",
            "friendly_name": "lamp",
            "type": "Router",
            "definition": {"exposes": []},
        }]).encode(),
    )

    adapter._handle_bridge_devices(message)
    assert adapter.devices_received is False
    assert adapter.inventory_current is False

    adapter.bridge_state = "online"
    adapter._handle_bridge_devices(message)
    assert adapter.devices_received is True
    assert adapter.inventory_current is True
    adapter.async_stop()


async def test_repeated_reconnects_require_a_new_snapshot_each_time(hass):
    """Every broker loss invalidates inventory, including identical reconnect cycles."""
    import json
    from types import SimpleNamespace

    adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", Mock())
    adapter._subscriptions_ready = True
    adapter._mqtt_connection_state = True
    adapter.mqtt_available = True
    adapter.bridge_state = "online"
    payload = json.dumps([{
        "ieee_address": "0x00124b0000000001",
        "friendly_name": "lamp",
        "type": "Router",
        "definition": {"exposes": []},
    }]).encode()
    message = SimpleNamespace(topic="zigbee2mqtt/bridge/devices", payload=payload)

    for _ in range(3):
        adapter._handle_bridge_devices(message)
        assert adapter.inventory_current is True
        adapter._handle_mqtt_connection(False)
        assert adapter.inventory_current is False
        adapter._handle_mqtt_connection(True)
        await hass.async_block_till_done()
        assert adapter.inventory_current is False

    adapter._handle_bridge_devices(message)
    assert adapter.inventory_current is True
    adapter.async_stop()


async def test_mqtt_wait_failure_does_not_block_adapter_retry(hass):
    """An exception while waiting for MQTT must leave SDM setup recoverable."""
    adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", Mock())
    wait_for_mqtt = AsyncMock(
        side_effect=[
            RuntimeError("controlled MQTT wait failure"),
            True,
        ]
    )
    subscribe = AsyncMock(return_value=Mock())

    with (
        patch(
            "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_wait_for_mqtt_client",
            new=wait_for_mqtt,
        ),
        patch(
            "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe",
            new=subscribe,
        ),
        patch(
            "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe_connection_status",
            return_value=Mock(),
        ),
        patch(
            "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.is_connected",
            return_value=True,
        ),
        patch(
            "custom_components.smart_device_manager.adapters.zigbee2mqtt.async_track_time_interval",
            return_value=Mock(name="unsubscribe_retry"),
        ),
    ):
        await adapter.async_start()
        assert adapter._subscriptions_ready is False
        assert adapter._retry_unsub is not None
        assert subscribe.await_count == 0

        await adapter.async_start()
        assert adapter._subscriptions_ready is True
        assert subscribe.await_count == 4

    adapter.async_stop()


async def test_mqtt_status_read_failure_keeps_adapter_started(hass):
    """A status lookup failure after subscribing must not fail SDM setup."""
    adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", Mock())
    with (
        patch(
            "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_wait_for_mqtt_client",
            new=AsyncMock(return_value=True),
        ),
        patch(
            "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe",
            new=AsyncMock(return_value=Mock()),
        ) as subscribe,
        patch(
            "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe_connection_status",
            return_value=Mock(),
        ),
        patch(
            "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.is_connected",
            side_effect=RuntimeError("controlled status lookup failure"),
        ),
    ):
        await adapter.async_start()
        assert adapter._subscriptions_ready is True
        assert adapter.mqtt_available is True
        assert subscribe.await_count == 4

    adapter.async_stop()


async def test_connection_listener_failure_does_not_block_adapter_retry(hass):
    """A broken MQTT status hook must not abort SDM setup permanently."""
    adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", Mock())
    connection_listener = Mock(
        side_effect=[
            RuntimeError("controlled connection listener failure"),
            Mock(name="unsubscribe_connection_status"),
        ]
    )
    subscribe = AsyncMock(return_value=Mock())

    with (
        patch(
            "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_wait_for_mqtt_client",
            new=AsyncMock(return_value=True),
        ),
        patch(
            "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe",
            new=subscribe,
        ),
        patch(
            "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe_connection_status",
            new=connection_listener,
        ),
        patch(
            "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.is_connected",
            return_value=True,
        ),
        patch(
            "custom_components.smart_device_manager.adapters.zigbee2mqtt.async_track_time_interval",
            return_value=Mock(name="unsubscribe_retry"),
        ),
    ):
        await adapter.async_start()
        assert adapter._subscriptions_ready is False
        assert adapter._retry_unsub is not None
        assert subscribe.await_count == 0

        await adapter.async_start()
        assert adapter._subscriptions_ready is True
        assert connection_listener.call_count == 2
        assert subscribe.await_count == 4

    adapter.async_stop()

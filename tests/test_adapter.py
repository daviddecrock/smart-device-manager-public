import asyncio
from unittest.mock import patch
from types import SimpleNamespace

from homeassistant.util import dt as dt_util

from custom_components.smart_device_manager.adapters.zigbee2mqtt import (
    Zigbee2MqttAdapter,
)
from custom_components.smart_device_manager.adapters.zigbee2mqtt.parser import parse_state


async def test_partial_start_failure_cleans_up_and_schedules_retry(hass):
    adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", lambda: None)
    cleanup = []
    retry_callbacks = []

    async def subscribe(_hass, topic, _handler, _qos):
        if topic.endswith("/bridge/info"):
            raise RuntimeError("simulated subscribe failure")

        def remove():
            cleanup.append(topic)

        return remove

    def track_interval(_hass, callback, _interval):
        retry_callbacks.append(callback)
        return lambda: None

    with patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_wait_for_mqtt_client",
        return_value=True,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe",
        side_effect=subscribe,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.async_track_time_interval",
        side_effect=track_interval,
    ):
        await adapter.async_start()

        assert cleanup == ["zigbee2mqtt/bridge/state"]
        assert adapter.mqtt_available is False
        assert adapter._unsubscribers == []
        assert len(retry_callbacks) == 1

        adapter.async_stop()

    assert adapter._retry_unsub is None


async def test_mqtt_added_later_starts_adapter_and_device_subscriptions(hass):
    adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", lambda: None)
    subscribed_topics = []
    retry_callbacks = []
    retry_cleanup = []

    async def subscribe(_hass, topic, _handler, _qos):
        subscribed_topics.append(topic)
        return lambda: None

    def track_interval(_hass, callback, _interval):
        retry_callbacks.append(callback)

        def remove():
            retry_cleanup.append(True)

        return remove

    with patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_wait_for_mqtt_client",
        side_effect=[False, True],
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe",
        side_effect=subscribe,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.async_track_time_interval",
        side_effect=track_interval,
    ):
        await adapter.async_start()
        assert adapter.mqtt_available is False
        assert len(retry_callbacks) == 1

        unsubscribe_device = await adapter.async_subscribe_device(
            "garage_button", lambda _msg: None
        )

        # Simuleer dat MQTT pas na de eerste SDM-start wordt geconfigureerd
        # en volledig geladen is wanneer de volgende controle plaatsvindt.
        retry_callbacks[0](None)
        await hass.async_block_till_done()

        assert adapter.mqtt_available is True
        assert set(subscribed_topics) == {
            "zigbee2mqtt/bridge/state",
            "zigbee2mqtt/bridge/info",
            "zigbee2mqtt/bridge/devices",
            "zigbee2mqtt/+/availability",
            "zigbee2mqtt/garage_button",
        }
        assert retry_cleanup == [True]

        unsubscribe_device()
        adapter.async_stop()

    assert adapter.mqtt_available is False
    assert adapter._device_subscriptions == {}


async def test_stop_before_mqtt_becomes_available_prevents_late_start(hass):
    adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", lambda: None)
    subscribed_topics = []
    retry_callbacks = []
    retry_cleanup = []

    async def subscribe(_hass, topic, _handler, _qos):
        subscribed_topics.append(topic)
        return lambda: None

    def track_interval(_hass, callback, _interval):
        retry_callbacks.append(callback)

        def remove():
            retry_cleanup.append(True)

        return remove

    with patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_wait_for_mqtt_client",
        return_value=False,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe",
        side_effect=subscribe,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.async_track_time_interval",
        side_effect=track_interval,
    ):
        await adapter.async_start()
        assert len(retry_callbacks) == 1

        adapter.async_stop()
        retry_callbacks[0](None)
        await hass.async_block_till_done()

    assert subscribed_topics == []
    assert adapter.mqtt_available is False
    assert adapter._retry_unsub is None
    assert retry_cleanup == [True]
    assert adapter._device_subscriptions == {}


async def test_stop_during_device_subscription_cleans_up_late_subscription(hass):
    adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", lambda: None)
    subscription_started = asyncio.Event()
    finish_subscription = asyncio.Event()
    device_unsubscribed = []

    async def subscribe(_hass, topic, _handler, _qos):
        if topic == "zigbee2mqtt/late_button":
            subscription_started.set()
            await finish_subscription.wait()

            def remove_device_subscription():
                device_unsubscribed.append(topic)

            return remove_device_subscription
        return lambda: None

    with patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_wait_for_mqtt_client",
        return_value=True,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe",
        side_effect=subscribe,
    ):
        await adapter.async_start()
        assert adapter.mqtt_available is True

        subscribe_task = hass.async_create_task(
            adapter.async_subscribe_device("late_button", lambda _msg: None)
        )
        await subscription_started.wait()

        adapter.async_stop()
        finish_subscription.set()
        unsubscribe_device = await subscribe_task

        assert adapter._device_subscriptions == {}
        assert device_unsubscribed == ["zigbee2mqtt/late_button"]

        # De unsubscribe-callback moet veilig blijven na async_stop.
        unsubscribe_device()


async def test_stop_during_bridge_subscription_cleans_up_late_subscription(hass):
    adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", lambda: None)
    subscription_started = asyncio.Event()
    finish_subscription = asyncio.Event()
    bridge_unsubscribed = []

    async def subscribe(_hass, topic, _handler, _qos):
        if topic == "zigbee2mqtt/bridge/state":
            subscription_started.set()
            await finish_subscription.wait()

            def remove_bridge_subscription():
                bridge_unsubscribed.append(topic)

            return remove_bridge_subscription
        return lambda: None

    with patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_wait_for_mqtt_client",
        return_value=True,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe",
        side_effect=subscribe,
    ):
        start_task = hass.async_create_task(adapter.async_start())
        await subscription_started.wait()

        adapter.async_stop()
        finish_subscription.set()
        await start_task

        assert bridge_unsubscribed == ["zigbee2mqtt/bridge/state"]
        assert adapter._unsubscribers == []
        assert adapter.mqtt_available is False
        assert adapter._device_subscriptions == {}

async def test_concurrent_start_calls_create_only_one_set_of_subscriptions(hass):
    adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", lambda: None)
    subscription_started = asyncio.Event()
    finish_subscription = asyncio.Event()
    subscribed_topics = []

    async def subscribe(_hass, topic, _handler, _qos):
        subscribed_topics.append(topic)
        if topic == "zigbee2mqtt/bridge/state":
            subscription_started.set()
            await finish_subscription.wait()
        return lambda: None

    with patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_wait_for_mqtt_client",
        return_value=True,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe",
        side_effect=subscribe,
    ):
        first_start = hass.async_create_task(adapter.async_start())
        await subscription_started.wait()

        second_start = hass.async_create_task(adapter.async_start())
        await asyncio.sleep(0)

        finish_subscription.set()
        await asyncio.gather(first_start, second_start)

        expected_topics = {
            "zigbee2mqtt/bridge/state",
            "zigbee2mqtt/bridge/info",
            "zigbee2mqtt/bridge/devices",
            "zigbee2mqtt/+/availability",
        }
        assert set(subscribed_topics) == expected_topics
        assert len(subscribed_topics) == len(expected_topics)
        assert adapter.mqtt_available is True

        adapter.async_stop()

async def test_device_added_during_startup_is_subscribed(hass):
    adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", lambda: None)
    subscription_started = asyncio.Event()
    finish_subscription = asyncio.Event()
    subscribed_topics = []

    async def subscribe(_hass, topic, _handler, _qos):
        subscribed_topics.append(topic)
        if topic == "zigbee2mqtt/first_button":
            subscription_started.set()
            await finish_subscription.wait()
        return lambda: None

    await adapter.async_subscribe_device("first_button", lambda _msg: None)

    with patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_wait_for_mqtt_client",
        return_value=True,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe",
        side_effect=subscribe,
    ):
        start_task = hass.async_create_task(adapter.async_start())
        await subscription_started.wait()

        # Dit apparaat meldt zich aan terwijl de startlus haar lijst al heeft vastgelegd.
        await adapter.async_subscribe_device("late_button", lambda _msg: None)

        finish_subscription.set()
        await start_task

        assert "zigbee2mqtt/late_button" in subscribed_topics
        assert adapter._device_subscriptions[2][2] is not None
        assert adapter.mqtt_available is True

        adapter.async_stop()

async def test_stop_while_waiting_for_mqtt_client_prevents_subscriptions(hass):
    adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", lambda: None)
    wait_started = asyncio.Event()
    finish_wait = asyncio.Event()
    subscribed_topics = []

    async def wait_for_client(_hass):
        wait_started.set()
        await finish_wait.wait()
        return True

    async def subscribe(_hass, topic, _handler, _qos):
        subscribed_topics.append(topic)
        return lambda: None

    with patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_wait_for_mqtt_client",
        side_effect=wait_for_client,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe",
        side_effect=subscribe,
    ):
        start_task = hass.async_create_task(adapter.async_start())
        await wait_started.wait()

        adapter.async_stop()
        finish_wait.set()
        await start_task

    assert subscribed_topics == []
    assert adapter.mqtt_available is False
    assert adapter._unsubscribers == []
    assert adapter._device_subscriptions == {}
    assert adapter._retry_unsub is None

async def test_transient_bridge_subscription_failure_is_retried(hass):
    adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", lambda: None)
    subscribed_topics = []
    cleanup = []
    retry_callbacks = []
    retry_cleanup = []
    failed_once = False

    async def subscribe(_hass, topic, _handler, _qos):
        nonlocal failed_once
        subscribed_topics.append(topic)

        if topic == "zigbee2mqtt/bridge/info" and not failed_once:
            failed_once = True
            raise RuntimeError("temporary MQTT subscribe failure")

        def remove():
            cleanup.append(topic)

        return remove

    def track_interval(_hass, callback, _interval):
        retry_callbacks.append(callback)

        def remove():
            retry_cleanup.append(True)

        return remove

    with patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_wait_for_mqtt_client",
        return_value=True,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe",
        side_effect=subscribe,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.async_track_time_interval",
        side_effect=track_interval,
    ):
        await adapter.async_start()

        assert adapter.mqtt_available is False
        assert cleanup == ["zigbee2mqtt/bridge/state"]
        assert len(retry_callbacks) == 1

        retry_callbacks[0](None)
        await hass.async_block_till_done()

        assert adapter.mqtt_available is True
        assert set(subscribed_topics) == {
            "zigbee2mqtt/bridge/state",
            "zigbee2mqtt/bridge/info",
            "zigbee2mqtt/bridge/devices",
            "zigbee2mqtt/+/availability",
        }
        assert retry_cleanup == [True]

        adapter.async_stop()

    assert adapter._unsubscribers == []
    assert adapter._device_subscriptions == {}

async def test_device_subscription_failure_after_start_is_retried(hass):
    adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", lambda: None)
    retry_callbacks = []
    subscribed_topics = []
    cleanup = []
    failed_once = False

    async def subscribe(_hass, topic, _handler, _qos):
        nonlocal failed_once
        subscribed_topics.append(topic)
        if topic == "zigbee2mqtt/later_button" and not failed_once:
            failed_once = True
            raise RuntimeError("temporary device subscribe failure")

        def remove():
            cleanup.append(topic)

        return remove

    def track_interval(_hass, callback, _interval):
        retry_callbacks.append(callback)
        return lambda: None

    with patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_wait_for_mqtt_client",
        return_value=True,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe",
        side_effect=subscribe,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.async_track_time_interval",
        side_effect=track_interval,
    ):
        await adapter.async_start()
        assert adapter.mqtt_available is True

        unsubscribe_device = await adapter.async_subscribe_device(
            "later_button", lambda _msg: None
        )

        assert adapter.mqtt_available is True
        assert len(retry_callbacks) == 1
        assert adapter._device_subscriptions[1][2] is None

        retry_callbacks[0](None)
        await hass.async_block_till_done()

        assert subscribed_topics.count("zigbee2mqtt/later_button") == 2
        assert adapter._device_subscriptions[1][2] is not None

        unsubscribe_device()
        assert adapter._device_subscriptions == {}
        assert cleanup == ["zigbee2mqtt/later_button"]

        adapter.async_stop()

    assert adapter._unsubscribers == []

async def test_removed_device_during_retry_subscription_is_not_resubscribed(hass):
    adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", lambda: None)
    retry_callbacks = []
    subscribed_topics = []
    late_unsubscribed = []
    retry_started = asyncio.Event()
    finish_retry = asyncio.Event()
    failed_once = False

    async def subscribe(_hass, topic, _handler, _qos):
        nonlocal failed_once
        subscribed_topics.append(topic)

        if topic == "zigbee2mqtt/removed_button":
            if not failed_once:
                failed_once = True
                raise RuntimeError("temporary device subscribe failure")

            retry_started.set()
            await finish_retry.wait()

            def remove_late_subscription():
                late_unsubscribed.append(topic)

            return remove_late_subscription

        return lambda: None

    def track_interval(_hass, callback, _interval):
        retry_callbacks.append(callback)
        return lambda: None

    with patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_wait_for_mqtt_client",
        return_value=True,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe",
        side_effect=subscribe,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.async_track_time_interval",
        side_effect=track_interval,
    ):
        await adapter.async_start()
        assert adapter.mqtt_available is True

        unsubscribe_device = await adapter.async_subscribe_device(
            "removed_button", lambda _msg: None
        )

        assert len(retry_callbacks) == 1
        assert adapter._device_subscriptions[1][2] is None

        # Start de automatische nieuwe poging en wacht tot MQTT subscribe bezig is.
        retry_callbacks[0](None)
        await retry_started.wait()

        # Verwijder het apparaat terwijl de MQTT-aanvraag nog niet is afgerond.
        unsubscribe_device()
        assert adapter._device_subscriptions == {}

        finish_retry.set()
        await hass.async_block_till_done()

        assert subscribed_topics.count("zigbee2mqtt/removed_button") == 2
        assert late_unsubscribed == ["zigbee2mqtt/removed_button"]
        assert adapter._device_subscriptions == {}
        assert adapter.mqtt_available is True
        assert adapter._retry_unsub is None

        adapter.async_stop()

    assert adapter._unsubscribers == []

async def test_device_subscription_keeps_retrying_until_mqtt_recovers(hass):
    adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", lambda: None)
    retry_callbacks = []
    retry_cleanup = []
    device_attempts = 0

    async def subscribe(_hass, topic, _handler, _qos):
        nonlocal device_attempts
        if topic == "zigbee2mqtt/intermittent_button":
            device_attempts += 1
            if device_attempts < 4:
                raise RuntimeError("MQTT temporarily unavailable")

        return lambda: None

    def track_interval(_hass, callback, _interval):
        retry_callbacks.append(callback)

        def remove():
            retry_cleanup.append(True)

        return remove

    with patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_wait_for_mqtt_client",
        return_value=True,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe",
        side_effect=subscribe,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.async_track_time_interval",
        side_effect=track_interval,
    ):
        await adapter.async_start()
        unsubscribe_device = await adapter.async_subscribe_device(
            "intermittent_button", lambda _msg: None
        )

        assert device_attempts == 1
        assert len(retry_callbacks) == 1
        assert adapter._device_subscriptions[1][2] is None
        assert adapter._retry_unsub is not None

        # Twee opeenvolgende mislukte pogingen mogen de retry niet stoppen.
        for expected_attempt in (2, 3):
            retry_callbacks[0](None)
            await hass.async_block_till_done()
            assert device_attempts == expected_attempt
            assert adapter._device_subscriptions[1][2] is None
            assert adapter._retry_unsub is not None
            assert len(retry_callbacks) == 1

        # Zodra MQTT weer reageert, wordt het abonnement actief en de timer verwijderd.
        retry_callbacks[0](None)
        await hass.async_block_till_done()

        assert device_attempts == 4
        assert adapter._device_subscriptions[1][2] is not None
        assert adapter._retry_unsub is None
        assert retry_cleanup == [True]

        unsubscribe_device()
        assert adapter._device_subscriptions == {}
        adapter.async_stop()

    assert adapter._unsubscribers == []

async def test_one_device_retry_failure_does_not_block_other_device_recovery(hass):
    adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", lambda: None)
    retry_callbacks = []
    retry_cleanup = []
    attempts = {"first_button": 0, "second_button": 0}

    async def subscribe(_hass, topic, _handler, _qos):
        for name in attempts:
            if topic == f"zigbee2mqtt/{name}":
                attempts[name] += 1
                # first_button faalt tweemaal; second_button slechts eenmaal.
                failure_limit = 3 if name == "first_button" else 2
                if attempts[name] < failure_limit:
                    raise RuntimeError(f"temporary failure for {name}")
        return lambda: None

    def track_interval(_hass, callback, _interval):
        retry_callbacks.append(callback)

        def remove():
            retry_cleanup.append(True)

        return remove

    with patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_wait_for_mqtt_client",
        return_value=True,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe",
        side_effect=subscribe,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.async_track_time_interval",
        side_effect=track_interval,
    ):
        await adapter.async_start()
        unsubscribe_first = await adapter.async_subscribe_device(
            "first_button", lambda _msg: None
        )
        unsubscribe_second = await adapter.async_subscribe_device(
            "second_button", lambda _msg: None
        )

        assert attempts == {"first_button": 1, "second_button": 1}
        assert len(retry_callbacks) == 1

        # Eerste herstelronde: first_button faalt opnieuw, second_button herstelt.
        retry_callbacks[0](None)
        await hass.async_block_till_done()

        assert attempts == {"first_button": 2, "second_button": 2}
        assert adapter._device_subscriptions[1][2] is None
        assert adapter._device_subscriptions[2][2] is not None
        assert adapter._retry_unsub is not None
        assert retry_cleanup == []

        # Tweede herstelronde: first_button herstelt; pas nu mag de timer stoppen.
        retry_callbacks[0](None)
        await hass.async_block_till_done()

        assert attempts == {"first_button": 3, "second_button": 2}
        assert adapter._device_subscriptions[1][2] is not None
        assert adapter._device_subscriptions[2][2] is not None
        assert adapter._retry_unsub is None
        assert retry_cleanup == [True]

        unsubscribe_first()
        unsubscribe_second()
        assert adapter._device_subscriptions == {}
        adapter.async_stop()

    assert adapter._unsubscribers == []

async def test_stop_during_device_retry_cleans_up_late_subscription(hass):
    adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", lambda: None)
    retry_callbacks = []
    retry_cleanup = []
    retry_started = asyncio.Event()
    finish_retry = asyncio.Event()
    device_attempts = 0
    late_unsubscribed = []

    async def subscribe(_hass, topic, _handler, _qos):
        nonlocal device_attempts
        if topic == "zigbee2mqtt/stopping_button":
            device_attempts += 1
            if device_attempts == 1:
                raise RuntimeError("temporary device subscribe failure")
            retry_started.set()
            await finish_retry.wait()

            def remove_late_subscription():
                late_unsubscribed.append(topic)

            return remove_late_subscription
        return lambda: None

    def track_interval(_hass, callback, _interval):
        retry_callbacks.append(callback)

        def remove():
            retry_cleanup.append(True)

        return remove

    with patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_wait_for_mqtt_client",
        return_value=True,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe",
        side_effect=subscribe,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.async_track_time_interval",
        side_effect=track_interval,
    ):
        await adapter.async_start()
        unsubscribe_device = await adapter.async_subscribe_device(
            "stopping_button", lambda _msg: None
        )
        assert len(retry_callbacks) == 1

        retry_callbacks[0](None)
        await retry_started.wait()

        # Stop SDM terwijl de nieuwe MQTT-aanvraag nog bezig is.
        adapter.async_stop()
        assert adapter._device_subscriptions == {}
        assert adapter.mqtt_available is False
        assert adapter._retry_unsub is None

        finish_retry.set()
        await hass.async_block_till_done()

        assert device_attempts == 2
        assert late_unsubscribed == ["zigbee2mqtt/stopping_button"]
        assert adapter._device_subscriptions == {}
        assert adapter._unsubscribers == []
        assert adapter.mqtt_available is False
        assert adapter._retry_unsub is None
        assert retry_cleanup == [True]

        # Een callback die na stop nog wordt aangeroepen blijft veilig.
        unsubscribe_device()

    assert adapter._stopped is True

async def test_startup_bridge_failure_recovers_all_pending_device_subscriptions(hass):
    adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", lambda: None)
    retry_callbacks = []
    retry_cleanup = []
    subscribed_topics = []
    unsubscribed_topics = []
    failed_once = False

    async def subscribe(_hass, topic, _handler, _qos):
        nonlocal failed_once
        subscribed_topics.append(topic)

        if topic == "zigbee2mqtt/bridge/info" and not failed_once:
            failed_once = True
            raise RuntimeError("temporary bridge subscribe failure")

        def remove():
            unsubscribed_topics.append(topic)

        return remove

    def track_interval(_hass, callback, _interval):
        retry_callbacks.append(callback)

        def remove():
            retry_cleanup.append(True)

        return remove

    with patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_wait_for_mqtt_client",
        return_value=True,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe",
        side_effect=subscribe,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.async_track_time_interval",
        side_effect=track_interval,
    ):
        unsubscribe_first = await adapter.async_subscribe_device(
            "first_button", lambda _msg: None
        )
        unsubscribe_second = await adapter.async_subscribe_device(
            "second_button", lambda _msg: None
        )

        # De eerste bridge-subscribe slaagt, de tweede faalt.
        await adapter.async_start()

        assert adapter.mqtt_available is False
        assert adapter._unsubscribers == []
        assert adapter._device_subscriptions[1][2] is None
        assert adapter._device_subscriptions[2][2] is None
        assert unsubscribed_topics == ["zigbee2mqtt/bridge/state"]
        assert len(retry_callbacks) == 1

        # De volgende startpoging moet bridge én alle wachtende apparaten herstellen.
        retry_callbacks[0](None)
        await hass.async_block_till_done()

        bridge_topics = {
            "zigbee2mqtt/bridge/state",
            "zigbee2mqtt/bridge/info",
            "zigbee2mqtt/bridge/devices",
            "zigbee2mqtt/+/availability",
        }
        assert adapter.mqtt_available is True
        assert bridge_topics.issubset(set(subscribed_topics))
        assert subscribed_topics.count("zigbee2mqtt/first_button") == 1
        assert subscribed_topics.count("zigbee2mqtt/second_button") == 1
        assert all(
            subscription[2] is not None
            for subscription in adapter._device_subscriptions.values()
        )
        assert len(adapter._unsubscribers) == 4
        assert adapter._retry_unsub is None
        assert retry_cleanup == [True]

        unsubscribe_first()
        unsubscribe_second()
        adapter.async_stop()

    assert adapter._device_subscriptions == {}
    assert adapter._unsubscribers == []
    assert set(unsubscribed_topics) == bridge_topics | {
        "zigbee2mqtt/first_button",
        "zigbee2mqtt/second_button",
    }

async def test_repeated_adapter_lifecycles_do_not_leak_subscriptions_or_retries(hass):
    subscribed_topics = []
    unsubscribed_topics = []
    retry_callbacks = []
    retry_cleanup = []

    async def subscribe(_hass, topic, _handler, _qos):
        subscribed_topics.append(topic)

        def remove():
            unsubscribed_topics.append(topic)

        return remove

    def track_interval(_hass, callback, _interval):
        retry_callbacks.append(callback)

        def remove():
            retry_cleanup.append(len(retry_callbacks))

        return remove

    bridge_topics = {
        "zigbee2mqtt/bridge/state",
        "zigbee2mqtt/bridge/info",
        "zigbee2mqtt/bridge/devices",
        "zigbee2mqtt/+/availability",
    }

    # Een nieuwe adapter wordt aangemaakt bij elke integratie-herlaadcyclus.
    with patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_wait_for_mqtt_client",
        side_effect=[False, True, False, True, False, True],
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe",
        side_effect=subscribe,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.async_track_time_interval",
        side_effect=track_interval,
    ):
        for cycle in range(3):
            adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", lambda: None)

            await adapter.async_start()
            assert adapter.mqtt_available is False
            assert adapter._retry_unsub is not None
            assert len(retry_callbacks) == cycle + 1

            # MQTT komt beschikbaar; de bestaande retry start de adapter.
            retry_callbacks[-1](None)
            await hass.async_block_till_done()

            assert adapter.mqtt_available is True
            assert adapter._retry_unsub is None
            assert set(subscribed_topics[cycle * 4 : (cycle + 1) * 4]) == bridge_topics
            assert len(subscribed_topics[cycle * 4 : (cycle + 1) * 4]) == 4

            # Een extra start terwijl de adapter actief is mag niets dupliceren.
            await adapter.async_start()
            assert len(subscribed_topics[cycle * 4 : (cycle + 1) * 4]) == 4

            adapter.async_stop()
            assert adapter.mqtt_available is False
            assert adapter._unsubscribers == []
            assert adapter._device_subscriptions == {}
            assert adapter._retry_unsub is None
            assert len(unsubscribed_topics) == (cycle + 1) * 4
            assert retry_cleanup == [1, 2, 3][: cycle + 1]

    assert subscribed_topics == unsubscribed_topics

async def test_removed_and_readded_device_during_adapter_restart_gets_fresh_subscription(hass):
    subscribed_topics = []
    unsubscribed_topics = []
    handlers = []

    async def subscribe(_hass, topic, handler, _qos):
        subscribed_topics.append(topic)
        handlers.append(handler)

        def remove():
            unsubscribed_topics.append(topic)

        return remove

    with patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_wait_for_mqtt_client",
        return_value=True,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe",
        side_effect=subscribe,
    ):
        # Eerste integratielevenscyclus met het oorspronkelijke apparaat.
        first_adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", lambda: None)
        old_unsubscribe = await first_adapter.async_subscribe_device(
            "workshop_button", lambda _msg: None
        )
        await first_adapter.async_start()

        assert first_adapter.mqtt_available is True
        assert subscribed_topics.count("zigbee2mqtt/workshop_button") == 1

        # Apparaat wordt verwijderd; daarna wordt de integratie herladen.
        old_unsubscribe()
        first_adapter.async_stop()

        assert first_adapter._device_subscriptions == {}
        assert first_adapter._unsubscribers == []
        assert unsubscribed_topics.count("zigbee2mqtt/workshop_button") == 1

        # Hetzelfde friendly_name wordt opnieuw aangemeld in de nieuwe adapter.
        second_adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", lambda: None)
        new_unsubscribe = await second_adapter.async_subscribe_device(
            "workshop_button", lambda _msg: None
        )
        await second_adapter.async_start()

        assert second_adapter.mqtt_available is True
        assert subscribed_topics.count("zigbee2mqtt/workshop_button") == 2
        assert second_adapter._device_subscriptions[1][2] is not None

        # Een oude callback mag het nieuwe abonnement niet beïnvloeden.
        old_unsubscribe()
        assert second_adapter._device_subscriptions[1][2] is not None
        assert unsubscribed_topics.count("zigbee2mqtt/workshop_button") == 1

        new_unsubscribe()
        assert second_adapter._device_subscriptions == {}
        assert unsubscribed_topics.count("zigbee2mqtt/workshop_button") == 2

        second_adapter.async_stop()

    assert subscribed_topics.count("zigbee2mqtt/workshop_button") == 2
    assert unsubscribed_topics.count("zigbee2mqtt/workshop_button") == 2

async def test_removed_device_during_subscribe_does_not_replace_readded_device(hass):
    adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", lambda: None)
    old_subscribe_started = asyncio.Event()
    finish_old_subscribe = asyncio.Event()
    subscribed_topics = []
    unsubscribed_topics = []

    async def subscribe(_hass, topic, _handler, _qos):
        subscribed_topics.append(topic)

        if topic == "zigbee2mqtt/old_button":
            old_subscribe_started.set()
            await finish_old_subscribe.wait()

        def remove():
            unsubscribed_topics.append(topic)

        return remove

    with patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_wait_for_mqtt_client",
        return_value=True,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe",
        side_effect=subscribe,
    ):
        await adapter.async_start()
        assert adapter.mqtt_available is True

        # Het oude apparaat begint een MQTT-subscribe die nog niet is afgerond.
        old_task = hass.async_create_task(
            adapter.async_subscribe_device("old_button", lambda _msg: None)
        )
        await old_subscribe_started.wait()
        assert 1 in adapter._device_subscriptions

        # Simuleer dat de oude apparaatregistratie intussen wordt verwijderd.
        adapter._device_subscriptions.pop(1)

        # Een vervangend apparaat wordt aangemeld terwijl de oude aanvraag nog loopt.
        new_unsubscribe = await adapter.async_subscribe_device(
            "replacement_button", lambda _msg: None
        )
        assert adapter._device_subscriptions[2][0] == "replacement_button"
        assert adapter._device_subscriptions[2][2] is not None

        # De oude aanvraag komt pas daarna terug en moet zichzelf opruimen.
        finish_old_subscribe.set()
        old_unsubscribe = await old_task

        assert subscribed_topics.count("zigbee2mqtt/old_button") == 1
        assert subscribed_topics.count("zigbee2mqtt/replacement_button") == 1
        assert unsubscribed_topics == ["zigbee2mqtt/old_button"]
        assert adapter._device_subscriptions == {
            2: adapter._device_subscriptions[2]
        }
        assert adapter._device_subscriptions[2][0] == "replacement_button"
        assert adapter._device_subscriptions[2][2] is not None

        # De oude callback mag de vervangende registratie niet verwijderen.
        old_unsubscribe()
        assert 2 in adapter._device_subscriptions
        assert adapter._device_subscriptions[2][0] == "replacement_button"

        new_unsubscribe()
        assert adapter._device_subscriptions == {}
        assert unsubscribed_topics == [
            "zigbee2mqtt/old_button",
            "zigbee2mqtt/replacement_button",
        ]

        adapter.async_stop()

    assert adapter._unsubscribers == []
    assert adapter._retry_unsub is None

async def test_simultaneous_device_retry_signals_create_only_one_subscription(hass):
    adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", lambda: None)
    retry_callbacks = []
    retry_cleanup = []
    device_attempts = 0
    retry_started = asyncio.Event()
    finish_retry = asyncio.Event()
    device_unsubscribed = []

    async def subscribe(_hass, topic, _handler, _qos):
        nonlocal device_attempts
        if topic == "zigbee2mqtt/concurrent_button":
            device_attempts += 1
            if device_attempts == 1:
                raise RuntimeError("temporary device subscribe failure")
            retry_started.set()
            await finish_retry.wait()

            def remove_device_subscription():
                device_unsubscribed.append(topic)

            return remove_device_subscription
        return lambda: None

    def track_interval(_hass, callback, _interval):
        retry_callbacks.append(callback)

        def remove():
            retry_cleanup.append(True)

        return remove

    with patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_wait_for_mqtt_client",
        return_value=True,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe",
        side_effect=subscribe,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.async_track_time_interval",
        side_effect=track_interval,
    ):
        await adapter.async_start()
        unsubscribe_device = await adapter.async_subscribe_device(
            "concurrent_button", lambda _msg: None
        )

        assert device_attempts == 1
        assert adapter._device_subscriptions[1][2] is None
        assert len(retry_callbacks) == 1
        assert adapter._retry_unsub is not None

        # Meerdere timer-signalen komen binnen voordat de eerste retry klaar is.
        retry_callbacks[0](None)
        retry_callbacks[0](None)
        await retry_started.wait()
        retry_callbacks[0](None)

        # De eerste MQTT-aanvraag blijft even open; andere pogingen wachten op de lock.
        assert device_attempts == 2
        assert adapter._device_subscriptions[1][2] is None

        finish_retry.set()
        await hass.async_block_till_done()

        # Slechts één retry mocht het MQTT-abonnement werkelijk registreren.
        assert device_attempts == 2
        assert adapter._device_subscriptions[1][2] is not None
        assert adapter._retry_unsub is None
        assert retry_cleanup == [True]
        assert device_unsubscribed == []

        unsubscribe_device()
        assert adapter._device_subscriptions == {}
        assert device_unsubscribed == ["zigbee2mqtt/concurrent_button"]

        adapter.async_stop()

    assert adapter._unsubscribers == []
    assert adapter._retry_unsub is None

async def test_device_added_during_retry_round_is_recovered_on_next_round(hass):
    adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", lambda: None)
    retry_callbacks = []
    retry_cleanup = []
    attempts = {"first_button": 0, "late_button": 0}
    first_retry_started = asyncio.Event()
    finish_first_retry = asyncio.Event()

    async def subscribe(_hass, topic, _handler, _qos):
        for name in attempts:
            if topic == f"zigbee2mqtt/{name}":
                attempts[name] += 1

                if name == "first_button" and attempts[name] == 1:
                    raise RuntimeError("temporary first device failure")

                if name == "first_button" and attempts[name] == 2:
                    first_retry_started.set()
                    await finish_first_retry.wait()

                if name == "late_button" and attempts[name] == 1:
                    raise RuntimeError("temporary late device failure")

        return lambda: None

    def track_interval(_hass, callback, _interval):
        retry_callbacks.append(callback)

        def remove():
            retry_cleanup.append(True)

        return remove

    with patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_wait_for_mqtt_client",
        return_value=True,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe",
        side_effect=subscribe,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.async_track_time_interval",
        side_effect=track_interval,
    ):
        await adapter.async_start()

        unsubscribe_first = await adapter.async_subscribe_device(
            "first_button", lambda _msg: None
        )
        assert attempts == {"first_button": 1, "late_button": 0}
        assert adapter._device_subscriptions[1][2] is None
        assert len(retry_callbacks) == 1

        # Start de herstelronde voor het eerste apparaat en houd MQTT even vast.
        retry_callbacks[0](None)
        await first_retry_started.wait()

        # Een tweede apparaat meldt zich aan terwijl de herstelronde bezig is.
        unsubscribe_late = await adapter.async_subscribe_device(
            "late_button", lambda _msg: None
        )
        assert attempts == {"first_button": 2, "late_button": 1}
        assert adapter._device_subscriptions[2][2] is None
        assert adapter._retry_unsub is not None

        finish_first_retry.set()
        await hass.async_block_till_done()

        # Het nieuwe apparaat viel buiten de lopende momentopname,
        # maar blijft pending en wordt in de volgende ronde opnieuw geprobeerd.
        assert attempts == {"first_button": 2, "late_button": 1}
        assert adapter._device_subscriptions[1][2] is not None
        assert adapter._device_subscriptions[2][2] is None
        assert adapter._retry_unsub is not None
        assert retry_cleanup == []

        retry_callbacks[0](None)
        await hass.async_block_till_done()

        assert attempts == {"first_button": 2, "late_button": 2}
        assert adapter._device_subscriptions[1][2] is not None
        assert adapter._device_subscriptions[2][2] is not None
        assert adapter._retry_unsub is None
        assert retry_cleanup == [True]

        unsubscribe_first()
        unsubscribe_late()
        assert adapter._device_subscriptions == {}
        adapter.async_stop()

    assert adapter._unsubscribers == []
    assert adapter._retry_unsub is None

async def test_removed_device_during_another_device_retry_is_not_resubscribed(hass):
    adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", lambda: None)
    retry_callbacks = []
    retry_cleanup = []
    attempts = {"first_button": 0, "removed_button": 0}
    first_retry_started = asyncio.Event()
    finish_first_retry = asyncio.Event()
    unsubscribed_topics = []

    async def subscribe(_hass, topic, _handler, _qos):
        for name in attempts:
            if topic == f"zigbee2mqtt/{name}":
                attempts[name] += 1

                if attempts[name] == 1:
                    raise RuntimeError("temporary device subscribe failure")

                if name == "first_button":
                    first_retry_started.set()
                    await finish_first_retry.wait()

                def remove():
                    unsubscribed_topics.append(topic)

                return remove

        return lambda: None

    def track_interval(_hass, callback, _interval):
        retry_callbacks.append(callback)

        def remove():
            retry_cleanup.append(True)

        return remove

    with patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_wait_for_mqtt_client",
        return_value=True,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe",
        side_effect=subscribe,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.async_track_time_interval",
        side_effect=track_interval,
    ):
        await adapter.async_start()

        unsubscribe_first = await adapter.async_subscribe_device(
            "first_button", lambda _msg: None
        )
        unsubscribe_removed = await adapter.async_subscribe_device(
            "removed_button", lambda _msg: None
        )

        assert attempts == {"first_button": 1, "removed_button": 1}
        assert adapter._device_subscriptions[1][2] is None
        assert adapter._device_subscriptions[2][2] is None
        assert len(retry_callbacks) == 1

        # De herstelronde start voor het eerste apparaat en wacht op MQTT.
        retry_callbacks[0](None)
        await first_retry_started.wait()

        # Verwijder het tweede apparaat terwijl de eerste retry nog loopt.
        unsubscribe_removed()
        assert 2 not in adapter._device_subscriptions

        finish_first_retry.set()
        await hass.async_block_till_done()

        # De snapshot bevatte het tweede apparaat, maar de retry moet de
        # inmiddels verwijderde registratie overslaan.
        assert attempts == {"first_button": 2, "removed_button": 1}
        assert adapter._device_subscriptions[1][2] is not None
        assert 2 not in adapter._device_subscriptions
        assert adapter._retry_unsub is None
        assert retry_cleanup == [True]
        assert unsubscribed_topics == []

        unsubscribe_first()
        assert adapter._device_subscriptions == {}
        assert unsubscribed_topics == ["zigbee2mqtt/first_button"]

        adapter.async_stop()

    assert adapter._unsubscribers == []
    assert adapter._retry_unsub is None

async def test_removed_and_readded_same_device_during_retry_keeps_new_subscription(hass):
    adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", lambda: None)
    retry_callbacks = []
    retry_cleanup = []
    attempts = {"first_button": 0, "reused_button": 0}
    first_retry_started = asyncio.Event()
    finish_first_retry = asyncio.Event()
    unsubscribed_topics = []

    async def subscribe(_hass, topic, _handler, _qos):
        for name in attempts:
            if topic == f"zigbee2mqtt/{name}":
                attempts[name] += 1

                if attempts[name] == 1:
                    raise RuntimeError("temporary device subscribe failure")

                if name == "first_button":
                    first_retry_started.set()
                    await finish_first_retry.wait()

                def remove():
                    unsubscribed_topics.append(topic)

                return remove

        return lambda: None

    def track_interval(_hass, callback, _interval):
        retry_callbacks.append(callback)

        def remove():
            retry_cleanup.append(True)

        return remove

    with patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_wait_for_mqtt_client",
        return_value=True,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe",
        side_effect=subscribe,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.async_track_time_interval",
        side_effect=track_interval,
    ):
        await adapter.async_start()

        unsubscribe_first = await adapter.async_subscribe_device(
            "first_button", lambda _msg: None
        )
        unsubscribe_old = await adapter.async_subscribe_device(
            "reused_button", lambda _msg: None
        )

        assert attempts == {"first_button": 1, "reused_button": 1}
        assert adapter._device_subscriptions[1][2] is None
        assert adapter._device_subscriptions[2][2] is None
        assert len(retry_callbacks) == 1

        # De herstelronde start; de eerste MQTT-aanvraag blijft open.
        retry_callbacks[0](None)
        await first_retry_started.wait()

        # Verwijder het oude apparaat en voeg dezelfde friendly_name opnieuw toe.
        unsubscribe_old()
        assert 2 not in adapter._device_subscriptions

        unsubscribe_new = await adapter.async_subscribe_device(
            "reused_button", lambda _msg: None
        )
        assert attempts == {"first_button": 2, "reused_button": 2}
        assert 3 in adapter._device_subscriptions
        assert adapter._device_subscriptions[3][0] == "reused_button"
        assert adapter._device_subscriptions[3][2] is not None

        finish_first_retry.set()
        await hass.async_block_till_done()

        # De oude snapshot-entry mag de nieuwe registratie niet overschrijven
        # of nogmaals aanmelden.
        assert attempts == {"first_button": 2, "reused_button": 2}
        assert 2 not in adapter._device_subscriptions
        assert adapter._device_subscriptions[3][2] is not None
        assert adapter._retry_unsub is None
        assert retry_cleanup == [True]
        assert unsubscribed_topics == []

        unsubscribe_new()
        unsubscribe_first()
        assert adapter._device_subscriptions == {}
        assert unsubscribed_topics == [
            "zigbee2mqtt/reused_button",
            "zigbee2mqtt/first_button",
        ]

        adapter.async_stop()

    assert adapter._unsubscribers == []
    assert adapter._retry_unsub is None

async def test_multiple_devices_removed_and_readded_during_retry_keep_new_subscriptions(hass):
    adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", lambda: None)
    retry_callbacks = []
    retry_cleanup = []
    attempts = {
        "first_button": 0,
        "old_alpha": 0,
        "old_beta": 0,
    }
    first_retry_started = asyncio.Event()
    finish_first_retry = asyncio.Event()
    unsubscribed_topics = []

    async def subscribe(_hass, topic, _handler, _qos):
        for name in attempts:
            if topic == f"zigbee2mqtt/{name}":
                attempts[name] += 1

                if attempts[name] == 1:
                    raise RuntimeError("temporary device subscribe failure")

                if name == "first_button":
                    first_retry_started.set()
                    await finish_first_retry.wait()

                def remove():
                    unsubscribed_topics.append(topic)

                return remove

        return lambda: None

    def track_interval(_hass, callback, _interval):
        retry_callbacks.append(callback)

        def remove():
            retry_cleanup.append(True)

        return remove

    with patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_wait_for_mqtt_client",
        return_value=True,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe",
        side_effect=subscribe,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.async_track_time_interval",
        side_effect=track_interval,
    ):
        await adapter.async_start()

        unsubscribe_first = await adapter.async_subscribe_device(
            "first_button", lambda _msg: None
        )
        unsubscribe_alpha_old = await adapter.async_subscribe_device(
            "old_alpha", lambda _msg: None
        )
        unsubscribe_beta_old = await adapter.async_subscribe_device(
            "old_beta", lambda _msg: None
        )

        assert attempts == {
            "first_button": 1,
            "old_alpha": 1,
            "old_beta": 1,
        }
        assert all(
            adapter._device_subscriptions[subscription_id][2] is None
            for subscription_id in (1, 2, 3)
        )
        assert len(retry_callbacks) == 1

        # Houd de herstelronde bezig met het eerste apparaat.
        retry_callbacks[0](None)
        await first_retry_started.wait()

        # Verwijder beide oude registraties en voeg ze opnieuw toe.
        unsubscribe_alpha_old()
        unsubscribe_beta_old()
        assert 2 not in adapter._device_subscriptions
        assert 3 not in adapter._device_subscriptions

        unsubscribe_alpha_new = await adapter.async_subscribe_device(
            "old_alpha", lambda _msg: None
        )
        unsubscribe_beta_new = await adapter.async_subscribe_device(
            "old_beta", lambda _msg: None
        )

        assert attempts == {
            "first_button": 2,
            "old_alpha": 2,
            "old_beta": 2,
        }
        assert adapter._device_subscriptions[4][0] == "old_alpha"
        assert adapter._device_subscriptions[4][2] is not None
        assert adapter._device_subscriptions[5][0] == "old_beta"
        assert adapter._device_subscriptions[5][2] is not None

        finish_first_retry.set()
        await hass.async_block_till_done()

        # De oude snapshotregistraties mogen geen extra abonnementen maken
        # of de twee nieuwe registraties overschrijven.
        assert attempts == {
            "first_button": 2,
            "old_alpha": 2,
            "old_beta": 2,
        }
        assert 2 not in adapter._device_subscriptions
        assert 3 not in adapter._device_subscriptions
        assert adapter._device_subscriptions[4][2] is not None
        assert adapter._device_subscriptions[5][2] is not None
        assert adapter._retry_unsub is None
        assert retry_cleanup == [True]
        assert unsubscribed_topics == []

        unsubscribe_alpha_new()
        unsubscribe_beta_new()
        unsubscribe_first()
        assert adapter._device_subscriptions == {}
        assert unsubscribed_topics == [
            "zigbee2mqtt/old_alpha",
            "zigbee2mqtt/old_beta",
            "zigbee2mqtt/first_button",
        ]

        adapter.async_stop()

    assert adapter._unsubscribers == []
    assert adapter._retry_unsub is None

async def test_mqtt_connection_drop_during_device_retry_recovers_on_next_round(hass):
    adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", lambda: None)
    retry_callbacks = []
    retry_cleanup = []
    attempts = {"first_button": 0, "second_button": 0}
    mqtt_connected = True
    first_retry_started = asyncio.Event()
    finish_first_retry = asyncio.Event()
    unsubscribed_topics = []

    async def subscribe(_hass, topic, _handler, _qos):
        nonlocal mqtt_connected

        for name in attempts:
            if topic != f"zigbee2mqtt/{name}":
                continue

            attempts[name] += 1

            if attempts[name] == 1:
                raise RuntimeError("temporary initial subscribe failure")

            if name == "first_button" and attempts[name] == 2:
                first_retry_started.set()
                await finish_first_retry.wait()

            if not mqtt_connected:
                raise RuntimeError("MQTT connection dropped during recovery")

            def remove():
                unsubscribed_topics.append(topic)

            return remove

        return lambda: None

    def track_interval(_hass, callback, _interval):
        retry_callbacks.append(callback)

        def remove():
            retry_cleanup.append(True)

        return remove

    with patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_wait_for_mqtt_client",
        return_value=True,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe",
        side_effect=subscribe,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.async_track_time_interval",
        side_effect=track_interval,
    ):
        await adapter.async_start()

        unsubscribe_first = await adapter.async_subscribe_device(
            "first_button", lambda _msg: None
        )
        unsubscribe_second = await adapter.async_subscribe_device(
            "second_button", lambda _msg: None
        )

        assert attempts == {"first_button": 1, "second_button": 1}
        assert adapter._device_subscriptions[1][2] is None
        assert adapter._device_subscriptions[2][2] is None
        assert len(retry_callbacks) == 1

        # De eerste herstelronde start, maar MQTT valt weg tijdens de aanvraag.
        retry_callbacks[0](None)
        await first_retry_started.wait()
        mqtt_connected = False
        finish_first_retry.set()
        await hass.async_block_till_done()

        # Beide apparaten blijven pending; de periodieke retry blijft actief.
        assert attempts == {"first_button": 2, "second_button": 2}
        assert adapter.mqtt_available is True
        assert adapter._device_subscriptions[1][2] is None
        assert adapter._device_subscriptions[2][2] is None
        assert adapter._retry_unsub is not None
        assert retry_cleanup == []

        # Zodra MQTT terug is, worden beide openstaande abonnementen hersteld.
        mqtt_connected = True
        retry_callbacks[0](None)
        await hass.async_block_till_done()

        assert attempts == {"first_button": 3, "second_button": 3}
        assert adapter._device_subscriptions[1][2] is not None
        assert adapter._device_subscriptions[2][2] is not None
        assert adapter._retry_unsub is None
        assert retry_cleanup == [True]
        assert unsubscribed_topics == []

        unsubscribe_first()
        unsubscribe_second()
        assert adapter._device_subscriptions == {}
        assert unsubscribed_topics == [
            "zigbee2mqtt/first_button",
            "zigbee2mqtt/second_button",
        ]

        adapter.async_stop()

    assert adapter._unsubscribers == []
    assert adapter._retry_unsub is None

async def test_repeated_mqtt_disconnects_during_recovery_do_not_duplicate_subscriptions(hass):
    adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", lambda: None)
    retry_callbacks = []
    retry_cleanup = []
    attempts = {"first_button": 0, "second_button": 0}
    mqtt_connected = True
    first_retry_started = asyncio.Event()
    finish_first_retry = asyncio.Event()
    unsubscribed_topics = []

    async def subscribe(_hass, topic, _handler, _qos):
        nonlocal mqtt_connected

        for name in attempts:
            if topic != f"zigbee2mqtt/{name}":
                continue

            attempts[name] += 1

            if attempts[name] == 1:
                raise RuntimeError("temporary initial subscribe failure")

            if name == "first_button" and attempts[name] == 2:
                first_retry_started.set()
                await finish_first_retry.wait()

            if not mqtt_connected:
                raise RuntimeError("MQTT disconnected during recovery")

            def remove():
                unsubscribed_topics.append(topic)

            return remove

        return lambda: None

    def track_interval(_hass, callback, _interval):
        retry_callbacks.append(callback)

        def remove():
            retry_cleanup.append(True)

        return remove

    with patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_wait_for_mqtt_client",
        return_value=True,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe",
        side_effect=subscribe,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.async_track_time_interval",
        side_effect=track_interval,
    ):
        await adapter.async_start()

        unsubscribe_first = await adapter.async_subscribe_device(
            "first_button", lambda _msg: None
        )
        unsubscribe_second = await adapter.async_subscribe_device(
            "second_button", lambda _msg: None
        )

        assert attempts == {"first_button": 1, "second_button": 1}
        assert adapter._device_subscriptions[1][2] is None
        assert adapter._device_subscriptions[2][2] is None
        assert len(retry_callbacks) == 1

        # Eerste herstelronde: de verbinding valt weg terwijl de eerste
        # MQTT-aanvraag nog bezig is.
        retry_callbacks[0](None)
        await first_retry_started.wait()
        mqtt_connected = False
        finish_first_retry.set()
        await hass.async_block_till_done()

        assert attempts == {"first_button": 2, "second_button": 2}
        assert adapter._device_subscriptions[1][2] is None
        assert adapter._device_subscriptions[2][2] is None
        assert adapter._retry_unsub is not None
        assert retry_cleanup == []

        # Een tweede herstelronde vindt plaats terwijl MQTT nog weg is.
        retry_callbacks[0](None)
        await hass.async_block_till_done()

        assert attempts == {"first_button": 3, "second_button": 3}
        assert adapter._device_subscriptions[1][2] is None
        assert adapter._device_subscriptions[2][2] is None
        assert adapter._retry_unsub is not None
        assert retry_cleanup == []

        # MQTT komt terug; beide apparaten worden precies één keer actief.
        mqtt_connected = True
        retry_callbacks[0](None)
        await hass.async_block_till_done()

        assert attempts == {"first_button": 4, "second_button": 4}
        assert adapter._device_subscriptions[1][2] is not None
        assert adapter._device_subscriptions[2][2] is not None
        assert adapter._retry_unsub is None
        assert retry_cleanup == [True]
        assert unsubscribed_topics == []

        unsubscribe_first()
        unsubscribe_second()
        assert adapter._device_subscriptions == {}
        assert unsubscribed_topics == [
            "zigbee2mqtt/first_button",
            "zigbee2mqtt/second_button",
        ]

        adapter.async_stop()

    assert adapter._unsubscribers == []
    assert adapter._retry_unsub is None

async def test_long_mqtt_outage_keeps_single_retry_until_all_devices_recover(hass):
    adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", lambda: None)
    retry_callbacks = []
    retry_cleanup = []
    retry_schedule_count = 0
    attempts = {"first_button": 0, "second_button": 0}
    mqtt_connected = False
    unsubscribed_topics = []

    async def subscribe(_hass, topic, _handler, _qos):
        nonlocal mqtt_connected

        for name in attempts:
            if topic != f"zigbee2mqtt/{name}":
                continue

            attempts[name] += 1
            if not mqtt_connected:
                raise RuntimeError("MQTT broker remains unavailable")

            def remove():
                unsubscribed_topics.append(topic)

            return remove

        return lambda: None

    def track_interval(_hass, callback, _interval):
        nonlocal retry_schedule_count
        retry_schedule_count += 1
        retry_callbacks.append(callback)

        def remove():
            retry_cleanup.append(True)

        return remove

    with patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_wait_for_mqtt_client",
        return_value=True,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe",
        side_effect=subscribe,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.async_track_time_interval",
        side_effect=track_interval,
    ):
        await adapter.async_start()

        unsubscribe_first = await adapter.async_subscribe_device(
            "first_button", lambda _msg: None
        )
        unsubscribe_second = await adapter.async_subscribe_device(
            "second_button", lambda _msg: None
        )

        assert attempts == {"first_button": 1, "second_button": 1}
        assert adapter._device_subscriptions[1][2] is None
        assert adapter._device_subscriptions[2][2] is None
        assert retry_schedule_count == 1
        assert len(retry_callbacks) == 1

        retry_unsub = adapter._retry_unsub

        # Houd MQTT gedurende meerdere volledige herstelrondes onbeschikbaar.
        for round_number in range(2, 8):
            retry_callbacks[0](None)
            await hass.async_block_till_done()

            assert attempts == {
                "first_button": round_number,
                "second_button": round_number,
            }
            assert adapter._device_subscriptions[1][2] is None
            assert adapter._device_subscriptions[2][2] is None
            assert adapter._retry_unsub is retry_unsub
            assert retry_schedule_count == 1
            assert retry_cleanup == []
            assert unsubscribed_topics == []

        # Na langdurige uitval komt MQTT terug; beide apparaten herstellen.
        mqtt_connected = True
        retry_callbacks[0](None)
        await hass.async_block_till_done()

        assert attempts == {"first_button": 8, "second_button": 8}
        assert adapter._device_subscriptions[1][2] is not None
        assert adapter._device_subscriptions[2][2] is not None
        assert adapter._retry_unsub is None
        assert retry_schedule_count == 1
        assert retry_cleanup == [True]
        assert unsubscribed_topics == []

        unsubscribe_first()
        unsubscribe_second()
        assert adapter._device_subscriptions == {}
        assert unsubscribed_topics == [
            "zigbee2mqtt/first_button",
            "zigbee2mqtt/second_button",
        ]

        adapter.async_stop()

    assert adapter._unsubscribers == []
    assert adapter._retry_unsub is None

async def test_mqtt_recovers_as_retry_callback_fires_without_duplicate_retry_or_subscriptions(hass):
    adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", lambda: None)
    retry_callbacks = []
    retry_cleanup = []
    attempts = {"first_button": 0, "second_button": 0}
    mqtt_connected = False
    first_retry_started = asyncio.Event()
    finish_first_retry = asyncio.Event()
    unsubscribed_topics = []

    async def subscribe(_hass, topic, _handler, _qos):
        nonlocal mqtt_connected

        for name in attempts:
            if topic != f"zigbee2mqtt/{name}":
                continue

            attempts[name] += 1
            if attempts[name] == 1:
                raise RuntimeError("MQTT is temporarily unavailable")

            if name == "first_button" and attempts[name] == 2:
                first_retry_started.set()
                await finish_first_retry.wait()

            if not mqtt_connected:
                raise RuntimeError("MQTT is still unavailable")

            def remove():
                unsubscribed_topics.append(topic)

            return remove

        return lambda: None

    def track_interval(_hass, callback, _interval):
        retry_callbacks.append(callback)

        def remove():
            retry_cleanup.append(True)

        return remove

    with patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_wait_for_mqtt_client",
        return_value=True,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe",
        side_effect=subscribe,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.async_track_time_interval",
        side_effect=track_interval,
    ):
        await adapter.async_start()

        unsubscribe_first = await adapter.async_subscribe_device(
            "first_button", lambda _msg: None
        )
        unsubscribe_second = await adapter.async_subscribe_device(
            "second_button", lambda _msg: None
        )

        assert attempts == {"first_button": 1, "second_button": 1}
        assert len(retry_callbacks) == 1
        retry_unsub = adapter._retry_unsub

        # De timer start een herstelronde; de eerste MQTT-aanvraag blijft wachten.
        retry_callbacks[0](None)
        await first_retry_started.wait()

        # MQTT komt terug precies wanneer de timer nogmaals een herstelronde start.
        retry_callbacks[0](None)
        await asyncio.sleep(0)
        mqtt_connected = True
        finish_first_retry.set()
        await hass.async_block_till_done()

        # De lock voorkomt dat de tweede, gelijktijdig gestarte ronde opnieuw abonneert.
        assert attempts == {"first_button": 2, "second_button": 2}
        assert adapter._device_subscriptions[1][2] is not None
        assert adapter._device_subscriptions[2][2] is not None
        assert adapter._retry_unsub is None
        assert retry_unsub is not None
        assert retry_cleanup == [True]
        assert unsubscribed_topics == []

        unsubscribe_first()
        unsubscribe_second()
        assert adapter._device_subscriptions == {}
        assert unsubscribed_topics == [
            "zigbee2mqtt/first_button",
            "zigbee2mqtt/second_button",
        ]

        adapter.async_stop()

    assert adapter._unsubscribers == []
    assert adapter._retry_unsub is None


async def test_mqtt_connection_status_updates_without_duplicate_subscriptions(hass):
    adapter_updates = []
    adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", lambda: adapter_updates.append(True))
    connection_callbacks = []
    connection_cleanup = []
    subscribed_topics = []

    def subscribe_connection_status(_hass, callback):
        connection_callbacks.append(callback)

        def remove():
            connection_cleanup.append(True)

        return remove

    async def subscribe(_hass, topic, _handler, _qos):
        subscribed_topics.append(topic)
        return lambda: None

    with patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_wait_for_mqtt_client",
        return_value=True,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe",
        side_effect=subscribe,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe_connection_status",
        side_effect=subscribe_connection_status,
    ):
        await adapter.async_start()

        assert adapter.mqtt_available is True
        assert len(connection_callbacks) == 1
        assert len(subscribed_topics) == 4

        connection_callbacks[0](False)
        assert adapter.mqtt_available is False

        connection_callbacks[0](True)
        assert adapter.mqtt_available is True

        # De MQTT-client beheert reconnects; SDM registreert geen dubbele topics.
        assert len(subscribed_topics) == 4
        assert adapter_updates == [True, True, True]

        adapter.async_stop()
        # Een al ingeplande callback mag na stop de status niet terug wijzigen.
        connection_callbacks[0](True)
        assert adapter.mqtt_available is False
        assert adapter_updates == [True, True, True]

    assert connection_cleanup == [True]
    assert adapter.mqtt_available is False


async def test_mqtt_connected_event_before_subscriptions_does_not_mark_adapter_ready(hass):
    adapter_updates = []
    adapter = Zigbee2MqttAdapter(
        hass, "zigbee2mqtt", lambda: adapter_updates.append(True)
    )
    connection_callbacks = []
    retry_callbacks = []
    subscribed_topics = []
    subscription_started = asyncio.Event()
    finish_subscription = asyncio.Event()

    def subscribe_connection_status(_hass, callback):
        connection_callbacks.append(callback)
        return lambda: None

    async def subscribe(_hass, topic, _handler, _qos):
        subscribed_topics.append(topic)
        if topic == "zigbee2mqtt/bridge/state":
            subscription_started.set()
            await finish_subscription.wait()
        return lambda: None

    def track_interval(_hass, callback, _interval):
        retry_callbacks.append(callback)
        return lambda: None

    with patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_wait_for_mqtt_client",
        side_effect=[False, True],
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe",
        side_effect=subscribe,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe_connection_status",
        side_effect=subscribe_connection_status,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.async_track_time_interval",
        side_effect=track_interval,
    ):
        await adapter.async_start()
        assert adapter.mqtt_available is False
        assert adapter._subscriptions_ready is False

        # De verbindingsmelding start SDM meteen, maar maakt hem niet
        # beschikbaar voordat de bridge-abonnementen werkelijk klaar zijn.
        connection_callbacks[0](True)
        await subscription_started.wait()
        assert adapter.mqtt_available is False
        finish_subscription.set()
        await hass.async_block_till_done()

        assert adapter._subscriptions_ready is True
        assert adapter.mqtt_available is True
        assert len(subscribed_topics) == 4
        # Zodra de late start echt klaar is, moet de diagnostiek vernieuwen.
        assert adapter_updates == [True]

        adapter.async_stop()


async def test_device_added_while_mqtt_offline_subscribes_when_connection_returns(hass):
    adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", lambda: None)
    connection_callbacks = []
    subscribed_topics = []
    unsubscribed_topics = []

    def subscribe_connection_status(_hass, callback):
        connection_callbacks.append(callback)
        return lambda: None

    async def subscribe(_hass, topic, _handler, _qos):
        subscribed_topics.append(topic)

        def remove():
            unsubscribed_topics.append(topic)

        return remove

    with patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_wait_for_mqtt_client",
        return_value=True,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe",
        side_effect=subscribe,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe_connection_status",
        side_effect=subscribe_connection_status,
    ):
        await adapter.async_start()
        assert adapter.mqtt_available is True
        assert len(subscribed_topics) == 4

        # MQTT valt weg en een nieuwe Zigbee-knop wordt intussen aangemaakt.
        connection_callbacks[0](False)
        unsubscribe_device = await adapter.async_subscribe_device(
            "late_button", lambda _msg: None
        )
        assert adapter._device_subscriptions[1][2] is None
        assert "zigbee2mqtt/late_button" not in subscribed_topics

        # De MQTT-verbinding keert terug: SDM moet het ontbrekende topic
        # onmiddellijk registreren, zonder de bridge-topics te dupliceren.
        connection_callbacks[0](True)
        await hass.async_block_till_done()

        assert adapter.mqtt_available is True
        assert subscribed_topics.count("zigbee2mqtt/late_button") == 1
        assert adapter._device_subscriptions[1][2] is not None
        assert len(subscribed_topics) == 5

        unsubscribe_device()
        assert unsubscribed_topics == ["zigbee2mqtt/late_button"]
        adapter.async_stop()

    assert adapter._device_subscriptions == {}
    assert adapter._unsubscribers == []


async def test_mqtt_reconnect_during_new_device_subscribe_does_not_duplicate(hass):
    adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", lambda: None)
    connection_callbacks = []
    subscription_started = asyncio.Event()
    finish_subscription = asyncio.Event()
    device_attempts = 0

    def subscribe_connection_status(_hass, callback):
        connection_callbacks.append(callback)
        return lambda: None

    async def subscribe(_hass, topic, _handler, _qos):
        nonlocal device_attempts
        if topic == "zigbee2mqtt/racing_button":
            device_attempts += 1
            subscription_started.set()
            await finish_subscription.wait()
        return lambda: None

    with patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_wait_for_mqtt_client",
        return_value=True,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe",
        side_effect=subscribe,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe_connection_status",
        side_effect=subscribe_connection_status,
    ):
        await adapter.async_start()
        subscribe_task = hass.async_create_task(
            adapter.async_subscribe_device("racing_button", lambda _msg: None)
        )
        await subscription_started.wait()

        # De broker valt weg en komt terug terwijl de eerste subscribe wacht.
        connection_callbacks[0](False)
        connection_callbacks[0](True)
        await asyncio.sleep(0)
        finish_subscription.set()
        unsubscribe_device = await subscribe_task
        await hass.async_block_till_done()

        assert device_attempts == 1
        assert adapter._device_subscriptions[1][2] is not None

        unsubscribe_device()
        adapter.async_stop()

    assert adapter._device_subscriptions == {}


async def test_loaded_mqtt_integration_does_not_mean_broker_is_connected(hass):
    adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", lambda: None)
    connection_callbacks = []

    def subscribe_connection_status(_hass, callback):
        connection_callbacks.append(callback)
        return lambda: None

    async def subscribe(_hass, _topic, _handler, _qos):
        return lambda: None

    with patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_wait_for_mqtt_client",
        return_value=True,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.is_connected",
        return_value=False,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe",
        side_effect=subscribe,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe_connection_status",
        side_effect=subscribe_connection_status,
    ):
        await adapter.async_start()

        # De MQTT-integratie is geladen, maar de brokerverbinding ontbreekt.
        assert adapter._subscriptions_ready is True
        assert adapter.mqtt_available is False

        connection_callbacks[0](True)
        assert adapter.mqtt_available is True

        adapter.async_stop()

    assert adapter.mqtt_available is False


async def test_offline_device_subscription_keeps_retrying_after_reconnect_failure(hass):
    adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", lambda: None)
    connection_callbacks = []
    retry_callbacks = []
    device_attempts = 0

    def subscribe_connection_status(_hass, callback):
        connection_callbacks.append(callback)
        return lambda: None

    async def subscribe(_hass, topic, _handler, _qos):
        nonlocal device_attempts
        if topic == "zigbee2mqtt/intermittent_button":
            device_attempts += 1
            if device_attempts == 1:
                raise RuntimeError("broker is still recovering")
        return lambda: None

    def track_interval(_hass, callback, _interval):
        retry_callbacks.append(callback)
        return lambda: None

    with patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_wait_for_mqtt_client",
        return_value=True,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe",
        side_effect=subscribe,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe_connection_status",
        side_effect=subscribe_connection_status,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.async_track_time_interval",
        side_effect=track_interval,
    ):
        await adapter.async_start()
        connection_callbacks[0](False)
        unsubscribe_device = await adapter.async_subscribe_device(
            "intermittent_button", lambda _msg: None
        )
        assert adapter._device_subscriptions[1][2] is None

        # De eerste poging na reconnect faalt; een periodieke retry blijft nodig.
        connection_callbacks[0](True)
        await hass.async_block_till_done()
        assert device_attempts == 1
        assert adapter._device_subscriptions[1][2] is None
        assert adapter._retry_unsub is not None
        assert len(retry_callbacks) == 1

        # De volgende poging slaagt en ruimt de retry-timer op.
        retry_callbacks[0](None)
        await hass.async_block_till_done()
        assert device_attempts == 2
        assert adapter._device_subscriptions[1][2] is not None
        assert adapter._retry_unsub is None

        unsubscribe_device()
        adapter.async_stop()

    assert adapter._device_subscriptions == {}


async def test_mqtt_disconnect_clears_stale_bridge_and_device_availability(hass):
    updates = []
    adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", lambda: updates.append(True))
    adapter._subscriptions_ready = True
    adapter.mqtt_available = True
    adapter.bridge_state = "online"
    adapter.devices_received = True
    adapter.devices = {
        "old_device": {
            "type": "Router",
            "kind": "router",
            "capabilities": [],
            "friendly_name": "old_device",
            "supported": True,
        }
    }
    adapter.availability = {"old_online": "online", "old_offline": "offline"}
    adapter.availability_last_changed = {
        "old_online": dt_util.utcnow(),
        "old_offline": dt_util.utcnow(),
    }

    adapter._handle_mqtt_connection(False)

    assert adapter.mqtt_available is False
    assert adapter.devices_received is False
    assert adapter.inventory_refresh_required is True
    assert adapter.bridge_state is None
    assert adapter.availability == {}
    assert adapter.availability_last_changed == {}
    assert adapter.summary()["offline"] == []
    assert adapter.summary()["inventory_received"] is False
    assert adapter.summary()["device_count"] is None
    assert adapter.summary()["per_type"] == {}
    assert adapter.devices_overview() == []
    assert updates == [True]

    # Een vertraagde callback na disconnect mag geen actuele data terugzetten.
    adapter._handle_bridge_state(SimpleNamespace(payload="online"))
    adapter._handle_bridge_devices(SimpleNamespace(payload=[], retain=False))
    adapter._handle_availability(
        SimpleNamespace(topic="zigbee2mqtt/old_online/availability", payload="online")
    )
    assert adapter.bridge_state is None
    assert adapter.devices_received is False
    assert adapter.availability == {}
    assert adapter.inventory_refresh_required is True

    # Herverbinden maakt oude statussen niet opnieuw actueel.
    adapter._handle_mqtt_connection(True)
    assert adapter.mqtt_available is True
    assert adapter.devices_received is False
    assert adapter.inventory_refresh_required is True
    assert adapter.bridge_state is None
    assert adapter.availability == {}

    # De retained bridge-status en apparatenlijst zijn de actuele snapshots
    # wanneer Zigbee2MQTT zelf online bleef tijdens de MQTT-clientonderbreking.
    adapter._handle_bridge_state(SimpleNamespace(payload="online"))
    adapter._handle_bridge_devices(SimpleNamespace(payload=[], retain=True))
    assert adapter.inventory_refresh_required is False
    assert adapter.inventory_current is True
    assert updates == [True, True, True, True]

    adapter.async_stop()


def test_parse_state_normalizes_text_and_json_payloads():
    assert parse_state(" ONLINE ") == "online"
    assert parse_state({"state": " OFFLINE "}) == "offline"
    assert parse_state({"state": None}) is None
    assert parse_state({"other": "offline"}) is None


def test_disconnect_notifies_when_it_invalidates_inventory_before_ready(hass):
    updates = []
    adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", lambda: updates.append(True))
    # Race: a devices message arrived during subscription setup, before the
    # adapter was marked MQTT-ready. The disconnect must still refresh readers.
    adapter.mqtt_available = False
    adapter._subscriptions_ready = False
    adapter.devices_received = True

    adapter._handle_mqtt_connection(False)

    assert adapter.devices_received is False
    assert adapter.inventory_refresh_required is True
    assert updates == [True]
    adapter.async_stop()


def test_zigbee_bridge_offline_invalidates_inventory_until_fresh_devices(hass):
    adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", lambda: None)
    adapter.mqtt_available = True
    adapter.devices_received = True
    adapter.bridge_state = "online"
    adapter.devices = {
        "0x001": {
            "ieee_address": "0x001",
            "friendly_name": "Knop gang",
            "type": "EndDevice",
            "kind": "button",
            "capabilities": ["button"],
            "supported": True,
        }
    }
    adapter.availability = {"Knop gang": "online"}

    adapter._handle_bridge_state(SimpleNamespace(payload="offline"))

    assert adapter.devices_received is False
    assert adapter.inventory_refresh_required is True
    assert adapter.availability == {}
    assert adapter.inventory_current is False
    assert adapter.summary()["device_count"] is None
    assert adapter.devices_overview() == []

    # Een retained apparatenlijst tijdens offline bridge blijft verouderd.
    inventory_payload = [
        {
            "ieee_address": "0x001",
            "friendly_name": "Knop gang",
            "type": "EndDevice",
            "supported": True,
            "definition": {"exposes": []},
        }
    ]
    inventory_message = SimpleNamespace(payload=inventory_payload, retain=True)
    adapter._handle_bridge_devices(inventory_message)
    assert adapter.devices_received is False

    # Bij een bridge-herstart terwijl MQTT verbonden blijft, wordt de
    # apparatenlijst opnieuw live gepubliceerd (retain=False).
    adapter._handle_bridge_state(SimpleNamespace(payload="online"))
    assert adapter.inventory_current is False

    adapter._handle_bridge_devices(
        SimpleNamespace(payload=inventory_payload, retain=False)
    )
    assert adapter.inventory_refresh_required is False
    assert adapter.inventory_current is True
    assert adapter.summary()["device_count"] == 1
    adapter.async_stop()


def test_first_mqtt_disconnect_requires_inventory_even_before_first_devices_list(hass):
    updates = []
    adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", lambda: updates.append(True))
    adapter._subscriptions_ready = True

    # Eerste verbinding: nog geen inventaris en nog geen eerdere onderbreking.
    adapter._handle_mqtt_connection(True)
    assert adapter.inventory_refresh_required is False
    assert adapter.devices_received is False

    # De broker valt weg vóór de eerste bridge/devices-lijst.
    adapter._handle_mqtt_connection(False)
    assert adapter.inventory_refresh_required is True
    assert adapter.devices_received is False

    # Een vertraagde niet-retained lijst na disconnect telt ook niet.
    adapter._handle_bridge_devices(SimpleNamespace(payload=[], retain=False))
    assert adapter.inventory_refresh_required is True
    assert adapter.devices_received is False

    adapter._handle_mqtt_connection(True)
    adapter._handle_bridge_state(SimpleNamespace(payload="online"))
    adapter._handle_bridge_devices(SimpleNamespace(payload=[], retain=True))
    assert adapter.inventory_refresh_required is False
    assert adapter.inventory_current is True
    adapter.async_stop()


def test_bridge_offline_before_first_inventory_requires_fresh_devices(hass):
    adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", lambda: None)
    adapter.mqtt_available = True

    # De bridge meldt offline voordat de eerste apparatenlijst binnenkomt.
    adapter._handle_bridge_state(SimpleNamespace(payload="offline"))
    assert adapter.inventory_refresh_required is True
    assert adapter.devices_received is False

    adapter._handle_bridge_state(SimpleNamespace(payload="online"))
    adapter._handle_bridge_devices(SimpleNamespace(payload=[], retain=False))
    assert adapter.inventory_refresh_required is False
    assert adapter.inventory_current is True
    adapter.async_stop()


def test_inventory_current_requires_resynchronization_flag_to_be_clear(hass):
    adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", lambda: None)
    adapter.mqtt_available = True
    adapter.devices_received = True
    adapter.bridge_state = "online"

    assert adapter.inventory_current is True

    # Defensief invariant: een expliciete refresh-blokkade wint altijd,
    # ook als een andere callback de oude devices_received-vlag liet staan.
    adapter.inventory_refresh_required = True
    assert adapter.inventory_current is False

    adapter.inventory_refresh_required = False
    assert adapter.inventory_current is True
    adapter.async_stop()


async def test_start_detects_disconnect_after_initial_inventory_callback(hass):
    adapter = Zigbee2MqttAdapter(hass, "zigbee2mqtt", lambda: None)
    connection_callbacks = []
    handlers = {}
    inventory_topic = "zigbee2mqtt/bridge/devices"

    def subscribe_connection_status(_hass, callback):
        connection_callbacks.append(callback)
        return lambda: None

    async def subscribe(_hass, topic, handler, _qos):
        handlers[topic] = handler
        if topic == inventory_topic:
            # Een retained lijst komt binnen terwijl subscriptions worden gezet,
            # maar de actuele brokerstatus blijkt direct erna offline.
            handler(SimpleNamespace(payload="[]", retain=True))
        return lambda: None

    with patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_wait_for_mqtt_client",
        return_value=True,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.is_connected",
        return_value=False,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe",
        side_effect=subscribe,
    ), patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_subscribe_connection_status",
        side_effect=subscribe_connection_status,
    ):
        await adapter.async_start()

        assert adapter._mqtt_connection_state is False
        assert adapter.mqtt_available is False
        assert adapter.devices_received is False
        assert adapter.inventory_refresh_required is True

        # De retained bridge-status en apparatenlijst herstellen de inventaris
        # na een MQTT-clientreconnect zonder Zigbee2MQTT te herstarten.
        connection_callbacks[0](True)
        handlers["zigbee2mqtt/bridge/state"](SimpleNamespace(payload="online", retain=True))
        handlers[inventory_topic](SimpleNamespace(payload="[]", retain=True))
        assert adapter.inventory_refresh_required is False
        assert adapter.inventory_current is True

        handlers[inventory_topic](SimpleNamespace(payload="[]", retain=False))
        assert adapter.inventory_refresh_required is False
        assert adapter.inventory_current is True

        adapter.async_stop()

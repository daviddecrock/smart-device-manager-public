import asyncio
import json
from types import SimpleNamespace
from unittest.mock import patch

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.setup import async_setup_component
from pytest_homeassistant.common import MockConfigEntry

from custom_components.smart_device_manager.const import DOMAIN
from custom_components.smart_device_manager.event import SDMLogicalButton
from custom_components.smart_device_manager.adapters.zigbee2mqtt.parser import parse_devices

ADAPTER = "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt"

BRIDGE_DEVICES = [
    {"ieee_address": "0x00", "friendly_name": "Coordinator", "type": "Coordinator"},
    {
        "ieee_address": "0x01",
        "friendly_name": "Knop gang test",
        "type": "EndDevice",
        "supported": True,
        "definition": {
            "vendor": "Tuya",
            "model": "TS0041",
            "exposes": [
                {"type": "enum", "property": "action", "values": ["single", "double", "hold"]},
                {"type": "numeric", "property": "battery"},
            ],
        },
    },
    {
        "ieee_address": "0x02",
        "friendly_name": "Knop reserve",
        "type": "EndDevice",
        "supported": True,
        "definition": {
            "vendor": "Moes",
            "model": "X",
            "exposes": [{"type": "enum", "property": "action", "values": ["toggle", "long"]}],
        },
    },
]


def _msg(topic, payload, retain=False):
    return SimpleNamespace(topic=topic, payload=payload, retain=retain)


async def _setup_with_fake_mqtt(hass):
    callbacks: dict[str, list] = {}

    async def fake_subscribe(hass_, topic, cb, qos=0, **kwargs):
        callbacks.setdefault(topic, []).append(cb)
        return lambda: callbacks[topic].remove(cb)

    entry = MockConfigEntry(domain=DOMAIN, title="SDM", data={})
    entry.add_to_hass(hass)
    patches = (
        patch(f"{ADAPTER}.async_wait_for_mqtt_client", return_value=True),
        patch(f"{ADAPTER}.async_subscribe", side_effect=fake_subscribe),
    )
    for p in patches:
        p.start()
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    callbacks["zigbee2mqtt/bridge/devices"][0](
        _msg("zigbee2mqtt/bridge/devices", json.dumps(BRIDGE_DEVICES))
    )
    await hass.async_block_till_done()
    return entry, callbacks, patches


async def _replay_bridge(hass, callbacks):
    """Een echte broker stuurt bewaarde berichten opnieuw na een herlaad."""
    callbacks["zigbee2mqtt/bridge/devices"][0](
        _msg("zigbee2mqtt/bridge/devices", json.dumps(BRIDGE_DEVICES))
    )
    await hass.async_block_till_done()


async def _create_button(hass, entry, event_map=None, fallback=None):
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "logical_device"), context={"source": "user"}
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"creation_mode": "manual"}
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"name": "Knop gang", "type": "button"}
    )
    assert result["step_id"] == "sources", result
    data = {"source_primary": "Knop gang test"}
    if event_map:
        data["event_map"] = event_map
    return await hass.config_entries.subentries.async_configure(result["flow_id"], data)


async def test_button_events_and_mapping(hass: HomeAssistant) -> None:
    entry, callbacks, patches = await _setup_with_fake_mqtt(hass)
    try:
        result = await _create_button(hass, entry, event_map="single=druk")
        assert result["type"] == "create_entry", result
        await hass.async_block_till_done()

        state = hass.states.get("event.sdm_knop_gang")
        assert state is not None, [s.entity_id for s in hass.states.async_all("event")]
        assert state.attributes["event_types"] == ["druk", "double", "hold"]
        subentry = next(iter(entry.subentries.values()))
        assert subentry.data["source_signature"]["zigbee_ieee_address"] == "0x01"

        topic = "zigbee2mqtt/Knop gang test"
        assert callbacks[topic], list(callbacks)
        callbacks[topic][0](_msg(topic, '{"action":"single","battery":90}'))
        await hass.async_block_till_done()
        state = hass.states.get("event.sdm_knop_gang")
        assert state.attributes["event_type"] == "druk"
        assert state.attributes["bron"] == "Knop gang test"
        assert state.attributes["bron_actie"] == "single"

        callbacks[topic][0](_msg(topic, '{"action":"double"}'))
        await hass.async_block_till_done()
        assert hass.states.get("event.sdm_knop_gang").attributes["event_type"] == "double"

        # bewaard (retained) bericht, lege actie en onbekende actie doen niets
        before = hass.states.get("event.sdm_knop_gang").state
        callbacks[topic][0](_msg(topic, '{"action":"hold"}', retain=True))
        callbacks[topic][0](_msg(topic, '{"action":""}'))
        callbacks[topic][0](_msg(topic, '{"battery":80}'))
        callbacks[topic][0](_msg(topic, '{"action":"onbekend"}'))
        callbacks[topic][0](_msg(topic, "geen json"))
        await hass.async_block_till_done()
        assert hass.states.get("event.sdm_knop_gang").state == before

        # Een tweede fysieke knop wordt niet als automatische reservebron gebruikt.
        assert "zigbee2mqtt/Knop reserve" not in callbacks
    finally:
        for p in patches:
            p.stop()


async def test_button_validation(hass: HomeAssistant) -> None:
    entry, callbacks, patches = await _setup_with_fake_mqtt(hass)
    try:
        result = await _create_button(hass, entry, event_map="foutieveregel")
        assert result["type"] == "form" and result["errors"] == {"event_map": "bad_event_map"}
        result = await hass.config_entries.subentries.async_configure(
            result["flow_id"], {"source_primary": "Knop gang test", "event_map": "triple=x"}
        )
        assert result["errors"] == {"event_map": "unknown_action"}
    finally:
        for p in patches:
            p.stop()


async def test_button_reconfigure_keeps_entity(hass: HomeAssistant) -> None:
    entry, callbacks, patches = await _setup_with_fake_mqtt(hass)
    try:
        result = await _create_button(hass, entry)
        assert result["type"] == "create_entry"
        await hass.async_block_till_done()
        await _replay_bridge(hass, callbacks)
        entity_before = hass.states.get("event.sdm_knop_gang")
        assert entity_before is not None
        subentry_id = next(iter(entry.subentries))

        result = await hass.config_entries.subentries.async_init(
            (entry.entry_id, "logical_device"),
            context={"source": "reconfigure", "subentry_id": subentry_id},
        )
        result = await hass.config_entries.subentries.async_configure(
            result["flow_id"],
            {"name": "Knop gang", "source_primary": "Knop reserve", "event_map": "toggle=single"},
        )
        assert result["type"] == "abort" and result["reason"] == "reconfigure_successful", result
        await hass.async_block_till_done()
        await _replay_bridge(hass, callbacks)

        state = hass.states.get("event.sdm_knop_gang")
        assert state is not None
        assert state.attributes["event_types"] == ["single", "double", "hold"]

        topic = "zigbee2mqtt/Knop reserve"
        callbacks[topic][0](_msg(topic, '{"action":"toggle"}'))
        await hass.async_block_till_done()
        assert hass.states.get("event.sdm_knop_gang").attributes["event_type"] == "single"

        # Een nieuwe fysieke actie wordt niet automatisch een nieuwe SDM-functie.
        callbacks[topic][0](_msg(topic, '{"action":"long"}'))
        await hass.async_block_till_done()
        assert hass.states.get("event.sdm_knop_gang").attributes["event_type"] == "single"
    finally:
        for p in patches:
            p.stop()


async def test_button_where_used_with_device_automation(hass: HomeAssistant) -> None:
    entry, callbacks, patches = await _setup_with_fake_mqtt(hass)
    try:
        result = await _create_button(hass, entry)
        assert result["type"] == "create_entry"
        await hass.async_block_till_done()
        await _replay_bridge(hass, callbacks)
        device = dr.async_get(hass).async_get_or_create(
            config_entry_id=entry.entry_id,
            identifiers={("mqtt", "zigbee2mqtt_0x01")},
            name="Knop gang test",
        )
        assert await async_setup_component(
            hass,
            "automation",
            {
                "automation": [
                    {
                        "alias": "Gebruikt de knop",
                        "id": "k1",
                        "trigger": {"platform": "event", "event_type": "x"},
                        "action": {"service": "homeassistant.turn_on", "target": {"device_id": device.id}},
                    }
                ]
            },
        )
        result = await hass.services.async_call(
            DOMAIN, "where_used", {}, blocking=True, return_response=True
        )
        item = result["logische_apparaten"][0]
        assert item["naam"] == "Knop gang"
        source = item["bronnen"][0]
        assert source["rol"] == "hoofdbron" and source["totaal"] == 1
        assert source["gebruikt_in"]["automations"][0]["name"] == "Gebruikt de knop"
    finally:
        for p in patches:
            p.stop()


async def test_button_availability_tracks_mqtt_disconnect_and_reconnect(hass):
    connection_callbacks = []

    def subscribe_connection_status(_hass, callback):
        connection_callbacks.append(callback)
        return lambda: None

    with patch(
        f"{ADAPTER}.async_subscribe_connection_status",
        side_effect=subscribe_connection_status,
    ):
        entry, callbacks, patches = await _setup_with_fake_mqtt(hass)
        try:
            result = await _create_button(hass, entry)
            assert result["type"] == "create_entry"
            await hass.async_block_till_done()
            await _replay_bridge(hass, callbacks)

            state = hass.states.get("event.sdm_knop_gang")
            assert state is not None
            assert state.state != "unavailable"
            assert connection_callbacks

            # Een subentry-aanmaak kan de integratie herladen; gebruik de
            # verbindingslistener van de momenteel actieve adapter.
            connection_callback = connection_callbacks[-1]

            # De adapter ziet de broker wegvallen; ook de EventEntity moet volgen.
            connection_callback(False)
            await hass.async_block_till_done()
            state = hass.states.get("event.sdm_knop_gang")
            assert state is not None
            assert state.state == "unavailable"

            # Na herstel leveren de retained bridge-status en apparatenlijst
            # meteen de actuele snapshot zolang Zigbee2MQTT online bleef.
            connection_callback(True)
            await hass.async_block_till_done()
            callbacks["zigbee2mqtt/bridge/state"][0](
                _msg("zigbee2mqtt/bridge/state", "online", retain=True)
            )
            callbacks["zigbee2mqtt/bridge/devices"][0](
                _msg("zigbee2mqtt/bridge/devices", json.dumps(BRIDGE_DEVICES), retain=True)
            )
            await hass.async_block_till_done()
            state = hass.states.get("event.sdm_knop_gang")
            assert state is not None and state.state != "unavailable"
            assert entry.runtime_data.zigbee.inventory_refresh_required is False
        finally:
            for p in patches:
                p.stop()


async def test_button_removed_during_subscription_setup_cleans_up_late_subscription(hass):
    entry, callbacks, patches = await _setup_with_fake_mqtt(hass)
    try:
        result = await _create_button(hass, entry, fallback="Knop reserve")
        assert result["type"] == "create_entry"
        await hass.async_block_till_done()

        subentry = next(iter(entry.subentries.values()))
        entity = SDMLogicalButton(entry, subentry)
        entity.hass = hass
        subscription_started = asyncio.Event()
        finish_subscription = asyncio.Event()
        unsubscribed = []

        async def delayed_subscribe(name, _handler):
            subscription_started.set()
            await finish_subscription.wait()
            return lambda: unsubscribed.append(name)

        entry.runtime_data.zigbee.async_subscribe_device = delayed_subscribe
        add_task = hass.async_create_task(entity.async_added_to_hass())
        await subscription_started.wait()

        # Verwijder de entity terwijl het eerste MQTT-abonnement nog wacht.
        await entity.async_will_remove_from_hass()
        finish_subscription.set()
        await add_task

        assert unsubscribed == ["Knop gang test"]
        assert entity._unsubscribers == []
        assert entity._removed is True

        # Een al ingepland MQTT-bericht mag geen event meer afvuren.
        with patch.object(entity, "_trigger_event") as trigger_event:
            entity._handle_message(
                "Knop gang test",
                SimpleNamespace(payload='{"action":"single"}', retain=False),
            )
            trigger_event.assert_not_called()
    finally:
        for p in patches:
            p.stop()


async def test_logical_button_availability_follows_only_primary_source(hass):
    entry, callbacks, patches = await _setup_with_fake_mqtt(hass)
    try:
        result = await _create_button(hass, entry)
        assert result["type"] == "create_entry"
        await hass.async_block_till_done()
        subentry = next(iter(entry.subentries.values()))
        entity = SDMLogicalButton(entry, subentry)
        adapter = entry.runtime_data.zigbee
        adapter.devices = parse_devices(BRIDGE_DEVICES)
        adapter.devices_received = True
        adapter.mqtt_available = True
        adapter.bridge_state = "online"
        adapter.inventory_refresh_required = False
        assert entity.available

        adapter.availability["Knop gang test"] = "offline"
        adapter.availability["Knop reserve"] = "online"
        assert not entity.available

        adapter.availability["Knop gang test"] = "online"
        assert entity.available
    finally:
        for p in patches:
            p.stop()


async def test_logical_button_requires_its_exact_source_in_synced_inventory(hass):
    entry, callbacks, patches = await _setup_with_fake_mqtt(hass)
    try:
        result = await _create_button(hass, entry)
        assert result["type"] == "create_entry"
        await hass.async_block_till_done()
        entity_id = "event.sdm_knop_gang"
        assert hass.states.get(entity_id).state != "unavailable"
        inventory_callback = callbacks["zigbee2mqtt/bridge/devices"][0]
        # De reserveknop is aanwezig, maar vervangt de gekozen knop niet.
        inventory_callback(_msg("zigbee2mqtt/bridge/devices", json.dumps([BRIDGE_DEVICES[0], BRIDGE_DEVICES[2]])))
        await hass.async_block_till_done()
        assert hass.states.get(entity_id).state == "unavailable"
        # De oorspronkelijke bron komt terug en herstelt alleen zichzelf.
        inventory_callback(_msg("zigbee2mqtt/bridge/devices", json.dumps(BRIDGE_DEVICES)))
        await hass.async_block_till_done()
        assert hass.states.get(entity_id).state != "unavailable"
    finally:
        for p in patches:
            p.stop()


async def test_logical_button_does_not_assume_missing_before_first_inventory(hass):
    entry, callbacks, patches = await _setup_with_fake_mqtt(hass)
    try:
        result = await _create_button(hass, entry)
        assert result["type"] == "create_entry"
        await hass.async_block_till_done()
        entity_id = "event.sdm_knop_gang"
        adapter = entry.runtime_data.zigbee

        adapter.devices.clear()
        adapter.devices_received = False
        adapter._on_update()
        await hass.async_block_till_done()
        assert hass.states.get(entity_id).state != "unavailable"

        adapter.devices_received = True
        adapter._on_update()
        await hass.async_block_till_done()
        assert hass.states.get(entity_id).state == "unavailable"
    finally:
        for p in patches:
            p.stop()


async def test_logical_button_unavailable_when_zigbee_bridge_is_offline(hass):
    entry, callbacks, patches = await _setup_with_fake_mqtt(hass)
    try:
        result = await _create_button(hass, entry)
        assert result["type"] == "create_entry"
        await hass.async_block_till_done()
        entity_id = "event.sdm_knop_gang"
        assert hass.states.get(entity_id).state != "unavailable"

        bridge_callback = callbacks["zigbee2mqtt/bridge/state"][0]
        bridge_callback(_msg("zigbee2mqtt/bridge/state", "offline"))
        await hass.async_block_till_done()
        assert hass.states.get(entity_id).state == "unavailable"

        bridge_callback(_msg("zigbee2mqtt/bridge/state", "online"))
        await hass.async_block_till_done()
        # Bridge online alleen is onvoldoende: de eerste inventaris moet
        # na de storing opnieuw worden ontvangen.
        assert hass.states.get(entity_id).state == "unavailable"

        inventory_callback = callbacks["zigbee2mqtt/bridge/devices"][0]
        # De bridge heeft zelf opnieuw gepubliceerd terwijl MQTT verbonden bleef.
        inventory_callback(
            _msg("zigbee2mqtt/bridge/devices", json.dumps(BRIDGE_DEVICES))
        )
        await hass.async_block_till_done()
        assert hass.states.get(entity_id).state != "unavailable"
    finally:
        for p in patches:
            p.stop()


async def test_button_config_flow_rejects_stale_inventory_for_add_and_reconfigure(hass):
    entry, callbacks, patches = await _setup_with_fake_mqtt(hass)
    try:
        adapter = entry.runtime_data.zigbee

        # De adapter bewaart de oude lijst intern, maar die is niet actueel.
        adapter.devices_received = False
        result = await hass.config_entries.subentries.async_init(
            (entry.entry_id, "logical_device"), context={"source": "user"}
        )
        result = await hass.config_entries.subentries.async_configure(
            result["flow_id"], {"creation_mode": "manual"}
        )
        result = await hass.config_entries.subentries.async_configure(
            result["flow_id"], {"name": "Knop gang", "type": "button"}
        )
        assert result["type"] == "abort" and result["reason"] == "no_buttons"

        # Open ook het toevoegformulier terwijl de inventaris actueel is.
        adapter.devices_received = True
        result = await hass.config_entries.subentries.async_init(
            (entry.entry_id, "logical_device"), context={"source": "user"}
        )
        result = await hass.config_entries.subentries.async_configure(
            result["flow_id"], {"creation_mode": "manual"}
        )
        result = await hass.config_entries.subentries.async_configure(
            result["flow_id"], {"name": "Knop gang", "type": "button"}
        )
        assert result["type"] == "form" and result["step_id"] == "sources"

        # Als de inventaris wegvalt terwijl de bronkeuze openstaat, mag die
        # eerder getoonde keuze niet meer worden opgeslagen.
        adapter.devices_received = False
        result = await hass.config_entries.subentries.async_configure(
            result["flow_id"], {"source_primary": "Knop gang test"}
        )
        assert result["type"] == "abort" and result["reason"] == "no_buttons"

        # Met een herstelde actuele inventaris kan de knop wel worden aangemaakt.
        adapter.devices_received = True
        result = await _create_button(hass, entry)
        assert result["type"] == "create_entry"
        await hass.async_block_till_done()
        await _replay_bridge(hass, callbacks)
        adapter = entry.runtime_data.zigbee
        subentry_id = next(iter(entry.subentries))

        # Open het formulier terwijl de inventaris nog actueel is.
        result = await hass.config_entries.subentries.async_init(
            (entry.entry_id, "logical_device"),
            context={"source": "reconfigure", "subentry_id": subentry_id},
        )
        assert result["type"] == "form" and result["step_id"] == "reconfigure"

        # De verbinding valt weg terwijl het formulier openstaat. Indienen
        # mag de oude keuze niet opslaan op basis van de gecachte apparatenlijst.
        adapter.devices_received = False
        result = await hass.config_entries.subentries.async_configure(
            result["flow_id"],
            {"name": "Knop gang", "source_primary": "Knop gang test"},
        )
        assert result["type"] == "abort" and result["reason"] == "no_buttons"
        assert entry.subentries[subentry_id].data["source_primary"] == "Knop gang test"

        # Ook een nieuw herconfigureerformulier mag tijdens de storing niet openen.
        result = await hass.config_entries.subentries.async_init(
            (entry.entry_id, "logical_device"),
            context={"source": "reconfigure", "subentry_id": subentry_id},
        )
        assert result["type"] == "abort" and result["reason"] == "no_buttons"
    finally:
        for p in patches:
            p.stop()


async def test_button_ignores_late_actions_until_fresh_inventory_after_mqtt_reconnect(hass):
    entry, callbacks, patches = await _setup_with_fake_mqtt(hass)
    try:
        result = await _create_button(hass, entry)
        assert result["type"] == "create_entry"
        await hass.async_block_till_done()
        await _replay_bridge(hass, callbacks)

        adapter = entry.runtime_data.zigbee
        topic = "zigbee2mqtt/Knop gang test"
        device_callback = callbacks[topic][0]
        inventory_callback = callbacks["zigbee2mqtt/bridge/devices"][0]

        # Normale drukken werken zolang de actuele verbinding gezond is.
        device_callback(_msg(topic, '{"action":"single"}'))
        await hass.async_block_till_done()
        state = hass.states.get("event.sdm_knop_gang")
        assert state.attributes["event_type"] == "single"

        # Na een MQTT-onderbreking wordt een laat binnengekomen druk genegeerd.
        adapter._handle_mqtt_connection(False)
        adapter._handle_mqtt_connection(True)
        await hass.async_block_till_done()
        assert adapter.inventory_refresh_required is True
        device_callback(_msg(topic, '{"action":"double"}'))
        await hass.async_block_till_done()
        state = hass.states.get("event.sdm_knop_gang")
        assert state.state == "unavailable"
        assert state.attributes.get("event_type") is None

        # De retained bridge-status en apparatenlijst herstellen de inventaris.
        adapter._handle_bridge_state(SimpleNamespace(payload="online"))
        inventory_callback(
            _msg("zigbee2mqtt/bridge/devices", json.dumps(BRIDGE_DEVICES), retain=True)
        )
        await hass.async_block_till_done()
        assert adapter.inventory_refresh_required is False
        device_callback(_msg(topic, '{"action":"double"}'))
        await hass.async_block_till_done()
        state = hass.states.get("event.sdm_knop_gang")
        assert state.attributes["event_type"] == "double"

        # Ook een offline/online-cyclus van de Zigbee-bridge blokkeert late drukken.
        adapter._handle_bridge_state(SimpleNamespace(payload="offline"))
        adapter._handle_bridge_state(SimpleNamespace(payload="online"))
        await hass.async_block_till_done()
        device_callback(_msg(topic, '{"action":"single"}'))
        await hass.async_block_till_done()
        state = hass.states.get("event.sdm_knop_gang")
        assert state.attributes.get("event_type") is None
        assert adapter.inventory_refresh_required is True

        # Alleen een nieuwe inventaris maakt drukken opnieuw geldig.
        inventory_callback(
            _msg("zigbee2mqtt/bridge/devices", json.dumps(BRIDGE_DEVICES))
        )
        await hass.async_block_till_done()
        device_callback(_msg(topic, '{"action":"single"}'))
        await hass.async_block_till_done()
        state = hass.states.get("event.sdm_knop_gang")
        assert state.attributes["event_type"] == "single"
    finally:
        for p in patches:
            p.stop()


async def test_offline_primary_is_not_replaced_by_another_button(hass):
    entry, callbacks, patches = await _setup_with_fake_mqtt(hass)
    try:
        result = await _create_button(hass, entry)
        assert result["type"] == "create_entry"
        await hass.async_block_till_done()
        await _replay_bridge(hass, callbacks)
        primary_topic = "zigbee2mqtt/Knop gang test"
        callbacks["zigbee2mqtt/+/availability"][0](_msg("zigbee2mqtt/Knop gang test/availability", "offline"))
        await hass.async_block_till_done()
        state = hass.states.get("event.sdm_knop_gang")
        assert state is not None and state.state == "unavailable"
        assert "zigbee2mqtt/Knop reserve" not in callbacks
        callbacks[primary_topic][0](_msg(primary_topic, '{"action":"double"}'))
        await hass.async_block_till_done()
        state = hass.states.get("event.sdm_knop_gang")
        assert state.state == "unavailable"
        assert state.attributes.get("event_type") is None
    finally:
        for p in patches:
            p.stop()


async def test_legacy_button_fallback_is_inert(hass):
    entry, callbacks, patches = await _setup_with_fake_mqtt(hass)
    try:
        result = await _create_button(hass, entry)
        assert result["type"] == "create_entry"
        await hass.async_block_till_done()

        # Simuleer een oude configuratie die vóór de validatieregel is ontstaan.
        subentry = next(iter(entry.subentries.values()))
        hass.config_entries.async_update_subentry(
            entry,
            subentry,
            data={
                **subentry.data,
                "source_fallback": "Knop reserve",
            },
        )
        await hass.async_block_till_done()
        await _replay_bridge(hass, callbacks)

        topic = "zigbee2mqtt/Knop gang test"
        # Oude fallbackconfiguratie blijft inert; reservebron wordt niet geabonneerd.
        assert len(callbacks[topic]) == 1
        assert "zigbee2mqtt/Knop reserve" not in callbacks

        callbacks[topic][0](_msg(topic, '{"action":"single"}'))
        await hass.async_block_till_done()
        state = hass.states.get("event.sdm_knop_gang")
        assert state is not None
        assert state.attributes["event_type"] == "single"
    finally:
        for p in patches:
            p.stop()


async def test_legacy_button_with_unsafe_source_is_unavailable(hass):
    entry, callbacks, patches = await _setup_with_fake_mqtt(hass)
    try:
        result = await _create_button(hass, entry)
        assert result["type"] == "create_entry"
        await hass.async_block_till_done()

        subentry = next(iter(entry.subentries.values()))
        hass.config_entries.async_update_subentry(
            entry,
            subentry,
            data={
                **subentry.data,
                "source_primary": "unsafe/#",
            },
        )
        await hass.async_block_till_done()

        state = hass.states.get("event.sdm_knop_gang")
        assert state is not None
        assert state.state == "unavailable"
        assert "zigbee2mqtt/unsafe/#" not in callbacks
    finally:
        for patcher in patches:
            patcher.stop()


async def test_malformed_persisted_event_mapping_and_types_do_not_break_setup(hass):
    entry, callbacks, patches = await _setup_with_fake_mqtt(hass)
    try:
        result = await _create_button(hass, entry)
        assert result["type"] == "create_entry"
        await hass.async_block_till_done()

        subentry = next(iter(entry.subentries.values()))
        hass.config_entries.async_update_subentry(
            entry,
            subentry,
            data={
                **subentry.data,
                "event_map": {"unexpected": "object"},
                "event_types": None,
            },
        )
        await hass.async_block_till_done()

        state = hass.states.get("event.sdm_knop_gang")
        assert state is not None
        assert state.attributes["event_types"] == []
    finally:
        for patcher in patches:
            patcher.stop()


async def test_automatic_device_selection_includes_zigbee_buttons(hass: HomeAssistant) -> None:
    """Automatische selectie maakt van een Zigbee-knop een logisch eventapparaat."""
    entry, callbacks, patches = await _setup_with_fake_mqtt(hass)
    try:
        result = await hass.config_entries.subentries.async_init(
            (entry.entry_id, "logical_device"), context={"source": "user"}
        )
        result = await hass.config_entries.subentries.async_configure(
            result["flow_id"], {"creation_mode": "device"}
        )
        assert result["type"] == "form" and result["step_id"] == "device"

        result = await hass.config_entries.subentries.async_configure(
            result["flow_id"], {"device_id": "zigbee_button:0x01"}
        )
        assert result["type"] == "form" and result["step_id"] == "device_confirm"
        assert "single" in result["description_placeholders"]["capability_list"]
        assert "double" in result["description_placeholders"]["capability_list"]

        result = await hass.config_entries.subentries.async_configure(
            result["flow_id"], {"name": "Automatische knop gang"}
        )
        assert result["type"] == "create_entry", result
        await hass.async_block_till_done()

        subentry = next(iter(entry.subentries.values()))
        assert subentry.data["type"] == "button"
        assert subentry.data["source_primary"] == "Knop gang test"
        assert subentry.data["source_signature"]["zigbee_ieee_address"] == "0x01"
        assert subentry.data["event_types"] == ["single", "double", "hold"]
        assert hass.states.get("event.sdm_automatische_knop_gang") is not None

        # Een reeds gekoppelde fysieke knop mag niet opnieuw aangeboden worden.
        flow = await hass.config_entries.subentries.async_init(
            (entry.entry_id, "logical_device"), context={"source": "user"}
        )
        result = await hass.config_entries.subentries.async_configure(
            flow["flow_id"], {"creation_mode": "device"}
        )
        assert result["type"] == "abort"
        assert result["reason"] == "no_compatible_devices"
    finally:
        for patcher in patches:
            patcher.stop()

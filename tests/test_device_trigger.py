"""Tests for native Home Assistant device triggers on SDM buttons."""

from __future__ import annotations

from homeassistant.components.device_automation import (
    DeviceAutomationType,
    async_get_device_automations,
)
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from custom_components.smart_device_manager import device_trigger
from custom_components.smart_device_manager.const import DOMAIN
from tests.test_button import _create_button, _msg, _setup_with_fake_mqtt


async def test_button_device_trigger_fires_for_repeated_identical_events(hass):
    """Repeated presses of the same logical event must each fire the device trigger."""
    entry, callbacks, patches = await _setup_with_fake_mqtt(hass)
    try:
        result = await _create_button(hass, entry, event_map="single=druk")
        assert result["type"] == "create_entry", result
        await hass.async_block_till_done()

        entity_entry = er.async_get(hass).async_get("event.sdm_knop_gang")
        assert entity_entry is not None and entity_entry.device_id is not None
        device = dr.async_get(hass).async_get(entity_entry.device_id)
        assert device is not None
        assert device.config_entry_id == entry.entry_id, device

        direct_triggers = await device_trigger.async_get_triggers(hass, device.id)
        trigger_map = await async_get_device_automations(
            hass, DeviceAutomationType.TRIGGER, [device.id]
        )
        triggers = trigger_map[device.id]
        expected_triggers = {
            ("event", "double"), ("event", "druk"), ("event", "hold")
        }
        assert {
            (item["type"], item["subtype"])
            for item in direct_triggers
        } == expected_triggers, {
            "direct_triggers": direct_triggers,
            "device": device,
        }
        assert {
            (item["type"], item["subtype"])
            for item in triggers
        } == expected_triggers, {
            "trigger_map": trigger_map,
            "direct_triggers": direct_triggers,
            "device": device,
        }

        fired = []

        async def action(variables, _context):
            fired.append(variables["trigger"])

        config = {
            "platform": "device",
            "domain": DOMAIN,
            "device_id": device.id,
            "type": "event",
            "subtype": "druk",
        }
        remove = await device_trigger.async_attach_trigger(
            hass,
            config,
            action,
            {"trigger_data": {}, "variables": {}},
        )

        topic = "zigbee2mqtt/Knop gang test"
        callbacks[topic][0](_msg(topic, '{"action":"single"}'))
        await hass.async_block_till_done()
        callbacks[topic][0](_msg(topic, '{"action":"single"}'))
        await hass.async_block_till_done()
        callbacks[topic][0](_msg(topic, '{"action":"double"}'))
        await hass.async_block_till_done()

        assert len(fired) == 2, {"fired": fired, "state": hass.states.get("event.sdm_knop_gang")}
        assert all(item["platform"] == "device" for item in fired)
        assert [
            item["event"].data["new_state"].attributes["event_type"]
            for item in fired
        ] == ["druk", "druk"]
        remove()
    finally:
        for patcher in patches:
            patcher.stop()

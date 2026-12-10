import asyncio
from pathlib import Path

import pytest
from types import SimpleNamespace

from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry

from custom_components.smart_device_manager.core.storage import SDMStorage
from custom_components.smart_device_manager.usage import TextIndex
from custom_components.smart_device_manager.overview import _button_source, _entity_source

from .test_logical import _setup


async def test_ignored_devices_persist_and_can_be_restored(hass):
    storage = SDMStorage(hass)
    await storage.async_load()

    device_id = "device-physical-001"
    await storage.async_set_device_ignored(device_id, "Lamp bureau", True)
    assert storage.list_ignored_devices() == {
        device_id: {"name": "Lamp bureau", "device_id": device_id}
    }

    reloaded = SDMStorage(hass)
    await reloaded.async_load()
    assert device_id in reloaded.list_ignored_devices()

    await reloaded.async_set_device_ignored(device_id, "Lamp bureau", False)
    restored = SDMStorage(hass)
    await restored.async_load()
    assert restored.list_ignored_devices() == {}


async def test_ignore_websocket_requires_registered_device_and_toggles_state(
    hass, hass_ws_client
):
    entry = await _setup(hass, [])
    mqtt_entry = MockConfigEntry(domain="mqtt", title="MQTT")
    mqtt_entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=mqtt_entry.entry_id,
        identifiers={("mqtt", "physical_lamp_kitchen")},
        manufacturer="Example",
        model="Lamp",
    )

    client = await hass_ws_client(hass)
    await client.send_json(
        {
            "id": 1,
            "type": "smart_device_manager/device_ignore",
            "device_id": device.id,
            "name": "Lamp keuken",
            "ignored": True,
        }
    )
    ignored = await client.receive_json()
    assert ignored["success"], ignored
    assert device.id in entry.runtime_data.storage.list_ignored_devices()

    await client.send_json(
        {
            "id": 2,
            "type": "smart_device_manager/device_ignore",
            "device_id": device.id,
            "name": "Lamp keuken",
            "ignored": False,
        }
    )
    restored = await client.receive_json()
    assert restored["success"], restored
    assert device.id not in entry.runtime_data.storage.list_ignored_devices()


async def test_ignore_websocket_rejects_unknown_device(hass, hass_ws_client):
    await _setup(hass, [])
    client = await hass_ws_client(hass)
    await client.send_json(
        {
            "id": 1,
            "type": "smart_device_manager/device_ignore",
            "device_id": "missing-device-id",
            "name": "Verdwenen apparaat",
            "ignored": True,
        }
    )
    result = await client.receive_json()
    assert not result["success"]
    assert result["error"]["code"] == "device_not_found"


async def test_all_entities_of_same_physical_device_are_marked_ignored(hass):
    mqtt_entry = MockConfigEntry(domain="mqtt", title="MQTT")
    mqtt_entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=mqtt_entry.entry_id,
        identifiers={("example", "physical-relay")},
        manufacturer="Example",
        model="Two channel relay",
    )
    registry = er.async_get(hass)
    for entity_id in ("switch.relay_one", "switch.relay_two"):
        registry.async_get_or_create(
            "switch",
            "mqtt",
            entity_id.split(".", 1)[1],
            suggested_object_id=entity_id.split(".", 1)[1],
            device_id=device.id,
        )
        hass.states.async_set(entity_id, "on")

    storage = SDMStorage(hass)
    await storage.async_load()
    await storage.async_set_device_ignored(device.id, "Dubbel relais", True)
    ignored = set(storage.list_ignored_devices())

    for entity_id in ("switch.relay_one", "switch.relay_two"):
        source = _entity_source(hass, "primary", entity_id, TextIndex(hass), ignored)
        assert source["device_ieee"] is None
        assert source["device_id"] == device.id
        assert source["ignored"] is True


def test_ignored_zigbee_button_source_is_marked(hass):
    mqtt_entry = MockConfigEntry(domain="mqtt", title="MQTT")
    mqtt_entry.add_to_hass(hass)
    ieee = "0x00124b0000000004"
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=mqtt_entry.entry_id,
        identifiers={("mqtt", f"zigbee2mqtt_{ieee}")},
        manufacturer="Example",
        model="Button",
    )
    zigbee = SimpleNamespace(
        devices={
            ieee: {
                "friendly_name": "Knop hal",
                "ieee_address": ieee,
            }
        },
        availability={"Knop hal": "online"},
        mqtt_available=True,
        devices_received=True,
        inventory_refresh_required=False,
        bridge_state="online",
    )

    source = _button_source(hass, zigbee, "primary", "Knop hal", {device.id})
    assert source["ignored"] is True
    assert source["device_ieee"] == ieee
    assert source["device_id"] == device.id


def test_panel_has_ignore_and_restore_controls():
    panel = (
        Path(__file__).parents[1]
        / "custom_components/smart_device_manager/frontend/sdm-panel.js"
    )
    source = panel.read_text(encoding="utf-8")

    assert 'type: "smart_device_manager/device_ignore"' in source
    assert 'data-action="device-ignore"' in source
    assert "if (src.ignored) continue;" in source

@pytest.mark.parametrize("initial_ignored", [False, True])
async def test_ignore_storage_failure_preserves_previous_state(
    hass, monkeypatch, initial_ignored
):
    storage = SDMStorage(hass)
    await storage.async_load()
    device_id = "device-physical-rollback"

    if initial_ignored:
        await storage.async_set_device_ignored(device_id, "Lamp bureau", True)

    async def fail_save(*args):
        raise OSError("simulated storage failure")

    monkeypatch.setattr(storage, "_async_save_and_verify", fail_save)

    with pytest.raises(OSError, match="simulated storage failure"):
        await storage.async_set_device_ignored(
            device_id, "Lamp bureau", not initial_ignored
        )

    records = storage.list_ignored_devices()
    assert (device_id in records) is initial_ignored

@pytest.mark.parametrize("initial_ignored", [False, True])
async def test_ignore_state_is_not_visible_until_storage_is_verified(
    hass, monkeypatch, initial_ignored
):
    storage = SDMStorage(hass)
    await storage.async_load()
    device_id = "device-physical-atomic"

    if initial_ignored:
        await storage.async_set_device_ignored(device_id, "Lamp bureau", True)

    original_save = storage._async_save_and_verify
    save_started = asyncio.Event()
    allow_save = asyncio.Event()

    async def delayed_save(data=None):
        save_started.set()
        await allow_save.wait()
        await original_save(data)

    monkeypatch.setattr(storage, "_async_save_and_verify", delayed_save)
    update = asyncio.create_task(
        storage.async_set_device_ignored(
            device_id, "Lamp bureau", not initial_ignored
        )
    )

    await save_started.wait()
    # Readers must continue seeing the last committed state while disk I/O runs.
    assert (device_id in storage.list_ignored_devices()) is initial_ignored

    allow_save.set()
    await update
    assert (device_id in storage.list_ignored_devices()) is (not initial_ignored)


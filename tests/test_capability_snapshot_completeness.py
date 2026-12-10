from homeassistant.components.cover import CoverEntityFeature
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry

from custom_components.smart_device_manager.adapters.home_assistant.capabilities import (
    build_device_capability_snapshot,
)


async def test_device_snapshot_ignores_disabled_siblings_and_defers_unavailable_ones(
    hass: HomeAssistant,
) -> None:
    config_entry = MockConfigEntry(domain="mqtt", title="MQTT")
    config_entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=config_entry.entry_id,
        identifiers={("mqtt", "capability-incomplete-device")},
        manufacturer="Example",
        model="Cover with optional sensors",
    )
    registry = er.async_get(hass)
    registry.async_get_or_create(
        "cover",
        "mqtt",
        "incomplete_cover",
        suggested_object_id="incomplete_cover",
        device_id=device.id,
    )
    registry.async_get_or_create(
        "sensor",
        "mqtt",
        "disabled_power",
        suggested_object_id="disabled_power",
        device_id=device.id,
        disabled_by=er.RegistryEntryDisabler.USER,
    )
    registry.async_get_or_create(
        "binary_sensor",
        "mqtt",
        "offline_motion",
        suggested_object_id="offline_motion",
        device_id=device.id,
    )
    hass.states.async_set(
        "cover.incomplete_cover",
        "open",
        {
            "device_class": "shutter",
            "supported_features": int(CoverEntityFeature.SET_POSITION),
        },
    )
    hass.states.async_set(
        "binary_sensor.offline_motion",
        "unavailable",
        {"device_class": "motion"},
    )

    snapshot = build_device_capability_snapshot(hass, "cover.incomplete_cover")

    assert snapshot["status"] == "available"
    assert snapshot["complete"] is False
    assert "power" not in snapshot["capabilities"]
    assert "motion" not in snapshot["capabilities"]
    assert [item["entity_id"] for item in snapshot["entities"]] == [
        "cover.incomplete_cover"
    ]

async def test_unknown_unsupported_sibling_does_not_block_capability_snapshot(
    hass: HomeAssistant,
) -> None:
    config_entry = MockConfigEntry(domain="mqtt", title="MQTT")
    config_entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=config_entry.entry_id,
        identifiers={( "mqtt", "unsupported-sibling-device")},
        manufacturer="Example",
        model="Shutter with button",
    )
    registry = er.async_get(hass)
    registry.async_get_or_create(
        "cover",
        "mqtt",
        "supported_cover",
        suggested_object_id="supported_cover",
        device_id=device.id,
    )
    registry.async_get_or_create(
        "button",
        "mqtt",
        "unsupported_button",
        suggested_object_id="unsupported_button",
        device_id=device.id,
    )
    hass.states.async_set(
        "cover.supported_cover",
        "closed",
        {"supported_features": int(CoverEntityFeature.OPEN | CoverEntityFeature.CLOSE)},
    )

    snapshot = build_device_capability_snapshot(hass, "cover.supported_cover")

    assert snapshot["status"] == "available"
    assert snapshot["complete"] is True
    assert [item["entity_id"] for item in snapshot["entities"]] == [
        "cover.supported_cover"
    ]



async def test_device_snapshot_reuses_supplied_device_registry(
    hass: HomeAssistant, monkeypatch
) -> None:
    from custom_components.smart_device_manager.adapters.home_assistant import (
        capabilities as capabilities_module,
    )

    config_entry = MockConfigEntry(domain="mqtt", title="MQTT")
    config_entry.add_to_hass(hass)
    device_registry = dr.async_get(hass)
    device = device_registry.async_get_or_create(
        config_entry_id=config_entry.entry_id,
        identifiers={("mqtt", "shared-registry-device")},
        manufacturer="Example",
        model="Registry-backed cover",
    )
    entity_registry = er.async_get(hass)
    entity_registry.async_get_or_create(
        "cover",
        "mqtt",
        "shared_registry_cover",
        suggested_object_id="shared_registry_cover",
        device_id=device.id,
    )
    hass.states.async_set(
        "cover.shared_registry_cover",
        "open",
        {"supported_features": int(CoverEntityFeature.OPEN | CoverEntityFeature.CLOSE)},
    )

    def unexpected_registry_lookup(_hass):
        raise AssertionError("The supplied device registry must be reused")

    monkeypatch.setattr(
        capabilities_module.dr, "async_get", unexpected_registry_lookup
    )

    snapshot = build_device_capability_snapshot(
        hass,
        "cover.shared_registry_cover",
        entity_registry=entity_registry,
        device_registry=device_registry,
    )

    assert snapshot["status"] == "available"
    assert snapshot["complete"] is True
    assert snapshot["device_id"] == device.id
    assert snapshot["capabilities"] == ["cover"]

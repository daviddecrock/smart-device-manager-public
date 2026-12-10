from types import SimpleNamespace

import pytest

from custom_components.smart_device_manager.diagnostics import (
    _redact_zigbee_devices,
    _redact_zigbee_summary,
    async_get_config_entry_diagnostics,
)


def test_zigbee_diagnostics_redact_device_identity_and_names() -> None:
    summary = _redact_zigbee_summary(
        {
            "mqtt_available": True,
            "base_topic": "david_en_anja/thuis",
            "private_future_field": "Persoonlijke informatie",
            "unsupported": ["Knop slaapkamer"],
            "offline": ["Sensor kinderkamer"],
        }
    )
    devices = _redact_zigbee_devices(
        [
            {
                "ieee_address": "0x00124b0000000001",
                "friendly_name": "Knop slaapkamer",
                "vendor": "Example",
                "model": "Button",
                "capabilities": ["button"],
                "private_future_field": "Persoonlijke informatie",
            }
        ]
    )

    assert summary == {
        "mqtt_available": True,
        "unsupported_count": 1,
        "offline_count": 1,
    }
    assert devices == [
        {
            "vendor": "Example",
            "model": "Button",
            "capabilities": ["button"],
        }
    ]
    assert "0x00124b0000000001" not in repr(devices)
    assert "Knop slaapkamer" not in repr(summary) + repr(devices)


@pytest.mark.asyncio
async def test_downloaded_diagnostics_do_not_include_zigbee_identifiers(hass) -> None:
    zigbee = SimpleNamespace(
        summary=lambda: {
            "mqtt_available": True,
            "base_topic": "david_en_anja/thuis",
            "unsupported": ["Privé apparaat"],
            "offline": [],
        },
        devices_overview=lambda: [
            {
                "ieee_address": "0x00124b0000000001",
                "friendly_name": "Privé apparaat",
                "vendor": "Example",
                "model": "Sensor",
                "capabilities": ["temperature"],
                "private_future_field": "Niet delen",
            }
        ],
    )
    runtime = SimpleNamespace(
        zigbee=zigbee,
        coordinator=SimpleNamespace(
            data={"devices": 2, "entities": 3, "sources": {"z2m": {"entities": 1}}}
        ),
        storage=SimpleNamespace(data={}),
    )
    entry = SimpleNamespace(runtime_data=runtime)

    diagnostics = await async_get_config_entry_diagnostics(hass, entry)

    rendered = repr(diagnostics)
    assert "0x00124b0000000001" not in rendered
    assert "Privé apparaat" not in rendered
    assert "david_en_anja/thuis" not in rendered
    assert "Niet delen" not in rendered
    assert diagnostics["zigbee2mqtt"]["summary"]["unsupported_count"] == 1
    assert diagnostics["zigbee2mqtt"]["devices"][0]["model"] == "Sensor"

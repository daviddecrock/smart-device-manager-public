"""Diagnostiek: Instellingen > Apparaten en diensten > Smart Device Manager > Download diagnostiek."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

from .const import VERSION
from .coordinator import SDMConfigEntry

# Use explicit allowlists: future adapter fields must never become diagnostic
# output automatically. Device names, IEEE addresses, and custom MQTT topics
# can reveal a home's physical layout or uniquely identify its devices.
_SAFE_SUMMARY_FIELDS = {
    "mqtt_available",
    "inventory_received",
    "bridge_state",
    "version",
    "coordinator_type",
    "device_count",
    "per_type",
    "per_kind",
    "per_capability",
}
_SAFE_DEVICE_FIELDS = {
    "type",
    "vendor",
    "model",
    "description",
    "power_source",
    "supported",
    "disabled",
    "interview_state",
    "kind",
    "capabilities",
    "channels",
    "actions",
    "settings",
    "availability",
}


def _redact_zigbee_summary(summary: dict[str, Any]) -> dict[str, Any]:
    """Keep known-safe bridge metrics and aggregate private device lists."""
    result = {
        key: value for key, value in summary.items() if key in _SAFE_SUMMARY_FIELDS
    }
    result["unsupported_count"] = len(summary.get("unsupported", []))
    result["offline_count"] = len(summary.get("offline", []))
    return result


def _redact_zigbee_devices(devices: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep only explicitly approved technical fields for each device."""
    return [
        {key: value for key, value in device.items() if key in _SAFE_DEVICE_FIELDS}
        for device in devices
    ]


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: SDMConfigEntry
) -> dict[str, Any]:
    runtime = entry.runtime_data
    zigbee = runtime.zigbee
    return {
        "version": VERSION,
        "inventory": runtime.coordinator.data,
        "storage": {
            "logical_devices": len(runtime.storage.data.get("logical_devices", {})),
            "bindings": len(runtime.storage.data.get("bindings", {})),
            "migration_recovery": {
                "transactions": len(
                    runtime.storage.data.get("migration_recovery", {}).get(
                        "transactions", {}
                    )
                ),
                "backups": len(
                    runtime.storage.data.get("migration_recovery", {}).get(
                        "backups", {}
                    )
                ),
            },
        },
        "zigbee2mqtt": {
            "summary": _redact_zigbee_summary(zigbee.summary()),
            "devices": _redact_zigbee_devices(zigbee.devices_overview()),
        },
        "sources": runtime.coordinator.data.get("sources", {}),
    }

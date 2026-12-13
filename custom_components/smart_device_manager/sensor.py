"""Diagnostische sensoren en logische sensoren."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigSubentry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_CAPABILITY_REMOVED, CONF_LOGICAL_TYPE, LOGICAL_TYPES, SUBENTRY_LOGICAL_DEVICE
from .coordinator import SDMConfigEntry, SDMCoordinator
from .core.capability_manager import KIND_LABELS_NL
from .entities import LogicalEntityMixin, core_device_info, logical_device_parent_id
from .energy_history import SDMEnergyHistorySensor


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SDMConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data.coordinator
    async_add_entities(
        [
            SDMInventorySensor(coordinator, entry, "devices"),
            SDMInventorySensor(coordinator, entry, "entities"),
            SDMZigbeeSensor(coordinator, entry, "zigbee_devices"),
            SDMZigbeeSensor(coordinator, entry, "zigbee_bridge"),
        ]
    )

    for subentry_id, subentry in entry.subentries.items():
        if subentry.subentry_type != SUBENTRY_LOGICAL_DEVICE or subentry.data.get(CONF_CAPABILITY_REMOVED):
            continue
        type_key = subentry.data.get(CONF_LOGICAL_TYPE, "")
        type_info = LOGICAL_TYPES.get(type_key)
        if type_info is None or type_info["platform"] != "sensor":
            continue
        entities = [SDMLogicalSensor(entry, subentry, type_key)]
        if type_key == "energy" and subentry.data.get("create_energy_history"):
            entities.append(SDMEnergyHistorySensor(entry, subentry))
        async_add_entities(
            entities,
            config_subentry_id=logical_device_parent_id(subentry),
        )


class SDMInventorySensor(CoordinatorEntity[SDMCoordinator], SensorEntity):
    """Toont een teller uit de inventaris."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:counter"

    def __init__(
        self, coordinator: SDMCoordinator, entry: SDMConfigEntry, key: str
    ) -> None:
        super().__init__(coordinator)
        self._key = key
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = core_device_info(entry)

    @property
    def native_value(self) -> int:
        return self.coordinator.data[self._key]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = self.coordinator.data
        if self._key == "devices":
            return {"per_integratie": data["devices_per_integration"]}
        return {
            "per_integratie": data["entities_per_integration"],
            "per_type": data["entities_per_platform"],
        }


class SDMZigbeeSensor(CoordinatorEntity[SDMCoordinator], SensorEntity):
    """Toont gegevens uit de Zigbee2MQTT-adapter."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self, coordinator: SDMCoordinator, entry: SDMConfigEntry, key: str
    ) -> None:
        super().__init__(coordinator)
        self._key = key
        self._zigbee = entry.runtime_data.zigbee
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_icon = "mdi:zigbee" if key == "zigbee_bridge" else "mdi:counter"
        self._attr_device_info = core_device_info(entry)

    @property
    def native_value(self) -> int | str | None:
        summary = self._zigbee.summary()
        if self._key == "zigbee_devices":
            return summary["device_count"]
        if not summary["mqtt_available"]:
            return "mqtt_niet_beschikbaar"
        return summary["bridge_state"] or "onbekend"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        summary = self._zigbee.summary()
        if self._key == "zigbee_devices":
            return {
                "inventaris_actueel": summary["inventory_received"],
                "per_soort": {
                    KIND_LABELS_NL.get(kind, kind): count
                    for kind, count in summary["per_kind"].items()
                },
                "per_type": summary["per_type"],
                "per_mogelijkheid": summary["per_capability"],
                "niet_ondersteund": summary["unsupported"],
                "offline": summary["offline"],
            }
        return {
            "basistopic": summary["base_topic"],
            "versie": summary["version"],
            "coordinator": summary["coordinator_type"],
        }


class SDMLogicalSensor(LogicalEntityMixin, SensorEntity):
    """Vaste sensor die de waarde van de actieve bron overneemt.

    Bij de vaste types (temperatuur, ...) ligt het type vast; bij het type
    'sensor' wordt het type (en alles eromheen) van de bron overgenomen.
    """

    def __init__(
        self, entry: SDMConfigEntry, subentry: ConfigSubentry, type_key: str
    ) -> None:
        self._init_logical(entry, subentry)
        self._type_info = LOGICAL_TYPES[type_key]
        self._fixed_class = (
            SensorDeviceClass(type_key) if type_key != "sensor" else None
        )

    @property
    def device_class(self) -> SensorDeviceClass | None:
        if self._fixed_class is not None:
            return self._fixed_class
        try:
            return SensorDeviceClass(self._src_attr("device_class"))
        except ValueError:
            return None

    @property
    def options(self) -> list[str] | None:
        return self._src_attr("options")

    @property
    def native_value(self) -> Any:
        state = self._src()
        if state is None:
            return None
        raw = state.state
        device_class = self.device_class
        if device_class == SensorDeviceClass.ENUM:
            return raw
        if device_class == SensorDeviceClass.TIMESTAMP:
            return dt_util.parse_datetime(raw)
        if device_class == SensorDeviceClass.DATE:
            return dt_util.parse_date(raw)
        numeric = bool(
            device_class
            or state.attributes.get("unit_of_measurement")
            or state.attributes.get("state_class")
        )
        try:
            return float(raw)
        except (TypeError, ValueError):
            return None if numeric else raw

    @property
    def native_unit_of_measurement(self) -> str | None:
        state = self._src()
        if state is not None:
            unit = state.attributes.get("unit_of_measurement")
            if unit:
                return unit
        return self._type_info["default_unit"]

    @property
    def state_class(self) -> SensorStateClass | None:
        try:
            return SensorStateClass(self._src_attr("state_class"))
        except ValueError:
            return None

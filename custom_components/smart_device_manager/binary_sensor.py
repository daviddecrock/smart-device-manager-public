"""Logische aan/uit-sensoren (beweging, contact, rook, lek, ...)."""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.const import STATE_ON
from homeassistant.config_entries import ConfigSubentry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import CONF_CAPABILITY_REMOVED, CONF_LOGICAL_TYPE, LOGICAL_TYPES, SUBENTRY_LOGICAL_DEVICE
from .coordinator import SDMConfigEntry
from .entities import LogicalEntityMixin, logical_device_parent_id


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SDMConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    for subentry_id, subentry in entry.subentries.items():
        if subentry.subentry_type != SUBENTRY_LOGICAL_DEVICE or subentry.data.get(CONF_CAPABILITY_REMOVED):
            continue
        type_info = LOGICAL_TYPES.get(subentry.data.get(CONF_LOGICAL_TYPE, ""))
        if type_info is None or type_info["platform"] != "binary_sensor":
            continue
        async_add_entities(
            [SDMLogicalBinarySensor(entry, subentry)], config_subentry_id=logical_device_parent_id(subentry)
        )


class SDMLogicalBinarySensor(LogicalEntityMixin, BinarySensorEntity):
    """Neemt aan/uit en het type (beweging, deur, rook, ...) over van de bron."""

    def __init__(self, entry: SDMConfigEntry, subentry: ConfigSubentry) -> None:
        self._init_logical(entry, subentry)

    @property
    def is_on(self) -> bool | None:
        state = self._src()
        return None if state is None else state.state == STATE_ON

    @property
    def device_class(self) -> BinarySensorDeviceClass | None:
        try:
            return BinarySensorDeviceClass(self._src_attr("device_class"))
        except ValueError:
            return None

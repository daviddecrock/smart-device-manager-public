"""Optionele cumulatieve energieteller die fysieke meterwissels overbrugt."""

from __future__ import annotations

import math
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.config_entries import ConfigSubentry
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Event, callback
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.restore_state import RestoreEntity

from .coordinator import SDMConfigEntry
from .entities import logical_device_info, logical_device_parent_id


def _to_kwh(value: float, unit: str | None) -> float | None:
    """Normalize supported energy units to kWh."""
    if unit == "Wh":
        return value / 1000
    if unit == "kWh":
        return value
    if unit == "MWh":
        return value * 1000
    return None


class SDMEnergyHistorySensor(RestoreEntity, SensorEntity):
    """Cumulative energy counter with a persistent baseline per physical source."""

    _attr_has_entity_name = True
    _attr_name = "Cumulatieve energie"
    _attr_device_class = SensorDeviceClass.ENERGY
    _attr_state_class = SensorStateClass.TOTAL
    _attr_native_unit_of_measurement = "kWh"
    _attr_suggested_display_precision = 3
    _attr_icon = "mdi:counter"

    def __init__(self, entry: SDMConfigEntry, subentry: ConfigSubentry) -> None:
        self._source = subentry.data.get("source_primary")
        parent_id = logical_device_parent_id(subentry)
        parent = entry.subentries.get(parent_id)
        capability_name = str(subentry.data.get("name") or subentry.title)
        parent_name = (
            str(parent.data.get("name") or parent.title)
            if parent is not None
            else ""
        )
        if parent_id != subentry.subentry_id and parent_name and capability_name.casefold().startswith(parent_name.casefold()):
            capability_name = capability_name[len(parent_name):].strip(" -_")
        self._attr_name = (
            f"{capability_name} cumulatief"
            if capability_name and parent_id != subentry.subentry_id
            else "Energie cumulatief"
        )
        self._total = 0.0
        self._baseline = 0.0
        self._base_total = 0.0
        self._last_raw = 0.0
        self._last_source: str | None = None
        self._warning: str | None = None
        self._initialized = False
        self._attr_unique_id = f"{subentry.subentry_id}_energy_history"
        self._attr_device_info = logical_device_info(entry, subentry)

    @property
    def native_value(self) -> float | None:
        return round(self._total, 6) if self._initialized else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "bron_actief": self._source,
            "bron_beschikbaar": self.hass.states.get(self._source) is not None
            and self.hass.states.get(self._source).state not in (STATE_UNAVAILABLE, STATE_UNKNOWN),
            "laatste_meterstand_kwh": self._last_raw,
            "bron_baseline_kwh": self._baseline,
            "basis_totaal_kwh": self._base_total,
            "bron_opgeslagen": self._last_source,
            "waarschuwing": self._warning,
            "behoudsensor": True,
        }

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        previous = await self.async_get_last_state()
        if previous is not None:
            attrs = previous.attributes
            try:
                self._total = float(previous.state)
                self._baseline = float(attrs.get("bron_baseline_kwh", 0))
                self._base_total = float(attrs.get("basis_totaal_kwh", self._total))
                self._last_raw = float(attrs.get("laatste_meterstand_kwh", 0))
                self._last_source = attrs.get("bron_opgeslagen")
                warning = attrs.get("waarschuwing")
                self._warning = warning if isinstance(warning, str) else None
                self._initialized = True
            except (TypeError, ValueError):
                self._initialized = False
        self._process_source()
        if self._source:
            self.async_on_remove(
                async_track_state_change_event(
                    self.hass, [self._source], self._handle_source_change
                )
            )
        self.async_write_ha_state()

    @callback
    def _handle_source_change(self, _event: Event) -> None:
        self._process_source()
        self.async_write_ha_state()

    def _process_source(self) -> None:
        """Apply only positive meter increments; source changes establish a new baseline."""
        if not self._source:
            return
        state = self.hass.states.get(self._source)
        if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return
        try:
            raw = float(state.state)
        except (TypeError, ValueError):
            return
        if not math.isfinite(raw):
            return
        value = _to_kwh(raw, state.attributes.get("unit_of_measurement"))
        if value is None or not math.isfinite(value) or value < 0:
            return

        state_class = state.attributes.get("state_class")
        if state_class not in ("total", "total_increasing"):
            return

        if not self._initialized:
            self._total = value
            self._baseline = 0.0
            self._base_total = 0.0
            self._last_raw = value
            self._last_source = self._source
            self._initialized = True
            self._warning = None
            return

        if self._last_source != self._source:
            self._base_total = self._total
            self._baseline = value
            self._last_raw = value
            self._last_source = self._source
            self._warning = None
            return

        if self._warning == "unexpected_meter_decrease":
            # A total meter decrease needs explicit intervention. Do not silently
            # resume later, because doing so would undercount the reset segment.
            return

        if value < self._last_raw:
            if state_class == "total_increasing":
                # A documented meter reset starts a new segment without losing the total.
                self._base_total = self._total
                self._baseline = value
                self._last_raw = value
                self._warning = "meter_reset_detected"
            else:
                # A lifetime total should not decrease; freeze rather than invent energy.
                self._warning = "unexpected_meter_decrease"
            return

        self._total = max(self._total, self._base_total + value - self._baseline)
        self._last_raw = value
        self._warning = None

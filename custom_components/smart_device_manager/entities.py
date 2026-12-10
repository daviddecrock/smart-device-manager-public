"""Gedeelde basis voor logische entiteiten met één expliciete bron."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.const import ATTR_ENTITY_ID, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Event, State, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.event import (
    async_track_entity_registry_updated_event,
    async_track_state_change_event,
)

from .const import (
    CONF_SOURCE_PRIMARY,
    CONF_SOURCE_SUSPENDED,
    CONF_LOGICAL_DEVICE_PARENT_ID,
    DOMAIN,
    NAME,
    VERSION,
)


def core_device_info(entry: ConfigEntry) -> DeviceInfo:
    """Het centrale 'Core'-apparaat van Smart Device Manager."""
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name=NAME,
        manufacturer="Smart Device Manager",
        model="Core",
        sw_version=VERSION,
    )


def logical_device_parent_id(subentry: ConfigSubentry) -> str:
    """Return the stable parent ID; legacy subentries remain independent roots."""
    return subentry.data.get(CONF_LOGICAL_DEVICE_PARENT_ID) or subentry.subentry_id


def logical_device_info(entry: ConfigEntry, subentry: ConfigSubentry) -> DeviceInfo:
    """Attach every capability entity to its shared logical parent device."""
    parent_id = logical_device_parent_id(subentry)
    parent = entry.subentries.get(parent_id)
    parent_name = (
        parent.data.get("name", parent.title)
        if parent is not None
        else subentry.data.get("name", subentry.title)
    )
    return DeviceInfo(
        identifiers={(DOMAIN, parent_id)},
        name=f"SDM {parent_name}",
        manufacturer="Smart Device Manager",
        model="Logisch apparaat",
        sw_version=VERSION,
    )


class LogicalEntityMixin:
    """Volgt uitsluitend de expliciet geconfigureerde fysieke bron.

    Een onbeschikbare bron maakt de logische entiteit onbeschikbaar. SDM
    schakelt nooit automatisch over op een tweede bron.
    """

    _attr_should_poll = False
    # Hoofdentiteit van zijn eigen apparaat: de entity_id volgt de apparaatnaam ("SDM <naam>").
    _attr_has_entity_name = True
    _attr_name = None

    def _init_logical(self, entry: ConfigEntry, subentry: ConfigSubentry) -> None:
        data = subentry.data
        self._source: str | None = data.get(CONF_SOURCE_PRIMARY)
        self._source_suspended = bool(data.get(CONF_SOURCE_SUSPENDED, False))
        # Het unique_id blijft gelijk, ook als je de bronnen later wijzigt.
        self._attr_unique_id = subentry.subentry_id

        parent_id = logical_device_parent_id(subentry)
        if parent_id != subentry.subentry_id:
            # Een extra capability krijgt een eigen entiteitsnaam binnen het
            # bestaande apparaat. Strip de herhaalde apparaatnaam zodat
            # "Werkbank temperatuur" onder apparaat "Werkbank" eindigt als
            # sensor.sdm_werkbank_temperatuur, niet sensor.sdm_werkbank.
            parent = entry.subentries.get(parent_id)
            parent_name = (
                parent.data.get("name", parent.title)
                if parent is not None
                else ""
            )
            capability_name = data.get("name", subentry.title)
            if parent_name and capability_name.casefold().startswith(
                parent_name.casefold()
            ):
                capability_name = capability_name[len(parent_name):].strip(" -_")
            self._attr_name = capability_name or data.get("name", subentry.title)

        # Alle capabilities delen de stabiele apparaatidentiteit.
        self._attr_device_info = logical_device_info(entry, subentry)

    def _active_source(self) -> str | None:
        """De geconfigureerde bron, uitsluitend wanneer die beschikbaar is."""
        if self._source is None or self._source_suspended:
            return None
        state = self.hass.states.get(self._source)  # type: ignore[attr-defined]
        if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return None
        return self._source

    @property
    def icon(self) -> str | None:
        """Neem het icoon van de fysieke bron over zonder gebruikerskeuzes te overschrijven."""
        registry = er.async_get(self.hass)  # type: ignore[attr-defined]

        # Een expliciet door de gebruiker ingesteld SDM-icoon heeft altijd voorrang.
        entity_id = getattr(self, "entity_id", None)
        own_entry = registry.async_get(entity_id) if entity_id else None
        if own_entry is not None and own_entry.icon is not None:
            return own_entry.icon

        if self._source:
            source_entry = registry.async_get(self._source)
            # Een gebruikersoverride op de fysieke entiteit gaat vóór de
            # integratie-iconen en eventuele dynamische state-iconen.
            if source_entry is not None and source_entry.icon is not None:
                return source_entry.icon

            source_state = self.hass.states.get(self._source)  # type: ignore[attr-defined]
            if source_state is not None:
                source_icon = source_state.attributes.get("icon")
                if source_icon:
                    return source_icon

            if source_entry is not None and source_entry.original_icon is not None:
                return source_entry.original_icon

        # Laat Home Assistant anders het normale domein-/device_class-icoon kiezen.
        return super().icon  # type: ignore[misc]

    def _src(self) -> State | None:
        """Toestand van de actieve bron."""
        active = self._active_source()
        return self.hass.states.get(active) if active else None  # type: ignore[attr-defined]

    def _src_attr(self, name: str) -> Any:
        """Eén attribuut van de actieve bron."""
        state = self._src()
        return None if state is None else state.attributes.get(name)

    async def _async_forward(
        self, domain: str, service: str, data: dict[str, Any] | None = None
    ) -> None:
        """Geef een opdracht door aan de actieve bron (nooit aan twee bronnen)."""
        active = self._active_source()
        if active is None:
            raise HomeAssistantError("Geen beschikbare bron voor dit logische apparaat")
        await self.hass.services.async_call(  # type: ignore[attr-defined]
            domain,
            service,
            {ATTR_ENTITY_ID: active, **(data or {})},
            blocking=True,
            context=self._context,  # type: ignore[attr-defined]
        )

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()  # type: ignore[misc]
        self.async_on_remove(  # type: ignore[attr-defined]
            async_track_state_change_event(
                self.hass,
                [self._source] if self._source else [],
                self._handle_source_change,  # type: ignore[attr-defined]
            )
        )
        if self._source:
            self.async_on_remove(  # type: ignore[attr-defined]
                async_track_entity_registry_updated_event(
                    self.hass,
                    self._source,
                    self._handle_entity_registry_change,  # type: ignore[attr-defined]
                )
            )

    @callback
    def _handle_source_change(self, event: Event) -> None:
        self.async_write_ha_state()  # type: ignore[attr-defined]

    @callback
    def _handle_entity_registry_change(self, _event: Event) -> None:
        """Werk het icoon bij wanneer de fysieke bron in de registry wijzigt."""
        self.async_write_ha_state()  # type: ignore[attr-defined]

    @property
    def available(self) -> bool:
        return self._active_source() is not None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "bron_actief": self._source,
            "bron_beschikbaar": self._active_source() is not None,
        }

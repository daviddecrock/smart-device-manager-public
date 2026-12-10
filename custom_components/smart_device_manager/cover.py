"""Logische rolluiken: één vaste entiteit, vervangbare bron."""

from __future__ import annotations

from typing import Any

from homeassistant.components.cover import (
    ATTR_POSITION,
    ATTR_TILT_POSITION,
    CoverDeviceClass,
    CoverEntity,
    CoverEntityFeature,
)
from homeassistant.config_entries import ConfigSubentry
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import CONF_CAPABILITY_REMOVED, CONF_LOGICAL_TYPE, LOGICAL_TYPES, SUBENTRY_LOGICAL_DEVICE
from .coordinator import SDMConfigEntry
from .entities import LogicalEntityMixin, logical_device_parent_id

_DEFAULT_FEATURES = (
    CoverEntityFeature.OPEN | CoverEntityFeature.CLOSE | CoverEntityFeature.STOP
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SDMConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    for subentry_id, subentry in entry.subentries.items():
        if subentry.subentry_type != SUBENTRY_LOGICAL_DEVICE or subentry.data.get(CONF_CAPABILITY_REMOVED):
            continue
        type_info = LOGICAL_TYPES.get(subentry.data.get(CONF_LOGICAL_TYPE, ""))
        if type_info is None or type_info["platform"] != "cover":
            continue
        async_add_entities(
            [SDMLogicalCover(entry, subentry)], config_subentry_id=logical_device_parent_id(subentry)
        )


class SDMLogicalCover(LogicalEntityMixin, CoverEntity):
    """Geeft opdrachten enkel door aan de actieve bron."""

    def __init__(self, entry: SDMConfigEntry, subentry: ConfigSubentry) -> None:
        self._init_logical(entry, subentry)

    def _source_state(self):
        active = self._active_source()
        return self.hass.states.get(active) if active else None

    # ----- toestand overnemen van de bron -----
    @property
    def supported_features(self) -> CoverEntityFeature:
        state = self._source_state()
        if state is None:
            return _DEFAULT_FEATURES
        return CoverEntityFeature(state.attributes.get("supported_features", 0))

    @property
    def device_class(self) -> CoverDeviceClass | None:
        state = self._source_state()
        if state is None:
            return None
        try:
            return CoverDeviceClass(state.attributes.get("device_class"))
        except ValueError:
            return None

    @property
    def current_cover_position(self) -> int | None:
        state = self._source_state()
        return None if state is None else state.attributes.get("current_position")

    @property
    def current_cover_tilt_position(self) -> int | None:
        state = self._source_state()
        return None if state is None else state.attributes.get("current_tilt_position")

    @property
    def is_closed(self) -> bool | None:
        state = self._source_state()
        if state is None or state.state not in ("open", "closed", "opening", "closing"):
            return None
        return state.state == "closed"

    @property
    def is_opening(self) -> bool | None:
        state = self._source_state()
        return None if state is None else state.state == "opening"

    @property
    def is_closing(self) -> bool | None:
        state = self._source_state()
        return None if state is None else state.state == "closing"

    # ----- opdrachten doorgeven -----
    async def _async_call(self, service: str, data: dict[str, Any] | None = None) -> None:
        active = self._active_source()
        if active is None:
            raise HomeAssistantError("Geen beschikbare bron voor dit logische apparaat")
        await self.hass.services.async_call(
            "cover",
            service,
            {ATTR_ENTITY_ID: active, **(data or {})},
            blocking=True,
            context=self._context,
        )

    async def async_open_cover(self, **kwargs: Any) -> None:
        await self._async_call("open_cover")

    async def async_close_cover(self, **kwargs: Any) -> None:
        await self._async_call("close_cover")

    async def async_stop_cover(self, **kwargs: Any) -> None:
        await self._async_call("stop_cover")

    async def async_set_cover_position(self, **kwargs: Any) -> None:
        await self._async_call("set_cover_position", {ATTR_POSITION: kwargs[ATTR_POSITION]})

    async def async_open_cover_tilt(self, **kwargs: Any) -> None:
        await self._async_call("open_cover_tilt")

    async def async_close_cover_tilt(self, **kwargs: Any) -> None:
        await self._async_call("close_cover_tilt")

    async def async_stop_cover_tilt(self, **kwargs: Any) -> None:
        await self._async_call("stop_cover_tilt")

    async def async_set_cover_tilt_position(self, **kwargs: Any) -> None:
        await self._async_call(
            "set_cover_tilt_position", {ATTR_TILT_POSITION: kwargs[ATTR_TILT_POSITION]}
        )

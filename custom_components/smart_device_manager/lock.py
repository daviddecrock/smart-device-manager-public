"""Logisch slot."""

from __future__ import annotations

from typing import Any

from homeassistant.components.lock import LockEntity, LockEntityFeature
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
        if type_info is None or type_info["platform"] != "lock":
            continue
        async_add_entities(
            [SDMLogicalLock(entry, subentry)], config_subentry_id=logical_device_parent_id(subentry)
        )


class SDMLogicalLock(LogicalEntityMixin, LockEntity):
    """Neemt de slotstatus over en geeft vergrendelen/ontgrendelen door."""

    def __init__(self, entry: SDMConfigEntry, subentry: ConfigSubentry) -> None:
        self._init_logical(entry, subentry)

    def _is(self, value: str) -> bool | None:
        state = self._src()
        return None if state is None else state.state == value

    @property
    def supported_features(self) -> LockEntityFeature:
        return LockEntityFeature(self._src_attr("supported_features") or 0)

    @property
    def code_format(self) -> str | None:
        return self._src_attr("code_format")

    @property
    def is_locked(self) -> bool | None:
        return self._is("locked")

    @property
    def is_locking(self) -> bool | None:
        return self._is("locking")

    @property
    def is_unlocking(self) -> bool | None:
        return self._is("unlocking")

    @property
    def is_jammed(self) -> bool | None:
        return self._is("jammed")

    @property
    def is_open(self) -> bool | None:
        return self._is("open")

    @property
    def is_opening(self) -> bool | None:
        return self._is("opening")

    # ----- opdrachten doorgeven -----
    @staticmethod
    def _code(kwargs: dict[str, Any]) -> dict[str, Any]:
        return {"code": kwargs["code"]} if kwargs.get("code") else {}

    async def async_lock(self, **kwargs: Any) -> None:
        await self._async_forward("lock", "lock", self._code(kwargs))

    async def async_unlock(self, **kwargs: Any) -> None:
        await self._async_forward("lock", "unlock", self._code(kwargs))

    async def async_open(self, **kwargs: Any) -> None:
        await self._async_forward("lock", "open", self._code(kwargs))

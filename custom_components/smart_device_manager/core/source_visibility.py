"""Safe visibility management for physical source entities."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from ..const import (
    CONF_HIDE_SOURCE_ENTITY,
    CONF_SOURCE_ENTITY_HIDDEN_ID,
    CONF_SOURCE_PRIMARY,
)


def set_source_entity_hidden(
    hass: HomeAssistant,
    entity_id: str | None,
    hidden: bool,
    *,
    previously_hidden_by_sdm: bool = False,
) -> bool:
    """Hide or restore a source only when SDM can safely own that change.

    Entities hidden by the user or another integration are never claimed or
    unhidden by SDM. The return value indicates whether SDM owns the hidden
    state after this call.
    """
    if not isinstance(entity_id, str) or "." not in entity_id:
        return False

    registry = er.async_get(hass)
    entity = registry.async_get(entity_id)
    if entity is None:
        return False

    integration_hider = er.RegistryEntryHider.INTEGRATION
    if hidden:
        if entity.hidden_by is None:
            registry.async_update_entity(entity_id, hidden_by=integration_hider)
            return True
        return bool(
            previously_hidden_by_sdm and entity.hidden_by == integration_hider
        )

    if previously_hidden_by_sdm and entity.hidden_by == integration_hider:
        registry.async_update_entity(entity_id, hidden_by=None)
    return False


def sync_source_entity_visibility(
    hass: HomeAssistant,
    original_data: dict[str, Any],
    updated_data: dict[str, Any],
) -> None:
    """Keep the SDM-owned hidden state aligned with a changed source/config."""
    previous_hidden_id = original_data.get(CONF_SOURCE_ENTITY_HIDDEN_ID)
    source_id = updated_data.get(CONF_SOURCE_PRIMARY)
    should_hide = updated_data.get(CONF_HIDE_SOURCE_ENTITY) is True

    if previous_hidden_id and (
        not should_hide or previous_hidden_id != source_id
    ):
        set_source_entity_hidden(
            hass, previous_hidden_id, False, previously_hidden_by_sdm=True
        )
        updated_data.pop(CONF_SOURCE_ENTITY_HIDDEN_ID, None)

    if not should_hide or not isinstance(source_id, str):
        updated_data.pop(CONF_SOURCE_ENTITY_HIDDEN_ID, None)
        return

    # If this is the same source SDM previously hid, retain ownership only
    # while the registry still says it is hidden by an integration. If the
    # user has taken ownership (or made it visible), do not override that.
    if previous_hidden_id == source_id:
        entity = er.async_get(hass).async_get(source_id)
        if (
            entity is not None
            and entity.hidden_by == er.RegistryEntryHider.INTEGRATION
        ):
            updated_data[CONF_SOURCE_ENTITY_HIDDEN_ID] = source_id
            return
        if entity is None or entity.hidden_by is not None:
            updated_data.pop(CONF_SOURCE_ENTITY_HIDDEN_ID, None)
            return

    if set_source_entity_hidden(hass, source_id, True):
        updated_data[CONF_SOURCE_ENTITY_HIDDEN_ID] = source_id
    else:
        updated_data.pop(CONF_SOURCE_ENTITY_HIDDEN_ID, None)

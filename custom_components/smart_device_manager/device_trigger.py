"""Home Assistant-apparaattriggers voor stabiele SDM-knopgebeurtenissen."""

from __future__ import annotations

from collections import Counter
from typing import Any

import probatio
import voluptuous as vol

from homeassistant.components.device_automation import (
    DEVICE_TRIGGER_BASE_SCHEMA,
    InvalidDeviceAutomationConfig,
)
from homeassistant.components.homeassistant.triggers import event as event_trigger
from homeassistant.const import CONF_DEVICE_ID, CONF_DOMAIN, CONF_PLATFORM, CONF_TYPE
from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.trigger import TriggerActionType, TriggerInfo
from homeassistant.helpers.typing import ConfigType

from .const import CONF_EVENT_TYPES, DOMAIN

CONF_SUBTYPE = "subtype"
DEVICE = "device"
TRIGGER_TYPE_EVENT = "event"

_REQUIRED = (
    probatio.Required
    if isinstance(DEVICE_TRIGGER_BASE_SCHEMA, probatio.Schema)
    else vol.Required
)

TRIGGER_SCHEMA = DEVICE_TRIGGER_BASE_SCHEMA.extend(
    {
        _REQUIRED(CONF_TYPE): str,
        _REQUIRED(CONF_SUBTYPE): str,
    }
)


def _event_entities(hass: HomeAssistant, device_id: str) -> list[tuple[str, list[str]]]:
    """Return loaded SDM event entities belonging to one logical device."""
    device = dr.async_get(hass).async_get(device_id)
    if device is None or not any(
        isinstance(identifier, tuple)
        and len(identifier) == 2
        and identifier[0] == DOMAIN
        for identifier in device.identifiers
    ):
        return []

    registry = er.async_get(hass)
    entities: list[tuple[str, list[str]]] = []
    for entity in registry.entities.values():
        if (
            entity.device_id != device_id
            or entity.platform != DOMAIN
            or entity.domain != "event"
        ):
            continue
        config_entry = (
            hass.config_entries.async_get_entry(entity.config_entry_id)
            if entity.config_entry_id
            else None
        )
        subentry = (
            config_entry.subentries.get(entity.unique_id)
            if config_entry is not None
            else None
        )
        raw_types = (
            subentry.data.get(CONF_EVENT_TYPES)
            if subentry is not None
            else None
        )
        if raw_types is None:
            state = hass.states.get(entity.entity_id)
            raw_types = state.attributes.get("event_types") if state is not None else None
        if not isinstance(raw_types, (list, tuple)):
            continue
        event_types = list(dict.fromkeys(
            value for value in raw_types
            if isinstance(value, str) and value
        ))
        if event_types:
            entities.append((entity.entity_id, event_types))
    return entities


async def async_get_triggers(
    hass: HomeAssistant, device_id: str
) -> list[dict[str, str]]:
    """Expose each unambiguous logical event type as an SDM device trigger."""
    event_entities = _event_entities(hass, device_id)
    counts = Counter(
        event_type
        for _entity_id, event_types in event_entities
        for event_type in event_types
    )
    return [
        {
            CONF_PLATFORM: DEVICE,
            CONF_DOMAIN: DOMAIN,
            CONF_DEVICE_ID: device_id,
            CONF_TYPE: TRIGGER_TYPE_EVENT,
            CONF_SUBTYPE: event_type,
        }
        for event_type, count in sorted(counts.items())
        if count == 1
    ]


async def async_attach_trigger(
    hass: HomeAssistant,
    config: ConfigType,
    action: TriggerActionType,
    trigger_info: TriggerInfo,
) -> Any:
    """Attach to every occurrence of one logical event type, including repeats."""
    config = TRIGGER_SCHEMA(config)
    if config[CONF_DOMAIN] != DOMAIN or config[CONF_TYPE] != TRIGGER_TYPE_EVENT:
        raise InvalidDeviceAutomationConfig("unsupported SDM button trigger")

    subtype = config[CONF_SUBTYPE]
    matching_entities = [
        entity_id
        for entity_id, event_types in _event_entities(hass, config[CONF_DEVICE_ID])
        if subtype in event_types
    ]
    if len(matching_entities) != 1:
        raise InvalidDeviceAutomationConfig(
            "SDM button trigger is missing or ambiguous"
        )

    entity_id = matching_entities[0]
    state_trigger_config = event_trigger.TRIGGER_SCHEMA(
        {
            CONF_PLATFORM: "event",
            "event_type": "state_changed",
            "event_data": {"entity_id": entity_id},
        }
    )

    async def _filtered_action(
        variables: dict[str, Any], context: Context
    ) -> None:
        """Filter the entity state event by logical event type."""
        trigger = variables.get("trigger")
        event = trigger.get("event") if isinstance(trigger, dict) else None
        new_state = event.data.get("new_state") if event is not None else None
        if (
            new_state is None
            or new_state.attributes.get("event_type") != subtype
        ):
            return
        await action(variables, context)

    return await event_trigger.async_attach_trigger(
        hass,
        state_trigger_config,
        _filtered_action,
        trigger_info,
        platform_type=DEVICE,
    )

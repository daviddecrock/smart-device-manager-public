"""Waar wordt een entiteit gebruikt? (alleen lezen)

Gebruikt dezelfde functies als het paneel 'Gerelateerd' in Home Assistant.
Zoekt niet in dashboards, Jinja-sjablonen in tekstvelden of externe systemen
zoals Node-RED.
"""

from __future__ import annotations

from collections.abc import Callable
import copy
import json
import logging
import re
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .const import (
    CONF_LOGICAL_TYPE,
    CONF_SOURCE_FALLBACK,
    CONF_SOURCE_PRIMARY,
    DOMAIN,
    LOGICAL_TYPES,
    SUBENTRY_LOGICAL_DEVICE,
)

_LOGGER = logging.getLogger(__name__)
_ENTITY_ID_IN_TEXT_RE = re.compile(
    r"(?<!\w)([a-z_][a-z0-9_]*\.[a-z0-9_]+)(?!\w)"
)


def _finders() -> dict[str, Callable[[HomeAssistant, str], list[str]]]:
    """Zoekfuncties van Home Assistant; ontbrekende onderdelen worden overgeslagen."""
    finders: dict[str, Callable[[HomeAssistant, str], list[str]]] = {}
    try:
        from homeassistant.components.automation import automations_with_entity

        finders["automations"] = automations_with_entity
    except ImportError:  # pragma: no cover
        pass
    try:
        from homeassistant.components.script import scripts_with_entity

        finders["scripts"] = scripts_with_entity
    except ImportError:  # pragma: no cover
        pass
    try:
        from homeassistant.components.homeassistant.scene import scenes_with_entity

        finders["scenes"] = scenes_with_entity
    except ImportError:  # pragma: no cover
        pass
    try:
        from homeassistant.components.group import groups_with_entity

        finders["groups"] = groups_with_entity
    except ImportError:  # pragma: no cover
        pass
    return finders


def _snapshot_text_configs(
    hass: HomeAssistant,
) -> dict[str, list[tuple[str, Any]]]:
    """Neem op de eventloop een referentiesnapshot van geladen configuraties."""
    snapshot: dict[str, list[tuple[str, Any]]] = {
        "automations": [],
        "scripts": [],
    }
    for kind, domain in (("automations", "automation"), ("scripts", "script")):
        component = hass.data.get(domain)
        for entity in getattr(component, "entities", []) or []:
            raw = getattr(entity, "raw_config", None)
            if raw is not None:
                snapshot[kind].append((entity.entity_id, raw))
    return snapshot


class TextIndex:
    """Zoekt entiteiten ook als tekst in automatiseringen en scripts.

    Home Assistant vindt zelf enkel vaste verwijzingen. Een entiteit die enkel in
    een sjabloon staat (bijvoorbeeld states('switch.x')) vinden we zo ook.
    """

    def __init__(self, hass: HomeAssistant) -> None:
        self._initialize(_snapshot_text_configs(hass))

    def _initialize(
        self,
        snapshot: dict[str, list[tuple[str, Any]]],
        finders: dict[str, Callable[[HomeAssistant, str], list[str]]] | None = None,
    ) -> None:
        self._texts: dict[str, dict[str, str]] = {"automations": {}, "scripts": {}}
        # Build a reverse entity-to-automation/script index once. Without this,
        # every distinct entity lookup scans every loaded text configuration.
        self._entity_index: dict[str, dict[str, set[str]]] = {
            "automations": {},
            "scripts": {},
        }
        # These caches live only for this overview request. A new overview
        # creates a fresh snapshot, so YAML/configuration edits are not hidden.
        self._find_cache: dict[tuple[str, str], set[str]] = {}
        self._usage_cache: dict[str, dict[str, Any]] = {}
        self._finders = finders if finders is not None else _finders()
        for kind, configs in snapshot.items():
            for entity_id, raw in configs:
                try:
                    text = json.dumps(raw, default=str)
                except (TypeError, ValueError):  # pragma: no cover
                    continue
                self._texts.setdefault(kind, {})[entity_id] = text
                entity_map = self._entity_index.setdefault(kind, {})
                for match in _ENTITY_ID_IN_TEXT_RE.finditer(text):
                    entity_map.setdefault(match.group(1), set()).add(entity_id)

    @classmethod
    def from_snapshot(
        cls,
        snapshot: dict[str, list[tuple[str, Any]]],
        finders: dict[str, Callable[[HomeAssistant, str], list[str]]] | None = None,
    ) -> TextIndex:
        """Bouw de tekstindex uit een snapshot; geschikt voor een executor."""
        index = cls.__new__(cls)
        index._initialize(snapshot, finders)
        return index

    def find(self, kind: str, entity_id: str) -> set[str]:
        key = (kind, entity_id)
        cached = self._find_cache.get(key)
        if cached is not None:
            return set(cached)
        found = set(self._entity_index.get(kind, {}).get(entity_id, set()))
        self._find_cache[key] = found
        return set(found)


def _build_text_index(
    snapshot: dict[str, list[tuple[str, Any]]],
    finders: dict[str, Callable[[HomeAssistant, str], list[str]]] | None = None,
) -> TextIndex:
    return TextIndex.from_snapshot(snapshot, finders)


async def async_create_text_index(hass: HomeAssistant) -> TextIndex:
    """Bouw de index buiten de eventloop na een korte HA-configuratiesnapshot."""
    snapshot = _snapshot_text_configs(hass)
    # Resolve Home Assistant APIs on the event loop; only JSON serialization
    # and index construction are moved to the executor.
    finders = _finders()
    return await hass.async_add_executor_job(_build_text_index, snapshot, finders)


def _describe(hass: HomeAssistant, kind: str, entity_id: str) -> dict[str, Any]:
    state = hass.states.get(entity_id)
    item: dict[str, Any] = {
        "entity_id": entity_id,
        "name": state.name if state else entity_id,
    }
    object_id = entity_id.split(".", 1)[1]
    if kind == "automations" and state and state.attributes.get("id"):
        item["openen"] = f"/config/automation/edit/{state.attributes['id']}"
    elif kind == "scripts":
        item["openen"] = f"/config/script/edit/{object_id}"
    elif kind == "scenes" and state and state.attributes.get("id"):
        item["openen"] = f"/config/scene/edit/{state.attributes['id']}"
    return item


def entity_usage(
    hass: HomeAssistant, entity_id: str, index: TextIndex | None = None
) -> dict[str, Any]:
    """Waar komt deze entiteit voor? Lege categorieën worden weggelaten."""
    if index is not None and entity_id in index._usage_cache:
        return copy.deepcopy(index._usage_cache[entity_id])

    used_in: dict[str, list[dict[str, Any]]] = {}
    finders = index._finders if index is not None else _finders()
    for kind, finder in finders.items():
        try:
            found = set(finder(hass, entity_id))
        except Exception:  # noqa: BLE001 - nooit de actie laten mislukken
            _LOGGER.warning("Zoeken naar %s mislukt voor %s", kind, entity_id, exc_info=True)
            found = set()
        items = [_describe(hass, kind, eid) for eid in sorted(found)]
        if index is not None and kind in ("automations", "scripts"):
            for eid in sorted(index.find(kind, entity_id) - found):
                item = _describe(hass, kind, eid)
                item["in_template"] = True
                items.append(item)
        if items:
            used_in[kind] = items
    result = {
        "entity_id": entity_id,
        "totaal": sum(len(items) for items in used_in.values()),
        "gebruikt_in": used_in,
    }
    if index is not None:
        index._usage_cache[entity_id] = copy.deepcopy(result)
    return result


def button_usage(
    hass: HomeAssistant,
    zigbee: Any,
    friendly_name: str,
    *,
    zigbee_device: dict[str, Any] | None = None,
    registry_device: Any | None = None,
    registry_lookup_complete: bool = False,
    usage_cache: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Waar wordt een fysieke knop gebruikt? (ook apparaat-triggers)."""
    if usage_cache is not None and friendly_name in usage_cache:
        return copy.deepcopy(usage_cache[friendly_name])

    from homeassistant.helpers import device_registry as dr

    if zigbee_device is None:
        zigbee_device = next(
            (
                device
                for device in (getattr(zigbee, "devices", None) or {}).values()
                if device.get("friendly_name") == friendly_name
            ),
            None,
        )
    ieee = zigbee_device.get("ieee_address") if zigbee_device else None
    device = registry_device
    if device is None and ieee and not registry_lookup_complete:
        device = dr.async_get(hass).async_get_device(
            identifiers={("mqtt", f"zigbee2mqtt_{ieee}")}
        )

    used_in: dict[str, list[dict[str, Any]]] = {}
    if device is not None:
        finders: dict[str, Any] = {}
        try:
            from homeassistant.components.automation import automations_with_device

            finders["automations"] = automations_with_device
        except ImportError:  # pragma: no cover
            pass
        try:
            from homeassistant.components.script import scripts_with_device

            finders["scripts"] = scripts_with_device
        except ImportError:  # pragma: no cover
            pass
        for kind, finder in finders.items():
            try:
                found = finder(hass, device.id)
            except Exception:  # noqa: BLE001
                _LOGGER.warning("Device usage lookup failed for %s (%s)", friendly_name, kind, exc_info=True)
                continue
            if found:
                used_in[kind] = [_describe(hass, kind, eid) for eid in sorted(found)]
    result = {
        "entity_id": friendly_name,
        "totaal": sum(len(items) for items in used_in.values()),
        "gebruikt_in": used_in,
    }
    if usage_cache is not None:
        usage_cache[friendly_name] = copy.deepcopy(result)
    return result

def logical_devices_usage(hass: HomeAssistant, entry: ConfigEntry) -> list[dict[str, Any]]:
    """Overzicht per logisch apparaat: bronnen én de logische entiteit zelf."""
    registry = er.async_get(hass)
    result: list[dict[str, Any]] = []
    for subentry_id, subentry in entry.subentries.items():
        if subentry.subentry_type != SUBENTRY_LOGICAL_DEVICE:
            continue
        data = subentry.data
        type_info = LOGICAL_TYPES.get(data.get(CONF_LOGICAL_TYPE, ""))
        logical_entity = (
            registry.async_get_entity_id(type_info["platform"], DOMAIN, subentry_id)
            if type_info
            else None
        )
        sources = []
        is_button = bool(type_info and type_info["platform"] == "event")
        for role, key in (
            ("hoofdbron", CONF_SOURCE_PRIMARY),
            ("reservebron", CONF_SOURCE_FALLBACK),
        ):
            if not data.get(key):
                continue
            if is_button:
                usage = button_usage(hass, entry.runtime_data.zigbee, data[key])
            else:
                usage = entity_usage(hass, data[key])
            sources.append({"rol": role, **usage})
        result.append(
            {
                "naam": data.get("name", subentry.title),
                "soort": type_info["label"] if type_info else data.get(CONF_LOGICAL_TYPE),
                "logische_entiteit": (
                    entity_usage(hass, logical_entity) if logical_entity else None
                ),
                "bronnen": sources,
            }
        )
    return result

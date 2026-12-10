"""Veilige detectie van mogelijke fysieke vervangers voor SDM-bronnen.

Deze module leest uitsluitend de Home Assistant entity- en device-registry.
Er worden nooit koppelingen of fysieke apparaten gewijzigd.
"""
from __future__ import annotations

from datetime import timedelta
from typing import Any

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .events import parse_event_map
from ..adapters.zigbee2mqtt.topics import build_device_topic
from ..const import (
    CONF_EVENT_MAP,
    CONF_LOGICAL_TYPE,
    CONF_SOURCE_FALLBACK,
    CONF_SOURCE_PRIMARY,
    CONF_SOURCE_SUSPENDED,
    CONF_SOURCE_SIGNATURE,
    CONF_CAPABILITY_REMOVED,
    DOMAIN,
    LOGICAL_TYPES,
    SUBENTRY_LOGICAL_DEVICE,
)


def _zigbee_registry_ids_by_ieee(
    device_registry: Any,
    indexed_devices: dict[str, list[Any]] | None = None,
) -> dict[str, set[str]]:
    """Index all Zigbee2MQTT registry matches once, preserving duplicates."""
    if indexed_devices is not None:
        return {
            ieee_address: {device.id for device in devices}
            for ieee_address, devices in indexed_devices.items()
        }

    devices_by_ieee: dict[str, set[str]] = {}
    prefix = "zigbee2mqtt_"
    for device in device_registry.devices.values():
        for domain, identifier in device.identifiers:
            if (
                domain == "mqtt"
                and isinstance(identifier, str)
                and identifier.startswith(prefix)
            ):
                ieee_address = identifier[len(prefix):]
                if ieee_address:
                    devices_by_ieee.setdefault(ieee_address, set()).add(device.id)
    return devices_by_ieee


def _zigbee_device_ids(
    device_registry: Any,
    ieee_address: str | None,
    devices_by_ieee: dict[str, set[str]] | None = None,
) -> set[str]:
    """Return all registry IDs for an IEEE address; never guess on duplicates."""
    if not ieee_address:
        return set()
    if devices_by_ieee is not None:
        return devices_by_ieee.get(ieee_address, set())
    devices = device_registry.async_get_devices(
        identifiers={("mqtt", f"zigbee2mqtt_{ieee_address}")}
    )
    return {device.id for device in devices}


def _available_state(hass: HomeAssistant, entity_id: str, state=None):
    if state is None:
        state = hass.states.get(entity_id)
    if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
        return None
    return state


def _source_needs_replacement(
    hass: HomeAssistant, entity_id: str, state=None
) -> bool:
    """Een ontbrekende bron is direct verdacht; unavailable krijgt vijf minuten respijt."""
    if state is None:
        state = hass.states.get(entity_id)
    if state is None:
        return True
    if state.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN):
        return False
    return dt_util.utcnow() - state.last_changed >= timedelta(minutes=5)


def _registry_get_cached(
    registry: Any,
    key: str,
    cache: dict[str, Any] | None,
) -> Any:
    """Cache registry hits and misses for the duration of one detection scan."""
    if cache is None:
        return registry.async_get(key)
    if key not in cache:
        cache[key] = registry.async_get(key)
    return cache[key]


def _device_signature(
    hass: HomeAssistant,
    entity: Any,
    device_cache: dict[str, Any] | None = None,
    device_registry: Any | None = None,
) -> tuple[str, str] | None:
    """Gebruik fabrikant + model als sterke hardware-identificatie."""
    if entity.device_id is None:
        return None
    registry = device_registry if device_registry is not None else dr.async_get(hass)
    device = _registry_get_cached(registry, entity.device_id, device_cache)
    if device is None or not device.manufacturer or not device.model:
        return None
    return (device.manufacturer.strip().casefold(), device.model.strip().casefold())


def _source_signature(
    hass: HomeAssistant,
    entity_id: str,
    state=None,
    device_cache: dict[str, Any] | None = None,
    *,
    entity_registry: Any | None = None,
    device_registry: Any | None = None,
    entity_cache: dict[str, Any] | None = None,
) -> dict[str, Any]:
    registry = entity_registry if entity_registry is not None else er.async_get(hass)
    registered = _registry_get_cached(registry, entity_id, entity_cache)
    if state is None:
        state = hass.states.get(entity_id)
    if registered is None:
        return {}
    device_class = (
        (state.attributes.get("device_class") if state else None)
        or registered.original_device_class
        or registered.device_class
    )
    unit = state.attributes.get("unit_of_measurement") if state else None
    return {
        "domain": entity_id.split(".", 1)[0],
        "device_class": device_class,
        "unit": unit,
        "device": _device_signature(
            hass, registered, device_cache, device_registry
        ),
        "device_id": registered.device_id,
    }


def _compatible(
    source: dict[str, Any],
    candidate: dict[str, Any],
    allowed_domains: list[str],
) -> tuple[bool, str | None]:
    """Accepteer alleen een sterke overeenkomst; naam alleen telt nooit."""
    if candidate["domain"] not in allowed_domains:
        return False, None

    source_class = source.get("device_class")
    candidate_class = candidate.get("device_class")
    source_unit = source.get("unit")
    candidate_unit = candidate.get("unit")

    # Hardware-identiteit mag nooit tegenstrijdige entiteitssemantiek overrulen.
    # Een apparaatmodel kan bijvoorbeeld zowel temperatuur als vochtigheid
    # aanbieden; alleen de juiste klasse en bekende eenheid zijn uitwisselbaar.
    # Bekende semantiek moet aan beide kanten aanwezig en gelijk zijn.
    # Een gelijke fabrikant/modelcombinatie mag ontbrekende metadata niet
    # invullen: één fysiek model kan meerdere soorten sensorentiteiten hebben.
    if (source_class is not None or candidate_class is not None) and (
        source_class != candidate_class
    ):
        return False, None
    if (source_unit is not None or candidate_unit is not None) and (
        source_unit != candidate_unit
    ):
        return False, None

    if source.get("device") and candidate.get("device") == source["device"]:
        return True, "zelfde fabrikant en model"
    if (
        source_class
        and candidate_class == source_class
        and (
            (source_unit and candidate_unit == source_unit)
            or (
                source_unit is None
                and candidate_unit is None
                and source.get("domain") == "binary_sensor"
            )
        )
    ):
        return True, "zelfde apparaattype"
    return False, None





def _index_zigbee_actions(
    devices: list[dict[str, Any]],
) -> tuple[dict[str, dict[str, Any]], dict[str, set[str]]]:
    """Maak één scan-lokale index van Zigbee-apparaten en hun ruwe acties."""
    devices_by_name: dict[str, dict[str, Any]] = {}
    action_index: dict[str, set[str]] = {}
    for device in devices:
        name = device["friendly_name"]
        devices_by_name[name] = device
        for action in set(device.get("actions", [])):
            action_index.setdefault(action, set()).add(name)
    return devices_by_name, action_index


def _matching_zigbee_device_names(
    required_actions: set[str],
    event_mapping: dict[str, str],
    action_index: dict[str, set[str]],
) -> set[str]:
    """Vind apparaten waarvan alle acties na event-mapping vereist zijn."""
    matching: set[str] | None = None
    inverse_mapping: dict[str, set[str]] = {}
    for raw_action, mapped_action in event_mapping.items():
        inverse_mapping.setdefault(mapped_action, set()).add(raw_action)

    for required_action in required_actions:
        raw_actions = set(inverse_mapping.get(required_action, set()))
        if event_mapping.get(required_action, required_action) == required_action:
            raw_actions.add(required_action)
        action_matches: set[str] = set()
        for raw_action in raw_actions:
            action_matches.update(action_index.get(raw_action, set()))
        if not action_matches:
            return set()
        matching = (
            action_matches if matching is None else matching & action_matches
        )
        if not matching:
            return set()
    return matching or set()


def find_replacement_candidates(
    hass: HomeAssistant,
    entry: Any,
    ignored_device_ids: set[str] | None = None,
    *,
    zigbee_registry_devices_by_ieee: dict[str, list[Any]] | None = None,
) -> list[dict[str, Any]]:
    """Zoek mogelijke vervangers voor ontbrekende/onbeschikbare bronnen.

    Werkt op de entity registry van Home Assistant en is daardoor niet
    gebonden aan Zigbee2MQTT, Modbus, wifi of een andere specifieke integratie.
    """
    entity_registry = er.async_get(hass)
    device_registry = dr.async_get(hass)
    ignored_device_ids = ignored_device_ids or set()

    configured: set[str] = set()
    for subentry in entry.subentries.values():
        if subentry.subentry_type != SUBENTRY_LOGICAL_DEVICE or subentry.data.get(CONF_CAPABILITY_REMOVED):
            continue
        configured.update(
            value
            for value in (
                subentry.data.get(CONF_SOURCE_PRIMARY),
                # Keep a legacy secondary-button source reserved, but never
                # treat a normal entity's legacy fallback as an active source.
                subentry.data.get(CONF_SOURCE_FALLBACK)
                if subentry.data.get(CONF_LOGICAL_TYPE) == "button"
                else None,
            )
            if value
        )

    proposals: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()

    # Maak één consistente, lokale momentopname. Meerdere ontbrekende bronnen
    # delen dezelfde entity-state en device-metadata tijdens deze detectieronde.
    state_cache: dict[str, Any] = {}
    entity_cache: dict[str, Any] = {}
    device_cache: dict[str, Any] = {}

    def get_state(entity_id: str):
        if entity_id not in state_cache:
            state_cache[entity_id] = hass.states.get(entity_id)
        return state_cache[entity_id]

    # Bepaal vooraf welke domeinen werkelijk nodig zijn. Zo hoeft een
    # temperatuurscan bijvoorbeeld geen states/devices van switches te lezen.
    replacement_status: dict[tuple[str, str], bool] = {}
    required_candidate_domains: set[str] = set()
    for subentry_id, subentry in entry.subentries.items():
        if subentry.subentry_type != SUBENTRY_LOGICAL_DEVICE:
            continue
        type_key = subentry.data.get(CONF_LOGICAL_TYPE)
        type_info = LOGICAL_TYPES.get(type_key)
        if type_info is None or type_key == "button":
            continue
        for role, key in (("primary", CONF_SOURCE_PRIMARY),):
            source_id = subentry.data.get(key)
            if not source_id:
                continue
            source_entry = _registry_get_cached(
                entity_registry, source_id, entity_cache
            )
            if source_entry and source_entry.device_id in ignored_device_ids:
                replacement_status[(subentry_id, role)] = False
                continue
            source_state = get_state(source_id)
            suspended = bool(subentry.data.get(CONF_SOURCE_SUSPENDED))
            needs_replacement = suspended or _source_needs_replacement(
                hass, source_id, source_state
            )
            replacement_status[(subentry_id, role)] = needs_replacement
            if needs_replacement:
                required_candidate_domains.update(type_info["domains"])

    zigbee_devices_by_name: dict[str, dict[str, Any]] | None = None
    zigbee_action_index: dict[str, set[str]] | None = None
    zigbee_registry_index: dict[str, set[str]] | None = None

    def get_zigbee_registry_index() -> dict[str, set[str]]:
        nonlocal zigbee_registry_index
        if zigbee_registry_index is None:
            zigbee_registry_index = _zigbee_registry_ids_by_ieee(
                device_registry, zigbee_registry_devices_by_ieee
            )
        return zigbee_registry_index

    candidate_indexes: dict[str, dict[str, dict[Any, list[dict[str, Any]]]]] | None = None

    def get_candidate_indexes() -> dict[str, dict[str, dict[Any, list[dict[str, Any]]]]]:
        nonlocal candidate_indexes
        if candidate_indexes is not None:
            return candidate_indexes

        indexes: dict[str, dict[str, dict[Any, list[dict[str, Any]]]]] = {}
        for candidate_entry in entity_registry.entities.values():
            candidate_id = candidate_entry.entity_id
            if (
                candidate_id in configured
                or candidate_entry.platform == DOMAIN
                or candidate_entry.disabled_by is not None
            ):
                continue
            domain = candidate_id.split(".", 1)[0]
            if domain not in required_candidate_domains:
                continue
            state = get_state(candidate_id)
            if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
                continue
            device = None
            if candidate_entry.device_id is not None:
                if candidate_entry.device_id not in device_cache:
                    device_cache[candidate_entry.device_id] = device_registry.async_get(
                        candidate_entry.device_id
                    )
                device = device_cache[candidate_entry.device_id]
            if device and device.id in ignored_device_ids:
                continue
            device_signature = (
                (
                    device.manufacturer.strip().casefold(),
                    device.model.strip().casefold(),
                )
                if device and device.manufacturer and device.model
                else None
            )
            device_class = (
                state.attributes.get("device_class")
                or candidate_entry.original_device_class
                or candidate_entry.device_class
            )
            indexes.setdefault(
                domain, {"device": {}, "class_unit": {}}
            )
            record = {
                "entry": candidate_entry,
                "state": state,
                "device_info": device,
                "signature": {
                    "domain": domain,
                    "device_class": device_class,
                    "unit": state.attributes.get("unit_of_measurement"),
                    "device": device_signature,
                },
            }
            if device_signature:
                indexes[domain]["device"].setdefault(
                    device_signature, []
                ).append(record)
            if device_class:
                unit = state.attributes.get("unit_of_measurement")
                if unit or domain == "binary_sensor":
                    indexes[domain]["class_unit"].setdefault(
                        (device_class, unit), []
                    ).append(record)
        candidate_indexes = indexes
        return candidate_indexes

    for subentry_id, subentry in entry.subentries.items():
        if subentry.subentry_type != SUBENTRY_LOGICAL_DEVICE:
            continue
        type_key = subentry.data.get(CONF_LOGICAL_TYPE)
        type_info = LOGICAL_TYPES.get(type_key)
        if type_info is None:
            continue

        if type_key == "button":
            zigbee = getattr(getattr(entry, "runtime_data", None), "zigbee", None)
            if (
                zigbee is None
                or not zigbee.mqtt_available
                or not zigbee.devices_received
                or zigbee.inventory_refresh_required
                or zigbee.bridge_state == "offline"
            ):
                # Vervangingsvoorstellen vereisen een actuele Zigbee-inventaris.
                # De laatst bekende apparatenlijst is na een disconnect verouderd.
                continue
            required_actions = set(subentry.data.get("event_types", []))
            event_mapping, _ = parse_event_map(subentry.data.get(CONF_EVENT_MAP))
            if not required_actions:
                continue
            if zigbee_devices_by_name is None or zigbee_action_index is None:
                safe_devices = []
                for device in zigbee.real_devices:
                    try:
                        build_device_topic(
                            zigbee.base_topic, device.get("friendly_name")
                        )
                    except ValueError:
                        continue
                    safe_devices.append(device)
                (
                    zigbee_devices_by_name,
                    zigbee_action_index,
                ) = _index_zigbee_actions(safe_devices)
            matching_names = _matching_zigbee_device_names(
                required_actions, event_mapping, zigbee_action_index
            )
            for role, key in (
                ("primary", CONF_SOURCE_PRIMARY),
                ("fallback", CONF_SOURCE_FALLBACK),
            ):
                source_name = subentry.data.get(key)
                if not source_name:
                    continue
                paired_key = (
                    CONF_SOURCE_FALLBACK
                    if role == "primary"
                    else CONF_SOURCE_PRIMARY
                )
                paired_name = subentry.data.get(paired_key)
                paired_device = zigbee_devices_by_name.get(paired_name)
                paired_ieee = (
                    paired_device.get("ieee_address") if paired_device else None
                )
                source_device = zigbee_devices_by_name.get(source_name)
                if source_device is not None:
                    if _zigbee_device_ids(
                        device_registry,
                        source_device.get("ieee_address"),
                        get_zigbee_registry_index(),
                    ).intersection(ignored_device_ids):
                        continue
                    if zigbee.availability.get(source_name) != "offline":
                        continue
                    unavailable_since = zigbee.availability_last_changed.get(source_name)
                    if (
                        unavailable_since is None
                        or dt_util.utcnow() - unavailable_since < timedelta(minutes=5)
                    ):
                        continue
                candidates = []
                for name in sorted(matching_names):
                    if name == source_name or name in configured:
                        continue
                    device = zigbee_devices_by_name[name]
                    if _zigbee_device_ids(
                        device_registry,
                        device.get("ieee_address"),
                        get_zigbee_registry_index(),
                    ).intersection(ignored_device_ids):
                        continue
                    if zigbee.availability.get(name) == "offline":
                        continue
                    if (
                        paired_ieee
                        and device.get("ieee_address") == paired_ieee
                    ):
                        continue
                    shared = sorted(required_actions)
                    candidates.append({
                        "entity_id": name,
                        "name": name,
                        "state": zigbee.availability.get(name, "onbekend"),
                        "reason": "gedeelde knopacties: " + ", ".join(shared),
                        "integration": "zigbee2mqtt",
                        "manufacturer": device.get("vendor"),
                        "model": device.get("model"),
                    })
                if candidates:
                    proposals.append({
                        "logical_id": subentry_id,
                        "logical_name": subentry.data.get("name", subentry.title),
                        "logical_type": type_key,
                        "source_role": role,
                        "source_entity": source_name,
                        "candidates": sorted(candidates, key=lambda item: item["entity_id"]),
                    })
            continue

        allowed_domains = type_info["domains"]
        # Non-button logical devices have exactly one active physical source.
        # Legacy source_fallback values are intentionally ignored.
        for role, key in (("primary", CONF_SOURCE_PRIMARY),):
            source_id = subentry.data.get(key)
            if not source_id:
                continue
            source_state = get_state(source_id)
            if not replacement_status.get((subentry_id, role), False):
                continue

            if subentry.data.get(CONF_SOURCE_SUSPENDED):
                source = dict(subentry.data.get(CONF_SOURCE_SIGNATURE) or {})
                if isinstance(source.get("device"), list):
                    source["device"] = tuple(source["device"])
            else:
                source = _source_signature(
                    hass,
                    source_id,
                    source_state,
                    device_cache,
                    entity_registry=entity_registry,
                    device_registry=device_registry,
                    entity_cache=entity_cache,
                )
                stored_signature = dict(subentry.data.get(CONF_SOURCE_SIGNATURE) or {})
                if isinstance(stored_signature.get("device"), list):
                    stored_signature["device"] = tuple(stored_signature["device"])
                for key, value in stored_signature.items():
                    if source.get(key) is None:
                        source[key] = value
            if source.get("device_id") in ignored_device_ids:
                continue
            # Voor een vaste sensorklasse is de logische definitie leidend,
            # ook wanneer de oude entity registry-invoer verdwenen is.
            if type_info.get("device_class"):
                source["device_class"] = type_info["device_class"]
            if type_info.get("default_unit"):
                source["unit"] = type_info["default_unit"]

            matches: list[dict[str, Any]] = []
            candidate_indexes_for_scan = get_candidate_indexes()
            for domain in allowed_domains:
                domain_indexes = candidate_indexes_for_scan.get(domain)
                if domain_indexes is None:
                    continue
                matching_records: dict[str, dict[str, Any]] = {}
                if source.get("device"):
                    for record in domain_indexes["device"].get(
                        source["device"], ()
                    ):
                        matching_records[record["entry"].entity_id] = record
                source_class = source.get("device_class")
                source_unit = source.get("unit")
                if source_class and (
                    source_unit or domain == "binary_sensor"
                ):
                    for record in domain_indexes["class_unit"].get(
                        (source_class, source_unit), ()
                    ):
                        matching_records[record["entry"].entity_id] = record

                for record in matching_records.values():
                    candidate_entry = record["entry"]
                    candidate_id = candidate_entry.entity_id
                    if (
                        candidate_id == source_id
                        or (
                            source.get("device_id") is not None
                            and candidate_entry.device_id == source["device_id"]
                        )
                    ):
                        continue
                    state = record["state"]
                    compatible, reason = _compatible(
                        source, record["signature"], allowed_domains
                    )
                    if not compatible:
                        continue
                    device = record["device_info"]
                    matches.append(
                        {
                            "entity_id": candidate_id,
                            "name": state.name,
                            "state": state.state,
                            "reason": reason,
                            "integration": candidate_entry.platform,
                            "manufacturer": device.manufacturer if device else None,
                            "model": device.model if device else None,
                        }
                    )

            if not matches:
                continue
            # Een voorstel is uniek per logische bron en wordt niet automatisch
            # gekozen, ook niet wanneer er slechts één kandidaat is.
            marker = (subentry_id, source_id)
            if marker in seen:
                continue
            seen.add(marker)
            proposals.append(
                {
                    "logical_id": subentry_id,
                    "logical_name": subentry.data.get("name", subentry.title),
                    "logical_type": type_key,
                    "source_role": role,
                    "source_entity": source_id,
                    "candidates": sorted(
                        matches, key=lambda item: item["entity_id"]
                    ),
                }
            )

    return proposals

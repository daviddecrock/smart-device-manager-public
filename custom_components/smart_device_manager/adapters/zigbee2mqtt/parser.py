"""Zigbee2MQTT-berichten omzetten naar ons eigen, uniforme formaat.

Dit bestand bevat bewust geen Home Assistant-code, zodat het los getest kan worden.
"""

from __future__ import annotations

import re
from typing import Any

from ...core.capability_manager import CORE_CAPABILITIES, classify_kind

# Specifieke Zigbee2MQTT-types met eigen sub-eigenschappen ("features").
SPECIFIC_TYPES = {"light", "switch", "cover", "climate", "fan", "lock"}

# Eigenschappen die we helemaal negeren.
IGNORED_PROPERTIES = {
    "linkquality",
    "update",
    "update_available",
    "last_seen",
    "effect",
    "identify",
    "state",
}

# Zigbee2MQTT-naam -> onze genormaliseerde capability.
CAPABILITY_ALIASES = {
    "occupancy": "motion",
    "presence": "motion",
    "motion": "motion",
    "illuminance_lux": "illuminance",
    "water_leak": "leak",
    "color_xy": "color",
    "color_hs": "color",
    "color": "color",
    "position": "cover_position",
    "tilt": "cover_tilt",
    "ac_frequency": "frequency",
}

# Tweekanaals- of meerfasige meters: power_a, energy_b, current_ab, ...
_SUFFIX_RE = re.compile(
    r"^(power|energy|current|voltage|power_factor|energy_produced|energy_flow)"
    r"_(a|b|c|ab|l1|l2|l3)$"
)
# Meervoudige schakelaars: state_l1, state_l2, ...
_GANG_RE = re.compile(r"^state_l\d+$")


def _normalize(name: str) -> str:
    match = _SUFFIX_RE.match(name)
    if match:
        return match.group(1)
    if _GANG_RE.match(name):
        return "switch"
    return CAPABILITY_ALIASES.get(name, name)


def _collect(
    exposes: list[dict[str, Any]],
    caps: set[str],
    settings: set[str],
    gangs: set[str],
) -> None:
    for item in exposes or []:
        if not isinstance(item, dict):
            continue
        expose_type = item.get("type")
        if isinstance(expose_type, str) and expose_type in SPECIFIC_TYPES:
            caps.add(expose_type)
        features = item.get("features")
        if not isinstance(features, list):
            features = []
        prop = item.get("property")
        name = item.get("name")
        # Samengestelde eigenschap (bv. kleur): als één mogelijkheid tellen.
        for key in (name, prop):
            if features and isinstance(key, str) and key in CAPABILITY_ALIASES:
                caps.add(CAPABILITY_ALIASES[key])
                break
        else:
            if features:
                _collect(features, caps, settings, gangs)
                continue
            key = prop if isinstance(prop, str) and prop else (
                name if isinstance(name, str) else None
            )
            if not key or key in IGNORED_PROPERTIES:
                continue
            if _GANG_RE.match(key):
                gangs.add(key)
            normalized = _normalize(key)
            if normalized in CORE_CAPABILITIES:
                caps.add(normalized)
            else:
                settings.add(key)
            continue
        # (voor samengestelde eigenschappen is alles hierboven afgehandeld)


def analyse_exposes(
    exposes: list[dict[str, Any]] | None,
) -> tuple[list[str], list[str], int]:
    """Geef (mogelijkheden, instellingen, aantal kanalen) terug."""
    caps: set[str] = set()
    settings: set[str] = set()
    gangs: set[str] = set()
    _collect(exposes or [], caps, settings, gangs)
    caps &= CORE_CAPABILITIES
    channels = len(gangs) if gangs else (1 if "switch" in caps else 0)
    return sorted(caps), sorted(settings - CORE_CAPABILITIES), channels


def actions_from_exposes(exposes: list[dict[str, Any]] | None) -> list[str]:
    """Mogelijke acties van een knop (de waarden van de 'action'-expose)."""
    if not isinstance(exposes, list):
        return []
    for item in exposes:
        if not isinstance(item, dict):
            continue
        values = item.get("values")
        if item.get("property") == "action" and isinstance(values, list):
            return [str(value) for value in values]
        nested = actions_from_exposes(item.get("features"))
        if nested:
            return nested
    return []


def parse_device(raw: dict[str, Any]) -> dict[str, Any]:
    """Zet één item uit zigbee2mqtt/bridge/devices om naar ons formaat."""
    definition = raw.get("definition")
    if not isinstance(definition, dict):
        definition = {}
    capabilities, settings, channels = analyse_exposes(definition.get("exposes"))
    return {
        "ieee_address": raw.get("ieee_address"),
        "friendly_name": raw.get("friendly_name"),
        "type": raw.get("type"),  # Coordinator / Router / EndDevice
        "vendor": definition.get("vendor") or raw.get("manufacturer"),
        "model": definition.get("model") or raw.get("model_id"),
        "description": definition.get("description"),
        "power_source": raw.get("power_source"),
        "supported": bool(raw.get("supported", bool(definition))),
        "disabled": bool(raw.get("disabled", False)),
        "interview_state": raw.get("interview_state"),
        "kind": classify_kind(capabilities),
        "capabilities": capabilities,
        "channels": channels,
        "actions": actions_from_exposes(definition.get("exposes")),
        "settings": settings,
    }


def parse_devices(payload: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Zet de volledige apparatenlijst om, met het ieee-adres als sleutel."""
    result: dict[str, dict[str, Any]] = {}
    for raw in payload:
        if not isinstance(raw, dict):
            continue
        ieee_address = raw.get("ieee_address")
        friendly_name = raw.get("friendly_name")
        if (
            not isinstance(ieee_address, str)
            or not ieee_address
            or not isinstance(friendly_name, str)
            or not friendly_name
        ):
            continue
        try:
            device = parse_device(raw)
        except (AttributeError, TypeError, ValueError, RecursionError):
            # Eén beschadigd bridge-record mag de volledige inventaris niet blokkeren.
            continue
        result[ieee_address] = device
    return result


def parse_state(payload: Any) -> str | None:
    """Bridge- of apparaatstatus: 'online'/'offline', als tekst of als JSON."""
    if isinstance(payload, dict):
        value = payload.get("state")
        if not isinstance(value, str):
            return None
        return value.strip().lower() or None
    if isinstance(payload, str):
        return payload.strip().lower() or None
    return None

"""Capability Engine: eenduidige mogelijkheden en apparaatsoorten.

Dit bestand bevat bewust geen Home Assistant-code, zodat het los getest kan worden.
Alle adapters (Zigbee2MQTT, Home Assistant-entiteiten, later andere) gebruiken
dezelfde namen, zodat een 'temperature' altijd dezelfde betekenis heeft.
"""

from __future__ import annotations

# Mogelijkheden die we als echte functie beschouwen.
CORE_CAPABILITIES: frozenset[str] = frozenset(
    {
        # meten
        "temperature", "humidity", "pressure", "illuminance", "soil_moisture",
        "co2", "distance", "voltage", "current", "power", "energy",
        "power_factor", "frequency", "energy_produced", "energy_flow",
        "battery", "battery_state", "sensor", "binary_sensor",
        # detecteren
        "motion", "contact", "smoke", "leak", "tamper", "garage_door_contact",
        # bedienen
        "light", "switch", "cover", "climate", "fan", "lock",
        "brightness", "color_temp", "color", "cover_position", "cover_tilt",
        "cover_speed", "light_effect", "light_transition", "light_flash",
        "climate_target_temperature", "climate_target_temperature_range",
        "climate_target_humidity", "climate_fan_mode", "climate_preset_mode",
        "climate_swing_mode", "climate_swing_horizontal_mode",
        "climate_turn_on", "climate_turn_off", "fan_speed", "fan_oscillate",
        "fan_direction", "fan_preset_mode", "lock_open",
        # invoer
        "action",
    }
)

# Hoe we naar een apparaatsoort kijken. De volgorde bepaalt de prioriteit.
KIND_RULES: tuple[tuple[str, str], ...] = (
    ("cover", "cover"),
    ("light", "light"),
    ("climate", "climate"),
    ("lock", "lock"),
    ("fan", "fan"),
    ("garage_door_contact", "garage_door"),
    ("smoke", "smoke_detector"),
    ("leak", "leak_sensor"),
    ("contact", "contact_sensor"),
    ("motion", "motion_sensor"),
)

KIND_LABELS_NL: dict[str, str] = {
    "cover": "rolluik",
    "light": "lamp",
    "climate": "klimaat",
    "lock": "slot",
    "fan": "ventilator",
    "garage_door": "garagepoort",
    "smoke_detector": "rookmelder",
    "leak_sensor": "lekdetector",
    "contact_sensor": "deur-/raamcontact",
    "motion_sensor": "bewegingsmelder",
    "button": "knop",
    "smart_plug": "slimme stekker (met meting)",
    "switch": "schakelaar",
    "energy_meter": "energiemeter",
    "plant_sensor": "plantensensor",
    "climate_sensor": "thermometer",
    "other": "overig",
}


def classify_kind(capabilities: list[str] | set[str]) -> str:
    """Bepaal de apparaatsoort op basis van wat het apparaat kan."""
    caps = set(capabilities)
    for capability, kind in KIND_RULES:
        if capability in caps:
            return kind
    if "switch" in caps:
        return "smart_plug" if caps & {"power", "energy"} else "switch"
    if caps & {"power", "energy"}:
        return "energy_meter"
    if "action" in caps:
        return "button"
    if "soil_moisture" in caps:
        return "plant_sensor"
    if caps & {"temperature", "humidity"}:
        return "climate_sensor"
    return "other"


# ---------- Home Assistant-entiteiten ----------
_DIRECT_DOMAINS = frozenset({"light", "switch", "cover", "climate", "lock", "fan"})

_BINARY_CLASSES = {
    "motion": "motion",
    "occupancy": "motion",
    "presence": "motion",
    "door": "contact",
    "window": "contact",
    "opening": "contact",
    "garage_door": "contact",
    "smoke": "smoke",
    "moisture": "leak",
    "tamper": "tamper",
}

_SENSOR_CLASSES = {
    "temperature": "temperature",
    "humidity": "humidity",
    "pressure": "pressure",
    "illuminance": "illuminance",
    "power": "power",
    "energy": "energy",
    "voltage": "voltage",
    "current": "current",
    "power_factor": "power_factor",
    "frequency": "frequency",
    "battery": "battery",
    "carbon_dioxide": "co2",
    "moisture": "soil_moisture",
    "distance": "distance",
}

_UNIT_FALLBACK = {
    "W": "power",
    "kW": "power",
    "kWh": "energy",
    "Wh": "energy",
    "V": "voltage",
    "A": "current",
    "°C": "temperature",
}


def classify_entity(
    domain: str, device_class: str | None, unit: str | None
) -> str | None:
    """Geef de mogelijkheid van een Home Assistant-entiteit, of None."""
    if domain in _DIRECT_DOMAINS:
        return domain
    if domain == "binary_sensor":
        return _BINARY_CLASSES.get(device_class or "") or "binary_sensor"
    if domain == "sensor":
        if device_class and device_class in _SENSOR_CLASSES:
            return _SENSOR_CLASSES[device_class]
        return _UNIT_FALLBACK.get(unit or "") or "sensor"
    return None

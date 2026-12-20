"""Constanten voor Smart Device Manager."""

from __future__ import annotations

DOMAIN = "smart_device_manager"
NAME = "Smart Device Manager"
VERSION = "0.14.0"

# Bump together with the frontend constant when WebSocket payload/command
# contracts change incompatibly. Older in-memory Python handlers omit this.
WS_API_CONTRACT_VERSION = 1

STORAGE_KEY = f"{DOMAIN}.storage"
STORAGE_VERSION = 1

CONF_BASE_TOPIC = "base_topic"
DEFAULT_BASE_TOPIC = "zigbee2mqtt"

# Standaardinhoud van onze eigen opslag (voor latere versies).
DEFAULT_STORAGE_DATA: dict = {
    "logical_devices": {},
    "bindings": {},
    # Per fysiek Zigbee-apparaat; blijft bewaard tot de gebruiker het herstelt.
    "ignored_devices": {},
    # UI-gemaakte Home Assistant-groepen die de gebruiker bewust uitsluit
    # van SDM-groepsmigratie; records blijven bewaard tot herinschakeling.
    "excluded_groups": {},
    # Handmatig overgeslagen legacy- en niet-gekoppelde YAML-verwijzingen.
    "manual_reference_ignores": {},
    "capability_reconciliation": {
        "schema_version": 1,
        "snapshots": {},
        "pending": {},
    },
    # Herstelgegevens staan bewust los van de apparaatconfiguratie. Zo kan
    # SDM migraties terugdraaien zonder logische apparaten te overschrijven.
    "migration_recovery": {
        "schema_version": 1,
        "transactions": {},
        "backups": {},
    },
    # Begrensd auditlogboek met uitsluitend expliciete SDM-gebeurtenissen.
    "logbook": {"schema_version": 1, "events": [], "active_issues": [], "yaml_proposal_fingerprint": None},
}


# ---------- logische apparaten (config subentries) ----------
SUBENTRY_LOGICAL_DEVICE = "logical_device"

CONF_LOGICAL_TYPE = "type"
# Stable parent identity shared by multiple capability subentries.
CONF_LOGICAL_DEVICE_PARENT_ID = "logical_device_parent_id"
# Origin parent for an isolated partial-migration device partition.
CONF_LOGICAL_DEVICE_ORIGIN_ID = "logical_device_origin_id"
CONF_LOGICAL_DEVICE_ORIGIN_SOURCE_ID = "logical_device_origin_source_id"
CONF_PARTIAL_MIGRATION_DEVICE = "partial_migration_device"
CONF_SOURCE_PRIMARY = "source_primary"
CONF_HIDE_SOURCE_ENTITY = "hide_source_entity"
# Entity ID that SDM itself hid in the Home Assistant entity registry.
CONF_SOURCE_ENTITY_HIDDEN_ID = "source_entity_hidden_by_sdm"
CONF_CREATE_ENERGY_HISTORY = "create_energy_history"
CONF_ENERGY_HISTORY_SOURCES = "energy_history_sources"
# Preserved capability: do not route commands to the previous physical source.
CONF_SOURCE_SUSPENDED = "source_suspended"
# Deleted root capability remains as a hidden stable parent anchor for siblings.
CONF_CAPABILITY_REMOVED = "capability_removed"
CONF_SOURCE_SIGNATURE = "source_signature"
# Per-capability, persistent history of confirmed physical-source replacements.
CONF_SOURCE_REPLACEMENT_HISTORY = "source_replacement_history"
CONF_SOURCE_FALLBACK = "source_fallback"
CONF_EVENT_MAP = "event_map"
CONF_EVENT_TYPES = "event_types"

# type -> weergavenaam, platform, toegelaten bronnen, device class, extra knopbron toegestaan
LOGICAL_TYPES: dict[str, dict] = {
    "switch": {
        "label": "Schakelaar (aan/uit)",
        "platform": "switch",
        "domains": ["switch", "light"],
        "device_class": None,
        "fallback": False,
        "default_unit": None,
    },
    "light": {
        "label": "Lamp (helderheid en kleur)",
        "platform": "light",
        "domains": ["light"],
        "device_class": None,
        "fallback": False,
        "default_unit": None,
    },
    "cover": {
        "label": "Rolluik / cover (met positie)",
        "platform": "cover",
        "domains": ["cover"],
        "device_class": None,
        "fallback": False,
        "default_unit": None,
    },
    "button": {
        "label": "Knop (Zigbee-acties zoals enkel, dubbel, lang)",
        "platform": "event",
        "domains": [],
        "device_class": None,
        "fallback": True,
        "default_unit": None,
    },
    "climate": {
        "label": "Klimaat (thermostaat / airco)",
        "platform": "climate",
        "domains": ["climate"],
        "device_class": None,
        "fallback": False,
        "default_unit": None,
    },
    "fan": {
        "label": "Ventilator",
        "platform": "fan",
        "domains": ["fan"],
        "device_class": None,
        "fallback": False,
        "default_unit": None,
    },
    "lock": {
        "label": "Slot",
        "platform": "lock",
        "domains": ["lock"],
        "device_class": None,
        "fallback": False,
        "default_unit": None,
    },
    "binary_sensor": {
        "label": "Aan/uit-sensor (beweging, contact, rook, lek, ...)",
        "platform": "binary_sensor",
        "domains": ["binary_sensor"],
        "device_class": None,
        "fallback": False,
        "default_unit": None,
    },
    "sensor": {
        "label": "Sensor (willekeurig type)",
        "platform": "sensor",
        "domains": ["sensor"],
        "device_class": None,
        "fallback": False,
        "default_unit": None,
    },
    "temperature": {
        "label": "Temperatuur",
        "platform": "sensor",
        "domains": ["sensor"],
        "device_class": "temperature",
        "fallback": False,
        "default_unit": "°C",
    },
    "humidity": {
        "label": "Luchtvochtigheid",
        "platform": "sensor",
        "domains": ["sensor"],
        "device_class": "humidity",
        "fallback": False,
        "default_unit": "%",
    },
    "power": {
        "label": "Vermogen",
        "platform": "sensor",
        "domains": ["sensor"],
        "device_class": "power",
        "fallback": False,
        "default_unit": "W",
    },
    # Energietellers gebruiken één expliciet gekozen bron om sprongen te voorkomen.
    "energy": {
        "label": "Energie (teller)",
        "platform": "sensor",
        "domains": ["sensor"],
        "device_class": "energy",
        "fallback": False,
        "default_unit": "kWh",
    },
}


# Kenmerken van tellers die relevant zijn voor sensorclassificatie.
COUNTER_STATE_CLASSES = ("total", "total_increasing")
COUNTER_DEVICE_CLASSES = ("energy", "gas", "water")

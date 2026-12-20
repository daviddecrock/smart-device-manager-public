from datetime import timedelta

from homeassistant.config_entries import ConfigSubentryData
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant.common import MockConfigEntry

from custom_components.smart_device_manager.const import DOMAIN
from custom_components.smart_device_manager.core import replacement_detection
from custom_components.smart_device_manager.core.replacement_detection import (
    find_replacement_candidates,
)


def _sub(name, type_, primary, fallback=None):
    data = {"name": name, "type": type_, "source_primary": primary}
    if fallback:
        data["source_fallback"] = fallback
    return ConfigSubentryData(
        data=data, subentry_type="logical_device", title=name, unique_id=None
    )


async def _setup(hass: HomeAssistant, subentries):
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Smart Device Manager",
        data={},
        subentries_data=subentries,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry

def _age_unavailable(monkeypatch, hass, entity_id):
    state = hass.states.get(entity_id)
    assert state is not None
    future = state.last_changed + timedelta(minutes=6)
    monkeypatch.setattr(dt_util, "utcnow", lambda: future)


def _register_entity(hass, domain, platform, unique_id, object_id, device_id=None):
    return er.async_get(hass).async_get_or_create(
        domain,
        platform,
        unique_id,
        suggested_object_id=object_id,
        device_id=device_id,
    )


async def test_temperature_replacement_matches_class_and_unit(hass: HomeAssistant, monkeypatch):
    old = _register_entity(hass, "sensor", "modbus", "old_temp", "old_temp")
    candidate = _register_entity(hass, "sensor", "mqtt", "new_temp", "new_temp")
    hass.states.async_set(
        old.entity_id,
        "unavailable",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )
    _age_unavailable(monkeypatch, hass, old.entity_id)
    hass.states.async_set(
        candidate.entity_id,
        "21.5",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )
    entry = await _setup(hass, [_sub("Living temperatuur", "temperature", old.entity_id)])

    proposals = find_replacement_candidates(hass, entry)

    assert len(proposals) == 1
    assert proposals[0]["source_entity"] == old.entity_id
    assert proposals[0]["candidates"] == [
        {
            "entity_id": candidate.entity_id,
            "name": hass.states.get(candidate.entity_id).name,
            "state": "21.5",
            "reason": "zelfde apparaattype",
            "integration": "mqtt",
            "manufacturer": None,
            "model": None,
        }
    ]


async def test_similar_name_without_technical_match_is_not_a_candidate(hass: HomeAssistant, monkeypatch):
    old = _register_entity(hass, "sensor", "modbus", "old_temp", "living_temperature")
    candidate = _register_entity(hass, "sensor", "mqtt", "new_pressure", "living_temperature_new")
    hass.states.async_set(
        old.entity_id,
        "unavailable",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )
    _age_unavailable(monkeypatch, hass, old.entity_id)
    hass.states.async_set(
        candidate.entity_id,
        "1013",
        {"device_class": "pressure", "unit_of_measurement": "hPa"},
    )
    entry = await _setup(hass, [_sub("Living temperatuur", "temperature", old.entity_id)])

    assert find_replacement_candidates(hass, entry) == []


async def test_available_source_does_not_generate_replacement_proposal(hass: HomeAssistant):
    old = _register_entity(hass, "sensor", "modbus", "old_temp", "old_temp")
    candidate = _register_entity(hass, "sensor", "mqtt", "new_temp", "new_temp")
    hass.states.async_set(
        old.entity_id,
        "20",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )
    hass.states.async_set(
        candidate.entity_id,
        "21",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )
    entry = await _setup(hass, [_sub("Living temperatuur", "temperature", old.entity_id)])

    assert find_replacement_candidates(hass, entry) == []


async def test_candidate_already_used_by_another_sdm_device_is_excluded(hass: HomeAssistant, monkeypatch):
    old = _register_entity(hass, "sensor", "modbus", "old_temp", "old_temp")
    candidate = _register_entity(hass, "sensor", "mqtt", "new_temp", "new_temp")
    hass.states.async_set(
        old.entity_id,
        "unavailable",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )
    _age_unavailable(monkeypatch, hass, old.entity_id)
    hass.states.async_set(
        candidate.entity_id,
        "21",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )
    entry = await _setup(
        hass,
        [
            _sub("Living temperatuur", "temperature", old.entity_id),
            _sub("Keuken temperatuur", "temperature", candidate.entity_id),
        ],
    )

    assert find_replacement_candidates(hass, entry) == []


async def test_device_model_match_supports_switches_across_integrations(hass: HomeAssistant, monkeypatch):
    old_config = MockConfigEntry(domain="modbus", title="Modbus")
    old_config.add_to_hass(hass)
    new_config = MockConfigEntry(domain="mqtt", title="MQTT")
    new_config.add_to_hass(hass)
    old_device = dr.async_get(hass).async_get_or_create(
        config_entry_id=old_config.entry_id,
        identifiers={("modbus", "old-relay")},
        manufacturer="Example",
        model="Relay 4",
    )
    new_device = dr.async_get(hass).async_get_or_create(
        config_entry_id=new_config.entry_id,
        identifiers={("mqtt", "new-relay")},
        manufacturer="Example",
        model="Relay 4",
    )
    old = _register_entity(hass, "switch", "modbus", "old_switch", "old_switch", old_device.id)
    candidate = _register_entity(hass, "switch", "mqtt", "new_switch", "new_switch", new_device.id)
    hass.states.async_set(old.entity_id, "unavailable")
    _age_unavailable(monkeypatch, hass, old.entity_id)
    hass.states.async_set(candidate.entity_id, "off")
    entry = await _setup(hass, [_sub("Werkbank relais", "switch", old.entity_id)])

    proposals = find_replacement_candidates(hass, entry)

    assert len(proposals) == 1
    assert proposals[0]["candidates"][0]["entity_id"] == candidate.entity_id
    assert proposals[0]["candidates"][0]["reason"] == "zelfde fabrikant en model"



async def test_legacy_fallback_does_not_constrain_primary_replacement_candidates(
    hass: HomeAssistant, monkeypatch
):
    old_config = MockConfigEntry(domain="modbus", title="Modbus")
    old_config.add_to_hass(hass)
    config_entry = MockConfigEntry(domain="mqtt", title="MQTT")
    config_entry.add_to_hass(hass)
    device_registry = dr.async_get(hass)
    old_device = device_registry.async_get_or_create(
        config_entry_id=old_config.entry_id,
        identifiers={("modbus", "old-relay")},
        manufacturer="Example",
        model="Dual Relay",
    )
    old = _register_entity(
        hass, "switch", "modbus", "old_switch", "old_switch", old_device.id
    )
    fallback_device = device_registry.async_get_or_create(
        config_entry_id=config_entry.entry_id,
        identifiers={("mqtt", "fallback-device")},
        manufacturer="Example",
        model="Dual Relay",
    )
    replacement_device = device_registry.async_get_or_create(
        config_entry_id=config_entry.entry_id,
        identifiers={("mqtt", "replacement-device")},
        manufacturer="Example",
        model="Dual Relay",
    )
    fallback_sibling = _register_entity(
        hass,
        "switch",
        "mqtt",
        "fallback_sibling",
        "fallback_sibling",
        fallback_device.id,
    )
    fallback = _register_entity(
        hass,
        "switch",
        "mqtt",
        "fallback_relay",
        "fallback_relay",
        fallback_device.id,
    )
    valid_candidate = _register_entity(
        hass,
        "switch",
        "mqtt",
        "valid_replacement",
        "valid_replacement",
        replacement_device.id,
    )
    hass.states.async_set(old.entity_id, "unavailable")
    _age_unavailable(monkeypatch, hass, old.entity_id)
    hass.states.async_set(fallback_sibling.entity_id, "off")
    hass.states.async_set(valid_candidate.entity_id, "off")
    entry = await _setup(
        hass,
        [_sub("Werkbank relais", "switch", old.entity_id, fallback.entity_id)],
    )
    hass.states.async_set(fallback.entity_id, "on")

    proposals = find_replacement_candidates(hass, entry)

    assert len(proposals) == 1
    candidate_ids = {item["entity_id"] for item in proposals[0]["candidates"]}
    assert valid_candidate.entity_id in candidate_ids
    # A legacy fallback is not active; its sibling can be selected manually
    # as a replacement for the one configured primary source.
    assert fallback_sibling.entity_id in candidate_ids
    # The old fallback may be offered as a manual replacement, but is never
    # selected automatically or monitored as a second active source.
    assert fallback.entity_id in candidate_ids
    assert proposals[0]["source_role"] == "primary"


async def test_legacy_button_fallback_is_inert_for_replacement_candidates(
    hass: HomeAssistant,
):
    data = {
        "name": "Hal knop",
        "type": "button",
        "source_primary": "oude_knop",
        "source_fallback": "reserve_knop",
        "event_types": ["single"],
    }
    subentry = ConfigSubentryData(
        data=data, subentry_type="logical_device", title="Hal knop", unique_id=None
    )
    entry = await _setup(hass, [subentry])
    entry.runtime_data.zigbee.mqtt_available = True
    entry.runtime_data.zigbee.devices_received = True
    entry.runtime_data.zigbee.bridge_state = "online"
    entry.runtime_data.zigbee.devices = {
        "oude_knop": {
            "friendly_name": "oude_knop",
            "type": "EndDevice",
            "actions": ["single"],
            "ieee_address": "0x00124b0000000001",
        },
        "reserve_knop": {
            "friendly_name": "reserve_knop",
            "type": "EndDevice",
            "actions": ["single"],
            "ieee_address": "0x00124b0000000002",
        },
        "ander_kanaal_reserve": {
            "friendly_name": "ander_kanaal_reserve",
            "type": "EndDevice",
            "actions": ["single"],
            "ieee_address": "0x00124b0000000002",
        },
        "echte_vervanger": {
            "friendly_name": "echte_vervanger",
            "type": "EndDevice",
            "actions": ["single"],
            "ieee_address": "0x00124b0000000003",
        },
    }
    entry.runtime_data.zigbee.availability = {
        "oude_knop": "offline",
        "reserve_knop": "online",
        "ander_kanaal_reserve": "online",
        "echte_vervanger": "online",
    }
    entry.runtime_data.zigbee.availability_last_changed = {
        "oude_knop": dt_util.utcnow() - timedelta(minutes=6)
    }

    proposals = find_replacement_candidates(hass, entry)

    assert len(proposals) == 1
    assert proposals[0]["source_role"] == "primary"
    assert {item["entity_id"] for item in proposals[0]["candidates"]} == {
        "reserve_knop", "ander_kanaal_reserve", "echte_vervanger"
    }


async def test_recently_unavailable_source_waits_five_minutes(hass: HomeAssistant):
    old = _register_entity(hass, "sensor", "modbus", "old_temp", "old_temp")
    candidate = _register_entity(hass, "sensor", "mqtt", "new_temp", "new_temp")
    hass.states.async_set(
        old.entity_id,
        "unavailable",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )
    hass.states.async_set(
        candidate.entity_id,
        "21",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )
    entry = await _setup(hass, [_sub("Living temperatuur", "temperature", old.entity_id)])

    assert find_replacement_candidates(hass, entry) == []


async def test_button_replacement_requires_all_mapped_actions(hass: HomeAssistant):
    data = {
        "name": "Hal knop",
        "type": "button",
        "source_primary": "oude_knop",
        "event_types": ["single", "double"],
    }
    subentry = ConfigSubentryData(
        data=data, subentry_type="logical_device", title="Hal knop", unique_id=None
    )
    entry = await _setup(hass, [subentry])
    entry.runtime_data.zigbee.mqtt_available = True
    entry.runtime_data.zigbee.devices_received = True
    entry.runtime_data.zigbee.bridge_state = "online"
    entry.runtime_data.zigbee.devices = {
        "new_button": {
            "friendly_name": "new_button",
            "type": "EndDevice",
            "actions": ["single", "double", "hold"],
            "vendor": "Example",
            "model": "Remote",
        }
    }
    entry.runtime_data.zigbee.availability = {"new_button": "online"}

    proposals = find_replacement_candidates(hass, entry)

    assert len(proposals) == 1
    assert proposals[0]["source_entity"] == "oude_knop"
    assert proposals[0]["candidates"][0]["entity_id"] == "new_button"
    assert "double, single" in proposals[0]["candidates"][0]["reason"]


async def test_button_missing_one_mapped_action_is_not_a_candidate(hass: HomeAssistant):
    data = {
        "name": "Hal knop",
        "type": "button",
        "source_primary": "oude_knop",
        "event_types": ["single", "double"],
    }
    subentry = ConfigSubentryData(
        data=data, subentry_type="logical_device", title="Hal knop", unique_id=None
    )
    entry = await _setup(hass, [subentry])
    entry.runtime_data.zigbee.mqtt_available = True
    entry.runtime_data.zigbee.devices_received = True
    entry.runtime_data.zigbee.bridge_state = "online"
    entry.runtime_data.zigbee.devices = {
        "incompatible_button": {
            "friendly_name": "incompatible_button",
            "type": "EndDevice",
            "actions": ["single"],
        }
    }

    assert find_replacement_candidates(hass, entry) == []



async def test_binary_sensor_replacement_matches_device_class(hass: HomeAssistant, monkeypatch):
    old = _register_entity(hass, "binary_sensor", "zha", "old_contact", "old_contact")
    candidate = _register_entity(hass, "binary_sensor", "mqtt", "new_contact", "new_contact")
    hass.states.async_set(old.entity_id, "unavailable", {"device_class": "door"})
    _age_unavailable(monkeypatch, hass, old.entity_id)
    hass.states.async_set(candidate.entity_id, "off", {"device_class": "door"})
    entry = await _setup(hass, [_sub("Voordeur", "binary_sensor", old.entity_id)])

    proposals = find_replacement_candidates(hass, entry)

    assert len(proposals) == 1
    assert proposals[0]["candidates"][0]["entity_id"] == candidate.entity_id



async def test_other_entity_on_same_physical_device_is_not_a_replacement(hass: HomeAssistant, monkeypatch):
    config_entry = MockConfigEntry(domain="modbus", title="Modbus")
    config_entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=config_entry.entry_id,
        identifiers={("modbus", "multi-sensor")},
        manufacturer="Example",
        model="Multi Sensor",
    )
    old = _register_entity(hass, "sensor", "modbus", "old_temp", "old_temp", device.id)
    sibling = _register_entity(hass, "sensor", "modbus", "sibling_temp", "sibling_temp", device.id)
    hass.states.async_set(
        old.entity_id,
        "unavailable",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )
    _age_unavailable(monkeypatch, hass, old.entity_id)
    hass.states.async_set(
        sibling.entity_id,
        "20",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )
    entry = await _setup(hass, [_sub("Living temperatuur", "temperature", old.entity_id)])

    assert find_replacement_candidates(hass, entry) == []



async def test_offline_zigbee_button_waits_five_minutes(hass: HomeAssistant):
    data = {
        "name": "Hal knop",
        "type": "button",
        "source_primary": "oude_knop",
        "event_types": ["single"],
    }
    subentry = ConfigSubentryData(
        data=data, subentry_type="logical_device", title="Hal knop", unique_id=None
    )
    entry = await _setup(hass, [subentry])
    entry.runtime_data.zigbee.mqtt_available = True
    entry.runtime_data.zigbee.devices_received = True
    entry.runtime_data.zigbee.bridge_state = "online"
    entry.runtime_data.zigbee.devices = {
        "oude_knop": {
            "friendly_name": "oude_knop",
            "type": "EndDevice",
            "actions": ["single"],
        },
        "nieuwe_knop": {
            "friendly_name": "nieuwe_knop",
            "type": "EndDevice",
            "actions": ["single"],
        },
    }
    entry.runtime_data.zigbee.availability = {
        "oude_knop": "offline",
        "nieuwe_knop": "online",
    }
    entry.runtime_data.zigbee.availability_last_changed = {
        "oude_knop": dt_util.utcnow() - timedelta(minutes=6)
    }

    proposals = find_replacement_candidates(hass, entry)

    assert len(proposals) == 1
    assert proposals[0]["candidates"][0]["entity_id"] == "nieuwe_knop"



async def test_button_replacement_respects_event_mapping(hass: HomeAssistant):
    data = {
        "name": "Hal knop",
        "type": "button",
        "source_primary": "oude_knop",
        "event_map": "press=single\nhold=double",
        "event_types": ["single", "double"],
    }
    subentry = ConfigSubentryData(
        data=data, subentry_type="logical_device", title="Hal knop", unique_id=None
    )
    entry = await _setup(hass, [subentry])
    entry.runtime_data.zigbee.mqtt_available = True
    entry.runtime_data.zigbee.devices_received = True
    entry.runtime_data.zigbee.bridge_state = "online"
    entry.runtime_data.zigbee.devices = {
        "nieuwe_knop": {
            "friendly_name": "nieuwe_knop",
            "type": "EndDevice",
            "actions": ["press", "hold"],
        }
    }

    proposals = find_replacement_candidates(hass, entry)

    assert len(proposals) == 1
    assert proposals[0]["candidates"][0]["entity_id"] == "nieuwe_knop"


async def test_replacement_scan_reuses_device_registry_lookups(
    hass: HomeAssistant, monkeypatch
):
    config_entry = MockConfigEntry(domain="mqtt", title="MQTT")
    config_entry.add_to_hass(hass)
    device_registry = dr.async_get(hass)
    device = device_registry.async_get_or_create(
        config_entry_id=config_entry.entry_id,
        identifiers={("mqtt", "shared-sensors")},
        manufacturer="Example",
        model="Temperature Hub",
    )
    old = _register_entity(hass, "sensor", "modbus", "old_temp", "old_temp")
    first = _register_entity(
        hass, "sensor", "mqtt", "first_temp", "first_temp", device.id
    )
    second = _register_entity(
        hass, "sensor", "mqtt", "second_temp", "second_temp", device.id
    )
    hass.states.async_set(
        old.entity_id,
        "unavailable",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )
    _age_unavailable(monkeypatch, hass, old.entity_id)
    hass.states.async_set(
        first.entity_id,
        "20",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )
    hass.states.async_set(
        second.entity_id,
        "21",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )
    entry = await _setup(
        hass, [_sub("Living temperatuur", "temperature", old.entity_id)]
    )

    original_async_get = device_registry.async_get
    lookups = []

    def counted_async_get(device_id):
        lookups.append(device_id)
        return original_async_get(device_id)

    monkeypatch.setattr(device_registry, "async_get", counted_async_get)

    proposals = find_replacement_candidates(hass, entry)

    assert len(proposals) == 1
    assert {
        item["entity_id"] for item in proposals[0]["candidates"]
    } == {first.entity_id, second.entity_id}
    assert lookups.count(device.id) == 1



async def test_replacement_scan_reuses_source_registry_entries_and_registry_objects(
    hass: HomeAssistant, monkeypatch
):
    source_config = MockConfigEntry(domain="modbus", title="Modbus")
    source_config.add_to_hass(hass)
    candidate_config = MockConfigEntry(domain="mqtt", title="MQTT")
    candidate_config.add_to_hass(hass)
    device_registry = dr.async_get(hass)
    source_device = device_registry.async_get_or_create(
        config_entry_id=source_config.entry_id,
        identifiers={("modbus", "old-temperature-hub")},
        manufacturer="Example",
        model="Temperature Hub",
    )
    candidate_device = device_registry.async_get_or_create(
        config_entry_id=candidate_config.entry_id,
        identifiers={("mqtt", "new-temperature-hub")},
        manufacturer="Example",
        model="Temperature Hub",
    )
    source = _register_entity(
        hass, "sensor", "modbus", "old_temp", "old_temp", source_device.id
    )
    candidate = _register_entity(
        hass, "sensor", "mqtt", "new_temp", "new_temp", candidate_device.id
    )
    hass.states.async_set(
        source.entity_id,
        "unavailable",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )
    _age_unavailable(monkeypatch, hass, source.entity_id)
    hass.states.async_set(
        candidate.entity_id,
        "21",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )
    entry = await _setup(
        hass, [_sub("Living temperatuur", "temperature", source.entity_id)]
    )

    entity_registry = er.async_get(hass)
    original_entity_get = entity_registry.async_get
    entity_lookups = []

    def counted_entity_get(entity_id):
        entity_lookups.append(entity_id)
        return original_entity_get(entity_id)

    monkeypatch.setattr(entity_registry, "async_get", counted_entity_get)

    original_entity_registry_factory = replacement_detection.er.async_get
    original_device_registry_factory = replacement_detection.dr.async_get
    entity_registry_factory_calls = []
    device_registry_factory_calls = []

    def counted_entity_registry_factory(current_hass):
        entity_registry_factory_calls.append(current_hass)
        return original_entity_registry_factory(current_hass)

    def counted_device_registry_factory(current_hass):
        device_registry_factory_calls.append(current_hass)
        return original_device_registry_factory(current_hass)

    monkeypatch.setattr(
        replacement_detection.er, "async_get", counted_entity_registry_factory
    )
    monkeypatch.setattr(
        replacement_detection.dr, "async_get", counted_device_registry_factory
    )

    proposals = find_replacement_candidates(hass, entry)

    assert len(proposals) == 1
    assert proposals[0]["candidates"][0]["entity_id"] == candidate.entity_id
    assert entity_lookups.count(source.entity_id) == 1
    assert len(entity_registry_factory_calls) == 1
    assert len(device_registry_factory_calls) == 1


async def test_available_sources_do_not_build_candidate_snapshot(
    hass: HomeAssistant, monkeypatch
):
    old = _register_entity(hass, "sensor", "modbus", "old_temp", "old_temp")
    candidate = _register_entity(hass, "sensor", "mqtt", "new_temp", "new_temp")
    hass.states.async_set(
        old.entity_id,
        "20",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )
    hass.states.async_set(
        candidate.entity_id,
        "21",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )
    entry = await _setup(
        hass, [_sub("Living temperatuur", "temperature", old.entity_id)]
    )

    state_machine_type = type(hass.states)
    original_get = state_machine_type.get
    candidate_reads = []

    def counted_get(state_machine, entity_id):
        if entity_id == candidate.entity_id:
            candidate_reads.append(entity_id)
        return original_get(state_machine, entity_id)

    monkeypatch.setattr(state_machine_type, "get", counted_get)

    assert find_replacement_candidates(hass, entry) == []
    assert candidate_reads == []


async def test_replacement_scan_only_compares_allowed_entity_domains(
    hass: HomeAssistant, monkeypatch
):
    old = _register_entity(hass, "sensor", "modbus", "old_temp", "old_temp")
    sensor_candidate = _register_entity(
        hass, "sensor", "mqtt", "new_temp", "new_temp"
    )
    switch_candidate = _register_entity(
        hass, "switch", "mqtt", "unrelated_switch", "unrelated_switch"
    )
    hass.states.async_set(
        old.entity_id,
        "unavailable",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )
    _age_unavailable(monkeypatch, hass, old.entity_id)
    hass.states.async_set(
        sensor_candidate.entity_id,
        "20",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )
    hass.states.async_set(switch_candidate.entity_id, "on")
    entry = await _setup(
        hass, [_sub("Living temperatuur", "temperature", old.entity_id)]
    )

    compared_domains = []
    original_compatible = replacement_detection._compatible
    state_machine_type = type(hass.states)
    original_state_get = state_machine_type.get
    unrelated_state_reads = []

    def tracked_state_get(state_machine, entity_id):
        if entity_id == switch_candidate.entity_id:
            unrelated_state_reads.append(entity_id)
        return original_state_get(state_machine, entity_id)

    monkeypatch.setattr(state_machine_type, "get", tracked_state_get)

    def tracked_compatible(source, candidate, allowed_domains):
        compared_domains.append(candidate["domain"])
        return original_compatible(source, candidate, allowed_domains)

    monkeypatch.setattr(
        replacement_detection, "_compatible", tracked_compatible
    )

    proposals = find_replacement_candidates(hass, entry)

    assert len(proposals) == 1
    assert proposals[0]["candidates"][0]["entity_id"] == sensor_candidate.entity_id
    assert compared_domains == ["sensor"]
    assert unrelated_state_reads == []


async def test_replacement_index_compares_only_matching_signatures(
    hass: HomeAssistant, monkeypatch
):
    old = _register_entity(hass, "sensor", "modbus", "old_temp", "old_temp")
    matching = _register_entity(
        hass, "sensor", "mqtt", "matching_temp", "matching_temp"
    )
    unrelated = []
    for index in range(12):
        candidate = _register_entity(
            hass,
            "sensor",
            "mqtt",
            f"unrelated_{index}",
            f"unrelated_{index}",
        )
        unrelated.append(candidate)
    hass.states.async_set(
        old.entity_id,
        "unavailable",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )
    _age_unavailable(monkeypatch, hass, old.entity_id)
    hass.states.async_set(
        matching.entity_id,
        "20",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )
    for index, candidate in enumerate(unrelated):
        hass.states.async_set(
            candidate.entity_id,
            str(index),
            {
                "device_class": "humidity",
                "unit_of_measurement": "%",
            },
        )
    entry = await _setup(
        hass, [_sub("Living temperatuur", "temperature", old.entity_id)]
    )

    compared = []
    original_compatible = replacement_detection._compatible

    def tracked_compatible(source, candidate, allowed_domains):
        compared.append(candidate["domain"])
        return original_compatible(source, candidate, allowed_domains)

    monkeypatch.setattr(
        replacement_detection, "_compatible", tracked_compatible
    )

    proposals = find_replacement_candidates(hass, entry)

    assert len(proposals) == 1
    assert [item["entity_id"] for item in proposals[0]["candidates"]] == [
        matching.entity_id
    ]
    assert compared == ["sensor"]


def test_zigbee_action_index_intersects_required_actions_after_mapping():
    devices = [
        {
            "friendly_name": "matching",
            "actions": ["press", "hold"],
        },
        {
            "friendly_name": "missing_hold",
            "actions": ["press"],
        },
        {
            "friendly_name": "missing_press",
            "actions": ["hold"],
        },
        {
            "friendly_name": "unrelated",
            "actions": ["rotate"],
        },
    ]
    devices_by_name, action_index = replacement_detection._index_zigbee_actions(
        devices
    )

    matching = replacement_detection._matching_zigbee_device_names(
        {"single", "double"},
        {"press": "single", "hold": "double"},
        action_index,
    )

    assert set(devices_by_name) == {
        "matching",
        "missing_hold",
        "missing_press",
        "unrelated",
    }
    assert matching == {"matching"}


def test_zigbee_action_index_respects_non_identity_event_mapping():
    devices = [
        {"friendly_name": "identity", "actions": ["single", "hold"]},
        {"friendly_name": "mapped_elsewhere", "actions": ["press"]},
    ]
    _, action_index = replacement_detection._index_zigbee_actions(devices)

    matching = replacement_detection._matching_zigbee_device_names(
        {"single"}, {"press": "single", "single": "double"}, action_index
    )

    assert matching == {"mapped_elsewhere"}

async def test_deleted_temperature_source_can_match_from_logical_type(
    hass: HomeAssistant,
):
    """A removed registry entry must not prevent type-based replacement discovery."""
    candidate = _register_entity(
        hass, "sensor", "mqtt", "replacement_temp", "replacement_temp"
    )
    hass.states.async_set(
        candidate.entity_id,
        "21.5",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )
    missing_source = "sensor.removed_temperature_source"
    entry = await _setup(
        hass, [_sub("Living temperatuur", "temperature", missing_source)]
    )

    proposals = find_replacement_candidates(hass, entry)

    assert len(proposals) == 1
    assert proposals[0]["source_entity"] == missing_source
    assert proposals[0]["candidates"][0]["entity_id"] == candidate.entity_id
    assert proposals[0]["candidates"][0]["reason"] == "zelfde apparaattype"

async def test_same_model_candidates_must_match_sensor_semantics(
    hass: HomeAssistant, monkeypatch
):
    """A shared model must not override a conflicting sensor class or unit."""
    device_registry = dr.async_get(hass)
    old_config = MockConfigEntry(domain="modbus", title="Modbus")
    old_config.add_to_hass(hass)
    old_device = device_registry.async_get_or_create(
        config_entry_id=old_config.entry_id,
        identifiers={("modbus", "old-multisensor")},
        manufacturer="Example",
        model="Multi Sensor",
    )
    mqtt_config = MockConfigEntry(domain="mqtt", title="MQTT")
    mqtt_config.add_to_hass(hass)

    old = _register_entity(
        hass, "sensor", "modbus", "old_temp", "old_temp", old_device.id
    )
    matching_device = device_registry.async_get_or_create(
        config_entry_id=mqtt_config.entry_id,
        identifiers={("mqtt", "matching-multisensor")},
        manufacturer="Example",
        model="Multi Sensor",
    )
    wrong_class_device = device_registry.async_get_or_create(
        config_entry_id=mqtt_config.entry_id,
        identifiers={("mqtt", "pressure-multisensor")},
        manufacturer="Example",
        model="Multi Sensor",
    )
    wrong_unit_device = device_registry.async_get_or_create(
        config_entry_id=mqtt_config.entry_id,
        identifiers={("mqtt", "fahrenheit-multisensor")},
        manufacturer="Example",
        model="Multi Sensor",
    )
    matching = _register_entity(
        hass, "sensor", "mqtt", "new_temp", "new_temp", matching_device.id
    )
    wrong_class = _register_entity(
        hass, "sensor", "mqtt", "new_pressure", "new_pressure",
        wrong_class_device.id,
    )
    wrong_unit = _register_entity(
        hass, "sensor", "mqtt", "new_fahrenheit", "new_fahrenheit",
        wrong_unit_device.id,
    )

    hass.states.async_set(
        old.entity_id,
        "unavailable",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )
    _age_unavailable(monkeypatch, hass, old.entity_id)
    hass.states.async_set(
        matching.entity_id,
        "20",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )
    hass.states.async_set(
        wrong_class.entity_id,
        "1013",
        {"device_class": "pressure", "unit_of_measurement": "hPa"},
    )
    hass.states.async_set(
        wrong_unit.entity_id,
        "68",
        {"device_class": "temperature", "unit_of_measurement": "°F"},
    )
    entry = await _setup(
        hass, [_sub("Living temperatuur", "temperature", old.entity_id)]
    )

    proposals = find_replacement_candidates(hass, entry)

    assert len(proposals) == 1
    assert [item["entity_id"] for item in proposals[0]["candidates"]] == [
        matching.entity_id
    ]


async def test_legacy_fallback_is_not_replacement_candidate_source(
    hass: HomeAssistant, monkeypatch
):
    old_config = MockConfigEntry(domain="modbus", title="Modbus")
    old_config.add_to_hass(hass)
    mqtt_config = MockConfigEntry(domain="mqtt", title="MQTT")
    mqtt_config.add_to_hass(hass)
    device_registry = dr.async_get(hass)
    fallback_device = device_registry.async_get_or_create(
        config_entry_id=old_config.entry_id,
        identifiers={("modbus", "old-fallback")},
        manufacturer="Example",
        model="Dual Relay",
    )
    primary_device = device_registry.async_get_or_create(
        config_entry_id=mqtt_config.entry_id,
        identifiers={("mqtt", "healthy-primary")},
        manufacturer="Example",
        model="Dual Relay",
    )
    fallback = _register_entity(
        hass, "switch", "modbus", "old_fallback", "old_fallback", fallback_device.id
    )
    primary = _register_entity(
        hass, "switch", "mqtt", "healthy_primary", "healthy_primary", primary_device.id
    )
    hass.states.async_set(fallback.entity_id, "unavailable")
    _age_unavailable(monkeypatch, hass, fallback.entity_id)
    hass.states.async_set(primary.entity_id, "on")

    entry = await _setup(
        hass,
        [_sub("Werkbank relais", "switch", primary.entity_id, fallback.entity_id)],
    )

    # An unavailable legacy fallback must not create a replacement proposal
    # while the configured primary source is healthy.
    assert find_replacement_candidates(hass, entry) == []

async def test_legacy_fallback_is_ignored_when_primary_is_healthy(
    hass: HomeAssistant, monkeypatch
):
    fallback = _register_entity(
        hass, "sensor", "modbus", "old_fallback_temp", "old_fallback_temp"
    )
    primary = _register_entity(
        hass, "sensor", "mqtt", "healthy_primary_temp", "healthy_primary_temp"
    )
    hass.states.async_set(
        fallback.entity_id,
        "unavailable",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )
    _age_unavailable(monkeypatch, hass, fallback.entity_id)
    hass.states.async_set(
        primary.entity_id,
        "20",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )

    entry = await _setup(
        hass,
        [_sub("Temperatuur", "temperature", primary.entity_id, fallback.entity_id)],
    )

    assert find_replacement_candidates(hass, entry) == []

async def test_zigbee_button_replacement_requires_fresh_inventory(hass: HomeAssistant):
    data = {
        "name": "Hal knop",
        "type": "button",
        "source_primary": "oude_knop",
        "event_types": ["single"],
    }
    subentry = ConfigSubentryData(
        data=data, subentry_type="logical_device", title="Hal knop", unique_id=None
    )
    entry = await _setup(hass, [subentry])
    zigbee = entry.runtime_data.zigbee
    zigbee.mqtt_available = True
    zigbee.bridge_state = "online"
    zigbee.devices = {
        "oude_knop": {
            "friendly_name": "oude_knop",
            "type": "EndDevice",
            "actions": ["single"],
            "ieee_address": "0x00124b0000000001",
        },
        "mogelijke_vervanger": {
            "friendly_name": "mogelijke_vervanger",
            "type": "EndDevice",
            "actions": ["single"],
            "ieee_address": "0x00124b0000000002",
        },
    }
    zigbee.availability = {"oude_knop": "offline", "mogelijke_vervanger": "online"}
    zigbee.availability_last_changed = {
        "oude_knop": dt_util.utcnow() - timedelta(minutes=6)
    }

    # MQTT is terug, maar de apparatenlijst is nog niet opnieuw ontvangen.
    zigbee.devices_received = False
    assert find_replacement_candidates(hass, entry) == []

    # Ook een achtergebleven devices_received-vlag mag de expliciete
    # synchronisatieblokkade niet omzeilen.
    zigbee.devices_received = True
    zigbee.inventory_refresh_required = True
    zigbee.bridge_state = "online"
    assert find_replacement_candidates(hass, entry) == []

    # Een verse lijst alleen volstaat niet zolang de bridge offline meldt.
    zigbee.inventory_refresh_required = False
    zigbee.bridge_state = "offline"
    assert find_replacement_candidates(hass, entry) == []

    # Pas met een actuele lijst én een online bridge zijn voorstellen toegestaan.
    zigbee.bridge_state = "online"
    proposals = find_replacement_candidates(hass, entry)
    assert len(proposals) == 1
    assert proposals[0]["candidates"][0]["entity_id"] == "mogelijke_vervanger"


async def test_unsafe_zigbee_topic_name_is_not_a_button_replacement(hass: HomeAssistant):
    subentry = ConfigSubentryData(
        data={
            "name": "Hal knop",
            "type": "button",
            "source_primary": "oude_knop",
            "event_types": ["single"],
        },
        subentry_type="logical_device",
        title="Hal knop",
        unique_id=None,
    )
    entry = await _setup(hass, [subentry])
    zigbee = entry.runtime_data.zigbee
    zigbee.mqtt_available = True
    zigbee.devices_received = True
    zigbee.bridge_state = "online"
    zigbee.devices = {
        "old": {
            "friendly_name": "oude_knop",
            "type": "EndDevice",
            "actions": ["single"],
        },
        "unsafe": {
            "friendly_name": "unsafe/#",
            "type": "EndDevice",
            "actions": ["single"],
        },
    }
    zigbee.availability = {"oude_knop": "offline", "unsafe/#": "online"}
    zigbee.availability_last_changed = {
        "oude_knop": dt_util.utcnow() - timedelta(minutes=6)
    }

    assert find_replacement_candidates(hass, entry) == []



async def test_ignored_physical_source_does_not_generate_replacement(
    hass: HomeAssistant, monkeypatch
):
    old_config = MockConfigEntry(domain="modbus", title="Modbus")
    old_config.add_to_hass(hass)
    candidate_config = MockConfigEntry(domain="mqtt", title="MQTT")
    candidate_config.add_to_hass(hass)
    registry = dr.async_get(hass)
    old_device = registry.async_get_or_create(
        config_entry_id=old_config.entry_id,
        identifiers={("modbus", "ignored-old-device")},
        manufacturer="Example",
        model="Temperature sensor",
    )
    candidate_device = registry.async_get_or_create(
        config_entry_id=candidate_config.entry_id,
        identifiers={("mqtt", "replacement-device")},
        manufacturer="Example",
        model="Temperature sensor",
    )
    old = _register_entity(
        hass, "sensor", "modbus", "ignored_old_temp", "ignored_old_temp", old_device.id
    )
    candidate = _register_entity(
        hass, "sensor", "mqtt", "replacement_temp", "replacement_temp", candidate_device.id
    )
    hass.states.async_set(
        old.entity_id,
        "unavailable",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )
    _age_unavailable(monkeypatch, hass, old.entity_id)
    hass.states.async_set(
        candidate.entity_id,
        "21",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )
    entry = await _setup(hass, [_sub("Temperatuur", "temperature", old.entity_id)])

    assert find_replacement_candidates(hass, entry, {old_device.id}) == []


async def test_ignored_physical_device_is_never_a_replacement_candidate(
    hass: HomeAssistant, monkeypatch
):
    old_config = MockConfigEntry(domain="modbus", title="Modbus")
    old_config.add_to_hass(hass)
    candidate_config = MockConfigEntry(domain="mqtt", title="MQTT")
    candidate_config.add_to_hass(hass)
    registry = dr.async_get(hass)
    old_device = registry.async_get_or_create(
        config_entry_id=old_config.entry_id,
        identifiers={("modbus", "old-device")},
        manufacturer="Example",
        model="Temperature sensor",
    )
    ignored_device = registry.async_get_or_create(
        config_entry_id=candidate_config.entry_id,
        identifiers={("mqtt", "ignored-candidate-device")},
        manufacturer="Example",
        model="Temperature sensor",
    )
    old = _register_entity(
        hass, "sensor", "modbus", "old_temp", "old_temp", old_device.id
    )
    candidate = _register_entity(
        hass, "sensor", "mqtt", "ignored_candidate_temp", "ignored_candidate_temp",
        ignored_device.id,
    )
    hass.states.async_set(
        old.entity_id,
        "unavailable",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )
    _age_unavailable(monkeypatch, hass, old.entity_id)
    hass.states.async_set(
        candidate.entity_id,
        "21",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )
    entry = await _setup(hass, [_sub("Temperatuur", "temperature", old.entity_id)])

    assert find_replacement_candidates(hass, entry, {ignored_device.id}) == []



async def test_ignored_zigbee_button_candidate_is_excluded(
    hass: HomeAssistant, monkeypatch
):
    first_mqtt_entry = MockConfigEntry(domain="mqtt", title="MQTT first")
    first_mqtt_entry.add_to_hass(hass)
    ignored_mqtt_entry = MockConfigEntry(domain="mqtt", title="MQTT duplicate")
    ignored_mqtt_entry.add_to_hass(hass)
    registry = dr.async_get(hass)
    # Deliberately create a non-ignored match first. A singular lookup could
    # otherwise return it and miss the second registry record that is ignored.
    registry.async_get_or_create(
        config_entry_id=first_mqtt_entry.entry_id,
        identifiers={("mqtt", "zigbee2mqtt_0x00124b0000000002")},
        manufacturer="Example",
        model="Button",
    )
    ignored_device = registry.async_get_or_create(
        config_entry_id=ignored_mqtt_entry.entry_id,
        identifiers={("mqtt", "zigbee2mqtt_0x00124b0000000002")},
        manufacturer="Example",
        model="Button",
    )
    entry = await _setup(
        hass,
        [
            ConfigSubentryData(
                data={
                    "name": "Hal knop",
                    "type": "button",
                    "source_primary": "oude_knop",
                    "event_types": ["single"],
                },
                subentry_type="logical_device",
                title="Hal knop",
                unique_id=None,
            )
        ],
    )
    def reject_per_ieee_registry_lookup(**_kwargs):
        raise AssertionError("Zigbee registry lookups must use the one-time index")

    monkeypatch.setattr(registry, "async_get_devices", reject_per_ieee_registry_lookup)

    zigbee = entry.runtime_data.zigbee
    zigbee.mqtt_available = True
    zigbee.devices_received = True
    zigbee.bridge_state = "online"
    zigbee.devices = {
        "oude_knop": {
            "friendly_name": "oude_knop",
            "type": "EndDevice",
            "actions": ["single"],
            "ieee_address": "0x00124b0000000001",
        },
        "genegeerde_knop": {
            "friendly_name": "genegeerde_knop",
            "type": "EndDevice",
            "actions": ["single"],
            "ieee_address": "0x00124b0000000002",
        },
        "geldige_knop": {
            "friendly_name": "geldige_knop",
            "type": "EndDevice",
            "actions": ["single"],
            "ieee_address": "0x00124b0000000003",
        },
    }
    zigbee.availability = {
        "oude_knop": "offline",
        "genegeerde_knop": "online",
        "geldige_knop": "online",
    }
    zigbee.availability_last_changed = {
        "oude_knop": dt_util.utcnow() - timedelta(minutes=6)
    }

    proposals = find_replacement_candidates(hass, entry, {ignored_device.id})

    assert len(proposals) == 1
    assert [item["entity_id"] for item in proposals[0]["candidates"]] == [
        "geldige_knop"
    ]


async def test_ignored_zigbee_button_source_has_no_replacement_proposal(
    hass: HomeAssistant,
):
    mqtt_entry = MockConfigEntry(domain="mqtt", title="MQTT")
    mqtt_entry.add_to_hass(hass)
    registry = dr.async_get(hass)
    ignored_source = registry.async_get_or_create(
        config_entry_id=mqtt_entry.entry_id,
        identifiers={("mqtt", "zigbee2mqtt_0x00124b0000000001")},
        manufacturer="Example",
        model="Button",
    )
    entry = await _setup(
        hass,
        [
            ConfigSubentryData(
                data={
                    "name": "Hal knop",
                    "type": "button",
                    "source_primary": "oude_knop",
                    "event_types": ["single"],
                },
                subentry_type="logical_device",
                title="Hal knop",
                unique_id=None,
            )
        ],
    )
    zigbee = entry.runtime_data.zigbee
    zigbee.mqtt_available = True
    zigbee.devices_received = True
    zigbee.bridge_state = "online"
    zigbee.devices = {
        "oude_knop": {
            "friendly_name": "oude_knop",
            "type": "EndDevice",
            "actions": ["single"],
            "ieee_address": "0x00124b0000000001",
        },
        "mogelijke_vervanger": {
            "friendly_name": "mogelijke_vervanger",
            "type": "EndDevice",
            "actions": ["single"],
            "ieee_address": "0x00124b0000000002",
        },
    }
    zigbee.availability = {
        "oude_knop": "offline",
        "mogelijke_vervanger": "online",
    }
    zigbee.availability_last_changed = {
        "oude_knop": dt_util.utcnow() - timedelta(minutes=6)
    }

    assert find_replacement_candidates(hass, entry, {ignored_source.id}) == []



async def test_device_model_match_does_not_override_missing_sensor_semantics(
    hass: HomeAssistant, monkeypatch
):
    old_config = MockConfigEntry(domain="modbus", title="Modbus")
    old_config.add_to_hass(hass)
    new_config = MockConfigEntry(domain="mqtt", title="MQTT")
    new_config.add_to_hass(hass)
    registry = dr.async_get(hass)
    old_device = registry.async_get_or_create(
        config_entry_id=old_config.entry_id,
        identifiers={("modbus", "generic-sensor-old")},
        manufacturer="Example",
        model="Multi Sensor",
    )
    new_device = registry.async_get_or_create(
        config_entry_id=new_config.entry_id,
        identifiers={("mqtt", "generic-sensor-new")},
        manufacturer="Example",
        model="Multi Sensor",
    )
    old = _register_entity(
        hass, "sensor", "modbus", "generic_old", "generic_old", old_device.id
    )
    temperature = _register_entity(
        hass, "sensor", "mqtt", "temperature_new", "temperature_new", new_device.id
    )
    power = _register_entity(
        hass, "sensor", "mqtt", "power_new", "power_new", new_device.id
    )
    hass.states.async_set(old.entity_id, "unavailable")
    _age_unavailable(monkeypatch, hass, old.entity_id)
    hass.states.async_set(
        temperature.entity_id,
        "21",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )
    hass.states.async_set(power.entity_id, "100", {"unit_of_measurement": "W"})
    entry = await _setup(
        hass, [_sub("Algemene sensor", "sensor", old.entity_id)]
    )

    # The identical manufacturer/model is not enough: the old source has no
    # class or unit with which either candidate's semantics can be verified.
    assert find_replacement_candidates(hass, entry) == []



def test_zigbee_registry_index_preserves_all_duplicate_matches() -> None:
    from types import SimpleNamespace

    from custom_components.smart_device_manager.core.replacement_detection import (
        _zigbee_device_ids,
        _zigbee_registry_ids_by_ieee,
    )

    first = SimpleNamespace(
        id="first",
        identifiers={("mqtt", "zigbee2mqtt_0x00124b0000000001")},
    )
    duplicate = SimpleNamespace(
        id="duplicate",
        identifiers={("mqtt", "zigbee2mqtt_0x00124b0000000001")},
    )
    unrelated = SimpleNamespace(
        id="unrelated",
        identifiers={("mqtt", "other_device")},
    )

    class Registry:
        devices = {
            "first": first,
            "duplicate": duplicate,
            "unrelated": unrelated,
        }

        def async_get_devices(self, **_kwargs):
            raise AssertionError("Indexed lookups must not query the registry")

    registry = Registry()
    index = _zigbee_registry_ids_by_ieee(registry)

    assert _zigbee_device_ids(
        registry, "0x00124b0000000001", index
    ) == {"first", "duplicate"}
    assert _zigbee_device_ids(registry, "0x00124b0000000002", index) == set()
    assert _zigbee_device_ids(registry, None, index) == set()

    # The overview already owns this object index. Replacement detection can
    # derive its ID index from it without traversing the full HA registry again.
    shared_index = _zigbee_registry_ids_by_ieee(
        SimpleNamespace(devices={}),
        {"0x00124b0000000001": [first, duplicate]},
    )
    assert shared_index == {
        "0x00124b0000000001": {"first", "duplicate"}
    }

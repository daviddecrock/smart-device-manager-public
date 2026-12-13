"""Regression tests for the optional cumulative energy history sensor."""

from homeassistant.config_entries import ConfigSubentryData
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry

from custom_components.smart_device_manager.const import (
    CONF_CREATE_ENERGY_HISTORY,
    CONF_SOURCE_PRIMARY,
    DOMAIN,
)
from tests.test_logical import _setup


def _energy_sub(name: str, source: str):
    return ConfigSubentryData(
        data={
            "name": name,
            "type": "energy",
            CONF_SOURCE_PRIMARY: source,
            CONF_CREATE_ENERGY_HISTORY: True,
        },
        subentry_type="logical_device",
        title=name,
        unique_id=None,
    )


def _history_entity_id(hass, entry) -> str:
    registry = er.async_get(hass)
    matches = [
        item.entity_id
        for item in registry.entities.values()
        if item.platform == DOMAIN
        and item.config_entry_id == entry.entry_id
        and item.unique_id.endswith("_energy_history")
    ]
    assert len(matches) == 1
    return matches[0]


async def test_history_sensor_tracks_energy_and_survives_reload(hass):
    hass.states.async_set(
        "sensor.meter_a", "1000",
        {"device_class": "energy", "state_class": "total_increasing", "unit_of_measurement": "Wh"},
    )
    entry = await _setup(hass, [_energy_sub("Energiemeter", "sensor.meter_a")])
    history_id = _history_entity_id(hass, entry)

    assert float(hass.states.get(history_id).state) == 1.0
    regular_id = "sensor.sdm_energiemeter"
    assert float(hass.states.get(regular_id).state) == 1000.0
    assert hass.states.get(regular_id).attributes["unit_of_measurement"] == "Wh"
    assert hass.states.get(history_id).attributes["unit_of_measurement"] == "kWh"
    assert hass.states.get(history_id).attributes["state_class"] == "total"

    hass.states.async_set("sensor.meter_a", "1500", {"device_class": "energy", "state_class": "total_increasing", "unit_of_measurement": "Wh"})
    await hass.async_block_till_done()
    assert hass.states.get(history_id).state == "1.5"
    assert float(hass.states.get(regular_id).state) == 1500.0

    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(history_id).state == "1.5"


async def test_history_sensor_continues_across_multiple_source_replacements(hass):
    hass.states.async_set(
        "sensor.meter_a", "100",
        {"device_class": "energy", "state_class": "total", "unit_of_measurement": "kWh"},
    )
    hass.states.async_set(
        "sensor.meter_b", "12",
        {"device_class": "energy", "state_class": "total", "unit_of_measurement": "kWh"},
    )
    hass.states.async_set(
        "sensor.meter_c", "4",
        {"device_class": "energy", "state_class": "total", "unit_of_measurement": "kWh"},
    )
    entry = await _setup(hass, [_energy_sub("Energiemeter", "sensor.meter_a")])
    history_id = _history_entity_id(hass, entry)
    assert hass.states.get(history_id).state == "100.0"

    async def replace_source(new_source):
        subentry_id = next(iter(entry.subentries))
        result = await hass.config_entries.subentries.async_init(
            (entry.entry_id, "logical_device"),
            context={"source": "reconfigure", "subentry_id": subentry_id},
        )
        result = await hass.config_entries.subentries.async_configure(
            result["flow_id"],
            {"name": "Energiemeter", CONF_SOURCE_PRIMARY: new_source},
        )
        assert result["type"] == "abort"
        await hass.async_block_till_done()

    await replace_source("sensor.meter_b")
    assert hass.states.get(history_id).state == "100.0"
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(history_id).state == "100.0"
    hass.states.async_set("sensor.meter_b", "15", {"device_class": "energy", "state_class": "total", "unit_of_measurement": "kWh"})
    await hass.async_block_till_done()
    assert hass.states.get(history_id).state == "103.0"

    await replace_source("sensor.meter_c")
    assert hass.states.get(history_id).state == "103.0"
    hass.states.async_set("sensor.meter_c", "9", {"device_class": "energy", "state_class": "total", "unit_of_measurement": "kWh"})
    await hass.async_block_till_done()
    assert hass.states.get(history_id).state == "108.0"


async def test_history_sensor_handles_total_increasing_reset_without_losing_total(hass):
    hass.states.async_set(
        "sensor.reset_meter", "20",
        {"device_class": "energy", "state_class": "total_increasing", "unit_of_measurement": "kWh"},
    )
    entry = await _setup(hass, [_energy_sub("Resetmeter", "sensor.reset_meter")])
    history_id = _history_entity_id(hass, entry)

    hass.states.async_set("sensor.reset_meter", "0", {"device_class": "energy", "state_class": "total_increasing", "unit_of_measurement": "kWh"})
    await hass.async_block_till_done()
    assert hass.states.get(history_id).state == "20.0"
    assert hass.states.get(history_id).attributes["waarschuwing"] == "meter_reset_detected"

    hass.states.async_set("sensor.reset_meter", "2", {"device_class": "energy", "state_class": "total_increasing", "unit_of_measurement": "kWh"})
    await hass.async_block_till_done()
    assert hass.states.get(history_id).state == "22.0"


async def test_history_sensor_freezes_on_unexpected_total_decrease(hass):
    hass.states.async_set(
        "sensor.lifetime_meter", "20",
        {"device_class": "energy", "state_class": "total", "unit_of_measurement": "kWh"},
    )
    entry = await _setup(hass, [_energy_sub("Levensduurmeter", "sensor.lifetime_meter")])
    history_id = _history_entity_id(hass, entry)

    hass.states.async_set("sensor.lifetime_meter", "5", {"device_class": "energy", "state_class": "total", "unit_of_measurement": "kWh"})
    await hass.async_block_till_done()
    assert hass.states.get(history_id).state == "20.0"
    assert hass.states.get(history_id).attributes["waarschuwing"] == "unexpected_meter_decrease"

    # The freeze state must survive a reload; otherwise a restart could
    # silently resume from a meter value whose reset was never reconciled.
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(history_id).state == "20.0"
    assert hass.states.get(history_id).attributes["waarschuwing"] == "unexpected_meter_decrease"

    hass.states.async_set(
        "sensor.lifetime_meter", "21",
        {"device_class": "energy", "state_class": "total", "unit_of_measurement": "kWh"},
    )
    await hass.async_block_till_done()
    assert hass.states.get(history_id).state == "20.0"


async def test_history_sensor_is_not_created_when_not_opted_in(hass):
    hass.states.async_set(
        "sensor.plain_meter", "5",
        {"device_class": "energy", "state_class": "total", "unit_of_measurement": "kWh"},
    )
    subentry = ConfigSubentryData(
        data={"name": "Gewone meter", "type": "energy", CONF_SOURCE_PRIMARY: "sensor.plain_meter"},
        subentry_type="logical_device",
        title="Gewone meter",
        unique_id=None,
    )
    entry = await _setup(hass, [subentry])
    assert not any(
        item.platform == DOMAIN
        and item.config_entry_id == entry.entry_id
        and item.unique_id.endswith("_energy_history")
        for item in er.async_get(hass).entities.values()
    )


async def test_manual_energy_setup_offers_and_creates_optional_history_sensor(hass):
    hass.states.async_set(
        "sensor.manual_meter", "8",
        {"device_class": "energy", "state_class": "total_increasing", "unit_of_measurement": "kWh"},
    )
    entry = await _setup(hass, [])
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "logical_device"), context={"source": "user"}
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"creation_mode": "manual"}
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"name": "Handmatige meter", "type": "energy"}
    )
    assert result["step_id"] == "sources"
    keys = [str(key) for key in result["data_schema"].schema]
    assert "create_energy_history" in keys

    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {CONF_SOURCE_PRIMARY: "sensor.manual_meter", CONF_CREATE_ENERGY_HISTORY: True},
    )
    assert result["type"] == "create_entry"
    await hass.async_block_till_done()
    history_id = _history_entity_id(hass, entry)
    assert hass.states.get(history_id).state == "8.0"


async def test_automatic_device_setup_offers_each_energy_meter_independently(hass):
    physical_entry = MockConfigEntry(domain="test_meter", title="Test energy meter")
    physical_entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=physical_entry.entry_id,
        identifiers={("test_meter", "dual_energy_meter")},
        manufacturer="Test",
        model="Dual meter",
        name="Dual energy meter",
    )
    registry = er.async_get(hass)
    for object_id, name, value in (
        ("meter_import", "Netafim verbruik", "10"),
        ("meter_export", "Netafim teruglevering", "4"),
    ):
        registry.async_get_or_create(
            "sensor",
            "test_meter",
            object_id,
            suggested_object_id=object_id,
            device_id=device.id,
            original_device_class="energy",
            unit_of_measurement="kWh",
        )
        hass.states.async_set(
            f"sensor.{object_id}",
            value,
            {"device_class": "energy", "state_class": "total_increasing", "unit_of_measurement": "kWh", "friendly_name": name},
        )

    entry = await _setup(hass, [])
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "logical_device"), context={"source": "user"}
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"creation_mode": "device"}
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"device_id": device.id}
    )
    assert result["step_id"] == "device_confirm"
    keys = [str(key) for key in result["data_schema"].schema]
    assert "energy_history_sources" in keys
    energy_selector = next(
        selector
        for key, selector in result["data_schema"].schema.items()
        if str(key) == "energy_history_sources"
    )
    # HA's form frontend can submit one selected dropdown option as a scalar.
    # Validate through the complete schema, as the config-flow API does.
    normalized_input = result["data_schema"](
        {
            "name": "Dual energy meter",
            "energy_history_sources": "sensor.meter_import",
        }
    )
    assert normalized_input["energy_history_sources"] == ["sensor.meter_import"]
    assert energy_selector.serialize()["selector"]["select"]["multiple"] is True
    # The same selector must continue accepting multiple selected entities.
    assert energy_selector(
        ["sensor.meter_import", "sensor.meter_export"]
    ) == ["sensor.meter_import", "sensor.meter_export"]

    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {
            "name": "Dual energy meter",
            "energy_history_sources": ["sensor.meter_import", "sensor.meter_export"],
        },
    )
    assert result["type"] == "abort" and result["reason"] == "device_created"
    await hass.async_block_till_done()

    selected = [
        subentry for subentry in entry.subentries.values()
        if subentry.data.get(CONF_CREATE_ENERGY_HISTORY)
    ]
    assert len(selected) == 2
    assert {subentry.data[CONF_SOURCE_PRIMARY] for subentry in selected} == {
        "sensor.meter_import",
        "sensor.meter_export",
    }
    assert len([
        item for item in registry.entities.values()
        if item.platform == DOMAIN
        and item.config_entry_id == entry.entry_id
        and item.unique_id.endswith("_energy_history")
    ]) == 2


async def test_existing_energy_device_can_enable_history_later(hass):
    hass.states.async_set(
        "sensor.later_meter", "6",
        {"device_class": "energy", "state_class": "total_increasing", "unit_of_measurement": "kWh"},
    )
    entry = await _setup(
        hass,
        [
            ConfigSubentryData(
                data={"name": "Later meter", "type": "energy", CONF_SOURCE_PRIMARY: "sensor.later_meter"},
                subentry_type="logical_device",
                title="Later meter",
                unique_id=None,
            )
        ],
    )
    subentry_id = next(iter(entry.subentries))
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "logical_device"),
        context={"source": "reconfigure", "subentry_id": subentry_id},
    )
    assert result["step_id"] == "reconfigure"
    keys = [str(key) for key in result["data_schema"].schema]
    assert "create_energy_history" in keys

    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {
            "name": "Later meter",
            CONF_SOURCE_PRIMARY: "sensor.later_meter",
            CONF_CREATE_ENERGY_HISTORY: True,
        },
    )
    assert result["type"] == "abort"
    await hass.async_block_till_done()
    history_id = _history_entity_id(hass, entry)
    assert hass.states.get(history_id).state == "6.0"


async def test_automatic_device_setup_with_empty_history_selection_creates_no_history_sensor(
    hass,
):
    physical_entry = MockConfigEntry(domain="test_meter", title="Test energy meter")
    physical_entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=physical_entry.entry_id,
        identifiers={("test_meter", "single_energy_meter")},
        manufacturer="Test",
        model="Single meter",
        name="Single energy meter",
    )
    registry = er.async_get(hass)
    registry.async_get_or_create(
        "sensor",
        "test_meter",
        "meter_energy",
        suggested_object_id="meter_energy",
        device_id=device.id,
        original_device_class="energy",
        unit_of_measurement="kWh",
    )
    hass.states.async_set(
        "sensor.meter_energy",
        "0",
        {
            "device_class": "energy",
            "state_class": "total_increasing",
            "unit_of_measurement": "kWh",
            "friendly_name": "Meter energie",
        },
    )

    entry = await _setup(hass, [])
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "logical_device"), context={"source": "user"}
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"creation_mode": "device"}
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"device_id": device.id}
    )
    assert result["step_id"] == "device_confirm"
    keys = [str(key) for key in result["data_schema"].schema]
    assert "energy_history_sources" in keys

    # Leaving the optional multi-select empty is the normal, safe default.
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"name": "Single energy meter"}
    )
    assert result["type"] == "abort" and result["reason"] == "device_created"
    await hass.async_block_till_done()

    assert not any(
        subentry.data.get(CONF_CREATE_ENERGY_HISTORY)
        for subentry in entry.subentries.values()
    )
    assert not any(
        item.platform == DOMAIN
        and item.config_entry_id == entry.entry_id
        and item.unique_id.endswith("_energy_history")
        for item in registry.entities.values()
    )
    regular_energy_id = "sensor.sdm_single_energy_meter"
    assert hass.states.get(regular_energy_id) is not None
    assert hass.states.get(regular_energy_id).state == "0.0"

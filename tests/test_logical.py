from types import MappingProxyType

from homeassistant.config_entries import ConfigSubentry, ConfigSubentryData
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import (
    MockConfigEntry,
)

from custom_components.smart_device_manager.const import (
    CONF_LOGICAL_DEVICE_ORIGIN_ID,
    CONF_LOGICAL_DEVICE_ORIGIN_SOURCE_ID,
    CONF_LOGICAL_DEVICE_PARENT_ID,
    CONF_PARTIAL_MIGRATION_DEVICE,
    CONF_SOURCE_PRIMARY,
    DOMAIN,
)


def _sub(name, type_, primary, fallback=None, parent_id=None):
    data = {"name": name, "type": type_, "source_primary": primary}
    if fallback:
        data["source_fallback"] = fallback
    if parent_id:
        data["logical_device_parent_id"] = parent_id
    return ConfigSubentryData(
        data=data, subentry_type="logical_device", title=name, unique_id=None
    )


async def _setup(hass: HomeAssistant, subentries) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN, title="Smart Device Manager", data={}, subentries_data=subentries
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_core_sensors(hass: HomeAssistant) -> None:
    await _setup(hass, [])
    assert hass.states.get("sensor.smart_device_manager_apparaten") is not None or any(
        s.entity_id.startswith("sensor.smart_device_manager") for s in hass.states.async_all()
    )
    names = [s.entity_id for s in hass.states.async_all("sensor")]
    print(names)
    assert len(names) >= 4


async def test_logical_switch_unavailable_without_reserve_source(hass: HomeAssistant) -> None:
    hass.states.async_set("switch.tablet_oplader", "on")
    hass.states.async_set("switch.tablet_oplader_reserve", "off")
    await _setup(
        hass,
        [_sub("Tablet oplader", "switch", "switch.tablet_oplader", "switch.tablet_oplader_reserve")],
    )
    state = hass.states.get("switch.sdm_tablet_oplader")
    assert state is not None, [s.entity_id for s in hass.states.async_all("switch")]
    assert state.state == "on"
    assert state.attributes["bron_actief"] == "switch.tablet_oplader"

    # commando gaat enkel naar de actieve bron
    calls = []
    hass.bus.async_listen("call_service", lambda e: calls.append(e.data["service_data"].get("entity_id")))
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": "switch.sdm_tablet_oplader"}, blocking=True
    )
    await hass.async_block_till_done()
    targets = [c for c in calls if c != "switch.sdm_tablet_oplader" and c != ["switch.sdm_tablet_oplader"]]
    assert targets == ["switch.tablet_oplader"], calls

    # Hoofdbron valt uit: SDM schakelt niet over op de oude reservebron.
    hass.states.async_set("switch.tablet_oplader", "unavailable")
    await hass.async_block_till_done()
    state = hass.states.get("switch.sdm_tablet_oplader")
    assert state.state == "unavailable"
    assert hass.states.get("switch.tablet_oplader_reserve").state == "off"

    # Herstel van de geconfigureerde bron herstelt dezelfde SDM-entiteit.
    hass.states.async_set("switch.tablet_oplader", "on")
    await hass.async_block_till_done()
    state = hass.states.get("switch.sdm_tablet_oplader")
    assert state.state == "on"
    assert state.attributes["bron_actief"] == "switch.tablet_oplader"


async def test_logical_temperature(hass: HomeAssistant) -> None:
    hass.states.async_set(
        "sensor.thermo_a", "21.4", {"unit_of_measurement": "°C", "device_class": "temperature", "state_class": "measurement"}
    )
    hass.states.async_set(
        "sensor.thermo_b", "19.0", {"unit_of_measurement": "°C", "device_class": "temperature"}
    )
    await _setup(hass, [_sub("Living temperatuur", "temperature", "sensor.thermo_a", "sensor.thermo_b")])
    state = hass.states.get("sensor.sdm_living_temperatuur")
    assert state is not None
    assert float(state.state) == 21.4
    assert state.attributes["unit_of_measurement"] == "°C"
    assert state.attributes["device_class"] == "temperature"
    hass.states.async_set("sensor.thermo_a", "unavailable")
    await hass.async_block_till_done()
    assert hass.states.get("sensor.sdm_living_temperatuur").state == "unavailable"


async def test_unique_id_stable_after_reconfigure(hass: HomeAssistant) -> None:
    hass.states.async_set("sensor.old", "10", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.new", "55", {"unit_of_measurement": "W"})
    entry = await _setup(hass, [_sub("Wasmachine", "power", "sensor.old")])
    registry = er.async_get(hass)
    before = registry.async_get("sensor.sdm_wasmachine")
    assert before is not None
    subentry_id = next(iter(entry.subentries))

    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "logical_device"),
        context={"source": "reconfigure", "subentry_id": subentry_id},
    )
    assert result["type"] == "form" and result["step_id"] == "reconfigure"
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {"name": "Wasmachine", "source_primary": "sensor.new"},
    )
    assert result["type"] == "abort" and result["reason"] == "reconfigure_successful", result
    await hass.async_block_till_done()

    after = registry.async_get("sensor.sdm_wasmachine")
    assert after is not None and after.unique_id == before.unique_id
    assert float(hass.states.get("sensor.sdm_wasmachine").state) == 55.0


async def test_add_flow_and_validation(hass: HomeAssistant) -> None:
    hass.states.async_set("switch.a", "on")
    entry = await _setup(hass, [])
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "logical_device"), context={"source": "user"}
    )
    assert result["step_id"] == "user"
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"creation_mode": "manual"}
    )
    assert result["step_id"] == "manual"
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"name": "Test lamp", "type": "switch"}
    )
    assert result["step_id"] == "sources"
    keys = [str(key) for key in result["data_schema"].schema]
    assert "source_primary" in keys
    assert "source_fallback" not in keys
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"source_primary": "switch.a"}
    )
    assert result["type"] == "create_entry", result
    await hass.async_block_till_done()
    assert hass.states.get("switch.sdm_test_lamp") is not None


def test_only_button_logical_devices_offer_an_additional_physical_source() -> None:
    from custom_components.smart_device_manager.config_flow import _source_schema
    from custom_components.smart_device_manager.const import LOGICAL_TYPES

    for type_key in LOGICAL_TYPES:
        options = ["knop_a", "knop_b"] if type_key == "button" else None
        keys = [str(key) for key in _source_schema(type_key, False, options).schema]
        assert ("source_fallback" in keys) is (type_key == "button"), type_key


def test_zigbee_button_sources_compare_ieee_identity(hass: HomeAssistant) -> None:
    from custom_components.smart_device_manager.config_flow import _same_physical_device

    devices = {
        "primary": {"ieee_address": "0x00124b0000000001"},
        "same_device_fallback": {"ieee_address": "0x00124b0000000001"},
        "separate_fallback": {"ieee_address": "0x00124b0000000002"},
        "unknown_fallback": {},
    }

    assert _same_physical_device(
        hass, "primary", "same_device_fallback", devices
    )
    assert not _same_physical_device(
        hass, "primary", "separate_fallback", devices
    )
    assert not _same_physical_device(
        hass, "primary", "unknown_fallback", devices
    )


async def test_energy_has_no_fallback_field(hass: HomeAssistant) -> None:
    entry = await _setup(hass, [])
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "logical_device"), context={"source": "user"}
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"creation_mode": "manual"}
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"name": "Verbruik", "type": "energy"}
    )
    keys = [str(k) for k in result["data_schema"].schema]
    assert "source_fallback" not in keys and "source_primary" in keys

async def test_logical_switch_recovers_when_primary_source_returns(hass: HomeAssistant) -> None:
    hass.states.async_set("switch.primary", "unavailable")
    hass.states.async_set("switch.fallback", "on")
    entry = await _setup(
        hass,
        [
            _sub("Herstel hoofdbron", "switch", "switch.primary")
        ],
    )

    logical_id = "switch.sdm_herstel_hoofdbron"
    state = hass.states.get(logical_id)
    assert state is not None
    assert state.state == "unavailable"

    # Zodra de expliciete hoofdbron
    # terugkomt, herstelt dezelfde logische entiteit zonder bronwisseling.
    hass.states.async_set("switch.primary", "off")
    await hass.async_block_till_done()

    state = hass.states.get(logical_id)
    assert state is not None
    assert state.state == "off"
    assert state.attributes["bron_actief"] == "switch.primary"

    # Een opdracht gaat na herstel uitsluitend naar de primaire bron.
    calls = []
    hass.bus.async_listen(
        "call_service",
        lambda event: calls.append(event.data["service_data"].get("entity_id")),
    )
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": logical_id}, blocking=True
    )
    await hass.async_block_till_done()

    source_targets = [
        target
        for target in calls
        if target not in (logical_id, [logical_id])
    ]
    assert source_targets == ["switch.primary"], calls

    # De logische entity_id en unique_id blijven ongewijzigd.
    registry = er.async_get(hass)
    registered = registry.async_get(logical_id)
    assert registered is not None
    assert registered.unique_id == next(iter(entry.subentries))

async def test_replacing_physical_source_keeps_logical_entity_and_routes_commands(hass: HomeAssistant) -> None:
    hass.states.async_set("switch.old_relay", "off")
    hass.states.async_set("switch.new_relay", "on")
    entry = await _setup(
        hass,
        [_sub("Werkbank verlichting", "switch", "switch.old_relay")],
    )
    logical_id = "switch.sdm_werkbank_verlichting"
    registry = er.async_get(hass)
    before = registry.async_get(logical_id)
    assert before is not None
    original_unique_id = before.unique_id

    subentry_id = next(iter(entry.subentries))
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "logical_device"),
        context={"source": "reconfigure", "subentry_id": subentry_id},
    )
    assert result["type"] == "form" and result["step_id"] == "reconfigure"
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {"name": "Werkbank verlichting", "source_primary": "switch.new_relay"},
    )
    assert result["type"] == "abort" and result["reason"] == "reconfigure_successful", result
    await hass.async_block_till_done()

    state = hass.states.get(logical_id)
    assert state is not None
    assert state.state == "on"
    assert state.attributes["bron_actief"] == "switch.new_relay"

    after = registry.async_get(logical_id)
    assert after is not None
    assert after.unique_id == original_unique_id
    assert after.unique_id == subentry_id

    calls = []
    hass.bus.async_listen(
        "call_service",
        lambda event: calls.append(event.data["service_data"].get("entity_id")),
    )
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": logical_id}, blocking=True
    )
    await hass.async_block_till_done()
    source_targets = [
        target
        for target in calls
        if target not in (logical_id, [logical_id])
    ]
    assert source_targets == ["switch.new_relay"], calls

async def test_integration_reload_preserves_logical_entity_identity(hass: HomeAssistant) -> None:
    hass.states.async_set("switch.reload_source", "on")
    entry = await _setup(
        hass,
        [_sub("Herlaad test", "switch", "switch.reload_source")],
    )
    logical_id = "switch.sdm_herlaad_test"
    registry = er.async_get(hass)
    before = registry.async_get(logical_id)
    assert before is not None
    original_unique_id = before.unique_id

    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    state = hass.states.get(logical_id)
    assert state is not None
    assert state.state == "on"
    assert state.attributes["bron_actief"] == "switch.reload_source"

    after = registry.async_get(logical_id)
    assert after is not None
    assert after.unique_id == original_unique_id

    matching_states = [
        item.entity_id
        for item in hass.states.async_all("switch")
        if item.entity_id == logical_id
    ]
    assert matching_states == [logical_id]


async def test_logical_source_unknown_during_startup_then_recovers(hass: HomeAssistant) -> None:
    """Unknown startup states are unavailable; a recovered primary regains priority."""
    hass.states.async_set("switch.startup_primary", "unknown")
    hass.states.async_set("switch.startup_fallback", "unknown")
    await _setup(
        hass,
        [
            _sub(
                "Opstart herstel",
                "switch",
                "switch.startup_primary",
            )
        ],
    )
    logical_id = "switch.sdm_opstart_herstel"
    state = hass.states.get(logical_id)
    assert state is not None and state.state == "unavailable"

    # De oude reservebron komt online, maar wordt niet automatisch gebruikt.
    hass.states.async_set("switch.startup_fallback", "on")
    await hass.async_block_till_done()
    state = hass.states.get(logical_id)
    assert state is not None and state.state == "unavailable"

    # Zodra de expliciet geconfigureerde primaire bron geldig is, herstelt SDM.
    hass.states.async_set("switch.startup_primary", "off")
    await hass.async_block_till_done()
    state = hass.states.get(logical_id)
    assert state is not None and state.state == "off"
    assert state.attributes["bron_actief"] == "switch.startup_primary"

    # Bij een volledige uitval blijft de logische entiteit unavailable.
    hass.states.async_set("switch.startup_primary", "unknown")
    hass.states.async_set("switch.startup_fallback", "unknown")
    await hass.async_block_till_done()
    assert hass.states.get(logical_id).state == "unavailable"


async def test_generic_sensor_uses_only_its_explicit_primary_source(hass: HomeAssistant) -> None:
    hass.states.async_set(
        "sensor.energy_counter",
        "100",
        {"unit_of_measurement": "kWh", "device_class": "energy", "state_class": "total_increasing"},
    )
    entry = await _setup(hass, [])
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "logical_device"), context={"source": "user"}
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"creation_mode": "manual"}
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"name": "Energiemeting", "type": "sensor"}
    )
    keys = [str(key) for key in result["data_schema"].schema]
    assert "source_primary" in keys
    assert "source_fallback" not in keys
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"source_primary": "sensor.energy_counter"}
    )
    assert result["type"] == "create_entry", result
    # Allow the config entry setup scheduled by the flow to finish before
    # unloading it; otherwise HA rejects unload during SETUP_IN_PROGRESS.
    await hass.async_block_till_done()
    # Stop the config-entry coordinator so its debounced refresh timer is cancelled.
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_add_capability_to_existing_logical_parent_shares_ha_device(hass: HomeAssistant, caplog) -> None:
    hass.states.async_set("switch.parent_relay", "off")
    hass.states.async_set("sensor.parent_temperature", "21.5", {"unit_of_measurement": "°C"})
    entry = await _setup(hass, [])

    first = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "logical_device"), context={"source": "user"}
    )
    await hass.config_entries.subentries.async_configure(
        first["flow_id"], {"creation_mode": "manual"}
    )
    await hass.config_entries.subentries.async_configure(
        first["flow_id"], {"name": "Werkbank", "type": "switch"}
    )
    first_result = await hass.config_entries.subentries.async_configure(
        first["flow_id"], {"source_primary": "switch.parent_relay"}
    )
    assert first_result["type"] == "create_entry", first_result
    await hass.async_block_till_done()
    parent_id = next(iter(entry.subentries))

    second = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "logical_device"), context={"source": "user"}
    )
    await hass.config_entries.subentries.async_configure(
        second["flow_id"], {"creation_mode": "manual"}
    )
    user_form = await hass.config_entries.subentries.async_configure(
        second["flow_id"],
        {"name": "Werkbank temperatuur", "type": "temperature", "logical_device_parent_id": parent_id},
    )
    assert user_form["step_id"] == "sources"
    second_result = await hass.config_entries.subentries.async_configure(
        second["flow_id"], {"source_primary": "sensor.parent_temperature"}
    )
    assert second_result["type"] == "create_entry", second_result
    await hass.async_block_till_done()

    entity_registry = er.async_get(hass)
    switch = entity_registry.async_get("switch.sdm_werkbank")
    temperature = entity_registry.async_get("sensor.sdm_werkbank_temperatuur")
    assert switch is not None and temperature is not None
    assert switch.unique_id != temperature.unique_id
    assert switch.device_id == temperature.device_id
    # Logical capability entities belong to the integration config entry,
    # not separate subentries. This prevents HA from moving the shared device
    # between subentries as each capability platform is loaded.
    assert switch.config_subentry_id == parent_id
    assert temperature.config_subentry_id == parent_id
    device = dr.async_get(hass).async_get(switch.device_id)
    assert device is not None
    assert device.config_subentry_id == parent_id
    assert (DOMAIN, parent_id) in device.identifiers
    assert "assigns an existing device to a different config subentry" not in caplog.text
    child = next(item for key, item in entry.subentries.items() if key != parent_id)
    assert child.data["logical_device_parent_id"] == parent_id

    # The overview payload is the source for both the tab badge and overview KPI.
    # It must expose one shared parent ID for all capabilities in this logical device.
    from custom_components.smart_device_manager.overview import async_build_overview

    overview = await async_build_overview(
        hass,
        entry,
        include_discovery=False,
        include_logical_details=True,
        include_logbook=False,
    )
    logical_rows = overview["logical_devices"]
    assert len(logical_rows) == 2
    assert {item["parent_id"] for item in logical_rows} == {parent_id}
    assert overview["performance"]["counts"]["logical_devices"] == 1



async def test_source_signature_is_persisted_for_future_physical_replacement(hass):
    """Store source identity while the original registry metadata is still available."""
    from homeassistant.helpers import entity_registry as er

    registry = er.async_get(hass)
    source_entry = registry.async_get_or_create(
        "sensor", "test", "signature-source", suggested_object_id="signature_source"
    )
    hass.states.async_set(
        source_entry.entity_id, "21.5",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )
    entry = await _setup(hass, [])
    flow = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "logical_device"), context={"source": "user"}
    )
    await hass.config_entries.subentries.async_configure(
        flow["flow_id"], {"creation_mode": "manual"}
    )
    result = await hass.config_entries.subentries.async_configure(
        flow["flow_id"], {"name": "Signatuur test", "type": "temperature"}
    )
    assert result["step_id"] == "sources"
    result = await hass.config_entries.subentries.async_configure(
        flow["flow_id"], {"source_primary": "sensor.signature_source"}
    )
    assert result["type"] == "create_entry", result
    subentry = next(iter(entry.subentries.values()))
    signature = subentry.data["source_signature"]
    assert signature["domain"] == "sensor"
    assert signature["device_class"] == "temperature"
    assert signature["unit"] == "°C"
    await hass.async_block_till_done()
    assert await hass.config_entries.async_unload(entry.entry_id)



async def test_suspended_logical_switch_never_controls_old_physical_source(hass):
    """A preserved entity is unavailable and cannot send commands to its old source."""
    from homeassistant.exceptions import HomeAssistantError

    hass.states.async_set("switch.old_preserved_relay", "off")
    entry = await _setup(
        hass, [_sub("Bewaarde schakelaar", "switch", "switch.old_preserved_relay")]
    )
    subentry_id = next(iter(entry.subentries))
    subentry = entry.subentries[subentry_id]
    hass.config_entries.async_update_subentry(
        entry,
        subentry,
        data={
            **subentry.data,
            "source_suspended": True,
            "source_signature": {"domain": "switch"},
        },
    )
    await hass.async_block_till_done()

    logical_id = "switch.sdm_bewaarde_schakelaar"
    state = hass.states.get(logical_id)
    assert state is not None and state.state == "unavailable"
    try:
        await hass.services.async_call(
            "switch", "turn_on", {"entity_id": logical_id}, blocking=True
        )
    except HomeAssistantError:
        pass
    assert hass.states.get("switch.old_preserved_relay").state == "off"


async def test_legacy_logical_subentries_remain_separate_parents(hass: HomeAssistant) -> None:
    hass.states.async_set("switch.legacy_a", "on")
    hass.states.async_set("switch.legacy_b", "off")
    await _setup(
        hass,
        [_sub("Legacy A", "switch", "switch.legacy_a"), _sub("Legacy B", "switch", "switch.legacy_b")],
    )
    registry = er.async_get(hass)
    first = registry.async_get("switch.sdm_legacy_a")
    second = registry.async_get("switch.sdm_legacy_b")
    assert first is not None and second is not None
    assert first.device_id != second.device_id



async def test_overview_initial_config_sources_load_concurrently(
    hass: HomeAssistant, monkeypatch
) -> None:
    """Independent config scans overlap instead of delaying each other."""
    import asyncio

    from custom_components.smart_device_manager import overview

    started: set[str] = set()
    all_started = asyncio.Event()
    text_index = object()
    include_graph = {"scan_status": "complete"}
    directory_scan = {"scan_status": "complete"}

    async def controlled_load(name: str, result):
        started.add(name)
        if len(started) == 3:
            all_started.set()
        await asyncio.wait_for(all_started.wait(), timeout=1)
        return result

    monkeypatch.setattr(
        overview,
        "async_create_text_index",
        lambda _hass: controlled_load("text_index", text_index),
    )
    monkeypatch.setattr(
        overview,
        "async_discover_yaml_include_graph",
        lambda _hass: controlled_load("include_graph", include_graph),
    )
    monkeypatch.setattr(
        overview,
        "async_discover_yaml_files",
        lambda _hass: controlled_load("directory_scan", directory_scan),
    )

    actual = await overview._load_overview_inputs(hass, include_discovery=True)

    assert started == {"text_index", "include_graph", "directory_scan"}
    assert actual[0] is text_index
    assert actual[1] is include_graph
    assert actual[2] is directory_scan
    assert set(actual[3]) == {
        "text_index_ms",
        "yaml_include_graph_ms",
        "yaml_directory_scan_ms",
    }


async def test_overview_without_discovery_only_loads_text_index(
    hass: HomeAssistant, monkeypatch
) -> None:
    """Partial overview callers do not trigger either YAML filesystem scan."""
    from custom_components.smart_device_manager import overview

    text_index = object()
    called = []

    async def load_text_index(_hass):
        called.append("text_index")
        return text_index

    async def unexpected_yaml_scan(_hass):
        raise AssertionError("YAML scans must stay disabled")

    monkeypatch.setattr(overview, "async_create_text_index", load_text_index)
    monkeypatch.setattr(
        overview, "async_discover_yaml_include_graph", unexpected_yaml_scan
    )
    monkeypatch.setattr(
        overview, "async_discover_yaml_files", unexpected_yaml_scan
    )

    actual = await overview._load_overview_inputs(hass, include_discovery=False)

    assert called == ["text_index"]
    assert actual[0] is text_index
    assert actual[1]["scan_status"] == "not_loaded"
    assert actual[2]["scan_status"] == "not_loaded"
    assert set(actual[3]) == {"text_index_ms"}



async def test_overview_yaml_and_dashboard_discovery_run_concurrently(
    hass: HomeAssistant, monkeypatch
) -> None:
    """Independent dashboard inventory overlaps without sharing the YAML cache."""
    import asyncio

    from custom_components.smart_device_manager import overview

    started: set[str] = set()
    all_started = asyncio.Event()
    yaml_result = (
        {"references": [], "device_references": []},
        {"references": [], "files": []},
        {"yaml_reference_analysis_ms": 1.0, "blueprint_analysis_ms": 1.0},
    )
    dashboard_result = ({}, {"scanned": [], "skipped": []}, {"references": []})

    async def controlled(name: str, result):
        started.add(name)
        if len(started) == 2:
            all_started.set()
        await asyncio.wait_for(all_started.wait(), timeout=1)
        return result

    async def load_yaml(_hass, _graph, _directory):
        return await controlled("yaml", yaml_result)

    async def load_dashboards(_hass, entity_ids):
        assert entity_ids == {"switch.sdm_test"}
        return await controlled("dashboards", dashboard_result)

    monkeypatch.setattr(overview, "_load_yaml_discovery", load_yaml)
    monkeypatch.setattr(overview, "async_inventory_dashboards", load_dashboards)

    actual = await overview._load_discovery_and_dashboards(
        hass,
        {"reachable_files": [], "_parsed_documents": {}},
        {"files": []},
        {"switch.sdm_test"},
    )

    assert started == {"yaml", "dashboards"}
    assert actual[0][0] is yaml_result[0]
    assert actual[0][1] is yaml_result[1]
    assert actual[1][0] is dashboard_result
    assert actual[1][1] >= 0

async def test_physical_device_flow_creates_all_capabilities_together(
    hass: HomeAssistant,
    monkeypatch,
) -> None:
    """One selected HA device becomes one SDM parent with every supported source."""
    mqtt_entry = MockConfigEntry(domain="hue", title="Philips Hue")
    mqtt_entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=mqtt_entry.entry_id,
        identifiers={("hue", "hue-motion-sensor")},
        manufacturer="Signify",
        model="Hue motion sensor",
        name="Philips Hue Motion Sensor",
    )
    registry = er.async_get(hass)
    registry.async_get_or_create(
        "binary_sensor",
        "hue",
        "motion",
        suggested_object_id="hue_motion",
        device_id=device.id,
    )
    registry.async_get_or_create(
        "sensor",
        "hue",
        "temperature",
        suggested_object_id="hue_temperature",
        device_id=device.id,
    )
    hass.states.async_set(
        "binary_sensor.hue_motion",
        "off",
        {"device_class": "motion", "friendly_name": "Beweging"},
    )
    hass.states.async_set(
        "sensor.hue_temperature",
        "20.5",
        {
            "device_class": "temperature",
            "unit_of_measurement": "°C",
            "friendly_name": "Temperatuur",
        },
    )

    entry = await _setup(hass, [])
    reload_calls = []
    original_reload = hass.config_entries.async_reload

    async def counted_reload(entry_id):
        reload_calls.append(entry_id)
        return await original_reload(entry_id)

    monkeypatch.setattr(
        hass.config_entries, "async_reload", counted_reload
    )
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "logical_device"), context={"source": "user"}
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"creation_mode": "device"}
    )
    assert result["type"] == "form" and result["step_id"] == "device"

    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"device_id": device.id}
    )
    assert result["type"] == "form" and result["step_id"] == "device_confirm"
    assert "Beweging" in result["description_placeholders"]["capability_list"]
    assert "Temperatuur" in result["description_placeholders"]["capability_list"]

    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"name": "Hue bewegingssensor"}
    )
    assert result["type"] == "abort" and result["reason"] == "device_created"
    await hass.async_block_till_done()
    assert reload_calls == [entry.entry_id], "the complete device group should trigger one SDM reload"

    assert len(entry.subentries) == 2
    roots = [
        item for item in entry.subentries.values()
        if not item.data.get("logical_device_parent_id")
    ]
    children = [
        item for item in entry.subentries.values()
        if item.data.get("logical_device_parent_id")
    ]
    assert len(roots) == 1
    assert len(children) == 1
    root = roots[0]
    assert root.unique_id == f"ha_device:{device.id}"
    assert children[0].data["logical_device_parent_id"] == root.subentry_id

    logical_states = [
        state for state in hass.states.async_all()
        if state.attributes.get("bron_actief") in {
            "binary_sensor.hue_motion",
            "sensor.hue_temperature",
        }
    ]
    assert {state.attributes["bron_actief"] for state in logical_states} == {
        "binary_sensor.hue_motion",
        "sensor.hue_temperature",
    }
    assert len(logical_states) == 2
    original_entity_ids = {state.entity_id for state in logical_states}
    original_subentry_ids = set(entry.subentries)

    # A full SDM reload must retain the whole capability group and its entity IDs.
    monkeypatch.undo()
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert set(entry.subentries) == original_subentry_ids
    reloaded_logical_states = [
        state for state in hass.states.async_all()
        if state.attributes.get("bron_actief") in {
            "binary_sensor.hue_motion",
            "sensor.hue_temperature",
        }
    ]
    assert {state.entity_id for state in reloaded_logical_states} == original_entity_ids
    assert len(reloaded_logical_states) == 2

    duplicate = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "logical_device"), context={"source": "user"}
    )
    duplicate = await hass.config_entries.subentries.async_configure(
        duplicate["flow_id"], {"creation_mode": "device"}
    )
    duplicate = await hass.config_entries.subentries.async_configure(
        duplicate["flow_id"], {"device_id": device.id}
    )
    assert duplicate["type"] == "abort"
    assert duplicate["reason"] == "device_sources_already_linked"
    assert len(entry.subentries) == 2

async def test_device_flow_creates_nothing_when_a_supported_sibling_is_unavailable(
    hass: HomeAssistant,
) -> None:
    """The device workflow must not silently create only part of a sensor."""
    mqtt_entry = MockConfigEntry(domain="hue", title="Philips Hue")
    mqtt_entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=mqtt_entry.entry_id,
        identifiers={("hue", "incomplete-motion-sensor")},
        manufacturer="Signify",
        model="Motion sensor",
        name="Hue motion sensor",
    )
    registry = er.async_get(hass)
    registry.async_get_or_create(
        "binary_sensor", "hue", "motion",
        suggested_object_id="hue_incomplete_motion", device_id=device.id,
    )
    registry.async_get_or_create(
        "sensor", "hue", "temperature",
        suggested_object_id="hue_incomplete_temperature", device_id=device.id,
    )
    hass.states.async_set(
        "binary_sensor.hue_incomplete_motion", "off", {"device_class": "motion"}
    )
    hass.states.async_set("sensor.hue_incomplete_temperature", "unavailable")

    entry = await _setup(hass, [])
    flow = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "logical_device"), context={"source": "user"}
    )
    result = await hass.config_entries.subentries.async_configure(
        flow["flow_id"], {"creation_mode": "device"}
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"device_id": device.id}
    )

    assert result["type"] == "abort"
    assert result["reason"] == "device_inventory_incomplete"
    assert entry.subentries == {}
    assert not any(
        state.attributes.get("bron_actief") in {
            "binary_sensor.hue_incomplete_motion",
            "sensor.hue_incomplete_temperature",
        }
        for state in hass.states.async_all()
    )

async def test_device_flow_does_not_partially_save_if_bulk_update_fails(
    hass: HomeAssistant,
    monkeypatch,
) -> None:
    """A failed bulk update must leave the config entry unchanged."""
    mqtt_entry = MockConfigEntry(domain="hue", title="Philips Hue")
    mqtt_entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=mqtt_entry.entry_id,
        identifiers={("hue", "rollback-motion-sensor")},
        manufacturer="Signify",
        model="Motion sensor",
        name="Hue motion sensor",
    )
    registry = er.async_get(hass)
    registry.async_get_or_create(
        "binary_sensor", "hue", "motion",
        suggested_object_id="hue_rollback_motion", device_id=device.id,
    )
    registry.async_get_or_create(
        "sensor", "hue", "temperature",
        suggested_object_id="hue_rollback_temperature", device_id=device.id,
    )
    hass.states.async_set(
        "binary_sensor.hue_rollback_motion", "off", {"device_class": "motion"}
    )
    hass.states.async_set(
        "sensor.hue_rollback_temperature", "20.0",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )

    entry = await _setup(hass, [])
    original_bulk_update = hass.config_entries._async_update_entry
    update_calls = 0

    def fail_bulk_update(config_entry, **kwargs):
        nonlocal update_calls
        if "subentries" in kwargs:
            update_calls += 1
            assert len(kwargs["subentries"]) == 2
            raise RuntimeError("controlled bulk-update failure")
        return original_bulk_update(config_entry, **kwargs)

    monkeypatch.setattr(
        hass.config_entries, "_async_update_entry", fail_bulk_update
    )
    flow = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "logical_device"), context={"source": "user"}
    )
    result = await hass.config_entries.subentries.async_configure(
        flow["flow_id"], {"creation_mode": "device"}
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"device_id": device.id}
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"name": "Hue rollback test"}
    )

    assert result["type"] == "abort"
    assert result["reason"] == "device_create_failed"
    await hass.async_block_till_done()
    assert update_calls == 1
    assert entry.subentries == {}
    assert not any(
        state.attributes.get("bron_actief") in {
            "binary_sensor.hue_rollback_motion",
            "sensor.hue_rollback_temperature",
        }
        for state in hass.states.async_all()
    )


async def test_device_flow_extends_existing_logical_parent_with_missing_capabilities(
    hass: HomeAssistant,
) -> None:
    """A partly linked physical device extends its existing SDM parent."""
    hue_entry = MockConfigEntry(domain="hue", title="Philips Hue")
    hue_entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=hue_entry.entry_id,
        identifiers={("hue", "partial-motion-sensor")},
        manufacturer="Signify",
        model="Hue motion sensor",
        name="Hue motion sensor",
    )
    registry = er.async_get(hass)
    registry.async_get_or_create(
        "binary_sensor", "hue", "motion",
        suggested_object_id="hue_partial_motion", device_id=device.id,
    )
    registry.async_get_or_create(
        "sensor", "hue", "temperature",
        suggested_object_id="hue_partial_temperature", device_id=device.id,
    )
    hass.states.async_set(
        "binary_sensor.hue_partial_motion", "off", {"device_class": "motion"}
    )
    hass.states.async_set(
        "sensor.hue_partial_temperature", "20.5",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )

    entry = await _setup(
        hass, [_sub("Hue beweging", "binary_sensor", "binary_sensor.hue_partial_motion")]
    )
    parent_id = next(iter(entry.subentries))
    flow = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "logical_device"), context={"source": "user"}
    )
    result = await hass.config_entries.subentries.async_configure(
        flow["flow_id"], {"creation_mode": "device"}
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"device_id": device.id}
    )
    assert result["type"] == "form" and result["step_id"] == "device_confirm"
    assert "Temperatuur" in result["description_placeholders"]["capability_list"]
    assert "Beweging" not in result["description_placeholders"]["capability_list"]

    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"name": "Hue bewegingssensor"}
    )
    assert result["type"] == "abort" and result["reason"] == "device_created"
    await hass.async_block_till_done()

    assert len(entry.subentries) == 2
    child = next(
        item for key, item in entry.subentries.items() if key != parent_id
    )
    assert child.data["logical_device_parent_id"] == parent_id
    assert child.data["source_primary"] == "sensor.hue_partial_temperature"
    assert child.unique_id is None

    entity_registry = er.async_get(hass)
    motion_state = next(
        state for state in hass.states.async_all()
        if state.attributes.get("bron_actief") == "binary_sensor.hue_partial_motion"
    )
    temperature_state = next(
        state for state in hass.states.async_all()
        if state.attributes.get("bron_actief") == "sensor.hue_partial_temperature"
    )
    motion = entity_registry.async_get(motion_state.entity_id)
    temperature = entity_registry.async_get(temperature_state.entity_id)
    assert motion is not None and temperature is not None
    assert motion.device_id == temperature.device_id
    assert motion.config_subentry_id == parent_id
    assert temperature.config_subentry_id == parent_id



async def test_device_flow_adds_missing_capabilities_to_existing_partial_child(
    hass: HomeAssistant,
) -> None:
    """Missing capabilities of the same HA device extend the partial child."""
    hue_entry = MockConfigEntry(domain="hue", title="Philips Hue")
    hue_entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=hue_entry.entry_id,
        identifiers={("hue", "partial-child-motion-sensor")},
        manufacturer="Signify",
        model="Hue motion sensor",
        name="Hue motion sensor",
    )
    registry = er.async_get(hass)
    registry.async_get_or_create(
        "binary_sensor", "hue", "motion",
        suggested_object_id="hue_partial_child_motion", device_id=device.id,
    )
    registry.async_get_or_create(
        "sensor", "hue", "temperature",
        suggested_object_id="hue_partial_child_temperature", device_id=device.id,
    )
    hass.states.async_set(
        "binary_sensor.hue_partial_child_motion", "off", {"device_class": "motion"}
    )
    hass.states.async_set(
        "sensor.hue_partial_child_temperature", "20.5",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )

    entry = await _setup(
        hass, [_sub("Hue beweging", "binary_sensor", "binary_sensor.hue_partial_child_motion")]
    )
    origin_parent_id = next(iter(entry.subentries))
    child_root_data = {
        "name": "Hue beweging afgesplitst",
        "type": "binary_sensor",
        CONF_SOURCE_PRIMARY: "binary_sensor.hue_partial_child_motion",
        CONF_PARTIAL_MIGRATION_DEVICE: True,
        CONF_LOGICAL_DEVICE_ORIGIN_ID: origin_parent_id,
        CONF_LOGICAL_DEVICE_ORIGIN_SOURCE_ID: origin_parent_id,
    }
    child_root = ConfigSubentry(
        data=MappingProxyType(child_root_data),
        subentry_type="logical_device",
        title="Hue beweging afgesplitst",
        unique_id=None,
    )
    hass.config_entries.async_add_subentry(entry, child_root)
    await hass.async_block_till_done()

    flow = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "logical_device"), context={"source": "user"}
    )
    result = await hass.config_entries.subentries.async_configure(
        flow["flow_id"], {"creation_mode": "device"}
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"device_id": device.id}
    )
    assert result["type"] == "form" and result["step_id"] == "device_confirm"
    assert "Temperatuur" in result["description_placeholders"]["capability_list"]
    assert "Beweging" not in result["description_placeholders"]["capability_list"]

    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"name": "Hue bewegingssensor"}
    )
    assert result["type"] == "abort" and result["reason"] == "device_created"
    await hass.async_block_till_done()

    child_temperature = next(
        item for item in entry.subentries.values()
        if item.data.get(CONF_SOURCE_PRIMARY) == "sensor.hue_partial_child_temperature"
    )
    assert child_temperature.data[CONF_LOGICAL_DEVICE_PARENT_ID] == child_root.subentry_id
    assert child_temperature.data[CONF_PARTIAL_MIGRATION_DEVICE] is True
    assert child_temperature.data[CONF_LOGICAL_DEVICE_ORIGIN_ID] == origin_parent_id
    assert child_temperature.unique_id is None

    entity_registry = er.async_get(hass)
    child_motion_state = next(
        state for state in hass.states.async_all()
        if state.attributes.get("bron_actief") == "binary_sensor.hue_partial_child_motion"
        and (
            entity_registry.async_get(state.entity_id) is not None
            and entity_registry.async_get(state.entity_id).config_subentry_id
            == child_root.subentry_id
        )
    )
    temperature_state = next(
        state for state in hass.states.async_all()
        if state.attributes.get("bron_actief") == "sensor.hue_partial_child_temperature"
    )
    child_motion = entity_registry.async_get(child_motion_state.entity_id)
    temperature = entity_registry.async_get(temperature_state.entity_id)
    assert child_motion is not None and temperature is not None
    assert child_motion.config_subentry_id == child_root.subentry_id
    assert temperature.config_subentry_id == child_root.subentry_id
    assert child_motion.device_id == temperature.device_id


async def test_device_flow_refuses_to_merge_multiple_existing_logical_parents(
    hass: HomeAssistant,
) -> None:
    """A physical device linked to separate SDM parents must remain separate."""
    hue_entry = MockConfigEntry(domain="hue", title="Philips Hue")
    hue_entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=hue_entry.entry_id,
        identifiers={("hue", "split-motion-sensor")},
        manufacturer="Signify",
        model="Hue motion sensor",
        name="Hue motion sensor",
    )
    registry = er.async_get(hass)
    registry.async_get_or_create(
        "binary_sensor", "hue", "motion",
        suggested_object_id="hue_split_motion", device_id=device.id,
    )
    registry.async_get_or_create(
        "sensor", "hue", "temperature",
        suggested_object_id="hue_split_temperature", device_id=device.id,
    )
    hass.states.async_set(
        "binary_sensor.hue_split_motion", "off", {"device_class": "motion"}
    )
    hass.states.async_set(
        "sensor.hue_split_temperature", "20.5",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )
    entry = await _setup(
        hass,
        [
            _sub("Hue beweging", "binary_sensor", "binary_sensor.hue_split_motion"),
            _sub("Hue temperatuur", "temperature", "sensor.hue_split_temperature"),
        ],
    )
    original_subentries = set(entry.subentries)

    flow = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "logical_device"), context={"source": "user"}
    )
    result = await hass.config_entries.subentries.async_configure(
        flow["flow_id"], {"creation_mode": "device"}
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"device_id": device.id}
    )

    assert result["type"] == "abort"
    assert result["reason"] == "device_split_across_groups"
    assert set(entry.subentries) == original_subentries

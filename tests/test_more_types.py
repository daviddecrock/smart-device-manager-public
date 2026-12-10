from homeassistant.components.climate import ClimateEntityFeature
from homeassistant.components.fan import FanEntityFeature
from homeassistant.components.lock import LockEntityFeature
from homeassistant.core import HomeAssistant

from .test_logical import _setup, _sub


def _capture(hass):
    calls = []
    hass.bus.async_listen(
        "call_service",
        lambda e: calls.append((e.data["domain"], e.data["service"], e.data["service_data"])),
    )
    return calls


def _forwarded(calls, own):
    out = []
    for domain, service, data in calls:
        eid = data.get("entity_id")
        if eid in (own, [own]):
            continue
        out.append((domain, service, eid, {k: v for k, v in data.items() if k != "entity_id"}))
    return out


# ---------------- binary_sensor ----------------
async def test_binary_sensor_is_unavailable_when_primary_source_fails(hass: HomeAssistant) -> None:
    hass.states.async_set("binary_sensor.pir_a", "on", {"device_class": "motion"})
    hass.states.async_set("binary_sensor.pir_b", "off", {"device_class": "motion"})
    await _setup(hass, [_sub("Beweging gang", "binary_sensor", "binary_sensor.pir_a", "binary_sensor.pir_b")])
    state = hass.states.get("binary_sensor.sdm_beweging_gang")
    assert state is not None
    assert state.state == "on" and state.attributes["device_class"] == "motion"
    hass.states.async_set("binary_sensor.pir_a", "unavailable")
    await hass.async_block_till_done()
    state = hass.states.get("binary_sensor.sdm_beweging_gang")
    assert state.state == "unavailable"
    assert hass.states.get("binary_sensor.pir_b").state == "off"


# ---------------- generieke sensor ----------------
async def test_generic_sensor_battery_and_enum_and_text(hass: HomeAssistant) -> None:
    hass.states.async_set(
        "sensor.batt", "87", {"device_class": "battery", "unit_of_measurement": "%", "state_class": "measurement"}
    )
    hass.states.async_set(
        "sensor.mode", "eco", {"device_class": "enum", "options": ["eco", "boost"]}
    )
    hass.states.async_set("sensor.tekst", "hallo wereld", {})
    await _setup(
        hass,
        [
            _sub("Batterij", "sensor", "sensor.batt"),
            _sub("Modus", "sensor", "sensor.mode"),
            _sub("Tekst", "sensor", "sensor.tekst"),
        ],
    )
    batt = hass.states.get("sensor.sdm_batterij")
    assert float(batt.state) == 87.0
    assert batt.attributes["device_class"] == "battery"
    assert batt.attributes["unit_of_measurement"] == "%"
    assert batt.attributes["state_class"] == "measurement"
    mode = hass.states.get("sensor.sdm_modus")
    assert mode.state == "eco" and mode.attributes["options"] == ["eco", "boost"]
    assert hass.states.get("sensor.sdm_tekst").state == "hallo wereld"


async def test_counter_uses_one_explicit_source_without_fallback_field(hass: HomeAssistant) -> None:
    hass.states.async_set(
        "sensor.teller", "100", {
            "device_class": "energy",
            "state_class": "total_increasing",
            "unit_of_measurement": "kWh",
        }
    )
    entry = await _setup(hass, [])
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "logical_device"), context={"source": "user"}
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"creation_mode": "manual"}
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"name": "Teller", "type": "sensor"}
    )
    keys = [str(key) for key in result["data_schema"].schema]
    assert "source_primary" in keys
    assert "source_fallback" not in keys
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"source_primary": "sensor.teller"}
    )
    assert result["type"] == "create_entry"
    await hass.async_block_till_done()

# ---------------- climate ----------------
async def test_climate_mirror_and_forward(hass: HomeAssistant) -> None:
    features = int(
        ClimateEntityFeature.TARGET_TEMPERATURE
        | ClimateEntityFeature.FAN_MODE
        | ClimateEntityFeature.PRESET_MODE
        | ClimateEntityFeature.SWING_MODE
        | ClimateEntityFeature.TURN_ON
        | ClimateEntityFeature.TURN_OFF
    )
    hass.states.async_set(
        "climate.airco", "heat",
        {
            "hvac_modes": ["off", "heat", "cool"],
            "temperature": 21.0,
            "current_temperature": 19.5,
            "min_temp": 16,
            "max_temp": 30,
            "target_temp_step": 0.5,
            "fan_modes": ["auto", "low"],
            "fan_mode": "auto",
            "preset_modes": ["eco", "comfort"],
            "preset_mode": "eco",
            "swing_modes": ["on", "off"],
            "swing_mode": "off",
            "hvac_action": "heating",
            "supported_features": features,
        },
    )
    await _setup(hass, [_sub("Airco slaapkamer", "climate", "climate.airco")])
    own = "climate.sdm_airco_slaapkamer"
    state = hass.states.get(own)
    assert state is not None, [s.entity_id for s in hass.states.async_all("climate")]
    assert state.state == "heat"
    a = state.attributes
    assert a["temperature"] == 21.0 and a["current_temperature"] == 19.5
    assert a["min_temp"] == 16 and a["max_temp"] == 30 and a["target_temp_step"] == 0.5
    assert a["fan_mode"] == "auto" and a["fan_modes"] == ["auto", "low"]
    assert a["preset_mode"] == "eco" and a["swing_mode"] == "off"
    assert a["hvac_action"] == "heating"
    assert set(a["hvac_modes"]) == {"off", "heat", "cool"}

    calls = _capture(hass)
    for service, data in (
        ("set_temperature", {"temperature": 22.5}),
        ("set_hvac_mode", {"hvac_mode": "cool"}),
        ("set_fan_mode", {"fan_mode": "low"}),
        ("set_preset_mode", {"preset_mode": "comfort"}),
        ("set_swing_mode", {"swing_mode": "on"}),
        ("turn_off", {}),
    ):
        await hass.services.async_call("climate", service, {"entity_id": own, **data}, blocking=True)
    await hass.async_block_till_done()
    result = [(s, d) for dom, s, e, d in _forwarded(calls, own) if dom == "climate"]
    expected = [
        ("set_temperature", {"temperature": 22.5}),
        ("set_hvac_mode", {"hvac_mode": "cool"}),
        ("set_fan_mode", {"fan_mode": "low"}),
        ("set_preset_mode", {"preset_mode": "comfort"}),
        ("set_swing_mode", {"swing_mode": "on"}),
        ("turn_off", {}),
    ]
    # HA kan asynchrone service-forwarding in een andere volgorde verwerken.
    # Controleer daarom alle diensten en parameters, maar niet de eventvolgorde.
    assert sorted(result, key=lambda item: item[0]) == sorted(
        expected, key=lambda item: item[0]
    ), result


# ---------------- fan ----------------
async def test_fan_mirror_and_forward(hass: HomeAssistant) -> None:
    features = int(
        FanEntityFeature.SET_SPEED
        | FanEntityFeature.OSCILLATE
        | FanEntityFeature.PRESET_MODE
        | FanEntityFeature.DIRECTION
        | FanEntityFeature.TURN_ON
        | FanEntityFeature.TURN_OFF
    )
    hass.states.async_set(
        "fan.badkamer", "on",
        {
            "percentage": 50, "percentage_step": 25.0,
            "preset_modes": ["auto", "sleep"], "preset_mode": None,
            "oscillating": False, "direction": "forward",
            "supported_features": features,
        },
    )
    await _setup(hass, [_sub("Ventilator badkamer", "fan", "fan.badkamer")])
    own = "fan.sdm_ventilator_badkamer"
    state = hass.states.get(own)
    assert state is not None
    assert state.state == "on" and state.attributes["percentage"] == 50
    assert state.attributes["percentage_step"] == 25.0
    assert state.attributes["preset_modes"] == ["auto", "sleep"]
    assert state.attributes["direction"] == "forward" and state.attributes["oscillating"] is False

    calls = _capture(hass)
    for service, data in (
        ("set_percentage", {"percentage": 75}),
        ("oscillate", {"oscillating": True}),
        ("set_direction", {"direction": "reverse"}),
        ("set_preset_mode", {"preset_mode": "sleep"}),
        ("turn_off", {}),
    ):
        await hass.services.async_call("fan", service, {"entity_id": own, **data}, blocking=True)
    await hass.async_block_till_done()
    result = [(s, d) for dom, s, e, d in _forwarded(calls, own) if dom == "fan"]
    expected = [
        ("set_percentage", {"percentage": 75}),
        ("oscillate", {"oscillating": True}),
        ("set_direction", {"direction": "reverse"}),
        ("set_preset_mode", {"preset_mode": "sleep"}),
        ("turn_off", {}),
    ]
    # HA kan asynchrone service-forwarding in een andere volgorde verwerken.
    assert sorted(result, key=lambda item: item[0]) == sorted(
        expected, key=lambda item: item[0]
    ), result


# ---------------- lock ----------------
async def test_lock_mirror_and_forward(hass: HomeAssistant) -> None:
    hass.states.async_set(
        "lock.voordeur", "locked",
        {"supported_features": int(LockEntityFeature.OPEN), "code_format": r"^\d{4}$"},
    )
    await _setup(hass, [_sub("Voordeur slot", "lock", "lock.voordeur")])
    own = "lock.sdm_voordeur_slot"
    assert hass.states.get(own).state == "locked"

    calls = _capture(hass)
    await hass.services.async_call("lock", "unlock", {"entity_id": own, "code": "1234"}, blocking=True)
    await hass.services.async_call("lock", "lock", {"entity_id": own, "code": "1234"}, blocking=True)
    await hass.services.async_call("lock", "open", {"entity_id": own, "code": "1234"}, blocking=True)
    await hass.async_block_till_done()
    result = [(s, d) for dom, s, e, d in _forwarded(calls, own) if dom == "lock"]
    # HA verwerkt service-call events asynchroon; de volgorde van de
    # eventregistratie is niet gegarandeerd, ook niet bij blocking calls.
    assert sorted(result, key=lambda item: item[0]) == sorted(
        [
            ("unlock", {"code": "1234"}),
            ("lock", {"code": "1234"}),
            ("open", {"code": "1234"}),
        ],
        key=lambda item: item[0],
    ), result

    hass.states.async_set("lock.voordeur", "jammed", {"supported_features": 1})
    await hass.async_block_till_done()
    assert hass.states.get(own).state == "jammed"
    hass.states.async_set("lock.voordeur", "unlocking", {"supported_features": 1})
    await hass.async_block_till_done()
    assert hass.states.get(own).state == "unlocking"

async def test_climate_fan_and_lock_features_follow_live_source_changes(
    hass: HomeAssistant,
) -> None:
    climate_base = int(ClimateEntityFeature.TARGET_TEMPERATURE)
    fan_base = int(FanEntityFeature.SET_SPEED)
    lock_base = 0
    hass.states.async_set(
        "climate.dynamic",
        "heat",
        {"supported_features": climate_base, "hvac_modes": ["off", "heat"]},
    )
    hass.states.async_set(
        "fan.dynamic",
        "on",
        {"supported_features": fan_base, "percentage": 40},
    )
    hass.states.async_set(
        "lock.dynamic",
        "locked",
        {"supported_features": lock_base},
    )
    await _setup(
        hass,
        [
            _sub("Dynamische klimaatregeling", "climate", "climate.dynamic"),
            _sub("Dynamische ventilator", "fan", "fan.dynamic"),
            _sub("Dynamisch slot", "lock", "lock.dynamic"),
        ],
    )

    climate_id = "climate.sdm_dynamische_klimaatregeling"
    fan_id = "fan.sdm_dynamische_ventilator"
    lock_id = "lock.sdm_dynamisch_slot"
    assert hass.states.get(climate_id).attributes["supported_features"] == climate_base
    assert hass.states.get(fan_id).attributes["supported_features"] == fan_base
    assert hass.states.get(lock_id).attributes["supported_features"] == lock_base

    climate_expanded = climate_base | int(
        ClimateEntityFeature.FAN_MODE | ClimateEntityFeature.PRESET_MODE
    )
    fan_expanded = fan_base | int(
        FanEntityFeature.OSCILLATE | FanEntityFeature.DIRECTION
    )
    lock_expanded = int(LockEntityFeature.OPEN)
    hass.states.async_set("climate.dynamic", "heat", {"supported_features": climate_expanded})
    hass.states.async_set("fan.dynamic", "on", {"supported_features": fan_expanded})
    hass.states.async_set("lock.dynamic", "locked", {"supported_features": lock_expanded})
    await hass.async_block_till_done()

    assert hass.states.get(climate_id).attributes["supported_features"] == climate_expanded
    assert hass.states.get(fan_id).attributes["supported_features"] == fan_expanded
    assert hass.states.get(lock_id).attributes["supported_features"] == lock_expanded

    hass.states.async_set("climate.dynamic", "heat", {"supported_features": climate_base})
    hass.states.async_set("fan.dynamic", "on", {"supported_features": fan_base})
    hass.states.async_set("lock.dynamic", "locked", {"supported_features": lock_base})
    await hass.async_block_till_done()

    assert hass.states.get(climate_id).attributes["supported_features"] == climate_base
    assert hass.states.get(fan_id).attributes["supported_features"] == fan_base
    assert hass.states.get(lock_id).attributes["supported_features"] == lock_base

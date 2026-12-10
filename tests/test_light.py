from homeassistant.core import HomeAssistant

from .test_logical import _setup, _sub


def _capture(hass):
    calls = []
    hass.bus.async_listen(
        "call_service",
        lambda e: calls.append((e.data["service"], e.data["service_data"])),
    )
    return calls


def _source_calls(calls, own="light.sdm_spot_living"):
    out = []
    for service, data in calls:
        eid = data.get("entity_id")
        if eid in (own, [own]):
            continue
        out.append((service, eid, {k: v for k, v in data.items() if k != "entity_id"}))
    return out


COLOR_ATTRS = {
    "supported_color_modes": ["color_temp", "xy"],
    "color_mode": "xy",
    "brightness": 128,
    "xy_color": (0.4, 0.4),
    "color_temp_kelvin": 3000,
    "min_color_temp_kelvin": 2000,
    "max_color_temp_kelvin": 6500,
    "supported_features": 32,
}


async def test_light_mirrors_and_forwards(hass: HomeAssistant) -> None:
    hass.states.async_set("light.spot_a", "on", COLOR_ATTRS)
    hass.states.async_set(
        "light.spot_b", "off", {"supported_color_modes": ["onoff"], "color_mode": None}
    )
    await _setup(hass, [_sub("Spot living", "light", "light.spot_a", "light.spot_b")])
    state = hass.states.get("light.sdm_spot_living")
    assert state is not None, [s.entity_id for s in hass.states.async_all("light")]
    assert state.state == "on"
    assert state.attributes["brightness"] == 128
    assert state.attributes["color_mode"] == "xy"
    assert set(state.attributes["supported_color_modes"]) == {"color_temp", "xy"}
    assert state.attributes["xy_color"] == (0.4, 0.4) or list(state.attributes["xy_color"]) == [0.4, 0.4]

    calls = _capture(hass)
    await hass.services.async_call(
        "light", "turn_on",
        {"entity_id": "light.sdm_spot_living", "brightness": 200, "color_temp_kelvin": 2700, "transition": 2},
        blocking=True,
    )
    await hass.services.async_call(
        "light", "turn_off", {"entity_id": "light.sdm_spot_living"}, blocking=True
    )
    await hass.async_block_till_done()
    result = _source_calls(calls)
    assert result[0][0] == "turn_on" and result[0][1] == "light.spot_a"
    assert result[0][2]["brightness"] == 200
    assert result[0][2]["color_temp_kelvin"] == 2700
    assert result[0][2]["transition"] == 2
    assert result[1][:2] == ("turn_off", "light.spot_a")


async def test_light_is_unavailable_when_primary_source_fails(hass: HomeAssistant) -> None:
    hass.states.async_set("light.spot_a", "on", COLOR_ATTRS)
    hass.states.async_set(
        "light.spot_b", "on", {"supported_color_modes": ["onoff"], "color_mode": "onoff"}
    )
    await _setup(hass, [_sub("Spot living", "light", "light.spot_a", "light.spot_b")])
    hass.states.async_set("light.spot_a", "unavailable")
    await hass.async_block_till_done()
    state = hass.states.get("light.sdm_spot_living")
    assert state.state == "unavailable"
    assert hass.states.get("light.spot_b").state == "on"

    calls = _capture(hass)
    await hass.services.async_call(
        "light", "turn_off", {"entity_id": "light.sdm_spot_living"}, blocking=True
    )
    await hass.async_block_till_done()
    assert _source_calls(calls) == []


async def test_light_hs_and_off_state(hass: HomeAssistant) -> None:
    hass.states.async_set(
        "light.kleur", "on",
        {"supported_color_modes": ["hs"], "color_mode": "hs", "hs_color": (120.0, 80.0), "brightness": 255},
    )
    await _setup(hass, [_sub("Spot living", "light", "light.kleur")])
    state = hass.states.get("light.sdm_spot_living")
    assert list(state.attributes["hs_color"]) == [120.0, 80.0]
    hass.states.async_set("light.kleur", "off", {"supported_color_modes": ["hs"]})
    await hass.async_block_till_done()
    assert hass.states.get("light.sdm_spot_living").state == "off"


async def test_light_effects_and_rgbw(hass: HomeAssistant) -> None:
    hass.states.async_set(
        "light.disco", "on",
        {
            "supported_color_modes": ["rgbw", "color_temp"],
            "color_mode": "rgbw",
            "rgbw_color": (10, 20, 30, 40),
            "brightness": 100,
            "effect_list": ["none", "party", "relax"],
            "effect": "party",
            "supported_features": 4 | 8 | 32,
            "min_color_temp_kelvin": 2200,
            "max_color_temp_kelvin": 6000,
        },
    )
    await _setup(hass, [_sub("Spot living", "light", "light.disco")])
    state = hass.states.get("light.sdm_spot_living")
    assert state.attributes["effect_list"] == ["none", "party", "relax"]
    assert state.attributes["effect"] == "party"
    assert list(state.attributes["rgbw_color"]) == [10, 20, 30, 40]
    assert state.attributes["supported_features"] & 4  # EFFECT
    assert state.attributes["supported_features"] & 32  # TRANSITION
    assert state.attributes["min_color_temp_kelvin"] == 2200

    calls = _capture(hass)
    await hass.services.async_call(
        "light", "turn_on",
        {"entity_id": "light.sdm_spot_living", "effect": "relax", "flash": "short"},
        blocking=True,
    )
    await hass.async_block_till_done()
    result = _source_calls(calls)[0]
    assert result[0] == "turn_on" and result[1] == "light.disco"
    assert result[2]["effect"] == "relax" and result[2]["flash"] == "short"

    calls.clear()
    await hass.services.async_call(
        "light", "turn_on",
        {"entity_id": "light.sdm_spot_living", "rgbw_color": [1, 2, 3, 4]},
        blocking=True,
    )
    await hass.async_block_till_done()
    assert _source_calls(calls)[0][2]["rgbw_color"] == [1, 2, 3, 4]

async def test_light_features_expand_and_shrink_with_source(hass: HomeAssistant) -> None:
    from homeassistant.components.light import LightEntityFeature

    hass.states.async_set(
        "light.dynamic",
        "on",
        {"supported_color_modes": ["onoff"], "color_mode": "onoff", "supported_features": 0},
    )
    await _setup(hass, [_sub("Dynamische lamp", "light", "light.dynamic")])
    logical_id = "light.sdm_dynamische_lamp"

    initial = hass.states.get(logical_id)
    assert initial is not None
    assert set(initial.attributes["supported_color_modes"]) == {"onoff"}
    assert not initial.attributes["supported_features"] & LightEntityFeature.EFFECT

    hass.states.async_set(
        "light.dynamic",
        "on",
        {
            "supported_color_modes": ["color_temp"],
            "color_mode": "color_temp",
            "color_temp_kelvin": 3000,
            "brightness": 100,
            "supported_features": int(LightEntityFeature.EFFECT),
            "effect_list": ["none", "relax"],
        },
    )
    await hass.async_block_till_done()
    expanded = hass.states.get(logical_id)
    assert expanded is not None
    assert set(expanded.attributes["supported_color_modes"]) == {"color_temp"}
    assert expanded.attributes["supported_features"] & LightEntityFeature.EFFECT
    assert expanded.attributes["effect_list"] == ["none", "relax"]

    hass.states.async_set(
        "light.dynamic",
        "on",
        {"supported_color_modes": ["onoff"], "color_mode": "onoff", "supported_features": 0},
    )
    await hass.async_block_till_done()
    reduced = hass.states.get(logical_id)
    assert reduced is not None
    assert set(reduced.attributes["supported_color_modes"]) == {"onoff"}
    assert not reduced.attributes["supported_features"] & LightEntityFeature.EFFECT

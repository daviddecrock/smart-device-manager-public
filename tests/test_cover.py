from homeassistant.components.cover import CoverEntityFeature
from homeassistant.core import HomeAssistant

from .test_logical import _setup, _sub

FEATURES = int(
    CoverEntityFeature.OPEN
    | CoverEntityFeature.CLOSE
    | CoverEntityFeature.STOP
    | CoverEntityFeature.SET_POSITION
)


def _capture(hass):
    calls = []
    hass.bus.async_listen(
        "call_service",
        lambda e: calls.append((e.data["service"], e.data["service_data"])),
    )
    return calls


def _source_calls(calls, own="cover.sdm_rolluik_living"):
    result = []
    for service, data in calls:
        eid = data.get("entity_id")
        if eid == own or eid == [own]:
            continue
        result.append((service, eid, data.get("position")))
    return result


async def test_cover_mirrors_and_controls(hass: HomeAssistant) -> None:
    hass.states.async_set(
        "cover.living_a", "open",
        {"current_position": 70, "supported_features": FEATURES, "device_class": "shutter"},
    )
    hass.states.async_set(
        "cover.living_b", "closed",
        {"current_position": 0, "supported_features": FEATURES},
    )
    await _setup(hass, [_sub("Rolluik living", "cover", "cover.living_a", "cover.living_b")])
    state = hass.states.get("cover.sdm_rolluik_living")
    assert state is not None, [s.entity_id for s in hass.states.async_all("cover")]
    assert state.state == "open"
    assert state.attributes["current_position"] == 70
    assert state.attributes["device_class"] == "shutter"
    assert state.attributes["supported_features"] & CoverEntityFeature.SET_POSITION

    calls = _capture(hass)
    await hass.services.async_call(
        "cover", "set_cover_position",
        {"entity_id": "cover.sdm_rolluik_living", "position": 30}, blocking=True,
    )
    await hass.services.async_call(
        "cover", "close_cover", {"entity_id": "cover.sdm_rolluik_living"}, blocking=True
    )
    await hass.services.async_call(
        "cover", "stop_cover", {"entity_id": "cover.sdm_rolluik_living"}, blocking=True
    )
    await hass.async_block_till_done()
    # HA dispatches service-call events asynchronously; their event order
    # is not guaranteed even though each blocking service call completed.
    assert sorted(_source_calls(calls)) == sorted([
        ("set_cover_position", "cover.living_a", 30),
        ("close_cover", "cover.living_a", None),
        ("stop_cover", "cover.living_a", None),
    ]), calls

    # De enige geconfigureerde bron valt uit: SDM wordt unavailable.
    hass.states.async_set("cover.living_a", "unavailable")
    await hass.async_block_till_done()
    state = hass.states.get("cover.sdm_rolluik_living")
    assert state.state == "unavailable"
    assert hass.states.get("cover.living_b").state == "closed"
    calls.clear()
    await hass.services.async_call(
        "cover", "open_cover", {"entity_id": "cover.sdm_rolluik_living"}, blocking=True
    )
    await hass.async_block_till_done()
    assert _source_calls(calls) == [], calls


async def test_cover_moving_states(hass: HomeAssistant) -> None:
    hass.states.async_set("cover.x", "closing", {"current_position": 40, "supported_features": FEATURES})
    await _setup(hass, [_sub("Rolluik living", "cover", "cover.x")])
    assert hass.states.get("cover.sdm_rolluik_living").state == "closing"
    hass.states.async_set("cover.x", "opening", {"current_position": 50, "supported_features": FEATURES})
    await hass.async_block_till_done()
    assert hass.states.get("cover.sdm_rolluik_living").state == "opening"

async def test_cover_features_expand_and_shrink_with_source(hass: HomeAssistant) -> None:
    basic = int(
        CoverEntityFeature.OPEN | CoverEntityFeature.CLOSE | CoverEntityFeature.STOP
    )
    hass.states.async_set(
        "cover.dynamic",
        "open",
        {"supported_features": basic, "device_class": "shutter"},
    )
    await _setup(hass, [_sub("Dynamisch rolluik", "cover", "cover.dynamic")])
    logical_id = "cover.sdm_dynamisch_rolluik"

    initial = hass.states.get(logical_id)
    assert initial is not None
    assert not initial.attributes["supported_features"] & CoverEntityFeature.SET_POSITION

    expanded = basic | int(
        CoverEntityFeature.SET_POSITION | CoverEntityFeature.SET_TILT_POSITION
    )
    hass.states.async_set("cover.dynamic", "open", {"supported_features": expanded})
    await hass.async_block_till_done()
    current = hass.states.get(logical_id)
    assert current is not None
    assert current.attributes["supported_features"] & CoverEntityFeature.SET_POSITION
    assert current.attributes["supported_features"] & CoverEntityFeature.SET_TILT_POSITION

    hass.states.async_set("cover.dynamic", "open", {"supported_features": basic})
    await hass.async_block_till_done()
    reduced = hass.states.get(logical_id)
    assert reduced is not None
    assert not reduced.attributes["supported_features"] & CoverEntityFeature.SET_POSITION
    assert not reduced.attributes["supported_features"] & CoverEntityFeature.SET_TILT_POSITION

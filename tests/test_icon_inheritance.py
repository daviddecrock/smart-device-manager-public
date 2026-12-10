"""Regressietests voor het overnemen van fysieke entiteitsiconen."""

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .test_logical import _setup, _sub


def _register_icon(hass: HomeAssistant, entity_id: str, icon: str) -> None:
    """Maak een fysieke entity-registry-entry met een integratie-icoon."""
    domain, object_id = entity_id.split(".", 1)
    registry = er.async_get(hass)
    entry = registry.async_get_or_create(
        domain,
        "icon_test",
        f"physical-{object_id}",
        suggested_object_id=object_id,
        original_icon=icon,
    )
    assert entry.entity_id == entity_id


async def test_logical_entity_inherits_physical_registry_icon(hass: HomeAssistant) -> None:
    _register_icon(hass, "switch.physical_lamp", "mdi:floor-lamp")
    hass.states.async_set("switch.physical_lamp", "on")

    await _setup(hass, [_sub("Bureaulamp", "switch", "switch.physical_lamp")])

    state = hass.states.get("switch.sdm_bureaulamp")
    assert state is not None
    assert state.attributes.get("icon") == "mdi:floor-lamp"


async def test_logical_entity_inherits_dynamic_physical_icon(hass: HomeAssistant) -> None:
    hass.states.async_set(
        "switch.physical_lamp",
        "on",
        {"icon": "mdi:led-strip-variant"},
    )

    await _setup(hass, [_sub("Sfeerlamp", "switch", "switch.physical_lamp")])

    state = hass.states.get("switch.sdm_sfeerlamp")
    assert state is not None
    assert state.attributes.get("icon") == "mdi:led-strip-variant"


async def test_icon_changes_when_physical_source_is_replaced(hass: HomeAssistant) -> None:
    _register_icon(hass, "switch.old_lamp", "mdi:lamp")
    _register_icon(hass, "switch.new_lamp", "mdi:ceiling-light")
    hass.states.async_set("switch.old_lamp", "on")
    hass.states.async_set("switch.new_lamp", "on")

    entry = await _setup(hass, [_sub("Vervangbare lamp", "switch", "switch.old_lamp")])
    logical_id = "switch.sdm_vervangbare_lamp"
    assert hass.states.get(logical_id).attributes.get("icon") == "mdi:lamp"

    subentry_id = next(iter(entry.subentries))
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "logical_device"),
        context={"source": "reconfigure", "subentry_id": subentry_id},
    )
    assert result["type"] == "form" and result["step_id"] == "reconfigure"
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {"name": "Vervangbare lamp", "source_primary": "switch.new_lamp"},
    )
    assert result["type"] == "abort" and result["reason"] == "reconfigure_successful", result
    await hass.async_block_till_done()

    state = hass.states.get(logical_id)
    assert state is not None
    assert state.attributes.get("icon") == "mdi:ceiling-light"


async def test_manual_logical_icon_is_not_overwritten(hass: HomeAssistant) -> None:
    _register_icon(hass, "switch.physical_lamp", "mdi:floor-lamp")
    hass.states.async_set("switch.physical_lamp", "on")

    await _setup(hass, [_sub("Handmatige lamp", "switch", "switch.physical_lamp")])

    registry = er.async_get(hass)
    logical_id = "switch.sdm_handmatige_lamp"
    registry.async_update_entity(logical_id, icon="mdi:star")
    await hass.async_block_till_done()

    state = hass.states.get(logical_id)
    assert state is not None
    assert state.attributes.get("icon") == "mdi:star"

    physical_entry = registry.async_get("switch.physical_lamp")
    assert physical_entry is not None
    registry.async_update_entity(physical_entry.entity_id, icon="mdi:ceiling-light")
    await hass.async_block_till_done()

    state = hass.states.get(logical_id)
    assert state is not None
    assert state.attributes.get("icon") == "mdi:star"


async def test_missing_physical_icon_keeps_home_assistant_default(hass: HomeAssistant) -> None:
    hass.states.async_set("switch.physical_lamp", "on")

    await _setup(hass, [_sub("Standaard lamp", "switch", "switch.physical_lamp")])

    state = hass.states.get("switch.sdm_standaard_lamp")
    assert state is not None
    # Geen expliciet icoon betekent dat Home Assistant het domein-/device_class-
    # standaardicoon kan toepassen in plaats van een onjuist bronicoon te bewaren.
    assert state.attributes.get("icon") is None


async def test_physical_registry_icon_override_updates_and_can_be_cleared(
    hass: HomeAssistant,
) -> None:
    _register_icon(hass, "switch.physical_lamp", "mdi:floor-lamp")
    hass.states.async_set("switch.physical_lamp", "on")
    await _setup(hass, [_sub("Registry lamp", "switch", "switch.physical_lamp")])

    registry = er.async_get(hass)
    logical_id = "switch.sdm_registry_lamp"
    physical_entry = registry.async_get("switch.physical_lamp")
    assert physical_entry is not None

    registry.async_update_entity(physical_entry.entity_id, icon="mdi:ceiling-light")
    await hass.async_block_till_done()
    state = hass.states.get(logical_id)
    assert state is not None
    assert state.attributes.get("icon") == "mdi:ceiling-light"

    registry.async_update_entity(physical_entry.entity_id, icon=None)
    await hass.async_block_till_done()
    state = hass.states.get(logical_id)
    assert state is not None
    assert state.attributes.get("icon") == "mdi:floor-lamp"


async def test_clearing_manual_logical_icon_restores_physical_inheritance(
    hass: HomeAssistant,
) -> None:
    _register_icon(hass, "switch.physical_lamp", "mdi:floor-lamp")
    hass.states.async_set("switch.physical_lamp", "on")
    await _setup(hass, [_sub("Herstel icoon", "switch", "switch.physical_lamp")])

    registry = er.async_get(hass)
    logical_id = "switch.sdm_herstel_icoon"
    registry.async_update_entity(logical_id, icon="mdi:star")
    await hass.async_block_till_done()
    assert hass.states.get(logical_id).attributes.get("icon") == "mdi:star"

    registry.async_update_entity(logical_id, icon=None)
    await hass.async_block_till_done()
    state = hass.states.get(logical_id)
    assert state is not None
    assert state.attributes.get("icon") == "mdi:floor-lamp"


async def test_dynamic_physical_icon_change_updates_logical_icon(
    hass: HomeAssistant,
) -> None:
    hass.states.async_set(
        "switch.physical_lamp", "on", {"icon": "mdi:lightbulb"}
    )
    await _setup(hass, [_sub("Dynamische lamp", "switch", "switch.physical_lamp")])

    logical_id = "switch.sdm_dynamische_lamp"
    hass.states.async_set(
        "switch.physical_lamp", "on", {"icon": "mdi:led-strip-variant"}
    )
    await hass.async_block_till_done()

    state = hass.states.get(logical_id)
    assert state is not None
    assert state.attributes.get("icon") == "mdi:led-strip-variant"


async def test_physical_registry_icon_remains_available_when_source_is_unavailable(
    hass: HomeAssistant,
) -> None:
    _register_icon(hass, "switch.physical_lamp", "mdi:floor-lamp")
    hass.states.async_set("switch.physical_lamp", "unavailable")
    await _setup(hass, [_sub("Onbereikbare lamp", "switch", "switch.physical_lamp")])

    state = hass.states.get("switch.sdm_onbereikbare_lamp")
    assert state is not None
    assert state.state == "unavailable"
    assert state.attributes.get("icon") == "mdi:floor-lamp"


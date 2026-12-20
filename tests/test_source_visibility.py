import asyncio
from types import SimpleNamespace

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from custom_components.smart_device_manager.api import ws_source_visibility
from custom_components.smart_device_manager.const import (
    CONF_HIDE_SOURCE_ENTITY,
    CONF_LOGICAL_DEVICE_PARENT_ID,
    CONF_SOURCE_ENTITY_HIDDEN_ID,
    CONF_SOURCE_PRIMARY,
    SUBENTRY_LOGICAL_DEVICE,
)
from custom_components.smart_device_manager.core.source_visibility import (
    sync_source_entity_visibility,
)


def test_hide_option_is_available_only_during_reconfigure() -> None:
    from custom_components.smart_device_manager.config_flow import _source_schema

    create_schema = _source_schema("switch", include_name=False)
    edit_schema = _source_schema("switch", include_name=True)
    button_schema = _source_schema(
        "button", include_name=True, button_options=[]
    )

    assert CONF_HIDE_SOURCE_ENTITY not in [
        str(key) for key in create_schema.schema
    ]
    assert CONF_HIDE_SOURCE_ENTITY not in [
        str(key) for key in edit_schema.schema
    ]
    assert CONF_HIDE_SOURCE_ENTITY not in [
        str(key) for key in button_schema.schema
    ]


async def test_source_replacement_moves_sdm_visibility(hass: HomeAssistant) -> None:
    registry = er.async_get(hass)
    registry.async_get_or_create(
        "switch", "test_integration", "old_source",
        suggested_object_id="old_source",
    )
    registry.async_get_or_create(
        "switch", "test_integration", "new_source",
        suggested_object_id="new_source",
    )
    registry.async_update_entity(
        "switch.old_source", hidden_by=er.RegistryEntryHider.INTEGRATION
    )

    original = {
        CONF_SOURCE_PRIMARY: "switch.old_source",
        CONF_HIDE_SOURCE_ENTITY: True,
        CONF_SOURCE_ENTITY_HIDDEN_ID: "switch.old_source",
    }
    updated = {**original, CONF_SOURCE_PRIMARY: "switch.new_source"}

    sync_source_entity_visibility(hass, original, updated)

    assert registry.async_get("switch.old_source").hidden_by is None
    assert (
        registry.async_get("switch.new_source").hidden_by
        == er.RegistryEntryHider.INTEGRATION
    )
    assert updated[CONF_SOURCE_ENTITY_HIDDEN_ID] == "switch.new_source"


async def test_disabling_visibility_restores_only_sdm_owned_entity(
    hass: HomeAssistant,
) -> None:
    registry = er.async_get(hass)
    registry.async_get_or_create(
        "switch", "test_integration", "user_source",
        suggested_object_id="user_source",
    )
    registry.async_update_entity(
        "switch.user_source", hidden_by=er.RegistryEntryHider.USER
    )

    original = {
        CONF_SOURCE_PRIMARY: "switch.user_source",
        CONF_HIDE_SOURCE_ENTITY: True,
    }
    updated = {CONF_SOURCE_PRIMARY: "switch.user_source"}

    sync_source_entity_visibility(hass, original, updated)

    assert (
        registry.async_get("switch.user_source").hidden_by
        == er.RegistryEntryHider.USER
    )
    assert CONF_SOURCE_ENTITY_HIDDEN_ID not in updated




def _mock_parent_visibility_entry(hass, monkeypatch, sources):
    subentries = {}
    for subentry_id, entity_id, parent_id in sources:
        data = {
            "name": subentry_id,
            "type": "switch",
            CONF_SOURCE_PRIMARY: entity_id,
        }
        if parent_id:
            data[CONF_LOGICAL_DEVICE_PARENT_ID] = parent_id
        subentries[subentry_id] = SimpleNamespace(
            subentry_id=subentry_id,
            subentry_type=SUBENTRY_LOGICAL_DEVICE,
            data=data,
        )
    entry = SimpleNamespace(
        state=ConfigEntryState.LOADED,
        runtime_data=SimpleNamespace(
            storage=SimpleNamespace(migration_lock=asyncio.Lock())
        ),
        subentries=subentries,
    )
    monkeypatch.setattr(
        hass.config_entries,
        "async_entries",
        lambda domain=None: [entry] if domain else [],
    )
    monkeypatch.setattr(
        hass.config_entries,
        "async_update_subentry",
        lambda _entry, subentry, *, data: setattr(subentry, "data", data),
    )
    return entry


async def test_device_visibility_switch_hides_and_restores_all_capabilities(
    hass: HomeAssistant,
    monkeypatch,
) -> None:
    registry = er.async_get(hass)
    for object_id in ("physical_light", "physical_cover"):
        registry.async_get_or_create(
            "switch", "test_integration", object_id,
            suggested_object_id=object_id,
        )
        hass.states.async_set(f"switch.{object_id}", "on")

    entry = _mock_parent_visibility_entry(
        hass,
        monkeypatch,
        [
            ("root", "switch.physical_light", None),
            ("child", "switch.physical_cover", "root"),
        ],
    )
    responses = []
    errors = []
    connection = SimpleNamespace(
        user=SimpleNamespace(is_admin=True),
        send_result=lambda _message_id, result: responses.append(result),
        send_error=lambda *args: errors.append(args),
    )

    ws_source_visibility(
        hass,
        connection,
        {"id": 1, "parent_id": "root", "hidden": True},
    )
    await hass.async_block_till_done()
    assert not errors
    assert responses[-1]["success"] is True

    for subentry_id, entity_id in (
        ("root", "switch.physical_light"),
        ("child", "switch.physical_cover"),
    ):
        entity = registry.async_get(entity_id)
        assert entity is not None
        assert entity.hidden_by == er.RegistryEntryHider.INTEGRATION
        assert entry.subentries[subentry_id].data[CONF_SOURCE_ENTITY_HIDDEN_ID] == entity_id
        assert entry.subentries[subentry_id].data[CONF_HIDE_SOURCE_ENTITY] is True

    responses.clear()
    ws_source_visibility(
        hass,
        connection,
        {"id": 2, "parent_id": "root", "hidden": False},
    )
    await hass.async_block_till_done()
    assert not errors
    assert responses[-1]["success"] is True

    for subentry_id, entity_id in (
        ("root", "switch.physical_light"),
        ("child", "switch.physical_cover"),
    ):
        entity = registry.async_get(entity_id)
        assert entity is not None
        assert entity.hidden_by is None
        assert CONF_SOURCE_ENTITY_HIDDEN_ID not in entry.subentries[subentry_id].data
        assert entry.subentries[subentry_id].data[CONF_HIDE_SOURCE_ENTITY] is False


async def test_device_visibility_never_claims_entities_hidden_elsewhere(
    hass: HomeAssistant,
    monkeypatch,
) -> None:
    registry = er.async_get(hass)
    for object_id in ("visible_source", "user_hidden_source"):
        registry.async_get_or_create(
            "switch", "test_integration", object_id,
            suggested_object_id=object_id,
        )
        hass.states.async_set(f"switch.{object_id}", "on")
    registry.async_update_entity(
        "switch.user_hidden_source", hidden_by=er.RegistryEntryHider.USER
    )

    entry = _mock_parent_visibility_entry(
        hass,
        monkeypatch,
        [
            ("root", "switch.visible_source", None),
            ("child", "switch.user_hidden_source", "root"),
        ],
    )
    responses = []
    errors = []
    connection = SimpleNamespace(
        user=SimpleNamespace(is_admin=True),
        send_result=lambda _message_id, result: responses.append(result),
        send_error=lambda *args: errors.append(args),
    )
    ws_source_visibility(
        hass,
        connection,
        {"id": 3, "parent_id": "root", "hidden": True},
    )
    await hass.async_block_till_done()
    assert not errors
    assert responses[-1]["success"] is True

    visible = registry.async_get("switch.visible_source")
    user_hidden = registry.async_get("switch.user_hidden_source")
    assert visible is not None
    assert visible.hidden_by == er.RegistryEntryHider.INTEGRATION
    assert user_hidden is not None
    assert user_hidden.hidden_by == er.RegistryEntryHider.USER
    assert CONF_SOURCE_ENTITY_HIDDEN_ID not in entry.subentries["child"].data

from homeassistant.config_entries import ConfigEntryState, ConfigSubentry, ConfigSubentryData
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry
from types import MappingProxyType

from custom_components.smart_device_manager.adapters.zigbee2mqtt import Zigbee2MqttAdapter
from custom_components.smart_device_manager.const import (
    CONF_LOGICAL_DEVICE_ORIGIN_ID,
    CONF_LOGICAL_DEVICE_ORIGIN_SOURCE_ID,
    CONF_LOGICAL_DEVICE_PARENT_ID,
    CONF_PARTIAL_MIGRATION_DEVICE,
    CONF_SOURCE_PRIMARY,
    CONF_SOURCE_SIGNATURE,
    CONF_SOURCE_SUSPENDED,
    DOMAIN,
)
from custom_components.smart_device_manager import api_whole_device
from custom_components.smart_device_manager.core import dashboard_scope
from custom_components.smart_device_manager.api_replacement import (
    _apply_subentry_source_updates,
    _parent_replacement_plan,
)
from .test_replacement_detection import _register_entity, _setup


def _source_entry(hass, domain, title, identifier, manufacturer="Example", model="Relay"):
    config = MockConfigEntry(domain=domain, title=title)
    config.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=config.entry_id,
        identifiers={(domain, identifier)},
        manufacturer=manufacturer,
        model=model,
    )
    return device


def _capability(name, type_, source, parent_id=None):
    data = {
        "name": name,
        "type": type_,
        "source_primary": source,
    }
    if parent_id:
        data[CONF_LOGICAL_DEVICE_PARENT_ID] = parent_id
    return ConfigSubentryData(
        data=data,
        subentry_type="logical_device",
        title=name,
        unique_id=None,
    )


async def _grouped_fixture(hass: HomeAssistant, *, same_old_device=True):
    old_config = MockConfigEntry(domain="modbus", title="Old hardware")
    old_config.add_to_hass(hass)
    old_switch_device = dr.async_get(hass).async_get_or_create(
        config_entry_id=old_config.entry_id,
        identifiers={("modbus", "old-switch")},
        manufacturer="Example",
        model="Relay 4",
    )
    old_light_device = old_switch_device
    if not same_old_device:
        old_light_device = dr.async_get(hass).async_get_or_create(
            config_entry_id=old_config.entry_id,
            identifiers={("modbus", "old-light")},
            manufacturer="Example",
            model="Relay 4",
        )
    new_device = _source_entry(hass, "mqtt", "New hardware", "new-relay", "Example", "Relay 4")
    old_switch = _register_entity(hass, "switch", "modbus", "old_switch", "old_switch", old_switch_device.id)
    old_light = _register_entity(hass, "light", "modbus", "old_light", "old_light", old_light_device.id)
    new_switch = _register_entity(hass, "switch", "mqtt", "new_switch", "new_switch", new_device.id)
    new_light = _register_entity(hass, "light", "mqtt", "new_light", "new_light", new_device.id)
    hass.states.async_set(old_switch.entity_id, "off")
    hass.states.async_set(
        old_light.entity_id, "off",
        {"supported_color_modes": ["onoff"], "color_mode": "onoff"},
    )
    hass.states.async_set(new_switch.entity_id, "on")
    hass.states.async_set(
        new_light.entity_id, "on",
        {"supported_color_modes": ["onoff"], "color_mode": "onoff"},
    )
    # The first capability is the stable parent anchor. A sibling must point
    # to its actual Home Assistant subentry ID, not an arbitrary parent label.
    entry = await _setup(
        hass, [_capability("Werkbank schakelaar", "switch", old_switch.entity_id)]
    )
    parent_id = next(iter(entry.subentries))
    child_data = _capability(
        "Werkbank lamp", "light", old_light.entity_id, parent_id
    )
    child = ConfigSubentry(
        data=MappingProxyType(dict(child_data["data"])),
        subentry_type=child_data["subentry_type"],
        title=child_data["title"],
        unique_id=child_data["unique_id"],
    )
    hass.config_entries.async_add_subentry(entry, child)
    await hass.async_block_till_done()
    return entry, parent_id, new_device, new_switch, new_light



def test_bounded_integration_scope_includes_nested_entity_id_attributes(
    hass: HomeAssistant, monkeypatch
):
    helper = _register_entity(
        hass, "sensor", "choreops", "dashboard_helper", "choreops_dashboard_helper"
    )
    hass.states.async_set(
        helper.entity_id,
        "ready",
        {
            "core_sensors": {
                "points_eid": "sensor.choreops_points",
                "badges": ["sensor.choreops_badges"],
            },
            "dashboard_helpers": {
                "translation_sensor_eid": "sensor.choreops_translations",
            },
        },
    )

    with monkeypatch.context() as scoped:
        scoped.setattr(
            dashboard_scope,
            "entity_sources",
            lambda _hass: {helper.entity_id: {"domain": "choreops"}},
        )
        resolved = api_whole_device._integration_scope_entity_ids(
            hass, "choreops"
        )

    assert helper.entity_id in resolved
    assert {
        "sensor.choreops_points",
        "sensor.choreops_badges",
        "sensor.choreops_translations",
    }.issubset(resolved)
    assert "switch.sdm_unrelated_device" not in resolved


async def test_partial_child_source_replacement_updates_original_and_child_together(
    hass: HomeAssistant, hass_ws_client
):
    entry, parent_id, new_device, new_switch, new_light = await _grouped_fixture(hass)
    original_switch = entry.subentries[parent_id]
    original_light = next(
        item for item in entry.subentries.values()
        if item.data.get("type") == "light"
    )
    child_data = _capability(
        "Partial switch", "switch", original_switch.data[CONF_SOURCE_PRIMARY]
    )
    child_data["data"].update({
        CONF_PARTIAL_MIGRATION_DEVICE: True,
        CONF_LOGICAL_DEVICE_ORIGIN_ID: parent_id,
        CONF_LOGICAL_DEVICE_ORIGIN_SOURCE_ID: parent_id,
    })
    child = ConfigSubentry(
        data=MappingProxyType(dict(child_data["data"])),
        subentry_type=child_data["subentry_type"],
        title=child_data["title"],
        unique_id=child_data["unique_id"],
    )
    hass.config_entries.async_add_subentry(entry, child)
    child_light_data = _capability(
        "Partial light",
        "light",
        original_light.data[CONF_SOURCE_PRIMARY],
        parent_id=child.subentry_id,
    )
    child_light = ConfigSubentry(
        data=MappingProxyType(dict(child_light_data["data"])),
        subentry_type=child_light_data["subentry_type"],
        title=child_light_data["title"],
        unique_id=child_light_data["unique_id"],
    )
    hass.config_entries.async_add_subentry(entry, child_light)
    await hass.async_block_till_done()

    preview = api_whole_device._build_whole_replacement_preview(hass, entry, parent_id)
    assert preview["capability_count"] == 4
    device = next(
        item for item in preview["devices"] if item["device_id"] == new_device.id
    )
    switch_capabilities = [
        item for item in device["capabilities"] if item["type"] == "switch"
    ]
    assert len(switch_capabilities) == 2
    assert all(
        new_switch.entity_id in {candidate["entity_id"] for candidate in item["candidates"]}
        for item in switch_capabilities
    )
    light_capabilities = [
        item for item in device["capabilities"] if item["type"] == "light"
    ]
    assert len(light_capabilities) == 2
    assert all(
        new_light.entity_id in {candidate["entity_id"] for candidate in item["candidates"]}
        for item in light_capabilities
    )
    child_preview = api_whole_device._build_whole_replacement_preview(
        hass, entry, child.subentry_id
    )
    assert child_preview["capability_count"] == 4

    proposals = [
        {
            "logical_id": parent_id,
            "source_role": "primary",
            "source_entity": original_switch.data[CONF_SOURCE_PRIMARY],
            "candidates": [{"entity_id": new_switch.entity_id}],
        },
        {
            "logical_id": original_light.subentry_id,
            "source_role": "primary",
            "source_entity": original_light.data[CONF_SOURCE_PRIMARY],
            "candidates": [{"entity_id": new_light.entity_id}],
        },
        {
            "logical_id": child.subentry_id,
            "source_role": "primary",
            "source_entity": child.data[CONF_SOURCE_PRIMARY],
            "candidates": [{"entity_id": new_switch.entity_id}],
        },
        {
            "logical_id": child_light.subentry_id,
            "source_role": "primary",
            "source_entity": child_light.data[CONF_SOURCE_PRIMARY],
            "candidates": [{"entity_id": new_light.entity_id}],
        },
    ]
    mappings, missing = _parent_replacement_plan(
        hass,
        entry,
        original_switch,
        "primary",
        original_switch.data[CONF_SOURCE_PRIMARY],
        new_switch.entity_id,
        proposals,
        {
            parent_id: new_switch.entity_id,
            original_light.subentry_id: new_light.entity_id,
            child.subentry_id: new_switch.entity_id,
            child_light.subentry_id: new_light.entity_id,
        },
    )
    assert len(mappings) == 4
    assert not missing

    client = await hass_ws_client(hass)
    await client.send_json({
        "id": 1,
        "type": f"{DOMAIN}/whole_replacement_apply",
        "parent_id": parent_id,
        "candidate_device_id": new_device.id,
        "preview_token": preview["preview_token"],
        "candidate_entities": {
            parent_id: new_switch.entity_id,
            original_light.subentry_id: new_light.entity_id,
            child.subentry_id: new_switch.entity_id,
            child_light.subentry_id: new_light.entity_id,
        },
        "missing_capability_ids": [],
    })
    response = await client.receive_json()
    assert response["success"] is True, response

    await hass.async_block_till_done()
    assert entry.subentries[parent_id].data[CONF_SOURCE_PRIMARY] == new_switch.entity_id
    assert entry.subentries[original_light.subentry_id].data[CONF_SOURCE_PRIMARY] == new_light.entity_id
    assert entry.subentries[child.subentry_id].data[CONF_SOURCE_PRIMARY] == new_switch.entity_id
    assert entry.subentries[child_light.subentry_id].data[CONF_SOURCE_PRIMARY] == new_light.entity_id
    affected_ids = (
        parent_id,
        original_light.subentry_id,
        child.subentry_id,
        child_light.subentry_id,
    )
    histories = [
        entry.subentries[item_id].data["source_replacement_history"][-1]
        for item_id in affected_ids
    ]
    assert len({item["transaction_id"] for item in histories}) == 1
    assert all(item["rollback_supported"] is True for item in histories)

    await client.send_json({
        "id": 2,
        "type": f"{DOMAIN}/replacement_rollback",
        "logical_id": child.subentry_id,
        "transaction_id": histories[0]["transaction_id"],
    })
    rollback_response = await client.receive_json()
    assert rollback_response["success"] is True, rollback_response
    await hass.async_block_till_done()
    assert entry.subentries[parent_id].data[CONF_SOURCE_PRIMARY] == (
        original_switch.data[CONF_SOURCE_PRIMARY]
    )
    assert entry.subentries[original_light.subentry_id].data[CONF_SOURCE_PRIMARY] == (
        original_light.data[CONF_SOURCE_PRIMARY]
    )
    assert entry.subentries[child.subentry_id].data[CONF_SOURCE_PRIMARY] == (
        original_switch.data[CONF_SOURCE_PRIMARY]
    )
    assert entry.subentries[child_light.subentry_id].data[CONF_SOURCE_PRIMARY] == (
        original_light.data[CONF_SOURCE_PRIMARY]
    )
    # A rollback is part of the source-replacement history, not deletion of it.
    for item_id in affected_ids:
        retained = entry.subentries[item_id].data["source_replacement_history"]
        assert len(retained) == 1
        assert retained[0]["transaction_id"] == histories[0]["transaction_id"]
        assert retained[0]["status"] == "rolled_back"
        assert isinstance(retained[0].get("rolled_back_at"), str)


async def test_whole_replacement_preview_groups_compatible_entities_by_physical_device(
    hass: HomeAssistant,
):
    entry, parent_id, new_device, new_switch, new_light = await _grouped_fixture(hass)

    preview = api_whole_device._build_whole_replacement_preview(
        hass, entry, parent_id
    )

    assert preview["capability_count"] == 2
    assert len(preview["devices"]) == 1
    device = preview["devices"][0]
    assert device["device_id"] == new_device.id
    capabilities = {item["logical_id"]: item for item in device["capabilities"]}
    assert len(capabilities) == 2
    candidate_ids = {
        candidate["entity_id"]
        for capability in capabilities.values()
        for candidate in capability["candidates"]
    }
    assert {new_switch.entity_id, new_light.entity_id} <= candidate_ids
    switch_capability = next(
        item for item in capabilities.values() if item["type"] == "switch"
    )
    light_capability = next(
        item for item in capabilities.values() if item["type"] == "light"
    )
    assert new_switch.entity_id in {
        item["entity_id"] for item in switch_capability["candidates"]
    }
    assert new_light.entity_id in {
        item["entity_id"] for item in light_capability["candidates"]
    }
    assert {item["logical_id"] for item in preview["capabilities"]} == set(entry.subentries)


async def test_whole_replacement_preview_includes_safe_manual_candidates(
    hass: HomeAssistant,
):
    entry, parent_id, _new_device, _new_switch, _new_light = await _grouped_fixture(hass)
    manual_device = _source_entry(
        hass, "mqtt", "Different relay model", "manual-relay", "Other manufacturer", "Relay 8"
    )
    manual_switch = _register_entity(
        hass, "switch", "mqtt", "manual_switch", "manual_switch", manual_device.id
    )
    hass.states.async_set(manual_switch.entity_id, "off")

    preview = api_whole_device._build_whole_replacement_preview(
        hass, entry, parent_id
    )
    device = next(item for item in preview["devices"] if item["device_id"] == manual_device.id)
    switch_capability = next(item for item in device["capabilities"] if item["type"] == "switch")
    candidate = next(
        item for item in switch_capability["candidates"]
        if item["entity_id"] == manual_switch.entity_id
    )
    assert candidate["manual_only"] is True
    assert "Handmatig gekozen" in candidate["reason"]


def test_manual_replacement_compatibility_blocks_semantic_conflicts():
    source = {"domain": "sensor", "device_class": "temperature", "unit": "°C"}
    assert api_whole_device._manual_replacement_compatible(
        source, {"domain": "sensor", "device_class": "temperature", "unit": "°C"}, ["sensor"]
    )
    assert not api_whole_device._manual_replacement_compatible(
        source, {"domain": "switch", "device_class": None, "unit": None}, ["sensor"]
    )
    assert not api_whole_device._manual_replacement_compatible(
        source, {"domain": "sensor", "device_class": "humidity", "unit": "%"}, ["sensor"]
    )
    assert not api_whole_device._manual_replacement_compatible(
        source, {"domain": "sensor", "device_class": "temperature", "unit": "°F"}, ["sensor"]
    )
    assert api_whole_device._manual_replacement_compatible(
        source, {"domain": "sensor", "device_class": "temperature", "unit": None}, ["sensor"]
    )


async def test_whole_replacement_preview_reports_extra_entities_without_mapping_them(
    hass: HomeAssistant,
):
    entry, parent_id, new_device, _new_switch, _new_light = await _grouped_fixture(hass)
    extra = _register_entity(
        hass, "sensor", "mqtt", "new_temperature", "new_temperature", new_device.id
    )
    hass.states.async_set(extra.entity_id, "21.5", {"unit_of_measurement": "°C"})

    preview = api_whole_device._build_whole_replacement_preview(
        hass, entry, parent_id
    )
    device = next(item for item in preview["devices"] if item["device_id"] == new_device.id)
    assert {item["entity_id"] for item in device["extra_entities"]} == {extra.entity_id}
    mapped = {
        candidate["entity_id"]
        for capability in device["capabilities"]
        for candidate in capability["candidates"]
    }
    assert extra.entity_id not in mapped


async def test_whole_replacement_preview_rejects_capabilities_from_different_old_devices(
    hass: HomeAssistant,
):
    entry, parent_id, _new_device, _new_switch, _new_light = await _grouped_fixture(
        hass, same_old_device=False
    )

    try:
        api_whole_device._build_whole_replacement_preview(
            hass, entry, parent_id
        )
    except ValueError as err:
        assert str(err).startswith("whole_replacement_source_device_mismatch:")
        assert "switch.old_switch" in str(err)
        assert "light.old_light" in str(err)
    else:
        raise AssertionError("A logical parent spanning two physical devices must be rejected")


async def test_whole_replacement_keeps_stable_sdm_identity_and_suspends_skipped_capability(
    hass: HomeAssistant, monkeypatch
):
    # This identity-only test does not exercise MQTT. Avoid starting the
    # adapter's periodic retry timer when no MQTT integration is configured.
    async def skip_zigbee_start(_adapter):
        return None

    monkeypatch.setattr(Zigbee2MqttAdapter, "async_start", skip_zigbee_start)
    entry, parent_id, _new_device, new_switch, _new_light = await _grouped_fixture(hass)
    before = {
        item.unique_id: item.entity_id
        for item in er.async_get(hass).entities.values()
        if item.config_entry_id == entry.entry_id and item.platform == DOMAIN
    }
    members = list(entry.subentries.values())
    switch_member = next(item for item in members if item.data["type"] == "switch")
    light_member = next(item for item in members if item.data["type"] == "light")
    old_light_source = light_member.data["source_primary"]
    mappings = [{
        "subentry": switch_member,
        "source_entity": switch_member.data["source_primary"],
        "candidate_entity": new_switch.entity_id,
        "source_role": "primary",
    }]
    _apply_subentry_source_updates(
        hass, entry, mappings,
        [{"logical_id": light_member.subentry_id, "name": "Werkbank lamp"}],
        "keep",
    )

    switch_updated = entry.subentries[switch_member.subentry_id]
    light_updated = entry.subentries[light_member.subentry_id]
    assert switch_updated.data["source_primary"] == new_switch.entity_id
    assert light_updated.data["source_suspended"] is True
    assert light_updated.data["source_primary"] == old_light_source
    after = {
        item.unique_id: item.entity_id
        for item in er.async_get(hass).entities.values()
        if item.config_entry_id == entry.entry_id and item.platform == DOMAIN
    }
    assert after == before


async def test_logical_delete_scan_reports_yaml_entity_and_device_id_references(
    hass: HomeAssistant, monkeypatch
):
    entry, parent_id, _new_device, _new_switch, _new_light = await _grouped_fixture(hass)

    async def fake_index(_hass):
        class Index:
            def find(self, _kind, _entity_id):
                return set()
        return Index()

    logical_device = dr.async_get(hass).async_get_device_by_identifier(
        (DOMAIN, parent_id), entry.entry_id
    )
    assert logical_device is not None

    async def fake_overview(*_args, **_kwargs):
        return {
            "configuration_discovery": {
                "yaml_entity_references": {
                    "scan_status": "complete",
                    "device_references": [{
                        "device_id": logical_device.id,
                        "path": "automations.yaml",
                        "line": 51,
                        "field": "device_id",
                    }],
                    "references": [{
                        "entity_id": next(
                            item.entity_id for item in er.async_get(hass).entities.values()
                            if item.config_entry_id == entry.entry_id
                            and item.platform == DOMAIN
                            and item.config_subentry_id == parent_id
                        ),
                        "path": "automations.yaml",
                        "line": 42,
                        "field": "entity_id",
                    }],
                    "dynamic_fields": [],
                    "template_fields": [],
                },
                "blueprint_references": {"scan_status": "not_present", "references": [], "device_references": []},
            },
            "dashboard_entity_references": {
                "scan_status": "complete",
                "references": [],
                "dynamic_references": [],
            },
        }

    monkeypatch.setattr(api_whole_device, "async_create_text_index", fake_index)
    monkeypatch.setattr(api_whole_device, "_finders", lambda: {
        kind: (lambda _hass, _value: []) for kind in ("automations", "scripts", "scenes", "groups")
    })
    monkeypatch.setattr(api_whole_device, "_device_reference_finders", lambda: {
        kind: (lambda _hass, _value: []) for kind in ("automation_device", "script_device")
    })
    monkeypatch.setattr(api_whole_device, "async_build_overview", fake_overview)

    result = await api_whole_device._scan_parent_usage(
        hass, entry, parent_id
    )

    assert result["scan_status"] == "complete"
    assert result["reference_count"] == 2
    entity_reference = next(item for item in result["references"] if item["source"] == "yaml")
    device_reference = next(item for item in result["references"] if item["source"] == "yaml_device_id")
    assert entity_reference["path"] == "automations.yaml"
    assert entity_reference["line"] == 42
    assert device_reference["device_id"] == logical_device.id
    assert device_reference["line"] == 51


async def test_logical_delete_scan_reports_runtime_device_based_references(
    hass: HomeAssistant, monkeypatch
):
    entry, parent_id, _new_device, _new_switch, _new_light = await _grouped_fixture(hass)
    logical_device = dr.async_get(hass).async_get_device_by_identifier(
        (DOMAIN, parent_id), entry.entry_id
    )
    assert logical_device is not None

    async def fake_index(_hass):
        class Index:
            def find(self, _kind, _entity_id):
                return set()
        return Index()

    async def fake_overview(*_args, **_kwargs):
        return {
            "configuration_discovery": {
                "yaml_entity_references": {
                    "scan_status": "complete", "references": [],
                    "device_references": [], "dynamic_fields": [], "template_fields": [],
                },
                "blueprint_references": {
                    "scan_status": "not_present", "references": [], "device_references": [],
                },
            },
            "dashboard_entity_references": {
                "scan_status": "complete", "references": [], "dynamic_references": [],
            },
        }

    monkeypatch.setattr(api_whole_device, "async_create_text_index", fake_index)
    monkeypatch.setattr(api_whole_device, "_finders", lambda: {
        kind: (lambda _hass, _value: []) for kind in ("automations", "scripts", "scenes", "groups")
    })
    monkeypatch.setattr(api_whole_device, "_device_reference_finders", lambda: {
        "automation_device": lambda _hass, device_id: ["automation.device_trigger"],
        "script_device": lambda _hass, device_id: ["script.device_action"],
    })
    monkeypatch.setattr(api_whole_device, "async_build_overview", fake_overview)

    result = await api_whole_device._scan_parent_usage(hass, entry, parent_id)
    assert result["scan_status"] == "complete"
    device_refs = [item for item in result["references"] if item["source"] in {
        "automation_device", "script_device"
    }]
    assert {item["location"] for item in device_refs} == {
        "automation.device_trigger", "script.device_action"
    }
    assert all(item["device_id"] == logical_device.id for item in device_refs)


async def test_logical_delete_scan_is_partial_when_runtime_device_finder_fails(
    hass: HomeAssistant, monkeypatch
):
    entry, parent_id, _new_device, _new_switch, _new_light = await _grouped_fixture(hass)

    async def fake_index(_hass):
        class Index:
            def find(self, _kind, _entity_id):
                return set()
        return Index()

    async def fake_overview(*_args, **_kwargs):
        return {
            "configuration_discovery": {
                "yaml_entity_references": {
                    "scan_status": "complete", "references": [],
                    "device_references": [], "dynamic_fields": [], "template_fields": [],
                },
                "blueprint_references": {
                    "scan_status": "not_present", "references": [], "device_references": [],
                },
            },
            "dashboard_entity_references": {
                "scan_status": "complete", "references": [], "dynamic_references": [],
            },
        }

    def fail_device_lookup(_hass, _device_id):
        raise RuntimeError("controlled runtime lookup failure")

    monkeypatch.setattr(api_whole_device, "async_create_text_index", fake_index)
    monkeypatch.setattr(api_whole_device, "_finders", lambda: {
        kind: (lambda _hass, _value: []) for kind in ("automations", "scripts", "scenes", "groups")
    })
    monkeypatch.setattr(api_whole_device, "_device_reference_finders", lambda: {
        "automation_device": fail_device_lookup,
        "script_device": lambda _hass, _device_id: [],
    })
    monkeypatch.setattr(api_whole_device, "async_build_overview", fake_overview)

    result = await api_whole_device._scan_parent_usage(hass, entry, parent_id)
    assert result["scan_status"] == "partial"
    assert {
        "source": "automation_device",
        "device_id": dr.async_get(hass).async_get_device_by_identifier(
            (DOMAIN, parent_id), entry.entry_id
        ).id,
        "reason": "RuntimeError",
    } in result["scan_errors"]


async def test_logical_delete_scan_is_partial_when_dashboard_inventory_is_incomplete(
    hass: HomeAssistant, monkeypatch
):
    entry, parent_id, _new_device, _new_switch, _new_light = await _grouped_fixture(hass)

    async def fake_index(_hass):
        class Index:
            def find(self, _kind, _entity_id):
                return set()
        return Index()

    async def fake_overview(*_args, **_kwargs):
        return {
            "configuration_discovery": {
                "yaml_entity_references": {
                    "scan_status": "complete", "references": [],
                    "dynamic_fields": [], "template_fields": [],
                },
            },
            "dashboard_entity_references": {
                "scan_status": "partial", "references": [],
                "dynamic_references": [],
            },
        }

    monkeypatch.setattr(api_whole_device, "async_create_text_index", fake_index)
    monkeypatch.setattr(api_whole_device, "_finders", lambda: {
        kind: (lambda _hass, _value: []) for kind in ("automations", "scripts", "scenes", "groups")
    })
    monkeypatch.setattr(api_whole_device, "_device_reference_finders", lambda: {
        kind: (lambda _hass, _value: []) for kind in ("automation_device", "script_device")
    })
    monkeypatch.setattr(api_whole_device, "async_build_overview", fake_overview)

    result = await api_whole_device._scan_parent_usage(
        hass, entry, parent_id
    )

    assert result["scan_status"] == "partial"
    assert {"source": "dashboards", "reason": "scan_incomplete"} in result["scan_errors"]



async def test_forced_logical_delete_preserves_physical_entities_and_persists_snapshot(
    hass: HomeAssistant, monkeypatch, hass_ws_client
):
    entry, parent_id, _new_device, _new_switch, _new_light = await _grouped_fixture(hass)
    registry = er.async_get(hass)
    members = list(entry.subentries.values())
    physical_source_ids = {item.data["source_primary"] for item in members}
    physical_device_ids = {
        registry.async_get(entity_id).device_id for entity_id in physical_source_ids
    }
    logical_entity_ids = {
        item.entity_id for item in registry.entities.values()
        if item.config_entry_id == entry.entry_id
        and item.platform == DOMAIN
        and item.config_subentry_id == parent_id
    }
    logical_device = dr.async_get(hass).async_get_device_by_identifier(
        (DOMAIN, parent_id), entry.entry_id
    )
    assert logical_device is not None

    async def fake_scan(*_args):
        return {
            "parent_id": parent_id,
            "entity_ids": sorted(logical_entity_ids),
            "references": [{
                "source": "yaml", "entity_id": next(iter(logical_entity_ids)),
                "path": "automations.yaml", "line": 77,
            }],
            "reference_count": 1,
            "scan_status": "complete",
            "scan_errors": [],
            "reversible": False,
            "deletion_mode": "irreversible",
            "capability_count": len(members),
            "preview_token": "preview-force",
        }

    monkeypatch.setattr(api_whole_device, "_scan_parent_usage", fake_scan)
    client = await hass_ws_client(hass)
    await client.send_json({
        "id": 1,
        "type": f"{DOMAIN}/logical_delete_apply",
        "parent_id": parent_id,
        "force": True,
        "confirm_irreversible": True,
        "preview_token": "preview-force",
    })
    response = await client.receive_json()
    assert response["success"] is True, response
    assert response["result"]["physical_sources_preserved"] is True
    assert response["result"]["reversible"] is False
    await hass.async_block_till_done()

    assert not entry.subentries
    assert all(registry.async_get(entity_id) is not None for entity_id in physical_source_ids)
    assert all(dr.async_get(hass).async_get(device_id) is not None for device_id in physical_device_ids)
    assert all(registry.async_get(entity_id) is None for entity_id in logical_entity_ids)
    assert dr.async_get(hass).async_get_device_by_identifier(
        (DOMAIN, parent_id), entry.entry_id
    ) is None
    recovery = entry.runtime_data.storage.data["logical_delete_recovery"][
        response["result"]["recovery_snapshot_id"]
    ]
    assert recovery["status"] == "completed"
    assert recovery["reversible"] is False
    assert len(recovery["snapshot"]["subentries"]) == 2
    assert len(recovery["snapshot"]["entity_registry"]) == len(logical_entity_ids)


async def test_forced_logical_delete_cleans_only_owned_migration_recovery_state(
    hass: HomeAssistant, monkeypatch, hass_ws_client
):
    entry, parent_id, _new_device, _new_switch, _new_light = await _grouped_fixture(hass)
    storage = entry.runtime_data.storage
    members = list(entry.subentries.values())
    registry = er.async_get(hass)
    logical_entity_ids = {
        item.entity_id for item in registry.entities.values()
        if item.config_entry_id == entry.entry_id
        and item.platform == DOMAIN
        and item.config_subentry_id == parent_id
    }
    assert len(logical_entity_ids) == 2

    logical_ids = {parent_id, *(item.subentry_id for item in members)}
    target_entity = sorted(logical_entity_ids)[0]
    source_entity = members[0].data["source_primary"]
    transaction = await storage.async_create_recovery_transaction(
        scope=["automations.yaml"],
        include_dashboards=True,
        mappings=[{
            "original_entity_id": source_entity,
            "sdm_entity_id": target_entity,
        }],
        metadata={
            "logical_device_id": parent_id,
            "source_logical_id": members[0].subentry_id,
            "logical_device_name": "Test rolluik",
        },
    )
    transaction_id = transaction["id"]
    backup = await storage.async_create_recovery_backup(
        transaction_id,
        backup_type="yaml",
        payload={"content": "cover.rolluik_test"},
        description="test migration backup",
    )
    backup_id = backup["id"]

    # A separate-source migration is owned by its child capability, but its
    # lineage must make it part of the original logical device's forced cleanup.
    partial_transaction = await storage.async_create_recovery_transaction(
        scope=["automations.yaml"],
        include_dashboards=True,
        mappings=[{
            "original_entity_id": source_entity,
            "sdm_entity_id": target_entity,
        }],
        metadata={
            "kind": "yaml_dashboard_and_group_entity_migration",
            "logical_device_id": members[0].subentry_id,
            "logical_device_name": "Test rolluik bron",
            "partial_migration": True,
            "partial_origin_parent_id": parent_id,
            "partial_origin_source_id": members[0].subentry_id,
            "partial_child_logical_id": members[0].subentry_id,
            "source_logical_id": members[0].subentry_id,
            "partial_source_entity_id": source_entity,
            "rollback_scope": "source",
        },
    )
    partial_transaction_id = partial_transaction["id"]
    partial_backup = await storage.async_create_recovery_backup(
        partial_transaction_id,
        backup_type="yaml",
        payload={"content": "cover.rolluik_test"},
        description="partial-source migration backup",
    )
    partial_backup_id = partial_backup["id"]
    await storage.async_update_recovery_transaction(
        partial_transaction_id, status="failed", error="rollback_conflict_file_changed"
    )
    await storage.async_update_recovery_transaction(
        partial_transaction_id, status="rollback_pending"
    )

    unrelated = await storage.async_create_recovery_transaction(
        scope=["scripts.yaml"],
        include_dashboards=False,
        metadata={"logical_device_id": "unrelated-logical-device"},
    )
    unrelated_id = unrelated["id"]
    owned_log_event_ids = {
        event["id"]
        for event in storage.data["logbook"]["events"]
        if event.get("reference") in {transaction_id, partial_transaction_id}
    }
    unrelated_log_event_ids = {
        event["id"]
        for event in storage.data["logbook"]["events"]
        if event.get("reference") == unrelated_id
    }
    assert owned_log_event_ids
    assert unrelated_log_event_ids

    baseline = {
        "status": "available",
        "complete": True,
        "capabilities": ["cover"],
        "entities": [],
    }
    changed = {
        **baseline,
        "entities": [{"entity_id": "sensor.extra_capability"}],
    }
    await storage.async_reconcile_capability_snapshot(members[0].subentry_id, baseline)
    await storage.async_reconcile_capability_snapshot(members[0].subentry_id, changed)
    await storage.async_reconcile_capability_snapshot(members[1].subentry_id, baseline)

    async def fake_scan(*_args):
        return {
            "parent_id": parent_id,
            "entity_ids": sorted(logical_entity_ids),
            "references": [],
            "reference_count": 0,
            "possible_references": [],
            "possible_reference_count": 0,
            "scan_status": "complete",
            "scan_errors": [],
            "reversible": False,
            "deletion_mode": "irreversible",
            "capability_count": len(members),
            "preview_token": "preview-force-cleanup",
        }

    monkeypatch.setattr(api_whole_device, "_scan_parent_usage", fake_scan)
    client = await hass_ws_client(hass)
    await client.send_json({
        "id": 1,
        "type": f"{DOMAIN}/logical_delete_apply",
        "parent_id": parent_id,
        "force": True,
        "confirm_irreversible": True,
        "preview_token": "preview-force-cleanup",
    })
    response = await client.receive_json()
    assert response["success"] is True, response
    result = response["result"]
    assert result["deleted_migration_transactions"] == 2
    assert result["deleted_migration_backups"] == 2
    assert result["deleted_capability_snapshots"] == 2
    assert result["deleted_capability_pending"] == 1
    assert result["deleted_migration_log_events"] == len(owned_log_event_ids)

    remaining_log_event_ids = {
        event["id"] for event in storage.data["logbook"]["events"]
    }
    assert not (owned_log_event_ids & remaining_log_event_ids)
    assert unrelated_log_event_ids <= remaining_log_event_ids

    recovery = storage.data["migration_recovery"]
    assert transaction_id not in recovery["transactions"]
    assert partial_transaction_id not in recovery["transactions"]
    assert backup_id not in recovery["backups"]
    assert partial_backup_id not in recovery["backups"]
    assert unrelated_id in recovery["transactions"]
    from custom_components.smart_device_manager.overview import (
        migration_recovery_for_panel,
    )
    visible_recovery_ids = {
        item["id"] for item in migration_recovery_for_panel(storage)
    }
    assert transaction_id not in visible_recovery_ids
    assert partial_transaction_id not in visible_recovery_ids
    assert unrelated_id in visible_recovery_ids
    capability = storage.data["capability_reconciliation"]
    assert not (logical_ids & set(capability["snapshots"]))
    assert not (logical_ids & set(capability["pending"]))
    deletion_record = storage.data["logical_delete_recovery"][
        result["recovery_snapshot_id"]
    ]
    assert deletion_record["status"] == "completed"
    assert "migration_state" not in deletion_record["snapshot"]
    await hass.async_block_till_done()


async def test_normal_logical_delete_blocks_references_and_incomplete_scans(
    hass: HomeAssistant, monkeypatch, hass_ws_client
):
    entry, parent_id, _new_device, _new_switch, _new_light = await _grouped_fixture(hass)
    original_subentries = set(entry.subentries)

    async def fake_referenced_scan(*_args):
        return {
            "reference_count": 1, "scan_status": "complete",
            "scan_errors": [], "references": [{"source": "yaml"}],
            "capability_count": 2, "entity_ids": [],
            "preview_token": "preview-referenced",
        }

    monkeypatch.setattr(api_whole_device, "_scan_parent_usage", fake_referenced_scan)
    client = await hass_ws_client(hass)
    await client.send_json({
        "id": 1, "type": f"{DOMAIN}/logical_delete_apply",
        "parent_id": parent_id, "force": False,
        "confirm_irreversible": True, "preview_token": "preview-referenced",
    })
    response = await client.receive_json()
    assert response["success"] is False
    assert set(entry.subentries) == original_subentries

    async def fake_possible_scan(*_args):
        return {
            "reference_count": 0, "possible_reference_count": 1,
            "scan_status": "complete", "scan_errors": [],
            "references": [], "possible_references": [{"source": "dashboard"}],
            "capability_count": 2, "entity_ids": [],
            "preview_token": "preview-possible",
        }

    monkeypatch.setattr(api_whole_device, "_scan_parent_usage", fake_possible_scan)
    await client.send_json({
        "id": 2, "type": f"{DOMAIN}/logical_delete_apply",
        "parent_id": parent_id, "force": False,
        "confirm_irreversible": True, "preview_token": "preview-possible",
    })
    response = await client.receive_json()
    assert response["success"] is False
    assert response["error"]["code"] == "logical_delete_blocked"
    assert set(entry.subentries) == original_subentries

    async def fake_incomplete_scan(*_args):
        return {
            "reference_count": 0, "scan_status": "partial",
            "scan_errors": [{"source": "dashboards", "reason": "scan_incomplete"}],
            "references": [], "capability_count": 2, "entity_ids": [],
            "preview_token": "preview-incomplete",
        }

    monkeypatch.setattr(api_whole_device, "_scan_parent_usage", fake_incomplete_scan)
    await client.send_json({
        "id": 3, "type": f"{DOMAIN}/logical_delete_apply",
        "parent_id": parent_id, "force": False,
        "confirm_irreversible": True, "preview_token": "preview-incomplete",
    })
    response = await client.receive_json()
    assert response["success"] is False
    assert set(entry.subentries) == original_subentries


def _logical_delete_empty_scan(parent_id, capability_count, entity_ids):
    return {
        "parent_id": parent_id,
        "entity_ids": sorted(entity_ids),
        "references": [],
        "reference_count": 0,
        "possible_references": [],
        "possible_reference_count": 0,
        "scan_status": "complete",
        "scan_errors": [],
        "capability_count": capability_count,
        "preview_token": "logical-delete-migration-test",
    }


async def test_logical_delete_summary_separates_partial_rollback_from_history(
    hass: HomeAssistant,
):
    entry, parent_id, _new_device, _new_switch, _new_light = await _grouped_fixture(hass)
    storage = entry.runtime_data.storage
    members = list(entry.subentries.values())
    logical_entity_ids = {
        item.entity_id for item in er.async_get(hass).entities.values()
        if item.config_entry_id == entry.entry_id
        and item.platform == DOMAIN
        and item.config_subentry_id == parent_id
    }

    complete = await storage.async_create_recovery_transaction(
        scope=["automations.yaml"], include_dashboards=False,
        mappings=[{
            "original_entity_id": members[0].data["source_primary"],
            "sdm_entity_id": sorted(logical_entity_ids)[0],
        }],
        metadata={
            "logical_device_id": parent_id,
            "logical_device_name": "Test Device 1",
            "recovery_artifacts_deleted": True,
        },
    )
    await storage.async_update_recovery_transaction(complete["id"], status="failed")
    await storage.async_update_recovery_transaction(complete["id"], status="rollback_pending")
    await storage.async_update_recovery_transaction(
        complete["id"], status="rolled_back",
        rollback_verification={"success": True, "partial": False},
    )

    partial = await storage.async_create_recovery_transaction(
        scope=["automations.yaml"], include_dashboards=False,
        mappings=[{
            "original_entity_id": members[0].data["source_primary"],
            "sdm_entity_id": sorted(logical_entity_ids)[0],
        }],
        metadata={"logical_device_id": parent_id, "logical_device_name": "Test Device 1"},
    )
    backup = await storage.async_create_recovery_backup(
        partial["id"], backup_type="yaml", payload={"content": "cover.synthetic_device"},
    )
    await storage.async_update_recovery_transaction(partial["id"], status="failed")
    await storage.async_update_recovery_transaction(partial["id"], status="rollback_pending")
    storage.data["migration_recovery"]["transactions"][partial["id"]].update({
        "status": "rolled_back",
        "rollback_verification": {
            "success": True,
            "partial": True,
            "failed_files": [{"path": "automations.yaml", "reason": "rollback_reference_conflict_changed"}],
            "file_results": [{
                "path": "automations.yaml", "status": "partial",
                "reason": "rollback_reference_conflict_changed",
            }],
            "component_results": [{
                "component": "automation_runtime",
                "path": "automation:reload",
                "status": "not_run",
                "raw_status": "not_run",
                "reason": "rollback_components_pending",
            }],
        },
    })

    summary = api_whole_device._logical_delete_migration_summary(
        storage, parent_id, members, logical_entity_ids,
    )

    assert summary["migration_transaction_count"] == 2
    assert summary["migration_history_count"] == 1
    assert summary["migration_pending_count"] == 1
    assert summary["migration_blocked"] is True
    complete_record = next(
        item for item in summary["migration_transactions"] if item["id"] == complete["id"]
    )
    assert complete_record["recovery_artifacts_deleted"] is True
    partial_record = next(
        item for item in summary["migration_transactions"] if item["id"] == partial["id"]
    )
    assert partial_record["rollback_verified"] is False
    assert partial_record["rollback_partial"] is True
    assert partial_record["rollback_available"] is True
    assert partial_record["rollback_failures"]
    assert any(
        item["path"] == "automation:reload"
        for item in partial_record["rollback_failures"]
    )
    panel_record = next(
        item for item in api_whole_device.migration_recovery_for_panel(storage)
        if item["id"] == partial["id"]
    )
    assert panel_record["rollback_verification"]["component_results"][0]["status"] == "not_run"
    assert storage.get_recovery_backup(backup["id"])["integrity_valid"] is True


async def test_normal_logical_delete_blocks_unverified_migration_recovery(
    hass: HomeAssistant, monkeypatch, hass_ws_client
):
    entry, parent_id, _new_device, _new_switch, _new_light = await _grouped_fixture(hass)
    storage = entry.runtime_data.storage
    members = list(entry.subentries.values())
    logical_entity_ids = {
        item.entity_id for item in er.async_get(hass).entities.values()
        if item.config_entry_id == entry.entry_id
        and item.platform == DOMAIN
        and item.config_subentry_id == parent_id
    }
    transaction = await storage.async_create_recovery_transaction(
        scope=["automations.yaml"], include_dashboards=False,
        mappings=[{
            "original_entity_id": members[0].data["source_primary"],
            "sdm_entity_id": sorted(logical_entity_ids)[0],
        }],
        metadata={"logical_device_id": parent_id, "logical_device_name": "Test rolluik"},
    )
    await storage.async_create_recovery_backup(
        transaction["id"], backup_type="yaml", payload={"content": "cover.rolluik_test"},
    )
    await storage.async_update_recovery_transaction(transaction["id"], status="failed")
    await storage.async_update_recovery_transaction(transaction["id"], status="rollback_pending")

    async def empty_scan(*_args):
        return _logical_delete_empty_scan(parent_id, len(members), logical_entity_ids)

    monkeypatch.setattr(api_whole_device, "_scan_parent_usage", empty_scan)
    client = await hass_ws_client(hass)
    await client.send_json({
        "id": 1, "type": f"{DOMAIN}/logical_delete_apply",
        "parent_id": parent_id, "force": False, "confirm_irreversible": True,
        "preview_token": "logical-delete-migration-test", "migration_retention": "keep",
    })
    response = await client.receive_json()
    assert response["success"] is False
    assert response["error"]["code"] == "logical_delete_blocked"
    assert transaction["id"] in storage.data["migration_recovery"]["transactions"]
    assert set(entry.subentries) == {item.subentry_id for item in members}


async def test_normal_logical_delete_can_keep_verified_migration_history(
    hass: HomeAssistant, monkeypatch, hass_ws_client
):
    entry, parent_id, _new_device, _new_switch, _new_light = await _grouped_fixture(hass)
    storage = entry.runtime_data.storage
    members = list(entry.subentries.values())
    logical_entity_ids = {
        item.entity_id for item in er.async_get(hass).entities.values()
        if item.config_entry_id == entry.entry_id
        and item.platform == DOMAIN
        and item.config_subentry_id == parent_id
    }
    transaction = await storage.async_create_recovery_transaction(
        scope=["automations.yaml"], include_dashboards=False,
        mappings=[{
            "original_entity_id": members[0].data["source_primary"],
            "sdm_entity_id": sorted(logical_entity_ids)[0],
        }],
        metadata={"logical_device_id": parent_id, "logical_device_name": "Test rolluik"},
    )
    backup = await storage.async_create_recovery_backup(
        transaction["id"], backup_type="yaml", payload={"content": "cover.rolluik_test"},
    )
    await storage.async_update_recovery_transaction(transaction["id"], status="failed")
    await storage.async_set_recovery_artifact_retention_choice(transaction["id"], False)
    await storage.async_update_recovery_transaction(transaction["id"], status="rollback_pending")
    # The delete dialog's global keep choice must override a previous
    # per-transaction cleanup preference while rollback is still pending.
    await storage.async_set_recovery_artifact_retention_choice(transaction["id"], True)
    await storage.async_update_recovery_transaction(
        transaction["id"], status="rolled_back",
        rollback_verification={"success": True, "partial": False},
    )
    event_ids = {
        event["id"] for event in storage.data["logbook"]["events"]
        if event.get("reference") == transaction["id"]
    }

    async def empty_scan(*_args):
        return _logical_delete_empty_scan(parent_id, len(members), logical_entity_ids)

    monkeypatch.setattr(api_whole_device, "_scan_parent_usage", empty_scan)
    client = await hass_ws_client(hass)
    await client.send_json({
        "id": 1, "type": f"{DOMAIN}/logical_delete_apply",
        "parent_id": parent_id, "force": False, "confirm_irreversible": True,
        "preview_token": "logical-delete-migration-test", "migration_retention": "keep",
    })
    response = await client.receive_json()
    assert response["success"] is True, response
    recovery = storage.data["migration_recovery"]
    assert transaction["id"] in recovery["transactions"]
    assert backup["id"] in recovery["backups"]
    assert event_ids <= {event["id"] for event in storage.data["logbook"]["events"]}
    assert response["result"]["migration_history_retained"] is True
    assert response["result"]["deleted_migration_transactions"] == 0
    # The MQTT adapter may be retrying while the test broker is unavailable.
    # Unload the config entry so its periodic retry listener is cancelled.
    await hass.async_block_till_done()
    if entry.state is ConfigEntryState.LOADED:
        await hass.config_entries.async_unload(entry.entry_id)


async def test_normal_logical_delete_can_remove_verified_migration_history(
    hass: HomeAssistant, monkeypatch, hass_ws_client
):
    entry, parent_id, _new_device, _new_switch, _new_light = await _grouped_fixture(hass)
    storage = entry.runtime_data.storage
    members = list(entry.subentries.values())
    logical_entity_ids = {
        item.entity_id for item in er.async_get(hass).entities.values()
        if item.config_entry_id == entry.entry_id
        and item.platform == DOMAIN
        and item.config_subentry_id == parent_id
    }
    transaction = await storage.async_create_recovery_transaction(
        scope=["automations.yaml"], include_dashboards=False,
        mappings=[{
            "original_entity_id": members[0].data["source_primary"],
            "sdm_entity_id": sorted(logical_entity_ids)[0],
        }],
        metadata={"logical_device_id": parent_id, "logical_device_name": "Test rolluik"},
    )
    backup = await storage.async_create_recovery_backup(
        transaction["id"], backup_type="yaml", payload={"content": "cover.rolluik_test"},
    )
    await storage.async_update_recovery_transaction(transaction["id"], status="failed")
    await storage.async_update_recovery_transaction(transaction["id"], status="rollback_pending")
    await storage.async_update_recovery_transaction(
        transaction["id"], status="rolled_back",
        rollback_verification={"success": True, "partial": False},
    )

    async def empty_scan(*_args):
        return _logical_delete_empty_scan(parent_id, len(members), logical_entity_ids)

    monkeypatch.setattr(api_whole_device, "_scan_parent_usage", empty_scan)
    client = await hass_ws_client(hass)
    await client.send_json({
        "id": 1, "type": f"{DOMAIN}/logical_delete_apply",
        "parent_id": parent_id, "force": False, "confirm_irreversible": True,
        "preview_token": "logical-delete-migration-test", "migration_retention": "delete",
    })
    response = await client.receive_json()
    assert response["success"] is True, response
    recovery = storage.data["migration_recovery"]
    assert transaction["id"] not in recovery["transactions"]
    assert backup["id"] not in recovery["backups"]
    assert not any(
        event.get("reference") == transaction["id"]
        for event in storage.data["logbook"]["events"]
    )
    assert response["result"]["migration_history_retained"] is False
    assert response["result"]["deleted_migration_transactions"] == 1
    # Removing recovery history persists a Store update and can trigger the
    # integration update listener; unload it so adapter retry timers are closed.
    await hass.async_block_till_done()
    if entry.state is ConfigEntryState.LOADED:
        await hass.config_entries.async_unload(entry.entry_id)


async def test_logical_delete_apply_rejects_stale_reference_scan_without_mutation(
    hass: HomeAssistant, monkeypatch, hass_ws_client
):
    entry, parent_id, _new_device, _new_switch, _new_light = await _grouped_fixture(hass)
    original_subentries = set(entry.subentries)

    async def changed_scan(*_args):
        return {
            "parent_id": parent_id,
            "entity_ids": [],
            "references": [{"source": "yaml", "entity_id": "light.sdm_example", "path": "automations.yaml", "line": 12}],
            "reference_count": 1,
            "scan_status": "complete",
            "scan_errors": [],
            "capability_count": 2,
            "preview_token": "new-reference-scan-token",
        }

    monkeypatch.setattr(api_whole_device, "_scan_parent_usage", changed_scan)
    client = await hass_ws_client(hass)
    await client.send_json({
        "id": 1, "type": f"{DOMAIN}/logical_delete_apply",
        "parent_id": parent_id, "force": True,
        "confirm_irreversible": True, "preview_token": "old-reference-scan-token",
    })
    response = await client.receive_json()
    assert response["success"] is False
    assert response["error"]["code"] == "logical_delete_preview_stale"
    assert set(entry.subentries) == original_subentries
    assert not entry.runtime_data.storage.data.get("logical_delete_recovery")


async def test_failed_logical_delete_restores_every_removed_entity_registry_row(
    hass: HomeAssistant, monkeypatch, hass_ws_client
):
    entry, parent_id, _new_device, _new_switch, _new_light = await _grouped_fixture(hass)
    entity_registry = er.async_get(hass)
    device_registry = dr.async_get(hass)
    logical_device = device_registry.async_get_device_by_identifier(
        (DOMAIN, parent_id), entry.entry_id
    )
    assert logical_device is not None
    original_subentry_ids = set(entry.subentries)
    original_rows = {
        item.entity_id: {
            "id": item.id,
            "unique_id": item.unique_id,
            "device_id": item.device_id,
            "config_subentry_id": item.config_subentry_id,
            "area_id": item.area_id,
            "disabled_by": item.disabled_by,
            "hidden_by": item.hidden_by,
            "name": item.name,
            "icon": item.icon,
            "labels": set(item.labels),
            "options": item.options,
        }
        for item in entity_registry.entities.values()
        if item.config_entry_id == entry.entry_id
        and item.platform == DOMAIN
        and item.config_subentry_id == parent_id
    }
    assert len(original_rows) == 2

    async def fake_scan(*_args):
        return {
            "reference_count": 0, "scan_status": "complete",
            "scan_errors": [], "references": [], "capability_count": 2,
            "entity_ids": sorted(original_rows),
            "preview_token": "preview-partial",
        }

    monkeypatch.setattr(api_whole_device, "_scan_parent_usage", fake_scan)
    original_remove = entity_registry.async_remove
    calls = 0

    def fail_second_remove(entity_id):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("controlled entity-registry failure")
        return original_remove(entity_id)

    monkeypatch.setattr(entity_registry, "async_remove", fail_second_remove)
    client = await hass_ws_client(hass)
    await client.send_json({
        "id": 1, "type": f"{DOMAIN}/logical_delete_apply",
        "parent_id": parent_id, "force": False,
        "confirm_irreversible": True, "preview_token": "preview-partial",
    })
    response = await client.receive_json()
    assert response["success"] is False
    assert response["error"]["code"] == "logical_delete_rolled_back"

    assert set(entry.subentries) == original_subentry_ids
    restored_device = device_registry.async_get_device_by_identifier(
        (DOMAIN, parent_id), entry.entry_id
    )
    assert restored_device is not None
    assert restored_device.id == logical_device.id
    for entity_id, expected in original_rows.items():
        restored = entity_registry.async_get(entity_id)
        assert restored is not None
        assert restored.id == expected["id"]
        assert restored.unique_id == expected["unique_id"]
        assert restored.device_id == expected["device_id"]
        assert restored.config_subentry_id == expected["config_subentry_id"]
        assert restored.area_id == expected["area_id"]
        assert restored.disabled_by == expected["disabled_by"]
        assert restored.hidden_by == expected["hidden_by"]
        assert restored.name == expected["name"]
        assert restored.icon == expected["icon"]
        assert set(restored.labels) == expected["labels"]
        assert restored.options == expected["options"]

    records = entry.runtime_data.storage.data["logical_delete_recovery"]
    assert len(records) == 1
    recovery = next(iter(records.values()))
    assert recovery["status"] == "rolled_back"
    assert recovery["snapshot"]["restore_supported"] is False
    assert len(recovery["snapshot"]["subentries"]) == 2




async def test_logical_delete_rollback_failure_retains_critical_recovery_snapshot(
    hass: HomeAssistant, monkeypatch, hass_ws_client
):
    entry, parent_id, _new_device, _new_switch, _new_light = await _grouped_fixture(hass)
    entity_registry = er.async_get(hass)
    member_ids = set(entry.subentries)
    original_remove = entity_registry.async_remove
    original_create = entity_registry.async_get_or_create
    calls = 0

    async def fake_scan(*_args):
        return {
            "reference_count": 0, "scan_status": "complete",
            "scan_errors": [], "references": [], "capability_count": 2,
            "entity_ids": [],
            "preview_token": "preview-rollback-failure",
        }

    def fail_second_remove(entity_id):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("controlled entity-registry failure")
        return original_remove(entity_id)

    def fail_restore(domain, platform, unique_id, **kwargs):
        if unique_id in member_ids and entity_registry.async_get(
            next(
                (
                    item.entity_id
                    for item in er.async_get(hass).entities.values()
                    if item.unique_id == unique_id
                ),
                "",
            )
        ) is None:
            raise RuntimeError("controlled registry restore failure")
        return original_create(domain, platform, unique_id, **kwargs)

    monkeypatch.setattr(api_whole_device, "_scan_parent_usage", fake_scan)
    monkeypatch.setattr(entity_registry, "async_remove", fail_second_remove)
    monkeypatch.setattr(entity_registry, "async_get_or_create", fail_restore)
    client = await hass_ws_client(hass)
    await client.send_json({
        "id": 1, "type": f"{DOMAIN}/logical_delete_apply",
        "parent_id": parent_id, "force": False,
        "confirm_irreversible": True,
        "preview_token": "preview-rollback-failure",
    })
    response = await client.receive_json()
    assert response["success"] is False
    assert response["error"]["code"] == "logical_delete_partial_failure"
    records = entry.runtime_data.storage.data["logical_delete_recovery"]
    recovery = next(iter(records.values()))
    assert recovery["status"] == "partial_failure"
    assert len(recovery["snapshot"]["entity_registry"]) == 2
    assert len(entry.subentries) == 2
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_failed_logical_delete_after_subentry_update_restores_device_and_entities(
    hass: HomeAssistant, monkeypatch, hass_ws_client
):
    entry, parent_id, _new_device, _new_switch, _new_light = await _grouped_fixture(hass)
    entity_registry = er.async_get(hass)
    device_registry = dr.async_get(hass)
    logical_device = device_registry.async_get_device_by_identifier(
        (DOMAIN, parent_id), entry.entry_id
    )
    assert logical_device is not None
    original_subentry_ids = set(entry.subentries)
    original_entity_ids = {
        item.entity_id
        for item in entity_registry.entities.values()
        if item.config_entry_id == entry.entry_id
        and item.platform == DOMAIN
        and item.config_subentry_id == parent_id
    }
    assert len(original_entity_ids) == 2

    async def fake_scan(*_args):
        return {
            "reference_count": 0, "scan_status": "complete",
            "scan_errors": [], "references": [], "capability_count": 2,
            "entity_ids": sorted(original_entity_ids),
            "preview_token": "preview-after-update",
        }

    monkeypatch.setattr(api_whole_device, "_scan_parent_usage", fake_scan)
    original_update = hass.config_entries._async_update_entry

    def fail_after_subentry_removal(config_entry, **kwargs):
        result = original_update(config_entry, **kwargs)
        new_subentries = kwargs.get("subentries")
        if new_subentries is not None and set(new_subentries) < original_subentry_ids:
            raise RuntimeError("controlled failure after Config Entry mutation")
        return result

    monkeypatch.setattr(
        hass.config_entries, "_async_update_entry", fail_after_subentry_removal
    )
    client = await hass_ws_client(hass)
    await client.send_json({
        "id": 1, "type": f"{DOMAIN}/logical_delete_apply",
        "parent_id": parent_id, "force": False,
        "confirm_irreversible": True, "preview_token": "preview-after-update",
    })
    response = await client.receive_json()
    assert response["success"] is False
    assert response["error"]["code"] == "logical_delete_rolled_back"
    await hass.async_block_till_done()

    assert set(entry.subentries) == original_subentry_ids
    restored_device = device_registry.async_get_device_by_identifier(
        (DOMAIN, parent_id), entry.entry_id
    )
    assert restored_device is not None
    assert restored_device.id == logical_device.id
    assert {
        item.entity_id
        for item in entity_registry.entities.values()
        if item.config_entry_id == entry.entry_id
        and item.platform == DOMAIN
        and item.config_subentry_id == parent_id
    } == original_entity_ids
    recovery = next(iter(entry.runtime_data.storage.data["logical_delete_recovery"].values()))
    assert recovery["status"] == "rolled_back"
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_whole_replacement_apply_revalidates_preview_and_preserves_sdm_identity(
    hass: HomeAssistant, hass_ws_client
):
    entry, parent_id, new_device, new_switch, new_light = await _grouped_fixture(hass)
    preview = api_whole_device._build_whole_replacement_preview(hass, entry, parent_id)
    device = next(item for item in preview["devices"] if item["device_id"] == new_device.id)
    mapping = {}
    for capability in device["capabilities"]:
        candidate_ids = {item["entity_id"] for item in capability["candidates"]}
        expected = new_switch.entity_id if capability["type"] == "switch" else new_light.entity_id
        assert expected in candidate_ids
        mapping[capability["logical_id"]] = expected
    before = {
        item.unique_id: item.entity_id
        for item in er.async_get(hass).entities.values()
        if item.config_entry_id == entry.entry_id and item.platform == DOMAIN
    }
    old_sources = {
        item.data["source_primary"] for item in entry.subentries.values()
    }
    client = await hass_ws_client(hass)
    await client.send_json({
        "id": 1,
        "type": f"{DOMAIN}/whole_replacement_apply",
        "parent_id": parent_id,
        "candidate_device_id": new_device.id,
        "preview_token": preview["preview_token"],
        "candidate_entities": mapping,
        "missing_capability_ids": [],
    })
    response = await client.receive_json()
    assert response["success"] is True, response
    await hass.async_block_till_done()
    assert set(response["result"]["updated_capabilities"]) == set(mapping)
    assert {
        item.unique_id: item.entity_id
        for item in er.async_get(hass).entities.values()
        if item.config_entry_id == entry.entry_id and item.platform == DOMAIN
    } == before
    assert {
        item.data["source_primary"] for item in entry.subentries.values()
    } == {new_switch.entity_id, new_light.entity_id}
    assert all(er.async_get(hass).async_get(entity_id) is not None for entity_id in old_sources)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_whole_replacement_apply_suspends_missing_capability_over_websocket(
    hass: HomeAssistant, hass_ws_client
):
    entry, parent_id, new_device, new_switch, _new_light = await _grouped_fixture(hass)
    preview = api_whole_device._build_whole_replacement_preview(hass, entry, parent_id)
    switch = next(item for item in entry.subentries.values() if item.data["type"] == "switch")
    light = next(item for item in entry.subentries.values() if item.data["type"] == "light")
    old_light_source = light.data[CONF_SOURCE_PRIMARY]
    before = {
        item.unique_id: item.entity_id
        for item in er.async_get(hass).entities.values()
        if item.config_entry_id == entry.entry_id and item.platform == DOMAIN
    }
    client = await hass_ws_client(hass)
    await client.send_json({
        "id": 1,
        "type": f"{DOMAIN}/whole_replacement_apply",
        "parent_id": parent_id,
        "candidate_device_id": new_device.id,
        "preview_token": preview["preview_token"],
        "candidate_entities": {switch.subentry_id: new_switch.entity_id},
        "missing_capability_ids": [light.subentry_id],
        "missing_action": "keep",
    })
    response = await client.receive_json()
    assert response["success"] is True, response
    assert response["result"]["updated_capabilities"] == [switch.subentry_id]
    assert response["result"]["suspended_capabilities"] == [light.subentry_id]
    await hass.async_block_till_done()

    assert entry.subentries[switch.subentry_id].data[CONF_SOURCE_PRIMARY] == new_switch.entity_id
    assert entry.subentries[light.subentry_id].data[CONF_SOURCE_SUSPENDED] is True
    assert entry.subentries[light.subentry_id].data[CONF_SOURCE_PRIMARY] == old_light_source
    assert {
        item.unique_id: item.entity_id
        for item in er.async_get(hass).entities.values()
        if item.config_entry_id == entry.entry_id and item.platform == DOMAIN
    } == before
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_whole_replacement_apply_preserves_specific_update_error(
    hass: HomeAssistant, hass_ws_client, monkeypatch
):
    entry, parent_id, new_device, new_switch, new_light = await _grouped_fixture(hass)
    preview = api_whole_device._build_whole_replacement_preview(hass, entry, parent_id)
    mapping = {
        item.subentry_id: (
            new_switch.entity_id if item.data["type"] == "switch" else new_light.entity_id
        )
        for item in entry.subentries.values()
    }

    def fail_update(*_args, **_kwargs):
        raise ValueError("parent_replacement_signature_unavailable")

    monkeypatch.setattr(api_whole_device, "_apply_subentry_source_updates", fail_update)
    client = await hass_ws_client(hass)
    await client.send_json({
        "id": 1,
        "type": f"{DOMAIN}/whole_replacement_apply",
        "parent_id": parent_id,
        "candidate_device_id": new_device.id,
        "preview_token": preview["preview_token"],
        "candidate_entities": mapping,
        "missing_capability_ids": [],
    })
    response = await client.receive_json()
    assert response["success"] is False
    assert response["error"]["code"] == "parent_replacement_signature_unavailable"
    assert "parent_replacement_signature_unavailable" in response["error"]["message"]


async def test_whole_replacement_apply_rejects_stale_preview_without_mutation(
    hass: HomeAssistant, hass_ws_client
):
    entry, parent_id, new_device, new_switch, new_light = await _grouped_fixture(hass)
    preview = api_whole_device._build_whole_replacement_preview(hass, entry, parent_id)
    device = next(item for item in preview["devices"] if item["device_id"] == new_device.id)
    mapping = {}
    for capability in device["capabilities"]:
        expected = new_switch.entity_id if capability["type"] == "switch" else new_light.entity_id
        mapping[capability["logical_id"]] = expected

    member = next(iter(entry.subentries.values()))
    hass.config_entries.async_update_subentry(
        entry, member, data={**dict(member.data), CONF_SOURCE_SIGNATURE: {"device_id": "changed-after-preview"}}
    )
    # Updating a subentry can schedule a config-entry reload on newer HA
    # versions. Let that lifecycle transition finish before exercising the
    # WebSocket handler, which intentionally accepts only loaded entries.
    await hass.async_block_till_done()
    before = {
        item.subentry_id: dict(item.data) for item in entry.subentries.values()
    }
    client = await hass_ws_client(hass)
    await client.send_json({
        "id": 1,
        "type": f"{DOMAIN}/whole_replacement_apply",
        "parent_id": parent_id,
        "candidate_device_id": new_device.id,
        "preview_token": preview["preview_token"],
        "candidate_entities": mapping,
        "missing_capability_ids": [],
    })
    response = await client.receive_json()
    assert response["success"] is False
    assert response["error"]["code"] == "whole_replacement_preview_stale"
    assert {
        item.subentry_id: dict(item.data) for item in entry.subentries.values()
    } == before



async def test_whole_device_replacement_websocket_updates_all_selected_capabilities(
    hass: HomeAssistant, hass_ws_client
):
    entry, parent_id, _new_device, new_switch, new_light = await _grouped_fixture(hass)
    members = {item.data["type"]: item for item in entry.subentries.values()}
    registry = er.async_get(hass)
    logical_entity_ids = {
        item.unique_id: item.entity_id
        for item in registry.entities.values()
        if item.config_entry_id == entry.entry_id
        and item.platform == DOMAIN
        and item.config_subentry_id == parent_id
    }
    old_sources = {
        kind: member.data["source_primary"] for kind, member in members.items()
    }

    client = await hass_ws_client(hass)
    await client.send_json({
        "id": 1,
        "type": f"{DOMAIN}/whole_replacement_preview",
        "parent_id": parent_id,
    })
    preview_response = await client.receive_json()
    assert preview_response["success"] is True, preview_response
    preview = preview_response["result"]
    candidate_device = next(
        item for item in preview["devices"] if item["device_id"] == _new_device.id
    )
    available = {
        capability["logical_id"]: {
            candidate["entity_id"] for candidate in capability["candidates"]
        }
        for capability in candidate_device["capabilities"]
    }
    assert new_switch.entity_id in available[members["switch"].subentry_id]
    assert new_light.entity_id in available[members["light"].subentry_id]

    await client.send_json({
        "id": 2,
        "type": f"{DOMAIN}/whole_replacement_apply",
        "parent_id": parent_id,
        "candidate_device_id": _new_device.id,
        "preview_token": preview["preview_token"],
        "candidate_entities": {
            members["switch"].subentry_id: new_switch.entity_id,
            members["light"].subentry_id: new_light.entity_id,
        },
        "missing_capability_ids": [],
    })
    apply_response = await client.receive_json()
    assert apply_response["success"] is True, apply_response
    await hass.async_block_till_done()

    assert entry.subentries[members["switch"].subentry_id].data["source_primary"] == new_switch.entity_id
    assert entry.subentries[members["light"].subentry_id].data["source_primary"] == new_light.entity_id
    switch_history = entry.subentries[members["switch"].subentry_id].data["source_replacement_history"]
    light_history = entry.subentries[members["light"].subentry_id].data["source_replacement_history"]
    assert switch_history[-1]["transaction_id"] == light_history[-1]["transaction_id"]
    assert switch_history[-1]["rollback_supported"] is True
    assert light_history[-1]["rollback_supported"] is True
    assert {
        item.unique_id: item.entity_id
        for item in registry.entities.values()
        if item.config_entry_id == entry.entry_id
        and item.platform == DOMAIN
        and item.config_subentry_id == parent_id
    } == logical_entity_ids
    assert all(registry.async_get(source_id) is not None for source_id in old_sources.values())

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_logical_delete_classifies_dashboard_text_candidates_as_possible(
    hass: HomeAssistant, monkeypatch
):
    entry, parent_id, _new_device, _new_switch, _new_light = await _grouped_fixture(hass)
    entity_id = next(
        item.entity_id for item in er.async_get(hass).entities.values()
        if item.config_entry_id == entry.entry_id
        and item.platform == DOMAIN
        and item.config_subentry_id == parent_id
    )

    async def fake_index(_hass):
        class Index:
            def find(self, _kind, _entity_id):
                return set()
        return Index()

    async def fake_overview(*_args, **_kwargs):
        return {
            "configuration_discovery": {
                "yaml_entity_references": {
                    "scan_status": "complete", "references": [],
                    "device_references": [], "dynamic_fields": [], "template_fields": [],
                },
                "blueprint_references": {
                    "scan_status": "not_present", "references": [],
                    "device_references": [], "dynamic_fields": [], "template_fields": [],
                },
            },
            "dashboard_entity_references": {
                "scan_status": "complete",
                "references": [{
                    "entity_id": entity_id,
                    "dashboard_title": "Dashboard Alpha",
                    "view_title": "Woonkamer",
                    "location": "views[0].cards[0].content",
                }],
                "dynamic_references": [],
            },
        }

    monkeypatch.setattr(api_whole_device, "async_create_text_index", fake_index)
    monkeypatch.setattr(api_whole_device, "_finders", lambda: {
        kind: (lambda _hass, _value: [])
        for kind in ("automations", "scripts", "scenes", "groups")
    })
    monkeypatch.setattr(api_whole_device, "_device_reference_finders", lambda: {
        kind: (lambda _hass, _value: [])
        for kind in ("automation_device", "script_device")
    })
    monkeypatch.setattr(api_whole_device, "async_build_overview", fake_overview)

    result = await api_whole_device._scan_parent_usage(hass, entry, parent_id)

    assert result["scan_status"] == "complete"
    assert result["reference_count"] == 0
    assert result["possible_reference_count"] == 1
    assert result["possible_references"][0]["source"] == "dashboard"
    assert result["possible_references"][0]["reason"] == (
        "dashboard_text_candidate_not_proof_of_executable_usage"
    )
    assert result["possible_references"][0]["view"] == "Woonkamer"
    assert result["possible_references"][0]["location"] == "views[0].cards[0].content"


async def test_logical_delete_classifies_matching_yaml_dynamic_reference_as_possible(
    hass: HomeAssistant, monkeypatch
):
    import hashlib

    entry, parent_id, _new_device, _new_switch, _new_light = await _grouped_fixture(hass)
    entity_id = next(
        item.entity_id for item in er.async_get(hass).entities.values()
        if item.config_entry_id == entry.entry_id
        and item.platform == DOMAIN
        and item.config_subentry_id == parent_id
    )
    fingerprint = hashlib.sha256(entity_id.encode("utf-8")).hexdigest()

    async def fake_index(_hass):
        class Index:
            def find(self, _kind, _entity_id):
                return set()
        return Index()

    async def fake_overview(*_args, **_kwargs):
        return {
            "configuration_discovery": {
                "yaml_entity_references": {
                    "scan_status": "complete", "references": [],
                    "device_references": [],
                    "dynamic_fields": [{
                        "path": "automations.yaml", "line": 23,
                        "field": "action[0].target.entity_id",
                        "reason": "template_not_evaluated",
                        "literal_entity_id_hashes": [fingerprint],
                        "kind": "entity_reference",
                    }],
                    "template_fields": [], "errors": [],
                },
                "blueprint_references": {
                    "scan_status": "not_present", "references": [],
                    "device_references": [], "dynamic_fields": [], "template_fields": [],
                },
            },
            "dashboard_entity_references": {
                "scan_status": "complete", "references": [], "dynamic_references": [],
            },
        }

    monkeypatch.setattr(api_whole_device, "async_create_text_index", fake_index)
    monkeypatch.setattr(api_whole_device, "_finders", lambda: {
        kind: (lambda _hass, _value: [])
        for kind in ("automations", "scripts", "scenes", "groups")
    })
    monkeypatch.setattr(api_whole_device, "_device_reference_finders", lambda: {
        kind: (lambda _hass, _value: [])
        for kind in ("automation_device", "script_device")
    })
    monkeypatch.setattr(api_whole_device, "async_build_overview", fake_overview)

    result = await api_whole_device._scan_parent_usage(hass, entry, parent_id)

    assert result["scan_status"] == "complete"
    assert result["reference_count"] == 0
    assert result["possible_reference_count"] == 1
    assert result["possible_references"][0]["source"] == "yaml_dynamic"
    assert result["possible_references"][0]["path"] == "automations.yaml"

async def test_logical_delete_keeps_unattributed_yaml_dynamic_fields_global(
    hass: HomeAssistant, monkeypatch
):
    entry, parent_id, _new_device, _new_switch, _new_light = await _grouped_fixture(hass)

    async def fake_index(_hass):
        class Index:
            def find(self, _kind, _entity_id):
                return set()
        return Index()

    async def fake_overview(*_args, **_kwargs):
        return {
            "configuration_discovery": {
                "yaml_entity_references": {
                    "scan_status": "complete",
                    "references": [],
                    "device_references": [],
                    "dynamic_fields": [
                        {
                            "path": "packages/chore_ops/choreops_bonustijd.yaml",
                            "line": line,
                            "field": f"actions[{line}].target.entity_id",
                            "reason": "template_not_evaluated",
                            "literal_entity_id_hashes": [],
                            "kind": "entity_reference",
                        }
                        for line in (187, 189, 250, 259, 268, 272)
                    ],
                    "template_fields": [],
                    "errors": [],
                },
                "blueprint_references": {
                    "scan_status": "not_present",
                    "references": [],
                    "device_references": [],
                    "dynamic_fields": [],
                    "template_fields": [],
                },
            },
            "dashboard_entity_references": {
                "scan_status": "complete",
                "references": [],
                "dynamic_references": [],
            },
        }

    monkeypatch.setattr(api_whole_device, "async_create_text_index", fake_index)
    monkeypatch.setattr(api_whole_device, "_finders", lambda: {
        kind: (lambda _hass, _value: [])
        for kind in ("automations", "scripts", "scenes", "groups")
    })
    monkeypatch.setattr(api_whole_device, "_device_reference_finders", lambda: {
        kind: (lambda _hass, _value: [])
        for kind in ("automation_device", "script_device")
    })
    monkeypatch.setattr(api_whole_device, "async_build_overview", fake_overview)

    result = await api_whole_device._scan_parent_usage(hass, entry, parent_id)

    assert result["scan_status"] == "complete"
    assert result["reference_count"] == 0
    assert result["possible_reference_count"] == 0
    assert result["scan_errors"] == []



async def test_logical_delete_ignores_unrelated_dynamic_dashboard_entity_ids(
    hass: HomeAssistant, monkeypatch
):
    """A dashboard template naming another entity is not a gap for this device."""
    entry, parent_id, _new_device, _new_switch, _new_light = await _grouped_fixture(hass)
    helper = _register_entity(
        hass, "sensor", "choreops", "dashboard_helper", "choreops_dashboard_helper"
    )
    hass.states.async_set(
        helper.entity_id, "ready",
        {"core_sensors": {"points_eid": "sensor.other"}},
    )

    async def fake_index(_hass):
        class Index:
            def find(self, _kind, _entity_id):
                return set()
        return Index()

    async def fake_overview(*_args, **_kwargs):
        return {
            "configuration_discovery": {
                "yaml_entity_references": {
                    "scan_status": "complete", "references": [],
                    "device_references": [], "dynamic_fields": [], "errors": [],
                },
                "blueprint_references": {
                    "scan_status": "not_present", "references": [],
                    "device_references": [], "dynamic_fields": [], "errors": [],
                },
            },
            "dashboard_entity_references": {
                "scan_status": "complete",
                "references": [],
                "dynamic_references": [{
                    "dashboard_title": "Dashboard Alpha",
                    "location": "views[0].cards[0].content",
                    "entity_ids": ["sensor.other"],
                    "bounded_integration_domains": ["choreops"],
                    "unbounded": False,
                    "reason": "dashboard_dynamic_template_or_code",
                }],
                "auto_generated": [{"title": "Overzicht", "url_path": None}],
                "skipped": [],
            },
        }

    monkeypatch.setattr(api_whole_device, "async_create_text_index", fake_index)
    monkeypatch.setattr(api_whole_device, "_finders", lambda: {
        kind: (lambda _hass, _value: [])
        for kind in ("automations", "scripts", "scenes", "groups")
    })
    monkeypatch.setattr(api_whole_device, "_device_reference_finders", lambda: {
        kind: (lambda _hass, _value: [])
        for kind in ("automation_device", "script_device")
    })
    monkeypatch.setattr(api_whole_device, "async_build_overview", fake_overview)

    with monkeypatch.context() as scoped:
        scoped.setattr(
            dashboard_scope,
            "entity_sources",
            lambda _hass: {helper.entity_id: {"domain": "choreops"}},
        )
        result = await api_whole_device._scan_parent_usage(
            hass, entry, parent_id
        )

    assert result["scan_status"] == "complete"
    assert result["reference_count"] == 0
    assert result["possible_reference_count"] == 0
    assert result["scan_errors"] == []


async def test_logical_delete_attributes_bounded_integration_lookup_through_state_attributes(
    hass: HomeAssistant, monkeypatch
):
    """Indirect entity IDs exposed by a bounded integration remain possible references."""
    entry, parent_id, _new_device, _new_switch, _new_light = await _grouped_fixture(hass)
    target_entity_id = next(
        item.entity_id for item in er.async_get(hass).entities.values()
        if item.config_entry_id == entry.entry_id
        and item.platform == DOMAIN
        and (
            item.unique_id == parent_id
            or item.config_subentry_id == parent_id
        )
    )
    helper = _register_entity(
        hass, "sensor", "choreops", "dashboard_helper", "choreops_dashboard_helper"
    )
    hass.states.async_set(
        helper.entity_id, "ready",
        {"core_sensors": {"points_eid": target_entity_id}},
    )

    async def fake_index(_hass):
        class Index:
            def find(self, _kind, _entity_id):
                return set()
        return Index()

    async def fake_overview(*_args, **_kwargs):
        return {
            "configuration_discovery": {
                "yaml_entity_references": {
                    "scan_status": "complete", "references": [],
                    "device_references": [], "dynamic_fields": [], "errors": [],
                },
                "blueprint_references": {
                    "scan_status": "not_present", "references": [],
                    "device_references": [], "dynamic_fields": [], "errors": [],
                },
            },
            "dashboard_entity_references": {
                "scan_status": "complete",
                "references": [],
                "dynamic_references": [{
                    "dashboard_title": "Dashboard Alpha",
                    "location": "views[0].cards[0].filter.template",
                    "entity_ids": [],
                    "bounded_integration_domains": ["choreops"],
                    "unbounded": False,
                    "reason": "dashboard_dynamic_template_or_code",
                }],
                "auto_generated": [],
                "skipped": [],
            },
        }

    monkeypatch.setattr(api_whole_device, "async_create_text_index", fake_index)
    monkeypatch.setattr(api_whole_device, "_finders", lambda: {
        kind: (lambda _hass, _value: [])
        for kind in ("automations", "scripts", "scenes", "groups")
    })
    monkeypatch.setattr(api_whole_device, "_device_reference_finders", lambda: {
        kind: (lambda _hass, _value: [])
        for kind in ("automation_device", "script_device")
    })
    monkeypatch.setattr(api_whole_device, "async_build_overview", fake_overview)

    with monkeypatch.context() as scoped:
        scoped.setattr(
            dashboard_scope,
            "entity_sources",
            lambda _hass: {helper.entity_id: {"domain": "choreops"}},
        )
        result = await api_whole_device._scan_parent_usage(
            hass, entry, parent_id
        )

    assert result["scan_status"] == "complete"
    assert result["reference_count"] == 0
    assert result["possible_reference_count"] == 1
    assert result["possible_references"][0]["entity_id"] == target_entity_id
    assert result["possible_references"][0]["source"] == "dashboard_dynamic"


async def test_logical_delete_keeps_unbounded_dynamic_dashboard_lookup_as_gap(
    hass: HomeAssistant, monkeypatch
):
    """A dynamic lookup with no identifiable entity remains a real coverage gap."""
    entry, parent_id, _new_device, _new_switch, _new_light = await _grouped_fixture(hass)

    async def fake_index(_hass):
        class Index:
            def find(self, _kind, _entity_id):
                return set()
        return Index()

    async def fake_overview(*_args, **_kwargs):
        return {
            "configuration_discovery": {
                "yaml_entity_references": {
                    "scan_status": "complete", "references": [],
                    "device_references": [], "dynamic_fields": [], "errors": [],
                },
                "blueprint_references": {
                    "scan_status": "not_present", "references": [],
                    "device_references": [], "dynamic_fields": [], "errors": [],
                },
            },
            "dashboard_entity_references": {
                "scan_status": "complete",
                "references": [],
                "dynamic_references": [{
                    "dashboard_title": "Dashboard Alpha",
                    "location": "views[0].cards[0].content",
                    "entity_ids": ["group.dynamic_group"],
                    "unbounded": True,
                    "reason": "dashboard_dynamic_template_or_code",
                }],
                "auto_generated": [],
                "skipped": [],
            },
        }

    monkeypatch.setattr(api_whole_device, "async_create_text_index", fake_index)
    monkeypatch.setattr(api_whole_device, "_finders", lambda: {
        kind: (lambda _hass, _value: [])
        for kind in ("automations", "scripts", "scenes", "groups")
    })
    monkeypatch.setattr(api_whole_device, "_device_reference_finders", lambda: {
        kind: (lambda _hass, _value: [])
        for kind in ("automation_device", "script_device")
    })
    monkeypatch.setattr(api_whole_device, "async_build_overview", fake_overview)

    result = await api_whole_device._scan_parent_usage(hass, entry, parent_id)

    assert result["scan_status"] == "partial"
    assert result["reference_count"] == 0
    assert result["possible_reference_count"] == 0
    assert {
        "source": "dashboards",
        "dashboard": "Dashboard Alpha",
        "location": "views[0].cards[0].content",
        "reason": "dynamic_reference_cannot_be_attributed",
    } in result["scan_errors"]


async def test_logical_delete_ignores_unrelated_yaml_template_fields_for_coverage(
    hass: HomeAssistant, monkeypatch
):
    """Templates outside entity/device reference fields must not block deletion."""
    entry, parent_id, _new_device, _new_switch, _new_light = await _grouped_fixture(hass)

    async def fake_index(_hass):
        class Index:
            def find(self, _kind, _entity_id):
                return set()
        return Index()

    async def fake_overview(*_args, **_kwargs):
        return {
            "configuration_discovery": {
                "yaml_entity_references": {
                    "scan_status": "complete",
                    "references": [],
                    "device_references": [],
                    "dynamic_fields": [],
                    # The YAML discovery inventory includes unrelated Jinja
                    # scalars (for example sensor state templates). They are
                    # not candidate entity/device references.
                    "template_fields": [
                        {
                            "path": "templates.yaml",
                            "line": 12,
                            "field": "sensor[0].state",
                            "reason": "template_not_evaluated",
                        },
                        {
                            "path": "automations.yaml",
                            "line": 28,
                            "field": "action[0].data.message",
                            "reason": "template_not_evaluated",
                        },
                    ],
                    "errors": [],
                },
                "blueprint_references": {
                    "scan_status": "not_present",
                    "references": [],
                    "device_references": [],
                    "dynamic_fields": [],
                    "template_fields": [],
                    "errors": [],
                },
            },
            "dashboard_entity_references": {
                "scan_status": "complete",
                "references": [],
                "dynamic_references": [],
            },
        }

    monkeypatch.setattr(api_whole_device, "async_create_text_index", fake_index)
    monkeypatch.setattr(api_whole_device, "_finders", lambda: {
        kind: (lambda _hass, _value: [])
        for kind in ("automations", "scripts", "scenes", "groups")
    })
    monkeypatch.setattr(api_whole_device, "_device_reference_finders", lambda: {
        kind: (lambda _hass, _value: [])
        for kind in ("automation_device", "script_device")
    })
    monkeypatch.setattr(api_whole_device, "async_build_overview", fake_overview)

    result = await api_whole_device._scan_parent_usage(hass, entry, parent_id)

    assert result["scan_status"] == "complete"
    assert result["reference_count"] == 0
    assert result["possible_reference_count"] == 0
    assert result["scan_errors"] == []


async def test_zigbee_button_replacement_preview_apply_and_rollback(
    hass: HomeAssistant, hass_ws_client
):
    from custom_components.smart_device_manager.adapters.zigbee2mqtt.parser import parse_devices

    data = {
        "name": "Knop gang",
        "type": "button",
        CONF_SOURCE_PRIMARY: "Knop gang test",
        CONF_SOURCE_SIGNATURE: {
            "zigbee_ieee_address": "0x01", "manufacturer": "Tuya", "model": "TS0041"
        },
        "event_types": ["press", "double", "hold"],
        "event_map": "single=press",
    }
    subentry_data = ConfigSubentryData(
        data=data, subentry_type="logical_device", title="Knop gang", unique_id=None
    )
    entry = await _setup(hass, [subentry_data])
    parent_id = next(iter(entry.subentries))
    adapter = entry.runtime_data.zigbee
    adapter.devices = parse_devices([
        {"ieee_address": "0x00", "friendly_name": "Coordinator", "type": "Coordinator"},
        {
            "ieee_address": "0x01", "friendly_name": "Knop gang test", "type": "EndDevice",
            "supported": True, "definition": {
                "vendor": "Tuya", "model": "TS0041",
                "exposes": [{"type": "enum", "property": "action", "values": ["single", "double", "hold"]}],
            },
        },
        {
            "ieee_address": "0x02", "friendly_name": "Knop reserve", "type": "EndDevice",
            "supported": True, "definition": {
                "vendor": "Moes", "model": "X",
                "exposes": [{"type": "enum", "property": "action", "values": ["toggle", "long", "quadruple", "triple"]}],
            },
        },
    ])
    adapter.devices_received = True
    adapter.mqtt_available = True
    adapter.bridge_state = "online"

    preview = api_whole_device._build_whole_replacement_preview(hass, entry, parent_id)
    assert preview["replacement_kind"] == "zigbee_button"
    assert preview["old_device_id"] == "0x01"
    assert [item["device_id"] for item in preview["devices"]] == ["0x02"]
    assert len(preview["devices"][0]["actions"]) == 4
    assert preview["capabilities"][0]["event_types"] == ["press", "double", "hold"]

    client = await hass_ws_client(hass)
    await client.send_json({
        "id": 1,
        "type": f"{DOMAIN}/whole_replacement_apply",
        "parent_id": parent_id,
        "candidate_device_id": "0x02",
        "preview_token": preview["preview_token"],
        "candidate_entities": {},
        "missing_capability_ids": [],
        "button_action_mapping": {
            "toggle": "press", "long": "double"
        },
        "button_new_event_types": ["quadruple"],
    })
    applied = await client.receive_json()
    assert applied["success"] is True, applied
    await hass.async_block_till_done()
    updated = entry.subentries[parent_id].data
    transaction_id = updated["source_replacement_history"][-1]["transaction_id"]
    assert updated[CONF_SOURCE_PRIMARY] == "Knop reserve"
    assert updated[CONF_SOURCE_SIGNATURE]["zigbee_ieee_address"] == "0x02"
    assert updated["event_types"] == ["press", "double", "hold", "quadruple"]
    assert updated["event_map"] == "long=double\nquadruple=quadruple\ntoggle=press"
    assert updated["source_replacement_history"][-1]["rollback_supported"] is True

    # The subentry update may reinitialize the adapter. Rollback is allowed
    # only after the original IEEE device is present in a fresh inventory.
    adapter = entry.runtime_data.zigbee
    adapter.devices = parse_devices([
        {"ieee_address": "0x00", "friendly_name": "Coordinator", "type": "Coordinator"},
        {
            "ieee_address": "0x01", "friendly_name": "Knop gang test", "type": "EndDevice",
            "supported": True, "definition": {
                "vendor": "Tuya", "model": "TS0041",
                "exposes": [{"type": "enum", "property": "action", "values": ["single", "double", "hold"]}],
            },
        },
        {
            "ieee_address": "0x02", "friendly_name": "Knop reserve", "type": "EndDevice",
            "supported": True, "definition": {
                "vendor": "Moes", "model": "X",
                "exposes": [{"type": "enum", "property": "action", "values": ["toggle", "long", "quadruple", "triple"]}],
            },
        },
    ])
    adapter.devices_received = True
    adapter.mqtt_available = True
    adapter.bridge_state = "online"
    adapter.inventory_refresh_required = False

    await client.send_json({
        "id": 2,
        "type": f"{DOMAIN}/replacement_rollback",
        "logical_id": parent_id,
        "transaction_id": transaction_id,
    })
    rolled_back = await client.receive_json()
    assert rolled_back["success"] is True, rolled_back
    await hass.async_block_till_done()
    restored = entry.subentries[parent_id].data
    assert restored[CONF_SOURCE_PRIMARY] == "Knop gang test"
    assert restored[CONF_SOURCE_SIGNATURE]["zigbee_ieee_address"] == "0x01"
    assert restored["event_types"] == ["press", "double", "hold"]
    assert restored["event_map"] == "single=press"
    assert restored["source_replacement_history"][-1]["status"] == "rolled_back"

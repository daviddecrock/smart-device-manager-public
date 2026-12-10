import pytest

from homeassistant.components.climate import ClimateEntityFeature
from homeassistant.components.cover import CoverEntityFeature
from homeassistant.components.fan import FanEntityFeature
from homeassistant.components.light import ColorMode, LightEntityFeature
from homeassistant.components.lock import LockEntityFeature
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry

from custom_components.smart_device_manager.adapters.home_assistant.capabilities import (
    build_device_capability_snapshot,
    build_device_capability_snapshot_for_device,
    capabilities_for_entity,
)
from custom_components.smart_device_manager.core.capability_manager import (
    classify_entity,
)
from custom_components.smart_device_manager.core.capability_reconciliation import (
    compare_capability_snapshots,
)
from custom_components.smart_device_manager.core.storage import SDMStorage


def _snapshot(
    *,
    source="cover.old",
    device="device-old",
    capabilities=("cover", "cover_position"),
    entities=None,
    status="available",
    complete=True,
):
    return {
        "status": status,
        "complete": complete,
        "source_entity_id": source,
        "device_id": device,
        "capabilities": list(capabilities),
        "entities": entities or [
            {"entity_id": source, "capabilities": list(capabilities)}
        ],
    }


def test_first_confirmed_snapshot_becomes_baseline():
    result = compare_capability_snapshots(None, _snapshot())
    assert result["status"] == "baseline"
    assert result["added_capabilities"] == []
    assert result["removed_capabilities"] == []

def test_identical_confirmed_snapshots_take_the_no_change_fast_path():
    snapshot = _snapshot()
    assert compare_capability_snapshots(snapshot, snapshot.copy()) == {
        "status": "unchanged",
        "added_capabilities": [],
        "removed_capabilities": [],
        "added_entities": [],
        "removed_entities": [],
        "source_changed": False,
    }



def test_new_and_removed_capabilities_and_entities_are_reported():
    previous = _snapshot(
        capabilities=("cover", "cover_position", "power"),
        entities=[
            {"entity_id": "cover.old", "capabilities": ["cover", "cover_position"]},
            {"entity_id": "sensor.old_power", "capabilities": ["power"]},
        ],
    )
    current = _snapshot(
        source="cover.new",
        device="device-new",
        capabilities=("cover", "cover_tilt", "temperature"),
        entities=[
            {"entity_id": "cover.new", "capabilities": ["cover", "cover_tilt"]},
            {"entity_id": "sensor.new_temperature", "capabilities": ["temperature"]},
        ],
    )

    result = compare_capability_snapshots(previous, current)

    assert result == {
        "status": "changed",
        "added_capabilities": ["cover_tilt", "temperature"],
        "removed_capabilities": ["cover_position", "power"],
        "added_entities": ["sensor.new_temperature"],
        "removed_entities": ["sensor.old_power"],
        "source_changed": True,
    }


def test_temporary_unavailability_never_reports_removed_capabilities():
    previous = _snapshot()
    current = _snapshot(
        capabilities=(),
        status="temporarily_unavailable",
        complete=False,
    )

    result = compare_capability_snapshots(previous, current)

    assert result["status"] == "temporarily_unavailable"
    assert result["removed_capabilities"] == []
    assert result["removed_entities"] == []


def test_incomplete_snapshot_defers_reconciliation():
    result = compare_capability_snapshots(
        _snapshot(), _snapshot(capabilities=("cover",), complete=False)
    )
    assert result["status"] == "incomplete"
    assert result["removed_capabilities"] == []


def test_source_replacement_with_same_capabilities_updates_baseline_without_review():
    previous = _snapshot()
    current = _snapshot(source="cover.replacement", device="device-replacement")
    result = compare_capability_snapshots(previous, current)
    assert result["status"] == "source_replaced"
    assert result["source_changed"] is True
    assert result["added_capabilities"] == []
    assert result["removed_capabilities"] == []


def test_entity_and_capability_results_are_sorted():
    previous = _snapshot(
        capabilities=("cover", "cover_position", "cover_tilt", "power"),
        entities=[
            {"entity_id": "cover.a", "capabilities": ["cover"]},
            {"entity_id": "sensor.z", "capabilities": ["power"]},
        ],
    )
    current = _snapshot(
        source="cover.a",
        device="device-old",
        capabilities=("cover", "cover_position", "temperature"),
        entities=[
            {"entity_id": "cover.a", "capabilities": ["cover"]},
            {"entity_id": "sensor.a", "capabilities": ["temperature"]},
        ],
    )
    result = compare_capability_snapshots(previous, current)
    assert result["added_capabilities"] == ["temperature"]
    assert result["removed_capabilities"] == ["cover_tilt", "power"]
    assert result["added_entities"] == ["sensor.a"]
    assert result["removed_entities"] == ["sensor.z"]


async def test_storage_persists_pending_review_until_acknowledged(
    hass: HomeAssistant,
) -> None:
    storage = SDMStorage(hass)
    await storage.async_load()
    baseline = _snapshot()
    result = await storage.async_reconcile_capability_snapshot("logical-cover", baseline)
    assert result["status"] == "baseline"

    current = _snapshot(
        source="cover.new",
        device="device-new",
        capabilities=("cover", "cover_tilt"),
        entities=[
            {"entity_id": "cover.new", "capabilities": ["cover", "cover_tilt"]},
            {"entity_id": "sensor.new_power", "capabilities": ["power"]},
        ],
    )
    result = await storage.async_reconcile_capability_snapshot("logical-cover", current)
    assert result["status"] == "changed"
    assert result["pending"]["added_capabilities"] == ["cover_tilt"]
    assert result["pending"]["removed_capabilities"] == ["cover_position"]

    unavailable = _snapshot(
        status="temporarily_unavailable",
        complete=False,
        capabilities=(),
        entities=[],
    )
    deferred = await storage.async_reconcile_capability_snapshot(
        "logical-cover", unavailable
    )
    assert deferred["status"] == "temporarily_unavailable"
    assert deferred["pending"] == result["pending"]

    # A stale panel cannot acknowledge a different capability snapshot.
    assert not await storage.async_acknowledge_capability_changes(
        "logical-cover", expected_snapshot=baseline
    )
    assert (
        storage.get_capability_reconciliation("logical-cover")["pending"]
        is not None
    )

    assert await storage.async_acknowledge_capability_changes(
        "logical-cover", expected_snapshot=current
    )
    acknowledged = storage.get_capability_reconciliation("logical-cover")
    assert acknowledged["status"] == "baseline"
    assert acknowledged["snapshot"] == current
    assert acknowledged["pending"] is None

    reloaded = SDMStorage(hass)
    await reloaded.async_load()
    assert reloaded.get_capability_reconciliation("logical-cover") == acknowledged


async def test_single_capability_reconciliation_preserves_invalid_id_validation(
    hass: HomeAssistant,
) -> None:
    storage = SDMStorage(hass)
    await storage.async_load()

    with pytest.raises(ValueError, match="Ongeldig logisch apparaat-ID"):
        await storage.async_reconcile_capability_snapshot([], _snapshot())


async def test_batch_capability_reconciliation_persists_all_baselines_once(
    hass: HomeAssistant, monkeypatch
) -> None:
    storage = SDMStorage(hass)
    await storage.async_load()
    save_calls = 0
    original_save = storage._async_save_and_verify

    async def counted_save(data=None):
        nonlocal save_calls
        save_calls += 1
        await original_save(data)

    monkeypatch.setattr(storage, "_async_save_and_verify", counted_save)
    snapshots = {
        f"logical-{index}": _snapshot(
            source=f"cover.old_{index}",
            device=f"device-{index}",
        )
        for index in range(10)
    }

    results = await storage.async_reconcile_capability_snapshots(snapshots)
    assert save_calls == 1
    assert all(result["status"] == "baseline" for result in results.values())
    assert all(result["snapshot"] == snapshots[key] for key, result in results.items())

    from types import SimpleNamespace

    from custom_components.smart_device_manager.core import storage as storage_module

    storage_data_copies = 0
    original_deepcopy = storage_module.copy.deepcopy

    def track_storage_copy(value, *args, **kwargs):
        nonlocal storage_data_copies
        if value is storage.data:
            storage_data_copies += 1
        return original_deepcopy(value, *args, **kwargs)

    # Replace only the storage module's copy facade; do not monkeypatch the
    # process-wide copy module used by Home Assistant and pytest.
    monkeypatch.setattr(
        storage_module, "copy", SimpleNamespace(deepcopy=track_storage_copy)
    )
    repeated = await storage.async_reconcile_capability_snapshots(
        snapshots, include_snapshot=False
    )
    assert storage_data_copies == 0
    assert all(result["snapshot"] is None for result in repeated.values())
    assert all(result["status"] == "baseline" for result in repeated.values())
    assert save_calls == 1

    changed = {
        "logical-0": _snapshot(
            source="cover.new_0",
            device="device-new-0",
            capabilities=("cover", "cover_tilt"),
        ),
        "logical-1": _snapshot(
            source="cover.new_1",
            device="device-new-1",
            capabilities=("cover", "cover_tilt"),
        ),
    }
    changed_results = await storage.async_reconcile_capability_snapshots(changed)
    assert save_calls == 2
    assert all(result["status"] == "changed" for result in changed_results.values())
    # The first changed snapshot is expected to clone and persist the store.
    storage_data_copies = 0

    lightweight_changed = await storage.async_reconcile_capability_snapshots(
        changed, include_snapshot=False
    )
    assert all(result["snapshot"] is None for result in lightweight_changed.values())
    assert all(
        result["pending"] == changed_results[key]["pending"]
        for key, result in lightweight_changed.items()
    )
    assert storage_data_copies == 0
    assert save_calls == 2

    unavailable = {
        "logical-0": _snapshot(
            status="temporarily_unavailable",
            complete=False,
            capabilities=(),
            entities=[],
        )
    }
    deferred = await storage.async_reconcile_capability_snapshots(unavailable)
    assert deferred["logical-0"]["status"] == "temporarily_unavailable"
    assert deferred["logical-0"]["pending"] == changed_results["logical-0"]["pending"]
    assert save_calls == 2


async def test_unavailable_snapshot_does_not_create_a_capability_baseline(
    hass: HomeAssistant,
) -> None:
    storage = SDMStorage(hass)
    await storage.async_load()
    unavailable = _snapshot(status="temporarily_unavailable", complete=False)
    result = await storage.async_reconcile_capability_snapshot(
        "logical-cover", unavailable
    )
    assert result["status"] == "temporarily_unavailable"
    assert result["snapshot"] is None
    assert result["pending"] is None

def test_cover_and_light_feature_flags_are_discovered():
    cover_caps = capabilities_for_entity(
        "cover",
        "shutter",
        None,
        {
            "supported_features": int(
                CoverEntityFeature.SET_POSITION
                | CoverEntityFeature.SET_TILT_POSITION
            )
        },
    )
    assert cover_caps == ["cover", "cover_position", "cover_tilt"]

    light_caps = capabilities_for_entity(
        "light",
        None,
        None,
        {
            "supported_features": int(
                LightEntityFeature.EFFECT | LightEntityFeature.TRANSITION
            ),
            "supported_color_modes": [
                ColorMode.COLOR_TEMP.value,
                ColorMode.HS.value,
            ],
        },
    )
    assert {
        "light",
        "brightness",
        "color_temp",
        "color",
        "light_effect",
        "light_transition",
    }.issubset(light_caps)


async def test_device_snapshot_includes_enabled_sibling_capabilities(
    hass: HomeAssistant,
) -> None:
    config_entry = MockConfigEntry(domain="mqtt", title="MQTT")
    config_entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=config_entry.entry_id,
        identifiers={("mqtt", "capability-test-device")},
        manufacturer="Example",
        model="Smart cover with meter",
    )
    registry = er.async_get(hass)
    registry.async_get_or_create(
        "cover",
        "mqtt",
        "capability_cover",
        suggested_object_id="capability_cover",
        device_id=device.id,
    )
    registry.async_get_or_create(
        "sensor",
        "mqtt",
        "capability_power",
        suggested_object_id="capability_power",
        device_id=device.id,
    )
    hass.states.async_set(
        "cover.capability_cover",
        "open",
        {
            "device_class": "shutter",
            "supported_features": int(CoverEntityFeature.SET_POSITION),
        },
    )
    hass.states.async_set(
        "sensor.capability_power",
        "125",
        {
            "device_class": "power",
            "unit_of_measurement": "W",
            "state_class": "measurement",
        },
    )

    snapshot = build_device_capability_snapshot(hass, "cover.capability_cover")

    assert snapshot["status"] == "available"
    assert snapshot["complete"] is True
    assert snapshot["device_id"] == device.id
    assert {"cover", "cover_position", "power"}.issubset(snapshot["capabilities"])
    assert [item["entity_id"] for item in snapshot["entities"]] == [
        "cover.capability_cover",
        "sensor.capability_power",
    ]


async def test_unavailable_or_missing_source_is_not_a_capability_removal(
    hass: HomeAssistant,
) -> None:
    config_entry = MockConfigEntry(domain="mqtt", title="MQTT")
    config_entry.add_to_hass(hass)
    registry = er.async_get(hass)
    registry.async_get_or_create(
        "cover", "mqtt", "offline_cover", suggested_object_id="offline_cover"
    )
    hass.states.async_set("cover.offline_cover", "unavailable")

    unavailable = build_device_capability_snapshot(hass, "cover.offline_cover")
    missing = build_device_capability_snapshot(hass, "cover.not_registered")

    assert unavailable["status"] == "temporarily_unavailable"
    assert unavailable["complete"] is False
    assert missing["status"] == "source_missing"
    assert missing["complete"] is False


def test_climate_fan_and_lock_features_are_discovered():
    climate_caps = capabilities_for_entity(
        "climate",
        None,
        None,
        {
            "supported_features": int(
                ClimateEntityFeature.TARGET_TEMPERATURE
                | ClimateEntityFeature.FAN_MODE
                | ClimateEntityFeature.PRESET_MODE
            )
        },
    )
    assert {
        "climate",
        "climate_target_temperature",
        "climate_fan_mode",
        "climate_preset_mode",
    }.issubset(climate_caps)

    fan_caps = capabilities_for_entity(
        "fan",
        None,
        None,
        {
            "supported_features": int(
                FanEntityFeature.SET_SPEED
                | FanEntityFeature.OSCILLATE
                | FanEntityFeature.DIRECTION
            )
        },
    )
    assert {
        "fan",
        "fan_speed",
        "fan_oscillate",
        "fan_direction",
    }.issubset(fan_caps)

    lock_caps = capabilities_for_entity(
        "lock", None, None, {"supported_features": int(LockEntityFeature.OPEN)}
    )
    assert lock_caps == ["lock", "lock_open"]

def test_generic_sensor_and_binary_sensor_entities_are_discovered() -> None:
    assert classify_entity("sensor", None, None) == "sensor"
    assert classify_entity("sensor", "enum", None) == "sensor"
    assert classify_entity("binary_sensor", None, None) == "binary_sensor"
    assert classify_entity("binary_sensor", "motion", None) == "motion"

async def test_device_selection_snapshot_requires_every_supported_sibling(
    hass: HomeAssistant,
) -> None:
    """An unavailable supported sibling must block automatic partial creation."""
    config_entry = MockConfigEntry(domain="hue", title="Philips Hue")
    config_entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=config_entry.entry_id,
        identifiers={("hue", "multi-capability-device")},
        manufacturer="Signify",
        model="Motion sensor",
        name="Hue motion sensor",
    )
    registry = er.async_get(hass)
    registry.async_get_or_create(
        "binary_sensor", "hue", "motion",
        suggested_object_id="hue_multi_motion", device_id=device.id,
    )
    registry.async_get_or_create(
        "sensor", "hue", "temperature",
        suggested_object_id="hue_multi_temperature", device_id=device.id,
    )
    registry.async_get_or_create(
        "sensor", "hue", "battery",
        suggested_object_id="hue_multi_battery", device_id=device.id,
    )
    hass.states.async_set(
        "binary_sensor.hue_multi_motion", "off", {"device_class": "motion"}
    )
    hass.states.async_set(
        "sensor.hue_multi_temperature", "21.0",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    )
    hass.states.async_set("sensor.hue_multi_battery", "unavailable")

    incomplete = build_device_capability_snapshot_for_device(hass, device.id)
    assert incomplete["status"] == "available"
    assert incomplete["complete"] is False
    assert "sensor.hue_multi_battery" not in {
        item["entity_id"] for item in incomplete["entities"]
    }

    hass.states.async_set(
        "sensor.hue_multi_battery", "87",
        {"device_class": "battery", "unit_of_measurement": "%"},
    )
    complete = build_device_capability_snapshot_for_device(hass, device.id)
    assert complete["status"] == "available"
    assert complete["complete"] is True
    assert {
        item["entity_id"] for item in complete["entities"]
    } == {
        "binary_sensor.hue_multi_motion",
        "sensor.hue_multi_temperature",
        "sensor.hue_multi_battery",
    }


async def test_device_selection_snapshot_rejects_missing_device(
    hass: HomeAssistant,
) -> None:
    result = build_device_capability_snapshot_for_device(
        hass, "missing-device-id"
    )
    assert result["status"] == "source_missing"
    assert result["complete"] is False
    assert result["entities"] == []


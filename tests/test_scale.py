"""Synthetic SDM scale checks; these never connect to a live Home Assistant instance."""

from __future__ import annotations

import json
import os
import platform
import resource
import time
from datetime import timedelta
from importlib.metadata import version
from pathlib import Path

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed

from custom_components.smart_device_manager.overview import (
    _logical_device_count,
    async_build_overview,
)

from .test_logical import _setup, _sub


REPORT_PATH = Path("sdm-scale-results.json")


def test_logical_device_count_counts_parent_devices_not_capabilities():
    """Several capabilities belonging to one parent are one logical device."""
    logical_devices = [
        {"id": "light-capability", "parent_id": "living-room"},
        {"id": "brightness-capability", "parent_id": "living-room"},
        {"id": "temperature-device", "parent_id": "temperature-device"},
        {"id": "standalone-device"},
    ]

    assert _logical_device_count(logical_devices) == 3



def _host_hardware_info() -> dict:
    """Capture runner hardware so scale results can be compared across hosts."""
    cpu_model = platform.processor() or None
    total_memory_mb = None
    try:
        for line in Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines():
            if line.lower().startswith(("model name", "hardware")):
                cpu_model = line.split(":", 1)[-1].strip()
                break
    except OSError:
        pass
    try:
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("MemTotal:"):
                total_memory_mb = round(int(line.split()[1]) / 1024)
                break
    except (OSError, ValueError, IndexError):
        pass
    return {
        "cpu_model": cpu_model,
        "cpu_count": os.cpu_count(),
        "machine": platform.machine(),
        "platform": platform.platform(),
        "total_memory_mb": total_memory_mb,
        "yaml_parser": (
            "libyaml_c" if hasattr(__import__("yaml"), "CSafeLoader") else "python_safe"
        ),
    }


def _register_physical_switch_sources(
    hass: HomeAssistant, device_count: int, prefix: str
) -> list[str]:
    """Create registry-backed physical sources for capability scale coverage."""
    config_entry = MockConfigEntry(domain="mqtt", title=f"SDM scale {prefix}")
    config_entry.add_to_hass(hass)
    device_registry = dr.async_get(hass)
    entity_registry = er.async_get(hass)
    entity_ids = []
    for index in range(device_count):
        suffix = f"{index:05d}"
        device = device_registry.async_get_or_create(
            config_entry_id=config_entry.entry_id,
            identifiers={("mqtt", f"{prefix}_device_{suffix}")},
            manufacturer="SDM Scale",
            model="Synthetic switch",
        )
        entity = entity_registry.async_get_or_create(
            "switch",
            "mqtt",
            f"{prefix}_source_{suffix}",
            suggested_object_id=f"{prefix}_source_{suffix}",
            device_id=device.id,
        )
        entity_ids.append(entity.entity_id)
        hass.states.async_set(entity.entity_id, "off")
    return entity_ids


def _record_result(result: dict) -> None:
    existing = []
    if REPORT_PATH.exists():
        try:
            payload = json.loads(REPORT_PATH.read_text(encoding="utf-8"))
            if isinstance(payload, list):
                existing = payload
        except (OSError, json.JSONDecodeError):
            existing = []
    existing.append(result)
    REPORT_PATH.write_text(
        json.dumps(existing, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


@pytest.mark.parametrize("device_count", [100, 500, 1000, 5000])
async def test_logical_device_scale(hass: HomeAssistant, device_count: int, monkeypatch) -> None:
    """Measure initial and steady-state complete panel loads at increasing scale."""
    setup_wall_started = time.perf_counter()
    setup_cpu_started = time.process_time()
    subentries = []

    source_ids = _register_physical_switch_sources(hass, device_count, "scale")
    for index, source_id in enumerate(source_ids):
        name = f"Scale device {index:05d}"
        subentries.append(_sub(name, "switch", source_id))

    # Count the actual per-logical-entity source trackers installed by
    # LogicalEntityMixin. These are registration calls, not a claim about the
    # number of underlying Home Assistant event-bus listeners.
    from custom_components.smart_device_manager import entities as entities_module

    tracker_registrations = {"state_change": 0, "entity_registry": 0}
    original_state_tracker = entities_module.async_track_state_change_event
    original_registry_tracker = entities_module.async_track_entity_registry_updated_event

    def counted_state_tracker(*args, **kwargs):
        tracker_registrations["state_change"] += 1
        return original_state_tracker(*args, **kwargs)

    def counted_registry_tracker(*args, **kwargs):
        tracker_registrations["entity_registry"] += 1
        return original_registry_tracker(*args, **kwargs)

    monkeypatch.setattr(
        entities_module, "async_track_state_change_event", counted_state_tracker
    )
    monkeypatch.setattr(
        entities_module,
        "async_track_entity_registry_updated_event",
        counted_registry_tracker,
    )

    event_bus_listeners_before = hass.bus.async_listeners()
    entry = await _setup(hass, subentries)
    event_bus_listeners_after = hass.bus.async_listeners()
    tracked_event_types = {
        "state_changed": "state_changed",
        "device_registry_updated": dr.EVENT_DEVICE_REGISTRY_UPDATED,
        "entity_registry_updated": er.EVENT_ENTITY_REGISTRY_UPDATED,
    }
    event_bus_listener_deltas = {
        label: event_bus_listeners_after.get(event_type, 0)
        - event_bus_listeners_before.get(event_type, 0)
        for label, event_type in tracked_event_types.items()
    }
    # Home Assistant's tracking helpers must share their underlying event-bus
    # subscriptions instead of adding one global listener per logical entity.
    assert event_bus_listener_deltas == {
        "state_changed": 1,
        "device_registry_updated": 2,
        "entity_registry_updated": 2,
    }
    logical_subentry_ids = {
        subentry.subentry_id for subentry in entry.subentries.values()
    }
    logical_entity_entries = [
        registry_entry
        for registry_entry in er.async_get(hass).entities.values()
        if registry_entry.config_entry_id == entry.entry_id
        and registry_entry.unique_id in logical_subentry_ids
    ]
    logical_entity_states = sum(
        hass.states.get(registry_entry.entity_id) is not None
        for registry_entry in logical_entity_entries
    )
    assert len(logical_entity_entries) == device_count
    assert logical_entity_states == device_count
    assert tracker_registrations["state_change"] == device_count
    assert tracker_registrations["entity_registry"] == device_count

    setup_ms = round((time.perf_counter() - setup_wall_started) * 1000, 1)
    setup_cpu_ms = round((time.process_time() - setup_cpu_started) * 1000, 1)

    # Match the single request used by the production panel. The previous
    # benchmark measured separate partial payloads that the frontend no longer
    # requests and therefore did not represent the user's actual load cycle.
    overview_wall_started = time.perf_counter()
    overview_cpu_started = time.process_time()
    overview = await async_build_overview(
        hass,
        entry,
        include_discovery=True,
        include_logical_details=True,
        include_logbook=True,
    )
    overview_wall_ms = round((time.perf_counter() - overview_wall_started) * 1000, 1)
    overview_cpu_ms = round((time.process_time() - overview_cpu_started) * 1000, 1)

    assert len(overview["logical_devices"]) == device_count
    assert overview["discovery_loaded"] is True
    assert overview["logical_details_loaded"] is True
    assert overview["logbook_loaded"] is True
    counts = overview["performance"]["counts"]
    assert counts["logical_devices"] == device_count
    assert counts["capability_snapshots"] == device_count
    assert counts["capability_entities"] == device_count
    assert counts["capabilities"] == device_count

    # A second identical load exercises the steady-state path: capability
    # baselines already exist and no storage mutation should be necessary.
    repeat_wall_started = time.perf_counter()
    repeat_cpu_started = time.process_time()
    repeated_overview = await async_build_overview(
        hass,
        entry,
        include_discovery=True,
        include_logical_details=True,
        include_logbook=True,
    )
    repeat_overview_wall_ms = round(
        (time.perf_counter() - repeat_wall_started) * 1000, 1
    )
    repeat_overview_cpu_ms = round(
        (time.process_time() - repeat_cpu_started) * 1000, 1
    )
    repeated_counts = repeated_overview["performance"]["counts"]
    assert repeated_counts["logical_devices"] == device_count
    assert repeated_counts["capability_snapshots"] == device_count
    assert repeated_counts["capability_entities"] == device_count
    assert repeated_counts["capabilities"] == device_count
    assert repeated_overview["discovery_loaded"] is True
    assert repeated_overview["logical_details_loaded"] is True
    assert repeated_overview["logbook_loaded"] is True

    # Linux reports ru_maxrss in KiB. This is the process peak, not an estimate
    # of memory attributable only to SDM.
    peak_rss_mb = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)
    result = {
        "test": "unified_panel_overview_initial_and_repeat",
        "logical_devices": device_count,
        "logical_entity_registry_entries": len(logical_entity_entries),
        "logical_entity_states": logical_entity_states,
        "source_state_tracker_registrations": tracker_registrations["state_change"],
        "source_entity_registry_tracker_registrations": tracker_registrations["entity_registry"],
        "total_source_tracker_registrations": sum(tracker_registrations.values()),
        "event_bus_listener_deltas": event_bus_listener_deltas,
        "source_tracker_registrations_per_logical_device": round(
            sum(tracker_registrations.values()) / device_count, 2
        ),
        "setup_ms": setup_ms,
        "setup_cpu_ms": setup_cpu_ms,
        "overview_wall_ms": overview_wall_ms,
        "overview_cpu_ms": overview_cpu_ms,
        "overview_phases": overview["performance"],
        "repeat_overview_wall_ms": repeat_overview_wall_ms,
        "repeat_overview_cpu_ms": repeat_overview_cpu_ms,
        "repeat_overview_phases": repeated_overview["performance"],
        "process_peak_rss_mb": peak_rss_mb,
        "python": platform.python_version(),
        "home_assistant": version("homeassistant"),
        "host_hardware": _host_hardware_info(),
    }
    _record_result(result)

    print("\nSDM_SCALE_RESULT " + json.dumps(result, sort_keys=True))


async def test_registry_event_burst_baseline(
    hass: HomeAssistant, monkeypatch
) -> None:
    """Measure registry callback fan-out and resulting coordinator refreshes."""
    entry = await _setup(hass, [])
    coordinator = entry.runtime_data.coordinator

    refresh_requests = 0
    inventory_builds = 0
    original_refresh = coordinator.async_request_refresh
    from custom_components.smart_device_manager import coordinator as coordinator_module

    original_build_inventory = coordinator_module.build_inventory

    async def counted_refresh():
        nonlocal refresh_requests
        refresh_requests += 1
        return await original_refresh()

    def counted_build_inventory(hass):
        nonlocal inventory_builds
        inventory_builds += 1
        return original_build_inventory(hass)

    monkeypatch.setattr(coordinator, "async_request_refresh", counted_refresh)
    # DataUpdateCoordinator caches its update callable during construction;
    # patch the module-level dependency used by that callable instead.
    monkeypatch.setattr(
        coordinator_module, "build_inventory", counted_build_inventory
    )

    # A DataUpdateCoordinator only performs refreshes while it has listeners.
    # The empty synthetic config entry has no platform entities, so attach a
    # temporary listener to exercise the real update path during this test.
    remove_listener = coordinator.async_add_listener(lambda: None)

    event_count = 100
    wall_started = time.perf_counter()
    cpu_started = time.process_time()
    for index in range(event_count):
        hass.bus.async_fire(
            er.EVENT_ENTITY_REGISTRY_UPDATED,
            {
                "action": "update",
                "entity_id": f"sensor.scale_burst_{index:03d}",
                "changes": {},
            },
        )
    await hass.async_block_till_done()

    # Let Home Assistant's real coordinator debounce timer expire using the
    # test clock. This measures the refreshes caused by the event burst itself,
    # without adding a manual coordinator refresh.
    async_fire_time_changed(
        hass, dt_util.utcnow() + timedelta(seconds=60)
    )
    await hass.async_block_till_done()
    wall_ms = round((time.perf_counter() - wall_started) * 1000, 1)
    cpu_ms = round((time.process_time() - cpu_started) * 1000, 1)
    remove_listener()

    assert refresh_requests == event_count
    assert inventory_builds == 1

    result = {
        "test": "registry_event_burst",
        "registry_events": event_count,
        "refresh_requests": refresh_requests,
        "inventory_builds_after_debounce": inventory_builds,
        "wall_ms": wall_ms,
        "cpu_ms": cpu_ms,
        "python": platform.python_version(),
        "home_assistant": version("homeassistant"),
        "host_hardware": _host_hardware_info(),
    }
    _record_result(result)
    print("\nSDM_SCALE_RESULT " + json.dumps(result, sort_keys=True))


async def test_realistic_dashboard_and_yaml_scale(
    hass: HomeAssistant,
) -> None:
    """Exercise the unified panel request against dashboard and YAML fixtures."""
    from types import SimpleNamespace

    from custom_components.smart_device_manager.dashboards import LOVELACE_DATA

    device_count = 250
    subentries = []
    entity_ids = _register_physical_switch_sources(
        hass, device_count, "realistic"
    )
    for index, source_id in enumerate(entity_ids):
        subentries.append(_sub(f"Realistic device {index:04d}", "switch", source_id))

    entry = await _setup(hass, subentries)

    class ScaleDashboard:
        config = None
        mode = "storage"

        def __init__(self, config):
            self._config = config

        async def async_load(self, force):
            return self._config

    dashboard_config = {
        "views": [
            {
                "title": "Scale dashboard",
                "path": "scale",
                "cards": [
                    {
                        "type": "entities",
                        "title": "Logical devices",
                        "entities": entity_ids,
                    }
                ],
            }
        ]
    }
    hass.data[LOVELACE_DATA] = SimpleNamespace(
        dashboards={"scale": ScaleDashboard(dashboard_config)}
    )

    config_dir = Path(hass.config.config_dir)
    (config_dir / "configuration.yaml").write_text(
        "automation: !include automations.yaml\n", encoding="utf-8"
    )
    automation_lines = ["automation:"]
    for index, entity_id in enumerate(entity_ids):
        automation_lines.extend(
            [
                f"  - id: realistic_scale_{index:04d}",
                f"    alias: Realistic scale automation {index:04d}",
                "    trigger:",
                "      - platform: state",
                f"        entity_id: {entity_id}",
                "    action:",
                "      - service: switch.turn_off",
                "        target:",
                f"          entity_id: {entity_id}",
            ]
        )
    (config_dir / "automations.yaml").write_text(
        "\n".join(automation_lines) + "\n", encoding="utf-8"
    )

    started = time.perf_counter()
    overview = await async_build_overview(
        hass,
        entry,
        include_discovery=True,
        include_logical_details=True,
        include_logbook=True,
    )
    wall_ms = round((time.perf_counter() - started) * 1000, 1)

    counts = overview["performance"]["counts"]
    assert counts["logical_devices"] == device_count
    assert counts["capability_snapshots"] == device_count
    assert counts["capability_entities"] == device_count
    assert counts["capabilities"] == device_count
    assert counts["dashboards_scanned"] == 1
    assert counts["dashboard_references"] >= device_count
    assert counts["yaml_reachable_files"] == 2
    assert counts["yaml_entity_references"] == device_count * 2

    result = {
        "test": "realistic_dashboard_yaml_scale",
        "logical_devices": device_count,
        "dashboard_cards_referencing_devices": device_count,
        "yaml_automations_referencing_devices": device_count,
        "overview_wall_ms": wall_ms,
        "overview_phases": overview["performance"],
        "home_assistant": version("homeassistant"),
        "python": platform.python_version(),
        "host_hardware": _host_hardware_info(),
    }
    _record_result(result)
    print("\nSDM_SCALE_RESULT " + json.dumps(result, sort_keys=True))

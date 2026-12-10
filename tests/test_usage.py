from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

from custom_components.smart_device_manager.const import DOMAIN

from .test_logical import _setup, _sub


async def test_where_used(hass: HomeAssistant) -> None:
    hass.states.async_set("switch.tablet_oplader", "on")
    hass.states.async_set("switch.reserve", "off")
    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": [
                {
                    "alias": "Oplader uit bij nacht",
                    "id": "a1",
                    "trigger": {"platform": "event", "event_type": "test_a"},
                    "action": {
                        "service": "switch.turn_off",
                        "target": {"entity_id": "switch.tablet_oplader"},
                    },
                },
                {
                    "alias": "Al gemigreerd",
                    "id": "a2",
                    "trigger": {"platform": "event", "event_type": "test_b"},
                    "action": {
                        "service": "switch.turn_on",
                        "target": {"entity_id": "switch.sdm_tablet_oplader"},
                    },
                },
            ]
        },
    )
    assert await async_setup_component(
        hass,
        "script",
        {
            "script": {
                "oplader_aan": {
                    "alias": "Oplader aan",
                    "sequence": [
                        {"service": "switch.turn_on", "target": {"entity_id": "switch.tablet_oplader"}}
                    ],
                }
            }
        },
    )
    await _setup(
        hass,
        [_sub("Tablet oplader", "switch", "switch.tablet_oplader", "switch.reserve")],
    )

    # enkele entiteit
    result = await hass.services.async_call(
        DOMAIN, "where_used", {"entity_id": "switch.tablet_oplader"},
        blocking=True, return_response=True,
    )
    used = result["gebruikt_in"]
    assert [a["name"] for a in used["automations"]] == ["Oplader uit bij nacht"]
    assert used["automations"][0]["openen"] == "/config/automation/edit/a1"
    assert [s["entity_id"] for s in used["scripts"]] == ["script.oplader_aan"]
    assert result["totaal"] == 2

    # overzicht van alle logische apparaten
    result = await hass.services.async_call(
        DOMAIN, "where_used", {}, blocking=True, return_response=True
    )
    device = result["logische_apparaten"][0]
    assert device["naam"] == "Tablet oplader"
    assert device["logische_entiteit"]["entity_id"] == "switch.sdm_tablet_oplader"
    assert [a["name"] for a in device["logische_entiteit"]["gebruikt_in"]["automations"]] == ["Al gemigreerd"]
    roles = {s["rol"]: s["totaal"] for s in device["bronnen"]}
    assert roles == {"hoofdbron": 2, "reservebron": 0}


async def test_where_used_without_entry(hass: HomeAssistant) -> None:
    assert await async_setup_component(hass, DOMAIN, {})
    result = await hass.services.async_call(
        DOMAIN, "where_used", {}, blocking=True, return_response=True
    )
    assert result == {"logische_apparaten": []}

async def test_text_index_builds_reverse_entity_lookup_for_one_snapshot(
    hass: HomeAssistant,
) -> None:
    from custom_components.smart_device_manager.usage import TextIndex

    index = TextIndex.from_snapshot(
        {
            "automations": [
                ("automation.first", {"entity_id": "switch.target"}),
                ("automation.second", {"entity_id": "switch.other"}),
            ],
            "scripts": [],
        },
        finders={},
    )

    assert index.find("automations", "switch.target") == {"automation.first"}
    assert ("automations", "switch.target") in index._find_cache

    # A changed raw config is intentionally not mixed into this snapshot.
    index._texts["automations"]["automation.third"] = "switch.target"
    assert index.find("automations", "switch.target") == {"automation.first"}

    returned = index.find("automations", "switch.target")
    returned.add("automation.injected")
    assert index.find("automations", "switch.target") == {"automation.first"}


def test_new_text_index_sees_updated_automation_configuration() -> None:
    from custom_components.smart_device_manager.usage import TextIndex

    before = TextIndex.from_snapshot(
        {"automations": [("automation.example", "switch.before")], "scripts": []},
        finders={},
    )
    after = TextIndex.from_snapshot(
        {"automations": [("automation.example", "switch.after")], "scripts": []},
        finders={},
    )

    assert before.find("automations", "switch.before") == {"automation.example"}
    assert after.find("automations", "switch.after") == {"automation.example"}
    assert after.find("automations", "switch.before") == set()

async def test_async_text_index_builds_json_in_executor(
    hass: HomeAssistant, monkeypatch
) -> None:
    import threading

    import custom_components.smart_device_manager.usage as usage_module

    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": [
                {
                    "alias": "Index test",
                    "id": "index_test",
                    "trigger": {"platform": "event", "event_type": "index_test"},
                    "action": {
                        "service": "switch.turn_on",
                        "target": {"entity_id": "switch.index_target"},
                    },
                }
            ]
        },
    )

    main_thread = threading.get_ident()
    worker_threads: list[int] = []
    original = usage_module._build_text_index

    def record_worker(snapshot, finders):
        worker_threads.append(threading.get_ident())
        return original(snapshot, finders)

    monkeypatch.setattr(usage_module, "_build_text_index", record_worker)
    index = await usage_module.async_create_text_index(hass)

    assert worker_threads
    assert all(thread_id != main_thread for thread_id in worker_threads)
    assert index.find("automations", "switch.index_target") == {"automation.index_test"}


def test_text_index_matches_entity_ids_only_at_word_boundaries() -> None:
    from custom_components.smart_device_manager.usage import TextIndex

    index = TextIndex.__new__(TextIndex)
    index._initialize(
        {
            "automations": [
                ("automation.exact", "states('sensor.temp')"),
                ("automation.suffix", "states('sensor.temperature_backup')"),
                ("automation.prefix", "states('my_sensor.temp')"),
            ],
            "scripts": [],
        }
    )

    assert index.find("automations", "sensor.temp") == {"automation.exact"}



async def test_entity_usage_reuses_results_only_within_one_fresh_text_index(
    hass: HomeAssistant, monkeypatch
) -> None:
    import custom_components.smart_device_manager.usage as usage_module

    calls: list[str] = []

    def finder(_hass, entity_id: str):
        calls.append(entity_id)
        return ["automation.uses_target"]

    monkeypatch.setattr(
        usage_module, "_finders", lambda: {"automations": finder}
    )
    index = usage_module.TextIndex.from_snapshot(
        {"automations": [], "scripts": []}
    )

    first = usage_module.entity_usage(hass, "switch.target", index)
    second = usage_module.entity_usage(hass, "switch.target", index)

    assert calls == ["switch.target"]
    assert first == second
    first["gebruikt_in"]["automations"].clear()
    assert second["gebruikt_in"]["automations"]

    # A new overview index starts from a fresh snapshot and performs fresh lookups.
    next_index = usage_module.TextIndex.from_snapshot(
        {"automations": [], "scripts": []}
    )
    usage_module.entity_usage(hass, "switch.target", next_index)
    assert calls == ["switch.target", "switch.target"]



async def test_button_usage_reuses_resolved_device_and_request_cache(
    hass: HomeAssistant, monkeypatch
) -> None:
    from types import SimpleNamespace

    from homeassistant.components import automation, script

    from custom_components.smart_device_manager.usage import button_usage

    finder_calls = []
    monkeypatch.setattr(
        automation,
        "automations_with_device",
        lambda _hass, device_id: finder_calls.append(("automation", device_id))
        or ["automation.button_used"],
    )
    monkeypatch.setattr(
        script,
        "scripts_with_device",
        lambda _hass, device_id: finder_calls.append(("script", device_id)) or [],
    )

    zigbee_device = {
        "friendly_name": "Knop hal",
        "ieee_address": "0x00124b0000000001",
    }
    registry_device = SimpleNamespace(id="resolved-device")
    cache = {}

    first = button_usage(
        hass,
        SimpleNamespace(),
        "Knop hal",
        zigbee_device=zigbee_device,
        registry_device=registry_device,
        registry_lookup_complete=True,
        usage_cache=cache,
    )
    second = button_usage(
        hass,
        SimpleNamespace(),
        "Knop hal",
        zigbee_device=zigbee_device,
        registry_device=registry_device,
        registry_lookup_complete=True,
        usage_cache=cache,
    )

    assert first == second
    assert first["totaal"] == 1
    assert first["gebruikt_in"]["automations"][0]["entity_id"] == (
        "automation.button_used"
    )
    assert finder_calls == [
        ("automation", "resolved-device"),
        ("script", "resolved-device"),
    ]
    first["gebruikt_in"]["automations"].clear()
    assert second["gebruikt_in"]["automations"]

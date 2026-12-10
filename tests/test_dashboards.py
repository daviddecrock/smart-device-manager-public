from types import SimpleNamespace

from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

from custom_components.smart_device_manager.dashboards import (
    LOVELACE_DATA,
    async_discover_dashboard_entity_references,
    async_inventory_dashboards,
    async_scan_dashboards,
)
from custom_components.smart_device_manager.usage import TextIndex, entity_usage

from .test_logical import _setup, _sub


class FakeDashboard:
    def __init__(self, config, meta=None, mode="storage", error=False):
        self._config = config
        self.config = meta
        self.mode = mode
        self._error = error
        self.load_count = 0

    async def async_load(self, force):
        self.load_count += 1
        if self._error:
            raise RuntimeError("geen configuratie")
        return self._config


HOME = {
    "views": [
        {
            "title": "Home",
            "path": "home",
            "cards": [
                {"type": "entities", "title": "Laden", "entities": ["switch.tablet_oplader", "switch.andere"]},
                {"type": "markdown", "content": "Staat: {{ states('switch.tablet_oplader') }}"},
                {
                    "type": "custom:button-card",
                    "name": "Oplader",
                    "entity": "switch.sdm_tablet_oplader",
                    "tap_action": {
                        "action": "call-service",
                        "service": "switch.toggle",
                        "target": {"entity_id": "switch.tablet_oplader"},
                    },
                },
                {
                    "type": "vertical-stack",
                    "cards": [
                        {"type": "custom:mushroom-template-card", "primary": "{{ states.switch.tablet_oplader.state }}"},
                    ],
                },
            ],
        }
    ]
}
ENERGIE = {"views": [{"title": "Energie", "sections": [{"cards": [{"type": "tile", "entity": "switch.tablet_oplader"}]}]}]}


async def test_scan_dashboards(hass: HomeAssistant) -> None:
    hass.data[LOVELACE_DATA] = SimpleNamespace(
        dashboards={
            None: FakeDashboard(HOME),
            "energie": FakeDashboard(ENERGIE, meta={"title": "Energie"}),
            "auto": FakeDashboard({"strategy": {"type": "original-states"}}),
            "leeg": FakeDashboard(None, error=True),
        }
    )
    hits, info = await async_scan_dashboards(hass, {"switch.tablet_oplader", "switch.sdm_tablet_oplader"})
    source = hits["switch.tablet_oplader"]
    assert len(source) == 5, source
    by_type = {}
    for hit in source:
        by_type.setdefault(hit["card_type"], []).append(hit)
    assert [h["in_code"] for h in by_type["entities"]] == [False]
    assert [h["in_code"] for h in by_type["markdown"]] == [True]
    assert [h["in_code"] for h in by_type["custom:button-card"]] == [False]  # gewone verwijzing
    assert [h["in_code"] for h in by_type["custom:mushroom-template-card"]] == [True]
    assert by_type["tile"][0]["dashboard"] == "energie"
    assert by_type["tile"][0]["edit"] == "/energie/0?edit=1"
    assert by_type["entities"][0]["edit"] == "/lovelace/home?edit=1"
    assert by_type["entities"][0]["dashboard_title"] == "Overzicht"
    logical = hits["switch.sdm_tablet_oplader"]
    assert len(logical) == 1 and logical[0]["card_name"] == "Oplader"
    reasons = {s["url_path"]: s["reason"] for s in info["skipped"]}
    assert reasons == {"leeg": "load_error"}
    assert info["skipped"][0]["error_type"] == "RuntimeError"
    assert [item["url_path"] for item in info["auto_generated"]] == ["auto"]
    assert [d["url_path"] for d in info["scanned"]] == [None, "energie"]


async def test_combined_dashboard_inventory_loads_and_traverses_each_dashboard_once(
    hass: HomeAssistant,
) -> None:
    dashboard = FakeDashboard(
        {
            "views": [
                {
                    "title": "Woonkamer",
                    "cards": [
                        {
                            "type": "entities",
                            "entities": ["switch.physical", "switch.sdm_logical"],
                        }
                    ],
                }
            ]
        },
        meta={"title": "Woonkamer"},
    )
    hass.data[LOVELACE_DATA] = SimpleNamespace(dashboards={"woonkamer": dashboard})

    hits, info, inventory = await async_inventory_dashboards(
        hass, {"switch.physical", "switch.sdm_logical"}
    )

    assert dashboard.load_count == 1
    assert len(hits["switch.physical"]) == 1
    assert len(hits["switch.sdm_logical"]) == 1
    assert {item["entity_id"] for item in inventory["references"]} == {
        "switch.physical",
        "switch.sdm_logical",
    }
    assert info["scanned"] == inventory["scanned"]
    assert inventory["scan_status"] == "complete"


async def test_scan_without_lovelace(hass: HomeAssistant) -> None:
    hits, info = await async_scan_dashboards(hass, {"switch.x"})
    assert dict(hits) == {} and info == {"scanned": [], "skipped": []}


async def test_template_usage_in_automation(hass: HomeAssistant) -> None:
    hass.states.async_set("switch.tablet_oplader", "on")
    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": [
                {
                    "alias": "Sjabloon-gebruik",
                    "id": "t1",
                    "trigger": {"platform": "event", "event_type": "x"},
                    "condition": {
                        "condition": "template",
                        "value_template": "{{ is_state('switch.tablet_oplader', 'on') }}",
                    },
                    "action": {"service": "persistent_notification.create", "data": {"message": "hoi"}},
                },
                {
                    "alias": "Vaste verwijzing",
                    "id": "t2",
                    "trigger": {"platform": "event", "event_type": "y"},
                    "action": {"service": "switch.turn_off", "target": {"entity_id": "switch.tablet_oplader"}},
                },
            ]
        },
    )
    result = entity_usage(hass, "switch.tablet_oplader", TextIndex(hass))
    items = {i["name"]: i.get("in_template", False) for i in result["gebruikt_in"]["automations"]}
    assert items == {"Sjabloon-gebruik": True, "Vaste verwijzing": False}
    # zonder index: enkel de vaste verwijzing
    plain = entity_usage(hass, "switch.tablet_oplader")
    assert [i["name"] for i in plain["gebruikt_in"]["automations"]] == ["Vaste verwijzing"]


async def test_overview_contains_dashboard_hits(hass: HomeAssistant, hass_ws_client) -> None:
    hass.data[LOVELACE_DATA] = SimpleNamespace(dashboards={None: FakeDashboard(HOME)})
    hass.states.async_set("switch.tablet_oplader", "on")
    await _setup(hass, [_sub("Tablet oplader", "switch", "switch.tablet_oplader")])
    client = await hass_ws_client(hass)
    await client.send_json({
        "id": 1,
        "type": "smart_device_manager/overview",
        "include_discovery": True,
    })
    msg = await client.receive_json()
    assert msg["success"], msg
    data = msg["result"]
    assert data["discovery_loaded"] is True
    device = data["logical_devices"][0]
    assert len(device["sources"][0]["dashboards"]) == 4
    assert len(device["dashboards"]) == 1
    assert [d["url_path"] for d in data["dashboards"]["scanned"]] == [None]


async def test_dashboard_entity_inventory_finds_candidates_without_exposing_text(
    hass: HomeAssistant,
) -> None:
    dashboard = {
        "views": [
            {
                "title": "Test",
                "path": "test",
                "cards": [
                    {
                        "type": "entities",
                        "title": "Apparaten",
                        "entities": ["switch.alpha", "sensor.beta"],
                    },
                    {
                        "type": "markdown",
                        "content": "Status {{ states('sensor.template_only') }}",
                    },
                    {
                        "type": "custom:button-card",
                        "name": "Code",
                        "variables": {
                            "entity": "light.code_only",
                            "javascript": "return states['switch.code_ref'].state;",
                        },
                    },
                ],
            }
        ]
    }
    hass.data[LOVELACE_DATA] = SimpleNamespace(
        dashboards={
            None: FakeDashboard(dashboard),
            "generated": FakeDashboard({"strategy": {"type": "original-states"}}),
        }
    )

    result = await async_discover_dashboard_entity_references(hass)

    found = {
        item["entity_id"]: item
        for item in result["references"]
    }
    assert set(found) == {
        "switch.alpha",
        "sensor.beta",
        "sensor.template_only",
        "light.code_only",
        "switch.code_ref",
    }
    assert found["switch.alpha"]["location"].endswith("entities[0]")
    assert found["sensor.template_only"]["in_code"] is True
    assert found["light.code_only"]["card_type"] == "custom:button-card"
    assert found["switch.code_ref"]["classification"] == (
        "candidate_text_or_configuration_not_executable_usage_confirmation"
    )
    assert result["scan_status"] == "complete"
    assert result["skipped"] == []
    assert [item["url_path"] for item in result["auto_generated"]] == ["generated"]
    assert {item["location"] for item in result["dynamic_references"]} == {
        "cards[1].content",
        "cards[2].variables.javascript",
    }
    assert result["summary"] == {
        "dashboards_scanned": 1,
        "dashboards_skipped": 0,
        "entity_id_candidates": 5,
        "dynamic_references": 2,
        "truncated": False,
    }
    assert "Status" not in str(result)
    assert "return states" not in str(result)
    assert result["classification"] == (
        "dashboard_entity_id_candidates_not_proof_of_executable_references"
    )




async def test_literal_integration_entities_expand_pipeline_is_bounded(
    hass: HomeAssistant,
) -> None:
    dashboard = {
        "views": [
            {
                "title": "ChoreOps",
                "cards": [
                    {
                        "type": "custom:auto-entities",
                        "filter": {
                            "template": """
{%- set dashboard_helper = integration_entities('choreops')
    | select('search', '^sensor\\\\.')
    | list
    | expand
    | selectattr('attributes.purpose', 'eq', 'purpose_dashboard_helper')
    | map(attribute='entity_id')
    | first
    | default('err-dashboard_helper_missing', true) -%}
{{ states(dashboard_helper) }}
{{ state_attr(dashboard_helper, 'core_sensors') }}
"""
                        },
                    }
                ],
            }
        ]
    }
    hass.data[LOVELACE_DATA] = SimpleNamespace(
        dashboards={"chore-ops": FakeDashboard(dashboard)}
    )

    result = await async_discover_dashboard_entity_references(hass)

    assert len(result["dynamic_references"]) == 1
    dynamic = result["dynamic_references"][0]
    assert dynamic["bounded_integration_domains"] == ["choreops"]
    assert dynamic["unbounded"] is False
    assert result["scan_status"] == "complete"


async def test_multiline_choreops_helper_lookup_is_bounded_for_each_card(
    hass: HomeAssistant,
) -> None:
    template = """
{%- if not (use_override_dashboard_helper | default(false, true)) -%}
  {%- set dashboard_helper = integration_entities('choreops')
      | select('search', '^sensor\\\\.')
      | list
      | expand
      | selectattr('attributes.purpose', 'defined')
      | selectattr('attributes.purpose', 'eq', 'purpose_dashboard_helper')
      | selectattr('attributes.dashboard_lookup_key', 'eq', lookup_key)
      | map(attribute='entity_id')
      | first
      | default('err-dashboard_helper_missing', true) -%}
{%- endif -%}
{{ states(dashboard_helper) }}
{{ state_attr(dashboard_helper, 'core_sensors') }}
"""
    dashboard = {
        "views": [
            {
                "title": "ChoreOps",
                "sections": [
                    {
                        "cards": [
                            {
                                "type": "custom:auto-entities",
                                "filter": {"template": template},
                            }
                            for _ in range(5)
                        ]
                    }
                ],
            }
        ]
    }
    hass.data[LOVELACE_DATA] = SimpleNamespace(
        dashboards={"chore-ops": FakeDashboard(dashboard)}
    )

    result = await async_discover_dashboard_entity_references(hass)

    assert len(result["dynamic_references"]) == 5
    assert all(
        item["bounded_integration_domains"] == ["choreops"]
        and item["unbounded"] is False
        for item in result["dynamic_references"]
    )
    assert result["scan_status"] == "complete"


async def test_shared_admin_user_helper_chain_is_bounded_to_one_integration(
    hass: HomeAssistant,
) -> None:
    template = """
{%- set admin_selector_eid = integration_entities('choreops')
    | select('search', '^select\\\\.')
    | list
    | expand
    | selectattr('attributes.purpose', 'eq', 'purpose_system_dashboard_admin_user')
    | map(attribute='entity_id')
    | first
    | default('', true) -%}
{%- set shared_admin_helper_eid = integration_entities('choreops')
    | select('search', '^sensor\\\\.')
    | list
    | expand
    | selectattr('attributes.purpose', 'eq', 'purpose_system_dashboard_helper')
    | map(attribute='entity_id')
    | first
    | default('', true) -%}
{%- set user_dashboard_helpers = state_attr(shared_admin_helper_eid, 'user_dashboard_helpers') | default({}, true) -%}
{%- set helper_entity_ids = namespace(values=[]) -%}
{%- for helper_pair in user_dashboard_helpers | dictsort -%}
  {%- set helper_entity_ids.values = helper_entity_ids.values + [helper_pair[1]] -%}
{%- endfor -%}
{%- set helper_sensor_entities = helper_entity_ids.values | expand | list -%}
{{ states(admin_selector_eid) }}
{{ states(shared_admin_helper_eid) }}
{{ state_attr(shared_admin_helper_eid, 'user_dashboard_helpers') }}
"""
    dashboard = {
        "views": [
            {
                "title": "Shared dashboard",
                "cards": [
                    {
                        "type": "custom:auto-entities",
                        "filter": {"template": template},
                    }
                ],
            }
        ]
    }
    hass.data[LOVELACE_DATA] = SimpleNamespace(
        dashboards={"shared": FakeDashboard(dashboard)}
    )

    result = await async_discover_dashboard_entity_references(hass)

    assert len(result["dynamic_references"]) == 1
    dynamic = result["dynamic_references"][0]
    assert dynamic["bounded_integration_domains"] == ["choreops"]
    assert dynamic["unbounded"] is False
    assert result["scan_status"] == "complete"


async def test_multiple_integration_lookups_without_provenance_remain_unbounded(
    hass: HomeAssistant,
) -> None:
    template = """
{%- set first_entities = integration_entities('choreops') | expand | list -%}
{%- set second_entities = integration_entities('other_domain') | expand | list -%}
{{ states('sensor.dynamic_value') }}
"""
    dashboard = {
        "views": [
            {
                "title": "Unproven dynamic scope",
                "cards": [{"type": "markdown", "content": template}],
            }
        ]
    }
    hass.data[LOVELACE_DATA] = SimpleNamespace(
        dashboards={"unproven": FakeDashboard(dashboard)}
    )

    result = await async_discover_dashboard_entity_references(hass)

    assert len(result["dynamic_references"]) == 1
    dynamic = result["dynamic_references"][0]
    assert dynamic["bounded_integration_domains"] == []
    assert dynamic["unbounded"] is True


async def test_unscoped_expand_filter_remains_unbounded(
    hass: HomeAssistant,
) -> None:
    dashboard = {
        "views": [
            {
                "title": "Dynamic group",
                "cards": [
                    {
                        "type": "markdown",
                        "content": (
                            "{{ expand('group.dynamic_group') "
                            "| map(attribute='entity_id') | list }}"
                        ),
                    }
                ],
            }
        ]
    }
    hass.data[LOVELACE_DATA] = SimpleNamespace(
        dashboards={"dynamic": FakeDashboard(dashboard)}
    )

    result = await async_discover_dashboard_entity_references(hass)

    assert len(result["dynamic_references"]) == 1
    dynamic = result["dynamic_references"][0]
    assert dynamic["bounded_integration_domains"] == []
    assert dynamic["unbounded"] is True


async def test_dynamic_states_dot_notation_extracts_actual_entity_ids(
    hass: HomeAssistant,
) -> None:
    dashboard = {
        "views": [
            {
                "title": "ChoreOps",
                "cards": [
                    {
                        "type": "custom:button-card",
                        "name": "Chore status",
                        "variables": {
                            "legacy_template": "{{ states.sensor.choreops_status.state }}",
                            "modern_template": "{{ hass.states.switch.choreops_bonus.state }}",
                        },
                    }
                ],
            }
        ]
    }
    hass.data[LOVELACE_DATA] = SimpleNamespace(
        dashboards={"chore-ops-beheren": FakeDashboard(dashboard, meta={"title": "Chore ops beheren"})}
    )

    result = await async_discover_dashboard_entity_references(hass)

    assert {item["entity_id"] for item in result["references"]} == {
        "sensor.choreops_status",
        "switch.choreops_bonus",
    }
    assert {
        tuple(item["entity_ids"])
        for item in result["dynamic_references"]
    } == {
        ("sensor.choreops_status",),
        ("switch.choreops_bonus",),
    }
    assert all(not item["unbounded"] for item in result["dynamic_references"])
    assert {
        item["location"] for item in result["dynamic_references"]
    } == {
        "cards[0].variables.legacy_template",
        "cards[0].variables.modern_template",
    }
    assert all(item["view_title"] == "ChoreOps" for item in result["dynamic_references"])
    assert result["scan_status"] == "complete"


async def test_strategy_dashboard_options_are_still_inspected_for_entity_ids(
    hass: HomeAssistant,
) -> None:
    hass.data[LOVELACE_DATA] = SimpleNamespace(
        dashboards={
            "strategy": FakeDashboard({
                "strategy": {
                    "type": "custom",
                    "options": {"entity_id": "switch.sdm_logical"},
                }
            })
        }
    )

    result = await async_discover_dashboard_entity_references(hass)

    assert [item["entity_id"] for item in result["references"]] == [
        "switch.sdm_logical"
    ]
    assert result["scan_status"] == "complete"
    assert result["auto_generated"][0]["url_path"] == "strategy"


async def test_unrelated_dashboard_templates_do_not_create_dynamic_reference_gaps(
    hass: HomeAssistant,
) -> None:
    dashboard = {
        "views": [
            {
                "title": "{{ now().strftime('%H:%M') }}",
                "cards": [
                    {"type": "markdown", "content": "Welkom {{ user }}"},
                                    ],
            }
        ]
    }
    hass.data[LOVELACE_DATA] = SimpleNamespace(
        dashboards={"home": FakeDashboard(dashboard)}
    )

    result = await async_discover_dashboard_entity_references(hass)

    assert result["dynamic_references"] == []
    assert result["scan_status"] == "complete"
    assert result["summary"]["dynamic_references"] == 0


async def test_empty_dashboard_is_a_complete_reference_source(
    hass: HomeAssistant,
) -> None:
    hass.data[LOVELACE_DATA] = SimpleNamespace(
        dashboards={"empty": FakeDashboard({"views": []})}
    )

    result = await async_discover_dashboard_entity_references(hass)

    assert result["scan_status"] == "complete"
    assert result["scanned"] == [
        {"url_path": "empty", "title": "empty", "mode": "storage"}
    ]
    assert result["skipped"] == []


async def test_dashboard_entity_inventory_stops_at_reference_limit(
    hass: HomeAssistant,
) -> None:
    from custom_components.smart_device_manager.dashboards import (
        _MAX_DASHBOARD_REFERENCES,
    )

    dashboard = {
        "views": [
            {
                "title": "Groot",
                "cards": [
                    {
                        "type": "entities",
                        "entities": [
                            f"sensor.candidate_{index}"
                            for index in range(_MAX_DASHBOARD_REFERENCES + 25)
                        ],
                    }
                ],
            }
        ]
    }
    hass.data[LOVELACE_DATA] = SimpleNamespace(
        dashboards={None: FakeDashboard(dashboard)}
    )

    result = await async_discover_dashboard_entity_references(hass)

    assert len(result["references"]) == _MAX_DASHBOARD_REFERENCES
    assert result["scan_status"] == "partial"
    assert result["summary"]["truncated"] is True
    assert result["summary"]["entity_id_candidates"] == _MAX_DASHBOARD_REFERENCES
    assert result["references"][-1]["entity_id"] == (
        f"sensor.candidate_{_MAX_DASHBOARD_REFERENCES - 1}"
    )


async def test_dashboard_entity_inventory_continues_after_load_error(
    hass: HomeAssistant,
) -> None:
    first = {
        "views": [
            {
                "title": "Eerste",
                "cards": [{"type": "entities", "entities": ["sensor.first"]}],
            }
        ]
    }
    last = {
        "views": [
            {
                "title": "Laatste",
                "cards": [{"type": "entities", "entities": ["sensor.last"]}],
            }
        ]
    }
    hass.data[LOVELACE_DATA] = SimpleNamespace(
        dashboards={
            "eerste": FakeDashboard(first),
            "defect": FakeDashboard(
                None, error=True
            ),
            "laatste": FakeDashboard(last),
        }
    )

    result = await async_discover_dashboard_entity_references(hass)

    assert [item["entity_id"] for item in result["references"]] == [
        "sensor.first",
        "sensor.last",
    ]
    assert [item["url_path"] for item in result["scanned"]] == [
        "eerste",
        "laatste",
    ]
    assert result["skipped"] == [
        {
            "url_path": "defect",
            "title": "defect",
            "mode": "storage",
            "reason": "load_error",
            "error_type": "RuntimeError",
        }
    ]
    assert result["scan_status"] == "partial"
    assert result["summary"] == {
        "dashboards_scanned": 2,
        "dashboards_skipped": 1,
        "entity_id_candidates": 2,
        "dynamic_references": 0,
        "truncated": False,
    }
    assert "geen configuratie" not in str(result)


async def test_dashboard_entity_inventory_skips_excessive_nesting_and_continues(
    hass: HomeAssistant,
) -> None:
    nested: object = "sensor.too_deep"
    for _ in range(1100):
        nested = {"child": nested}
    valid = {
        "views": [
            {
                "title": "Geldig",
                "cards": [{"type": "entities", "entities": ["sensor.valid"]}],
            }
        ]
    }
    hass.data[LOVELACE_DATA] = SimpleNamespace(
        dashboards={
            "diep": FakeDashboard(
                {"views": [{"title": "Te diep", "cards": [nested]}]}
            ),
            "geldig": FakeDashboard(valid),
        }
    )

    result = await async_discover_dashboard_entity_references(hass)

    assert [item["entity_id"] for item in result["references"]] == ["sensor.valid"]
    assert [item["url_path"] for item in result["scanned"]] == ["geldig"]
    assert result["skipped"] == [
        {
            "url_path": "diep",
            "title": "diep",
            "mode": "storage",
            "reason": "structure_too_deep",
        }
    ]
    assert result["scan_status"] == "partial"
    assert result["summary"]["entity_id_candidates"] == 1


async def test_dashboard_entity_inventory_unavailable_without_lovelace(
    hass: HomeAssistant,
) -> None:
    result = await async_discover_dashboard_entity_references(hass)
    assert result["references"] == []
    assert result["scan_status"] == "unavailable"
    assert result["summary"]["entity_id_candidates"] == 0



async def test_dashboard_inventory_enforces_node_limit_and_rolls_back_dashboard(
    hass: HomeAssistant, monkeypatch
) -> None:
    import custom_components.smart_device_manager.dashboards as module

    monkeypatch.setattr(module, "_MAX_DASHBOARD_NODES", 5)
    too_large = {
        "views": [
            {
                "title": "sensor.partial",
                "cards": [{"type": "entities", "entities": ["sensor.extra"]}],
            }
        ]
    }
    valid = {"views": [{"title": "sensor.valid"}]}
    hass.data[LOVELACE_DATA] = SimpleNamespace(
        dashboards={
            "large": FakeDashboard(too_large),
            "valid": FakeDashboard(valid),
        }
    )

    result = await async_discover_dashboard_entity_references(hass)

    assert [item["entity_id"] for item in result["references"]] == ["sensor.valid"]
    assert [item["url_path"] for item in result["scanned"]] == ["valid"]
    assert result["skipped"] == [
        {
            "url_path": "large",
            "title": "large",
            "mode": "storage",
            "reason": "structure_node_limit_exceeded",
        }
    ]
    assert result["scan_status"] == "partial"


async def test_dashboard_match_scan_enforces_node_limit_and_rolls_back(
    hass: HomeAssistant, monkeypatch
) -> None:
    import custom_components.smart_device_manager.dashboards as module

    monkeypatch.setattr(module, "_MAX_DASHBOARD_NODES", 5)
    too_large = {
        "views": [
            {
                "title": "switch.partial",
                "cards": [{"type": "entities", "entities": ["switch.extra"]}],
            }
        ]
    }
    valid = {"views": [{"title": "switch.valid"}]}
    hass.data[LOVELACE_DATA] = SimpleNamespace(
        dashboards={
            "large": FakeDashboard(too_large),
            "valid": FakeDashboard(valid),
        }
    )

    hits, info = await async_scan_dashboards(hass, {"switch.partial", "switch.valid"})

    assert [item["view_title"] for item in hits["switch.valid"]] == ["switch.valid"]
    assert "switch.partial" not in hits
    assert [item["url_path"] for item in info["scanned"]] == ["valid"]
    assert info["skipped"] == [
        {
            "url_path": "large",
            "title": "large",
            "mode": "storage",
            "reason": "structure_node_limit_exceeded",
        }
    ]



async def test_dashboard_traversal_rejects_wide_lists_before_queue_expansion(
    hass: HomeAssistant, monkeypatch
) -> None:
    import custom_components.smart_device_manager.dashboards as module

    monkeypatch.setattr(module, "_MAX_DASHBOARD_NODES", 5)
    dashboard = {"views": [{"cards": [[None] * 1000]}]}
    hass.data[LOVELACE_DATA] = SimpleNamespace(
        dashboards={"wide": FakeDashboard(dashboard)}
    )

    result = await async_discover_dashboard_entity_references(hass)

    assert result["references"] == []
    assert result["scan_status"] == "partial"
    assert result["skipped"] == [
        {
            "url_path": "wide",
            "title": "wide",
            "mode": "storage",
            "reason": "structure_node_limit_exceeded",
        }
    ]



async def test_dashboard_node_budget_is_shared_across_views(
    hass: HomeAssistant, monkeypatch
) -> None:
    import custom_components.smart_device_manager.dashboards as module

    monkeypatch.setattr(module, "_MAX_DASHBOARD_NODES", 5)
    dashboard = {
        "views": [
            {"title": "sensor.first"},
            {"title": "sensor.second"},
            {"title": "sensor.third"},
        ]
    }
    hass.data[LOVELACE_DATA] = SimpleNamespace(
        dashboards={"multi_view": FakeDashboard(dashboard)}
    )

    result = await async_discover_dashboard_entity_references(hass)

    assert result["references"] == []
    assert result["scan_status"] == "partial"
    assert result["skipped"] == [
        {
            "url_path": "multi_view",
            "title": "multi_view",
            "mode": "storage",
            "reason": "structure_node_limit_exceeded",
        }
    ]


async def test_dashboard_cpu_traversal_runs_in_executor(
    hass: HomeAssistant, monkeypatch
) -> None:
    import threading

    import custom_components.smart_device_manager.dashboards as module

    main_thread = threading.get_ident()
    worker_threads: list[int] = []
    original_match_scan = module._scan_dashboard_config
    original_inventory_scan = module._discover_dashboard_config_references

    def record_match_scan(*args, **kwargs):
        worker_threads.append(threading.get_ident())
        return original_match_scan(*args, **kwargs)

    def record_inventory_scan(*args, **kwargs):
        worker_threads.append(threading.get_ident())
        return original_inventory_scan(*args, **kwargs)

    monkeypatch.setattr(module, "_scan_dashboard_config", record_match_scan)
    monkeypatch.setattr(
        module, "_discover_dashboard_config_references", record_inventory_scan
    )
    hass.data[LOVELACE_DATA] = SimpleNamespace(
        dashboards={
            "test": FakeDashboard(
                {
                    "views": [
                        {
                            "title": "Test",
                            "cards": [
                                {"type": "entities", "entities": ["switch.alpha"]}
                            ],
                        }
                    ]
                }
            )
        }
    )

    await async_scan_dashboards(hass, {"switch.alpha"})
    await async_discover_dashboard_entity_references(hass)

    assert len(worker_threads) == 2
    assert all(thread_id != main_thread for thread_id in worker_threads)

async def test_choreops_markers_without_connected_helper_provenance_remain_unbounded(
    hass: HomeAssistant,
) -> None:
    # Merely mentioning ChoreOps marker names must not make unrelated dynamic
    # lookups appear bounded. The helper IDs must be connected by the actual
    # shared-admin -> user_dashboard_helpers -> expand chain.
    template = """
{%- set first_entities = integration_entities('choreops')
    | list
    | expand
    | selectattr('attributes.purpose', 'eq', 'purpose_system_dashboard_admin_user')
    | list -%}
{%- set second_entities = integration_entities('choreops')
    | list
    | expand
    | selectattr('attributes.purpose', 'eq', 'purpose_system_dashboard_helper')
    | list -%}
{%- set user_dashboard_helpers = state_attr('sensor.unrelated', 'user_dashboard_helpers') -%}
{%- set helper_entity_ids = namespace(values=[]) -%}
{%- for helper_pair in unrelated_mapping | dictsort -%}
  {%- set helper_entity_ids.values = helper_entity_ids.values + [helper_pair[1]] -%}
{%- endfor -%}
{%- set helper_sensor_entities = unrelated_values | expand | list -%}
{{ states('sensor.dynamic_value') }}
"""
    dashboard = {
        "views": [
            {
                "title": "Unconnected ChoreOps markers",
                "cards": [
                    {
                        "type": "custom:auto-entities",
                        "filter": {"template": template},
                    }
                ],
            }
        ]
    }
    hass.data[LOVELACE_DATA] = SimpleNamespace(
        dashboards={"unconnected": FakeDashboard(dashboard)}
    )

    result = await async_discover_dashboard_entity_references(hass)

    assert len(result["dynamic_references"]) == 1
    dynamic = result["dynamic_references"][0]
    assert dynamic["bounded_integration_domains"] == []
    assert dynamic["unbounded"] is True


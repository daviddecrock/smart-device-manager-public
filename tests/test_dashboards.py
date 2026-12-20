from types import SimpleNamespace

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

from custom_components.smart_device_manager.dashboards import (
    LOVELACE_DATA,
    _discover_dashboard_config_references,
    _static_jinja_entity_references,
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


def test_static_jinja_reference_spans_select_only_the_entity_id():
    template = """{% set entity = 'sensor.first' %}
prefix={{ states('sensor.second') }}; {{ is_state(entity, 'on') }}
"""

    references, unresolved = _static_jinja_entity_references(template, None)

    assert not unresolved
    assert {entity_id for entity_id, _start, _end in references} == {
        "sensor.first",
        "sensor.second",
    }
    for entity_id, start, end in references:
        assert template[start:end] == entity_id


@pytest.mark.parametrize("use_number", [True, False])
async def test_full_mushroom_card_mod_template_tracks_aliases_and_context(
    hass, use_number
):
    """Exercise the complete user-provided Mushroom entity card fixture."""
    from pathlib import Path

    import yaml

    fixture_path = Path(__file__).parent / "fixtures/dashboard_mushroom_entity_card.yaml"
    fixture_text = fixture_path.read_text(encoding="utf-8")
    card = yaml.safe_load(fixture_text)
    card_mod_template = card["card_mod"]["style"]["mushroom-shape-icon$"]
    if not use_number:
        card_mod_template = card_mod_template.replace(
            "{% set use_number      = true %}",
            "{% set use_number      = false %}",
            1,
        )
        card["card_mod"]["style"]["mushroom-shape-icon$"] = card_mod_template
    dashboard = {"views": [{"title": "Test", "sections": [{"cards": [card]}]}]}
    hass.data[LOVELACE_DATA] = SimpleNamespace(
        dashboards={"test": FakeDashboard(dashboard)}
    )

    inventory = await async_discover_dashboard_entity_references(hass)
    template_refs = [
        item for item in inventory["references"]
        if item.get("template_static")
    ]
    assert {item["entity_id"] for item in template_refs} == {
        "switch.plug_6_local",
        "sensor.airco_meter_power",
    }
    assert all(
        card_mod_template[item["template_start"]:item["template_end"]]
        == item["entity_id"]
        for item in template_refs
    )
    assert all(
        item["location"].endswith("card_mod.style.mushroom-shape-icon$")
        for item in template_refs
    )
    assert any(
        item["entity_id"] == "sensor.airco_meter_power"
        and item["location"].endswith("cards[0].entity")
        and item.get("template_static") is not True
        for item in inventory["references"]
    )
    assert all(
        item["card_type"] == "custom:mushroom-entity-card"
        for item in inventory["references"]
    )
    assert "config.icon_color" not in {
        item["entity_id"] for item in inventory["references"]
    }
    assert inventory["dynamic_references"] == []


async def test_jinja_config_entity_requires_complete_card_context(hass):
    template = "{{ state_attr(config.entity, 'percentage') }}"
    assert _static_jinja_entity_references(template, None) == ([], True)
    assert _static_jinja_entity_references(
        template, {"entity": "sensor.card_power"}
    ) == ([], False)
    assert _static_jinja_entity_references(
        template, {"entity": "not-an-entity-id"}
    ) == ([], True)


async def test_unresolved_jinja_expression_stays_a_dynamic_blocker(hass):
    dashboard = {"views": [{"cards": [{
        "type": "markdown",
        "content": "{{ states('sensor.' ~ selected_name) }}",
    }]}]}
    hass.data[LOVELACE_DATA] = SimpleNamespace(
        dashboards={"test": FakeDashboard(dashboard)}
    )

    result = await async_discover_dashboard_entity_references(hass)

    assert len(result["dynamic_references"]) == 1
    assert result["dynamic_references"][0]["entity_ids"] == []
    assert result["dynamic_references"][0]["unbounded"] is False
    assert result["dynamic_references"][0]["opaque_lookup"] is True


async def test_nested_auto_entities_and_button_card_dynamic_code_are_inventoried(hass):
    dashboard = {"views": [{"cards": [{
        "type": "vertical-stack",
        "cards": [
            {"type": "markdown", "content": "safe text"},
            {
                "type": "custom:auto-entities",
                "filter": {"template": "{{ states(selected_entity) }}"},
            },
            {
                "type": "custom:button-card",
                "custom_fields": {
                    "details": "[[[ return states[variables.entity].state; ]]]",
                },
            },
        ],
    }]}]}
    hass.data[LOVELACE_DATA] = SimpleNamespace(
        dashboards={"nested": FakeDashboard(dashboard)}
    )

    result = await async_discover_dashboard_entity_references(hass)

    assert {item["location"] for item in result["dynamic_references"]} == {
        "cards[0].cards[1].filter.template",
        "cards[0].cards[2].custom_fields.details",
    }
    assert all(
        item["entity_ids"] == [] for item in result["dynamic_references"]
    )


def test_dynamic_states_dot_notation_inventory_uses_actual_entity_ids():
    config = {
        "views": [{
            "cards": [{
                "variables": {
                    "legacy_template": "{{ states.sensor.choreops_status.state }}",
                    "modern_template": "{{ hass.states.switch.choreops_bonus.state }}",
                },
            }],
        }],
    }

    references, dynamic_references, truncated = (
        _discover_dashboard_config_references(config, None, "Test", "storage", 20)
    )

    assert not truncated
    assert {item["entity_id"] for item in references} == {
        "sensor.choreops_status",
        "switch.choreops_bonus",
    }
    assert dynamic_references == []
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


async def test_dashboard_inventory_reuses_jinja_ast_and_skips_presentation_only_templates(
    hass: HomeAssistant,
) -> None:
    from custom_components.smart_device_manager.dashboards import (
        async_discover_dashboard_entity_references,
    )

    scoped_template = """
{% set user_id = 'user-example' %}
{% set entry_id = 'entry-main' %}
{% set lookup_key = entry_id ~ ':' ~ user_id %}
{% set dashboard_helper = integration_entities('choreops')
    | select('search', '^sensor\\\\.')
    | list | expand
    | selectattr('attributes.purpose', 'eq', 'purpose_dashboard_helper')
    | selectattr('attributes.dashboard_lookup_key', 'eq', lookup_key)
    | map(attribute='entity_id') | first | default('', true) %}
{{ states(dashboard_helper) }}
{{ state_attr(dashboard_helper, 'core_sensors') }}
{{ is_state('sensor.literal_entity', 'on') }}
{{ states['sensor.bracket_entity'].state }}
{{ states.sensor.dot_entity.state }}
"""
    hass.data[LOVELACE_DATA] = SimpleNamespace(
        dashboards={
            "templates": FakeDashboard({
                "views": [{
                    "title": "Templates",
                    "cards": [
                        {
                            "type": "custom:button-card",
                            "card_mod": {"style": scoped_template},
                        },
                        {"type": "markdown", "content": "{{ now() }}"},
                    ],
                }],
            }),
        }
    )

    result = await async_discover_dashboard_entity_references(hass)

    assert {
        item["entity_id"] for item in result["references"]
    } >= {
        "sensor.literal_entity",
        "sensor.bracket_entity",
        "sensor.dot_entity",
    }
    assert {
        item["entity_id"]
        for item in result["references"]
        if item.get("template_static")
    } >= {"sensor.literal_entity", "sensor.bracket_entity", "sensor.dot_entity"}
    assert len(result["dynamic_references"]) == 1
    assert result["dynamic_references"][0]["bounded_integration_scopes"] == [{
        "domain": "choreops",
        "root_entity_domain": "sensor",
        "root_attribute_filters": {
            "purpose": "purpose_dashboard_helper",
            "dashboard_lookup_key": "entry-main:user-example",
        },
    }]
    assert result["performance"]["jinja_templates_seen"] == 2
    # The static, dynamic-scope and bounded-scope analyzers share one parsed AST.
    # A presentation-only template (now()) does not need Jinja AST analysis.
    assert result["performance"]["jinja_ast_parse_count"] == 1
    assert result["performance"]["dashboards_scanned"] == 1
    assert result["performance"]["dashboard_load_ms"] >= 0
    assert result["performance"]["dashboard_scan_executor_ms"] >= 0
    assert result["performance"]["dashboard_scan_cpu_ms"] >= 0
    assert result["performance"]["dashboard_nodes_visited"] > 0
    assert result["performance"]["dashboard_strings_scanned"] > 0


async def test_static_jinja_entity_variables_aliases_and_nested_card_mod(hass):
    hass.data[LOVELACE_DATA] = SimpleNamespace(dashboards={
        "yaml_style": FakeDashboard({"views": [{"title": "Test", "sections": [{"cards": [{
            "type": "custom:button-card",
            "entity": "sensor.context_entity",
            "card_mod": {"style": {"ha-card": """
{% set number_entity = 'sensor.direct_entity' %}
{% set state_entity = 'sensor.alias_entity' %}
{% set sensor_entity = state_entity %}
{{ states(number_entity) }} {{ is_state(sensor_entity, 'on') }}
{{ is_state_attr('sensor.branch_a', 'x', 1) if is_state('sensor.branch_b', 'on') else state_attr('sensor.branch_c', 'x') }}
{{ has_value(config.entity) }}
"""},},
        }]}]}]})
    })

    _hits, _info, inventory = await async_inventory_dashboards(hass, set())
    refs = inventory["references"]
    found = {item["entity_id"] for item in refs}
    assert {
        "sensor.direct_entity", "sensor.alias_entity", "sensor.branch_a",
        "sensor.branch_b", "sensor.branch_c", "sensor.context_entity",
    } <= found
    assert any(item.get("template_static") for item in refs)
    assert inventory["dynamic_references"] == []


async def test_unresolved_jinja_lookup_is_reported_as_dynamic(hass):
    hass.data[LOVELACE_DATA] = SimpleNamespace(dashboards={
        "storage": FakeDashboard({"views": [{"cards": [{
            "type": "markdown", "content": "{{ states(entity_name) }} {{ unknown_state_helper('x') }}",
        }]}]})
    })
    _hits, _info, inventory = await async_inventory_dashboards(hass, set())
    assert inventory["dynamic_references"]
    assert inventory["dynamic_references"][0]["unbounded"] is False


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
        "cards[2].variables.javascript",
    }
    assert result["summary"] == {
        "dashboards_scanned": 1,
        "dashboards_skipped": 0,
        "entity_id_candidates": 5,
        "dynamic_references": 1,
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


async def test_conditional_choreops_override_does_not_inherit_lookup_provenance(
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
        item["bounded_integration_domains"] == []
        and item["entity_ids"] == []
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


async def test_provenance_follows_renamed_variables_and_loop_collections(
    hass: HomeAssistant,
) -> None:
    template = """
{%- set candidate_pool = integration_entities('sample_bridge') | expand | list -%}
{%- set selected_helper = candidate_pool | first -%}
{%- set helper_values = state_attr(selected_helper, 'linked_entities') -%}
{%- set collected = namespace(ids=[]) -%}
{%- for pair in helper_values | dictsort -%}
  {%- set collected.ids = collected.ids + [pair[1]] -%}
{%- endfor -%}
{%- set resolved = collected.ids | expand | list -%}
{{ states(selected_helper) }}
"""
    hass.data[LOVELACE_DATA] = SimpleNamespace(
        dashboards={
            "generic-provenance": FakeDashboard({
                "views": [{"cards": [{"type": "markdown", "content": template}]}]
            })
        }
    )

    result = await async_discover_dashboard_entity_references(hass)

    dynamic = result["dynamic_references"][0]
    assert dynamic["bounded_integration_domains"] == ["sample_bridge"]
    assert dynamic["unbounded"] is False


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
    assert result["dynamic_references"] == []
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



async def test_choreops_conditional_namespace_provenance_is_bounded_for_five_cards(
    hass: HomeAssistant,
) -> None:
    """The real ChoreOps helper shape must retain provenance through Jinja control flow."""
    from types import SimpleNamespace

    from homeassistant.components.lovelace.const import LOVELACE_DATA

    from custom_components.smart_device_manager.dashboards import (
        async_discover_dashboard_entity_references,
    )

    common = """
{% set override_dashboard_helper = '' %}
{% set use_override_dashboard_helper = override_dashboard_helper != '' %}
{% if use_override_dashboard_helper %}
  {% set admin_selector_eid = dashboard_helper %}
{% else %}
  {% set admin_selector_eid = integration_entities('choreops')
      | select('match', '^select\\\\.')
      | list | expand | first | default('', true) %}
{% endif %}
{% set shared_admin_helper_eid = integration_entities('choreops')
    | select('match', '^sensor\\\\.')
    | list | expand | first | default('', true) %}
{% set shared_admin_helper_ready = shared_admin_helper_eid not in ['', None]
    and states(shared_admin_helper_eid) not in ['unknown', 'unavailable'] %}
{% set shared_admin_translation_sensor_eid = state_attr(shared_admin_helper_eid, 'translation_sensor_eid')
    if shared_admin_helper_ready else '' %}
{% set shared_admin_ui = state_attr(shared_admin_translation_sensor_eid, 'ui_translations')
    | default({}, true) if shared_admin_translation_sensor_eid not in ['', None]
    and states(shared_admin_translation_sensor_eid) not in ['unknown', 'unavailable'] else {} %}
{% set user_dashboard_helpers = state_attr(shared_admin_helper_eid, 'user_dashboard_helpers')
    | default({}, true) if shared_admin_helper_ready else {} %}
{% set helper_entity_ids = namespace(values=[]) %}
{% for helper_pair in user_dashboard_helpers | dictsort %}
  {% set helper_entity_ids.values = helper_entity_ids.values + [helper_pair[1]] %}
{% endfor %}
{% set helper_sensor_entities = helper_entity_ids.values | expand | list %}
{% set selected_user_name = states(admin_selector_eid) if admin_selector_eid not in ['', None] else '' %}
{% set has_selected_user = selected_user_name not in ['None', 'none', '', 'unknown', 'unavailable'] %}
{% set selected_dashboard_helper = state_attr(admin_selector_eid, 'dashboard_helper_eid')
    if has_selected_user and admin_selector_eid not in ['', None] else '' %}
{% set selected_helper_matches = helper_sensor_entities
    | selectattr('attributes.user_name', 'eq', selected_user_name) | list if has_selected_user else [] %}
{% if selected_dashboard_helper in ['', None, 'None'] and selected_helper_matches | count > 0 %}
  {% set selected_dashboard_helper = selected_helper_matches[0].entity_id %}
{% endif %}
{% set has_selected_dashboard_helper = selected_dashboard_helper not in ['', None, 'None']
    and states(selected_dashboard_helper) not in ['unknown', 'unavailable'] %}
{% set selected_user_id = state_attr(selected_dashboard_helper, 'user_id')
    if has_selected_dashboard_helper else '' %}
{% set helper_chore_items_ns = namespace(items=state_attr(helper_sensor_entities[0].entity_id, 'chores')
    | default([], true)) %}
{% for helper_state in helper_sensor_entities %}
  {% set helper_attrs = helper_state.attributes %}
  {% set dashboard_helpers = helper_attrs.dashboard_helpers | default({}, true) %}
  {% set helper_chore_helper_eids = dashboard_helpers.get('chore_helper_eids', []) %}
  {% for chore_helper_eid in helper_chore_helper_eids %}
    {% set helper_chore_items_ns.items = helper_chore_items_ns.items
        + (state_attr(chore_helper_eid, 'chores') | default([], true)) %}
  {% endfor %}
  {% for helper_chore in helper_chore_items_ns.items %}
    {% set chore_eid = helper_chore.eid %}
    {{ state_attr(chore_eid, 'icon') }}
    BODY_MARKER
  {% endfor %}
{% endfor %}
"""
    bodies = [
        "{{ states(chore_eid) }}",
        "{{ state_attr(chore_eid, 'chores') }}",
        "{{ state_attr(helper_state.entity_id, 'user_name') }}",
        "{{ state_attr(shared_admin_helper_eid, 'ui_control') }}",
        "{{ state_attr(chore_eid, 'last_completed') }}",
    ]
    cards = [
        {
            "type": "custom:auto-entities",
            "filter": {"template": common.replace("BODY_MARKER", body)},
        }
        for body in bodies
    ]

    class Dashboard:
        mode = "storage"
        config = {"title": "Chore Ops"}

        async def async_load(self, _force):
            return {"views": [{"title": "OpsCenter", "cards": cards}]}

    hass.data[LOVELACE_DATA] = SimpleNamespace(
        dashboards={"chore-ops": Dashboard()}
    )
    result = await async_discover_dashboard_entity_references(hass)

    assert len(result["dynamic_references"]) == 5
    assert all(
        item["bounded_integration_domains"] == ["choreops"]
        and item["unbounded"] is False
        and item["opaque_lookup"] is False
        for item in result["dynamic_references"]
    ), result["dynamic_references"]


async def test_button_card_javascript_helper_lookups_are_attributed_to_literal_ids(
    hass: HomeAssistant,
) -> None:
    """Known JS helper arguments are scoped; unresolved arguments remain opaque."""
    from types import SimpleNamespace

    from homeassistant.components.lovelace.const import LOVELACE_DATA

    from custom_components.smart_device_manager.dashboards import (
        async_discover_dashboard_entity_references,
    )

    tablet_code = """
const getBattery = (entity) => {
  const value = states[entity]?.state;
  return value;
};
const isCharging = (entity) => {
  const state = states[entity]?.state;
  return state === 'on';
};
const phone = getBattery('sensor.galaxys22plusdavid_battery_level');
const charging = isCharging('sensor.galaxys22plusdavid_battery_state');
const home = states['device_tracker.galaxys22plusdavid']?.state === 'home';
"""
    claude_code = """
const S = (e) => states[e] ? states[e].state : '--';
const A = (e, a) => (states[e] && states[e].attributes)
  ? states[e].attributes[a] : null;
const num = (e, d) => {
  const value = parseFloat(S(e));
  return isNaN(value) ? '--' : value.toFixed(d);
};
return S('sensor.life_dashboard_heart_rate')
  + A('sensor.life_dashboard_heart_rate', 'measured_at')
  + num('sensor.samsung_bridge_energy_score', 0);
"""
    unresolved_code = """
const S = (entity) => states[entity] ? states[entity].state : '--';
return S(selected_entity_id);
"""
    dashboard = {
        "views": [{
            "title": "JavaScript helpers",
            "cards": [
                {"type": "custom:button-card", "name": "Tablet", "custom_fields": {"main": tablet_code}},
                {"type": "custom:button-card", "name": "Vitals", "custom_fields": {"main": claude_code}},
                {"type": "custom:button-card", "name": "Unknown", "custom_fields": {"main": unresolved_code}},
            ],
        }],
    }

    class Dashboard:
        mode = "storage"
        config = {"title": "JavaScript helpers"}

        async def async_load(self, _force):
            return dashboard

    hass.data[LOVELACE_DATA] = SimpleNamespace(
        dashboards={"javascript": Dashboard()}
    )
    result = await async_discover_dashboard_entity_references(hass)

    by_name = {item["card_name"]: item for item in result["dynamic_references"]}
    assert set(by_name) == {"Tablet", "Vitals", "Unknown"}
    assert set(by_name["Tablet"]["entity_ids"]) == {
        "sensor.galaxys22plusdavid_battery_level",
        "sensor.galaxys22plusdavid_battery_state",
        "device_tracker.galaxys22plusdavid",
    }
    assert by_name["Tablet"]["opaque_lookup"] is False
    assert set(by_name["Vitals"]["entity_ids"]) == {
        "sensor.life_dashboard_heart_rate",
        "sensor.samsung_bridge_energy_score",
    }
    assert by_name["Vitals"]["opaque_lookup"] is False
    assert by_name["Unknown"]["entity_ids"] == []
    assert by_name["Unknown"]["opaque_lookup"] is True


async def test_choreops_states_subscript_uses_helper_provenance(
    hass: HomeAssistant,
) -> None:
    """Five real ChoreOps dashboard patterns retain bounded helper provenance."""
    from types import SimpleNamespace

    from homeassistant.components.lovelace.const import LOVELACE_DATA

    from custom_components.smart_device_manager.dashboards import (
        async_discover_dashboard_entity_references,
    )

    common = r"""
{% set override_dashboard_helper = '' %}
{% set use_override_dashboard_helper = override_dashboard_helper != '' %}
{% if not (use_override_dashboard_helper | default(false, true)) %}
  {% set dashboard_helper = integration_entities('choreops')
      | select('search', '^sensor\\.')
      | list | expand
      | selectattr('attributes.purpose', 'eq', 'purpose_dashboard_helper')
      | map(attribute='entity_id') | first | default('', true) %}
{% endif %}
{% set core_sensors = state_attr(dashboard_helper, 'core_sensors') or {} %}
{% set badge_list = state_attr(dashboard_helper, 'badges') | default([], true) %}
{% set achievement_list = state_attr(dashboard_helper, 'achievements') | default([], true) %}
{% set reward_list = state_attr(dashboard_helper, 'rewards') | default([], true) %}
{% set chores = state_attr(dashboard_helper, 'chores') | default([], true) %}
{% set highest_badge_attrs = states[core_sensors.get('badges_eid')].attributes
    if core_sensors.get('badges_eid') else {} %}
"""
    bodies = [
        r"""
{% for chore in chores %}
  {% set chore_eid = chore.eid if chore is mapping else chore %}
  {{ states(chore_eid) }}
  {{ state_attr(chore_eid, 'due_date') }}
{% endfor %}
""",
        r"""
{% for reward in reward_list %}
  {% set reward_sensor_eid = reward.get('eid') %}
  {{ state_attr(reward_sensor_eid, 'icon') }}
  {{ state_attr(reward_sensor_eid, 'claim_button_eid') }}
{% endfor %}
""",
        r"""
{% for badge in badge_list %}
  {% set badge_eid = badge.get('eid') %}
  {{ states[badge_eid].attributes }}
  {{ state_attr(badge_eid, 'friendly_name') }}
{% endfor %}
""",
        r"""
{% set ns = namespace(highest_earned_badge_eid=highest_badge_attrs.get('highest_earned_badge_eid', '')) %}
{{ state_attr(ns.highest_earned_badge_eid, 'awards') }}
""",
        r"""
{% for achievement in achievement_list %}
  {% set achievement_eid = achievement.get('eid') if achievement is mapping else achievement %}
  {{ states[achievement_eid].attributes }}
  {{ state_attr(achievement_eid, 'friendly_name') }}
{% endfor %}
""",
    ]
    cards = [
        {
            "type": "custom:auto-entities",
            "filter": {"template": common + body},
        }
        for body in bodies
    ]

    class Dashboard:
        mode = "storage"
        config = {"title": "ChoreOps dashboard variants"}

        async def async_load(self, _force):
            return {
                "views": [{
                    "title": "ChoreOps",
                    "cards": cards,
                }],
            }

    hass.data[LOVELACE_DATA] = SimpleNamespace(
        dashboards={"choreops-variants": Dashboard()}
    )
    result = await async_discover_dashboard_entity_references(hass)

    assert len(result["dynamic_references"]) == 5
    assert all(
        item["bounded_integration_domains"] == ["choreops"]
        and item["unbounded"] is False
        and item["opaque_lookup"] is False
        for item in result["dynamic_references"]
    ), result["dynamic_references"]


async def test_unknown_dynamic_states_subscript_clears_bounded_scope(
    hass: HomeAssistant,
) -> None:
    """An unrelated ChoreOps collection must not mask an opaque states[key] read."""
    from types import SimpleNamespace

    from homeassistant.components.lovelace.const import LOVELACE_DATA

    from custom_components.smart_device_manager.dashboards import (
        async_discover_dashboard_entity_references,
    )

    template = """
{% set choreops_helpers = integration_entities('choreops') | expand | list %}
{{ states[dynamic_entity_id].state }}
"""

    class Dashboard:
        mode = "storage"
        config = {"title": "Mixed dynamic subscript"}

        async def async_load(self, _force):
            return {
                "views": [{
                    "title": "Overzicht",
                    "cards": [{
                        "type": "custom:auto-entities",
                        "filter": {"template": template},
                    }],
                }],
            }

    hass.data[LOVELACE_DATA] = SimpleNamespace(
        dashboards={"mixed-dynamic-subscript": Dashboard()}
    )
    result = await async_discover_dashboard_entity_references(hass)

    assert len(result["dynamic_references"]) == 1
    reference = result["dynamic_references"][0]
    assert reference["bounded_integration_domains"] == []
    assert reference["unbounded"] is False
    assert reference["opaque_lookup"] is True


async def test_unknown_dynamic_jinja_lookup_remains_unattributed(hass: HomeAssistant) -> None:
    """Unknown lookups remain dynamic blockers even without a collection scope."""
    from types import SimpleNamespace

    from homeassistant.components.lovelace.const import LOVELACE_DATA

    from custom_components.smart_device_manager.dashboards import (
        async_discover_dashboard_entity_references,
    )

    class Dashboard:
        mode = "storage"
        config = {"title": "Unknown dynamic"}

        async def async_load(self, _force):
            return {
                "views": [{
                    "title": "Overzicht",
                    "cards": [{
                        "type": "markdown",
                        "content": "{{ states(dynamic_entity_id) }}",
                    }],
                }],
            }

    hass.data[LOVELACE_DATA] = SimpleNamespace(
        dashboards={"unknown-dynamic": Dashboard()}
    )
    result = await async_discover_dashboard_entity_references(hass)

    assert len(result["dynamic_references"]) == 1
    assert result["dynamic_references"][0]["bounded_integration_domains"] == []
    assert result["dynamic_references"][0]["unbounded"] is False


async def test_opaque_lookup_clears_an_otherwise_bounded_integration_scope(
    hass: HomeAssistant,
) -> None:
    """An unrelated bounded collection must not hide an opaque state lookup."""
    from types import SimpleNamespace

    from homeassistant.components.lovelace.const import LOVELACE_DATA

    from custom_components.smart_device_manager.dashboards import (
        async_discover_dashboard_entity_references,
    )

    class Dashboard:
        mode = "storage"
        config = {"title": "Mixed dynamic scope"}

        async def async_load(self, _force):
            return {
                "views": [{
                    "title": "Overzicht",
                    "cards": [{
                        "type": "markdown",
                        "content": (
                            "{% set helpers = integration_entities('choreops') | expand %}"
                            "{{ states(helpers[0].entity_id) }}"
                            "{{ states(dynamic_entity_id) }}"
                        ),
                    }],
                }],
            }

    hass.data[LOVELACE_DATA] = SimpleNamespace(
        dashboards={"mixed-dynamic": Dashboard()}
    )
    result = await async_discover_dashboard_entity_references(hass)

    assert len(result["dynamic_references"]) == 1
    reference = result["dynamic_references"][0]
    assert reference["bounded_integration_domains"] == []
    assert reference["unbounded"] is False
    assert reference["opaque_lookup"] is True

def test_real_choreops_override_default_keeps_lookup_bounded():
    """The shipped ChoreOps cards set the override to empty before this branch."""
    from custom_components.smart_device_manager.dashboards import (
        _jinja_dynamic_scope_details,
    )

    template = """
{%- set override_dashboard_helper = '' -%}
{%- set use_override_dashboard_helper = override_dashboard_helper != '' -%}
{%- if use_override_dashboard_helper -%}
  {%- set dashboard_helper = override_dashboard_helper -%}
{%- endif -%}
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
    assert _jinja_dynamic_scope_details(template) == (["choreops"], False, False)



def test_choreops_dynamic_scope_extracts_exact_dashboard_helper_lookup_key():
    from custom_components.smart_device_manager.dashboards import (
        _jinja_bounded_integration_scopes,
    )

    template = """
{% set user_id = 'user-example' %}
{% set entry_id = 'entry-main' %}
{% set lookup_key = entry_id ~ ':' ~ user_id %}
{% set dashboard_helper = integration_entities('choreops')
    | select('search', '^sensor\\\\.')
    | list | expand
    | selectattr('attributes.purpose', 'defined')
    | selectattr('attributes.purpose', 'eq', 'purpose_dashboard_helper')
    | selectattr('attributes.dashboard_lookup_key', 'eq', lookup_key)
    | map(attribute='entity_id') | first | default('', true) %}
{{ states(dashboard_helper) }}
{{ state_attr(dashboard_helper, 'core_sensors') }}
"""

    assert _jinja_bounded_integration_scopes(
        template, ["choreops"]
    ) == [{
        "domain": "choreops",
        "root_entity_domain": "sensor",
        "root_attribute_filters": {
            "purpose": "purpose_dashboard_helper",
            "dashboard_lookup_key": (
                "entry-main:"
                "user-example"
            ),
        },
    }]


def test_choreops_dynamic_scope_does_not_infer_when_lookup_key_is_not_constant():
    from custom_components.smart_device_manager.dashboards import (
        _jinja_bounded_integration_scopes,
    )

    template = """
{% set lookup_key = entry_id ~ ':' ~ user_id %}
{% set dashboard_helper = integration_entities('choreops')
    | selectattr('attributes.purpose', 'eq', 'purpose_dashboard_helper')
    | selectattr('attributes.dashboard_lookup_key', 'eq', lookup_key)
    | first %}
{{ states(dashboard_helper) }}
"""

    assert _jinja_bounded_integration_scopes(
        template, ["choreops"]
    ) == []



async def test_dashboard_scan_attaches_exact_choreops_helper_scope(hass):
    from types import SimpleNamespace

    from homeassistant.components.lovelace.const import LOVELACE_DATA

    from custom_components.smart_device_manager.dashboards import (
        async_discover_dashboard_entity_references,
    )

    template = """
{% set user_id = 'user-example' %}
{% set entry_id = 'entry-main' %}
{% set lookup_key = entry_id ~ ':' ~ user_id %}
{% set dashboard_helper = integration_entities('choreops')
    | select('search', '^sensor\\\\.')
    | list | expand
    | selectattr('attributes.purpose', 'eq', 'purpose_dashboard_helper')
    | selectattr('attributes.dashboard_lookup_key', 'eq', lookup_key)
    | map(attribute='entity_id') | first | default('', true) %}
{{ states(dashboard_helper) }}
{{ state_attr(dashboard_helper, 'core_sensors') }}
{% set chore_items = state_attr(dashboard_helper, 'chores') | default([], true) %}
{% for chore in chore_items %}
  {% if chore is not mapping %}
    {% continue %}
  {% endif %}
  {{ states(chore.eid) }}
{% endfor %}
"""

    class Dashboard:
        mode = "storage"
        config = {"title": "ChoreOps helper scope"}

        async def async_load(self, _force):
            return {
                "views": [{
                    "title": "ChoreOps",
                    "cards": [{
                        "type": "custom:auto-entities",
                        "filter": {"template": template},
                    }],
                }],
            }

    hass.data[LOVELACE_DATA] = SimpleNamespace(
        dashboards={"choreops-scope": Dashboard()}
    )

    result = await async_discover_dashboard_entity_references(hass)

    assert len(result["dynamic_references"]) == 1
    assert result["dynamic_references"][0]["bounded_integration_scopes"] == [{
        "domain": "choreops",
        "root_entity_domain": "sensor",
        "root_attribute_filters": {
            "purpose": "purpose_dashboard_helper",
            "dashboard_lookup_key": "entry-main:user-example",
        },
    }]

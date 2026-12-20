from types import SimpleNamespace

from custom_components.smart_device_manager.core import dashboard_scope


def _patch_choreops_entity_sources(monkeypatch, *entity_ids):
    monkeypatch.setattr(
        dashboard_scope,
        "entity_sources",
        lambda _hass: {
            entity_id: {"domain": "choreops"} for entity_id in entity_ids
        },
    )


async def test_integration_scope_follows_nested_entity_ids_in_state_attributes(
    hass, monkeypatch
):
    registry = SimpleNamespace(entities={
        "root": SimpleNamespace(entity_id="sensor.choreops_root", platform="choreops"),
    })
    monkeypatch.setattr(
        dashboard_scope.er, "async_get", lambda _hass: registry
    )
    _patch_choreops_entity_sources(monkeypatch, "sensor.choreops_root")
    hass.states.async_set(
        "sensor.choreops_root",
        "ready",
        {"nested_helper": "sensor.choreops_nested"},
    )
    hass.states.async_set(
        "sensor.choreops_nested",
        "ready",
        {"target": {"entity_id": "sensor.physical_source"}},
    )

    entity_ids, complete = dashboard_scope.integration_scope_entity_ids(
        hass, "choreops"
    )

    assert complete is True
    assert entity_ids == {
        "sensor.choreops_root",
        "sensor.choreops_nested",
        "sensor.physical_source",
    }


async def test_integration_scope_without_registered_roots_is_incomplete(
    hass, monkeypatch
):
    monkeypatch.setattr(
        dashboard_scope.er,
        "async_get",
        lambda _hass: SimpleNamespace(entities={}),
    )

    entity_ids, complete = dashboard_scope.integration_scope_entity_ids(
        hass, "choreops"
    )

    assert entity_ids == set()
    assert complete is False


async def test_integration_scope_limit_is_fail_closed(hass, monkeypatch):
    registry = SimpleNamespace(entities={
        "root": SimpleNamespace(entity_id="sensor.choreops_root", platform="choreops"),
    })
    monkeypatch.setattr(
        dashboard_scope.er, "async_get", lambda _hass: registry
    )
    _patch_choreops_entity_sources(monkeypatch, "sensor.choreops_root")
    hass.states.async_set(
        "sensor.choreops_root",
        "ready",
        {"nested_helper": "sensor.choreops_nested"},
    )
    hass.states.async_set("sensor.choreops_nested", "ready", {})

    entity_ids, complete = dashboard_scope.integration_scope_entity_ids(
        hass, "choreops", max_entities=1
    )

    assert "sensor.choreops_root" in entity_ids
    assert complete is False

async def test_integration_scope_ignores_entity_ids_only_mentioned_in_text(
    hass, monkeypatch
):
    registry = SimpleNamespace(entities={
        "root": SimpleNamespace(entity_id="sensor.choreops_root", platform="choreops"),
    })
    monkeypatch.setattr(
        dashboard_scope.er, "async_get", lambda _hass: registry
    )
    _patch_choreops_entity_sources(monkeypatch, "sensor.choreops_root")
    hass.states.async_set(
        "sensor.choreops_root",
        "ready",
        {
            "description": "Documentation mentions sensor.airco_meter_power",
            "nested": {
                "entity_id": "sensor.actual_reference",
                "note": "Example: sensor.not_a_reference",
            },
            "items": [
                "sensor.list_reference",
                "prefix sensor.embedded_reference suffix",
            ],
        },
    )

    entity_ids, complete = dashboard_scope.integration_scope_entity_ids(
        hass, "choreops"
    )

    assert complete is True
    assert entity_ids == {
        "sensor.choreops_root",
        "sensor.actual_reference",
        "sensor.list_reference",
    }



async def test_filtered_integration_scope_ignores_other_dashboard_helpers(
    hass, monkeypatch
):
    registry = SimpleNamespace(entities={
        "member_one": SimpleNamespace(
            entity_id="sensor.choreops_david_helper", platform="choreops"
        ),
        "member_two": SimpleNamespace(
            entity_id="sensor.choreops_anja_helper", platform="choreops"
        ),
    })
    monkeypatch.setattr(
        dashboard_scope.er, "async_get", lambda _hass: registry
    )
    _patch_choreops_entity_sources(
        monkeypatch, "sensor.choreops_david_helper", "sensor.choreops_anja_helper"
    )
    hass.states.async_set(
        "sensor.choreops_david_helper",
        "ready",
        {
            "purpose": "purpose_dashboard_helper",
            "dashboard_lookup_key": "entry:member_one",
            "core_sensors": {"chores_eid": "sensor.david_chores"},
        },
    )
    hass.states.async_set(
        "sensor.david_chores", "ready", {}
    )
    hass.states.async_set(
        "sensor.choreops_anja_helper",
        "ready",
        {
            "purpose": "purpose_dashboard_helper",
            "dashboard_lookup_key": "entry:member_two",
            "core_sensors": {"chores_eid": "sensor.airco_meter_power"},
        },
    )
    hass.states.async_set("sensor.airco_meter_power", "ready", {})

    entity_ids, complete = dashboard_scope.integration_scope_entity_ids(
        hass,
        "choreops",
        root_attribute_filters={
            "purpose": "purpose_dashboard_helper",
            "dashboard_lookup_key": "entry:member_one",
        },
    )

    assert complete is True
    assert entity_ids == {
        "sensor.choreops_david_helper",
        "sensor.david_chores",
    }
    assert "sensor.airco_meter_power" not in entity_ids


async def test_filtered_integration_scope_fails_closed_for_ambiguous_helper(
    hass, monkeypatch
):
    registry = SimpleNamespace(entities={
        "one": SimpleNamespace(
            entity_id="sensor.choreops_helper_one", platform="choreops"
        ),
        "two": SimpleNamespace(
            entity_id="sensor.choreops_helper_two", platform="choreops"
        ),
    })
    monkeypatch.setattr(
        dashboard_scope.er, "async_get", lambda _hass: registry
    )
    _patch_choreops_entity_sources(
        monkeypatch, "sensor.choreops_helper_one", "sensor.choreops_helper_two"
    )
    for entity_id in (
        "sensor.choreops_helper_one",
        "sensor.choreops_helper_two",
    ):
        hass.states.async_set(
            entity_id,
            "ready",
            {
                "purpose": "purpose_dashboard_helper",
                "dashboard_lookup_key": "entry:member_one",
            },
        )

    entity_ids, complete = dashboard_scope.integration_scope_entity_ids(
        hass,
        "choreops",
        root_attribute_filters={
            "purpose": "purpose_dashboard_helper",
            "dashboard_lookup_key": "entry:member_one",
        },
    )

    assert entity_ids == set()
    assert complete is False



async def test_filtered_scope_uses_only_active_integration_entities(
    hass, monkeypatch
):
    """Inactive registry entries are not part of integration_entities(domain)."""
    registry = SimpleNamespace(entities={
        "active": SimpleNamespace(
            entity_id="sensor.choreops_active_helper", platform="choreops"
        ),
        "stale": SimpleNamespace(
            entity_id="sensor.choreops_stale_helper", platform="choreops"
        ),
    })
    monkeypatch.setattr(
        dashboard_scope.er, "async_get", lambda _hass: registry
    )
    monkeypatch.setattr(
        dashboard_scope,
        "entity_sources",
        lambda _hass: {
            "sensor.choreops_active_helper": {"domain": "choreops"},
        },
    )
    filters = {
        "purpose": "purpose_dashboard_helper",
        "dashboard_lookup_key": "entry:member_one",
    }
    hass.states.async_set(
        "sensor.choreops_active_helper",
        "ready",
        {**filters, "core_sensors": {"chores_eid": "sensor.david_chores"}},
    )
    # This stale registry entry deliberately has the same selector attributes.
    # HA's integration_entities() fallback does not return it because it is
    # not an active entity source.
    hass.states.async_set(
        "sensor.choreops_stale_helper",
        "ready",
        {**filters, "core_sensors": {"chores_eid": "sensor.airco_meter_power"}},
    )
    hass.states.async_set("sensor.david_chores", "ready", {})
    hass.states.async_set("sensor.airco_meter_power", "ready", {})

    entity_ids, complete = dashboard_scope.integration_scope_entity_ids(
        hass, "choreops", root_attribute_filters=filters
    )

    assert complete is True
    assert entity_ids == {
        "sensor.choreops_active_helper",
        "sensor.david_chores",
    }


async def test_filtered_scope_matches_integration_entities_config_entry_title(
    hass, monkeypatch
):
    """A matching config-entry title takes precedence over integration domain."""
    entry = SimpleNamespace(title="choreops", entry_id="matching-entry")
    registry = SimpleNamespace(entities={})
    title_entity = SimpleNamespace(entity_id="sensor.title_selected_helper")
    filters = {
        "purpose": "purpose_dashboard_helper",
        "dashboard_lookup_key": "entry:member_one",
    }
    hass.states.async_set(
        "sensor.title_selected_helper", "ready", filters
    )
    hass.states.async_set(
        "sensor.domain_fallback_helper",
        "ready",
        {**filters, "nested": "sensor.airco_meter_power"},
    )
    hass.states.async_set("sensor.airco_meter_power", "ready", {})

    # Restore the config-entry method before HA's fixture teardown. The
    # temporary registry view models the exact title-based branch used by HA.
    with monkeypatch.context() as scoped:
        scoped.setattr(
            hass.config_entries, "async_entries", lambda: [entry]
        )
        scoped.setattr(
            dashboard_scope.er, "async_get", lambda _hass: registry
        )
        scoped.setattr(
            dashboard_scope.er,
            "async_entries_for_config_entry",
            lambda _registry, entry_id: (
                [title_entity] if entry_id == "matching-entry" else []
            ),
        )
        scoped.setattr(
            dashboard_scope,
            "entity_sources",
            lambda _hass: {
                "sensor.domain_fallback_helper": {"domain": "choreops"},
            },
        )
        entity_ids, complete = dashboard_scope.integration_scope_entity_ids(
            hass, "choreops", root_attribute_filters=filters
        )

    assert complete is True
    assert entity_ids == {"sensor.title_selected_helper"}



async def test_filtered_scope_applies_selected_entity_domain(
    hass, monkeypatch
):
    """The root entity-domain selector is part of the Jinja collection scope."""
    registry = SimpleNamespace(entities={
        "sensor": SimpleNamespace(
            entity_id="sensor.choreops_helper", platform="choreops"
        ),
        "binary_sensor": SimpleNamespace(
            entity_id="binary_sensor.choreops_helper", platform="choreops"
        ),
    })
    monkeypatch.setattr(
        dashboard_scope.er, "async_get", lambda _hass: registry
    )
    monkeypatch.setattr(
        dashboard_scope,
        "entity_sources",
        lambda _hass: {
            "sensor.choreops_helper": {"domain": "choreops"},
            "binary_sensor.choreops_helper": {"domain": "choreops"},
        },
    )
    filters = {
        "purpose": "purpose_dashboard_helper",
        "dashboard_lookup_key": "entry:member_one",
    }
    hass.states.async_set(
        "sensor.choreops_helper",
        "ready",
        {**filters, "core_sensors": {"chores_eid": "sensor.david_chores"}},
    )
    hass.states.async_set(
        "binary_sensor.choreops_helper",
        "ready",
        {**filters, "core_sensors": {"chores_eid": "sensor.airco_meter_power"}},
    )
    hass.states.async_set("sensor.david_chores", "ready", {})
    hass.states.async_set("sensor.airco_meter_power", "ready", {})

    entity_ids, complete = dashboard_scope.integration_scope_entity_ids(
        hass,
        "choreops",
        root_attribute_filters=filters,
        root_entity_domain="sensor",
    )

    assert complete is True
    assert entity_ids == {
        "sensor.choreops_helper",
        "sensor.david_chores",
    }

import hashlib

import pytest
import yaml

from custom_components.smart_device_manager.core.migration import (
    add_dashboard_migration_safety,
    build_yaml_migration_plan,
    select_yaml_migration_references,
)


def _device(source: str, target: str = "light.sdm_lamp", *, ignored: bool = False):
    return {
        "id": "logical-lamp",
        "name": "Lamp",
        "entity_id": target,
        "sources": [
            {
                "kind": "entity",
                "id": source,
                "ignored": ignored,
            }
        ],
    }


def _entity_hash(entity_id: str) -> str:
    return hashlib.sha256(entity_id.encode("utf-8")).hexdigest()


def _discovery(*spans, scan_status="complete"):
    return {
        "scan_status": scan_status,
        "source_spans": list(spans),
        "dynamic_fields": [],
        "template_fields": [],
        "errors": [],
    }


def _span(source="light.old_lamp", *, style=None, start=10, end=24):
    return {
        "entity_id": source,
        "path": "automations.yaml",
        "line": 4,
        "field": "automation[0].action[0].target.entity_id",
        "start_index": start,
        "end_index": end,
        "style": style,
        "tag": "tag:yaml.org,2002:str",
    }


def test_plans_plain_scalar_replacement_without_writing():
    plan = build_yaml_migration_plan(
        _discovery(_span()),
        [_device("light.old_lamp")],
    )

    assert plan["ready"] == 1
    assert plan["blocked"] == 0
    assert plan["items"][0]["replacement"] == "light.sdm_lamp"
    assert plan["writes_performed"] == 0
    assert plan["classification"] == (
        "preview_only_static_yaml_scalar_replacements_not_applied"
    )


def test_accepts_plain_scalar_style_from_libyaml():
    loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
    document = yaml.compose(
        "entity_id: light.old_lamp\n",
        Loader=loader,
    )
    plain_scalar_style = document.value[0][1].style

    plan = build_yaml_migration_plan(
        _discovery(_span(style=plain_scalar_style)),
        [_device("light.old_lamp")],
    )

    assert plain_scalar_style in (None, "")
    assert plan["ready"] == 1
    assert plan["blocked"] == 0
    assert plan["items"][0]["replacement"] == "light.sdm_lamp"


def test_preserves_single_and_double_quote_styles():
    single = build_yaml_migration_plan(
        _discovery(_span(style="'")),
        [_device("light.old_lamp")],
    )
    double = build_yaml_migration_plan(
        _discovery(_span(style='"')),
        [_device("light.old_lamp")],
    )

    assert single["items"][0]["replacement"] == "'light.sdm_lamp'"
    assert double["items"][0]["replacement"] == '"light.sdm_lamp"'


def test_blocks_multiple_logical_targets_for_one_source():
    plan = build_yaml_migration_plan(
        _discovery(_span()),
        [
            _device("light.old_lamp", "light.sdm_one"),
            {
                **_device("light.old_lamp", "light.sdm_two"),
                "id": "logical-two",
                "name": "Second lamp",
            },
        ],
    )

    assert plan["ready"] == 0
    assert plan["blocked"] == 1
    assert plan["items"][0]["reason"] == "ambiguous_logical_target"


def test_ignored_source_is_excluded():
    plan = build_yaml_migration_plan(
        _discovery(_span()),
        [_device("light.old_lamp", ignored=True)],
    )

    assert plan["total"] == 0
    assert plan["skipped_ignored"] == 1


def test_restoring_ignored_source_makes_it_migratable_again():
    device = _device("light.old_lamp", ignored=True)

    ignored_plan = build_yaml_migration_plan(
        _discovery(_span()),
        [device],
    )
    assert ignored_plan["total"] == 0
    assert ignored_plan["skipped_ignored"] == 1

    # Simuleer de omkeerbare actie uit de beheerinterface.
    device["sources"][0]["ignored"] = False
    restored_plan = build_yaml_migration_plan(
        _discovery(_span()),
        [device],
    )

    assert restored_plan["ready"] == 1
    assert restored_plan["blocked"] == 0
    assert restored_plan["skipped_ignored"] == 0
    assert restored_plan["items"][0]["target_entity_id"] == "light.sdm_lamp"


def test_ignoring_one_physical_device_keeps_other_sources_migratable():
    device = {
        "id": "logical-lamp",
        "name": "Lamp",
        "entity_id": "light.sdm_lamp",
        "sources": [
            {"kind": "entity", "id": "light.old_ignored", "ignored": True},
            {"kind": "entity", "id": "light.old_active", "ignored": False},
        ],
    }

    plan = build_yaml_migration_plan(
        _discovery(
            _span("light.old_ignored"),
            _span("light.old_active", start=40, end=54),
        ),
        [device],
    )

    assert plan["total"] == 1
    assert plan["skipped_ignored"] == 1
    assert plan["ready"] == 1
    assert plan["blocked"] == 0
    assert plan["items"][0]["entity_id"] == "light.old_active"
    assert plan["items"][0]["target_entity_id"] == "light.sdm_lamp"


def test_ignored_source_wins_over_conflicting_active_mapping():
    plan = build_yaml_migration_plan(
        _discovery(_span()),
        [
            _device("light.old_lamp", ignored=True),
            {
                **_device("light.old_lamp"),
                "id": "second-logical-device",
                "name": "Second lamp",
            },
        ],
    )

    assert plan["total"] == 0
    assert plan["ready"] == 0
    assert plan["skipped_ignored"] == 1


def test_incomplete_scan_keeps_verified_references_ready_but_plan_blocked():
    plan = build_yaml_migration_plan(
        _discovery(_span(), scan_status="partial"),
        [_device("light.old_lamp")],
    )

    assert plan["ready"] == 1
    assert plan["blocked"] == 0
    assert plan["status"] == "review_required"
    assert plan["scan_complete"] is False
    assert plan["items"][0]["status"] == "ready"


def test_duplicate_scalar_span_is_blocked_as_alias_or_overlap():
    plan = build_yaml_migration_plan(
        _discovery(_span(), _span()),
        [_device("light.old_lamp")],
    )

    assert plan["ready"] == 0
    assert plan["blocked"] == 2
    assert all(
        item["reason"] == "overlapping_or_aliased_scalar"
        for item in plan["items"]
    )


@pytest.mark.parametrize("style", ["|", ">"])
def test_block_scalar_styles_are_planned_for_execution(style):
    plan = build_yaml_migration_plan(
        _discovery(_span(style=style)),
        [_device("light.old_lamp")],
    )

    assert plan["ready"] == 1
    assert plan["blocked"] == 0
    assert plan["items"][0]["style"] == style
    assert plan["items"][0]["replacement"] == "light.sdm_lamp"


def test_dynamic_entity_reference_requires_manual_review_even_with_safe_static_candidate():
    discovery = _discovery(_span())
    discovery["dynamic_fields"] = [
        {
            "kind": "entity_reference",
            "path": "automations.yaml",
            "line": 8,
            "field": "automation[1].target.entity_id",
            "literal_entity_id_hashes": [_entity_hash("light.old_lamp")],
        }
    ]

    plan = build_yaml_migration_plan(
        discovery,
        [_device("light.old_lamp")],
    )

    assert plan["ready"] == 1
    assert plan["unresolved_dynamic_references"] == 1
    assert plan["status"] == "review_required"


def test_dynamic_yaml_references_can_be_skipped_individually_without_changing_them():
    discovery = _discovery(_span())
    discovery["dynamic_fields"] = [
        {
            "kind": "entity_reference",
            "path": "packages/chore_ops/choreops_bonustijd.yaml",
            "line": 187,
            "field": "script.claim.target.entity_id",
            "reason": "template_not_evaluated",
            "literal_entity_id_hashes": [_entity_hash("light.old_lamp")],
        },
        {
            "kind": "entity_reference",
            "path": "packages/chore_ops/choreops_bonustijd.yaml",
            "line": 192,
            "field": "script.claim.target.entity_id",
            "reason": "template_not_evaluated",
            "literal_entity_id_hashes": [_entity_hash("light.old_lamp")],
        },
    ]

    preview = build_yaml_migration_plan(
        discovery,
        [_device("light.old_lamp")],
    )
    assert preview["status"] == "review_required"
    assert preview["unresolved_dynamic_references"] == 2
    assert all(not item["skipped"] for item in preview["dynamic_references"])

    selected_ids = {preview["dynamic_references"][0]["item_id"]}
    reviewed = build_yaml_migration_plan(
        discovery,
        [_device("light.old_lamp")],
        skip_dynamic_reference_ids=selected_ids,
    )

    assert reviewed["status"] == "review_required"
    assert reviewed["unresolved_dynamic_references"] == 1
    assert len(reviewed["skipped_dynamic_references"]) == 1
    assert reviewed["dynamic_references"][0]["skipped"] is True
    assert reviewed["dynamic_references"][1]["skipped"] is False
    assert reviewed["ready"] == 1
    assert reviewed["writes_performed"] == 0


def test_all_selected_dynamic_yaml_references_allow_safe_static_plan():
    discovery = _discovery(_span())
    discovery["dynamic_fields"] = [
        {
            "kind": "entity_reference",
            "path": "packages/chore_ops/choreops_bonustijd.yaml",
            "line": 187,
            "field": "script.claim.target.entity_id",
            "reason": "template_not_evaluated",
            "literal_entity_id_hashes": [_entity_hash("light.old_lamp")],
        },
        {
            "kind": "group_member",
            "path": "packages/groups.yaml",
            "line": 20,
            "field": "group.all.entities[0]",
            "reason": "template_not_evaluated",
            "literal_entity_id_hashes": [_entity_hash("light.old_lamp")],
        },
    ]

    preview = build_yaml_migration_plan(discovery, [_device("light.old_lamp")])
    selected_ids = {item["item_id"] for item in preview["dynamic_references"]}
    reviewed = build_yaml_migration_plan(
        discovery,
        [_device("light.old_lamp")],
        skip_dynamic_reference_ids=selected_ids,
    )

    assert reviewed["status"] == "ready_for_review"
    assert reviewed["unresolved_dynamic_references"] == 0
    assert len(reviewed["skipped_dynamic_references"]) == 2
    assert reviewed["ready"] == 1
    assert reviewed["blocked"] == 0


def test_stale_or_fabricated_dynamic_skip_id_does_not_bypass_review():
    discovery = _discovery(_span())
    discovery["dynamic_fields"] = [{
        "kind": "entity_reference",
        "path": "packages/chore_ops/choreops_bonustijd.yaml",
        "line": 187,
        "field": "script.claim.target.entity_id",
        "reason": "template_not_evaluated",
    }]

    reviewed = build_yaml_migration_plan(
        discovery,
        [_device("light.old_lamp")],
        skip_dynamic_reference_ids={"not-a-current-reference"},
    )

    assert reviewed["status"] == "review_required"
    assert reviewed["unresolved_dynamic_references"] == 1
    assert reviewed["invalid_skip_dynamic_reference_ids"] == ["not-a-current-reference"]
    assert reviewed["skipped_dynamic_references"] == []


def test_unrelated_template_fields_warn_without_blocking_safe_static_candidate():
    discovery = _discovery(_span())
    discovery["template_fields"] = [
        {
            "path": "automations.yaml",
            "line": 12,
            "field": "automation[2].action[0].data.message",
            "reason": "template_not_evaluated",
        }
    ]

    plan = build_yaml_migration_plan(
        discovery,
        [_device("light.old_lamp")],
    )

    assert plan["ready"] == 1
    assert plan["unresolved_template_fields"] == 1
    assert plan["status"] == "ready_for_review"


@pytest.mark.parametrize(
    ("source", "target"),
    [
        ("cover.old_cover", "cover.sdm_cover"),
        ("sensor.old_sensor", "sensor.sdm_sensor"),
    ],
)
def test_per_device_plan_keeps_unlinked_dynamic_fields_global(source, target):
    discovery = _discovery(_span(source))
    # These six ChoreOps templates contain no provable reference to the
    # selected source. They remain in global discovery, not this device plan.
    discovery["dynamic_fields"] = [
        {
            "kind": "entity_reference",
            "path": "packages/chore_ops/choreops_bonustijd.yaml",
            "line": line,
            "field": f"script.choreops.sequence[{index}].target.entity_id",
            "reason": "template_not_evaluated",
        }
        for index, line in enumerate((187, 192, 250, 259, 268, 272))
    ]
    discovery["template_fields"] = [
        {
            "path": "packages/example.yaml",
            "line": line,
            "field": f"script.example.sequence[{index}].data.message",
            "reason": "template_not_evaluated",
        }
        for index, line in enumerate(range(10, 125))
    ]

    plan = build_yaml_migration_plan(
        discovery,
        [_device(source, target)],
        logical_device_id="logical-lamp",
    )

    assert plan["ready"] == 1
    assert plan["blocked"] == 0
    assert plan["unresolved_dynamic_references"] == 0
    assert plan["dynamic_references"] == []
    assert plan["unscoped_dynamic_reference_count"] == 0
    assert plan["unresolved_template_fields"] == 0
    assert plan["unscoped_template_field_count"] == 115
    assert plan["status"] == "ready_for_review"
    # The scanner's global inventory is untouched: all six fields remain visible.
    assert len(discovery["dynamic_fields"]) == 6


def test_dynamic_reference_with_selected_source_literal_still_requires_review():
    discovery = _discovery(_span())
    discovery["dynamic_fields"] = [{
        "kind": "entity_reference",
        "path": "automations.yaml",
        "line": 18,
        "field": "automation[2].action[0].target.entity_id",
        "reason": "template_not_evaluated",
        "literal_entity_id_hashes": [_entity_hash("light.old_lamp")],
    }]

    plan = build_yaml_migration_plan(
        discovery,
        [_device("light.old_lamp")],
        logical_device_id="logical-lamp",
    )

    assert plan["unresolved_dynamic_references"] == 1
    assert plan["unscoped_dynamic_reference_count"] == 0
    assert plan["status"] == "review_required"


def test_custom_tagged_scalar_is_not_planned_for_replacement():
    span = _span()
    span["tag"] = "!secret"
    plan = build_yaml_migration_plan(
        _discovery(span),
        [_device("light.old_lamp")],
    )

    assert plan["ready"] == 0
    assert plan["blocked"] == 1
    assert plan["items"][0]["reason"] == "unsupported_yaml_tag"


def test_empty_complete_scan_reports_nothing_to_migrate():
    plan = build_yaml_migration_plan(_discovery(), [_device("light.old_lamp")])

    assert plan["status"] == "nothing_to_migrate"
    assert plan["total"] == 0
    assert plan["writes_performed"] == 0



def test_template_reference_is_not_double_counted_as_dynamic():
    discovery = _discovery(_span())
    template = {
        "path": "automations.yaml",
        "line": 12,
        "field": "automation[2].action[0].data.message",
        "reason": "template_not_evaluated",
    }
    discovery["template_fields"] = [template]
    discovery["dynamic_fields"] = [
        {
            **template,
            "kind": "entity_reference",
        }
    ]

    plan = build_yaml_migration_plan(
        discovery,
        [_device("light.old_lamp")],
    )

    assert plan["unresolved_dynamic_references"] == 1
    assert plan["unresolved_template_fields"] == 0
    assert plan["status"] == "review_required"



def test_per_device_plan_only_includes_selected_device_sources():
    discovery = _discovery(
        _span("light.old_lamp", start=10, end=24),
        _span("light.old_second", start=40, end=56),
    )
    second = {
        **_device("light.old_second", "light.sdm_second"),
        "id": "logical-second",
        "name": "Second lamp",
    }

    plan = build_yaml_migration_plan(
        discovery,
        [_device("light.old_lamp"), second],
        logical_device_id="logical-lamp",
    )

    assert plan["logical_device_id"] == "logical-lamp"
    assert plan["logical_device_name"] == "Lamp"
    assert plan["ready"] == 1
    assert [item["entity_id"] for item in plan["items"]] == ["light.old_lamp"]
    assert plan["items"][0]["target_entity_id"] == "light.sdm_lamp"
    assert plan["items"][0]["item_id"]


def test_per_device_plan_still_blocks_shared_ambiguous_source():
    second = {
        **_device("light.old_lamp", "light.sdm_second"),
        "id": "logical-second",
        "name": "Second lamp",
    }

    plan = build_yaml_migration_plan(
        _discovery(_span()),
        [_device("light.old_lamp"), second],
        logical_device_id="logical-lamp",
    )

    assert plan["ready"] == 0
    assert plan["blocked"] == 1
    assert plan["items"][0]["reason"] == "ambiguous_logical_target"


def test_per_device_plan_rejects_unknown_logical_device():
    import pytest

    with pytest.raises(ValueError, match="logical_device_not_found"):
        build_yaml_migration_plan(
            _discovery(_span()),
            [_device("light.old_lamp")],
            logical_device_id="missing-device",
        )



def test_bulk_plan_items_keep_their_logical_device_identity():
    second = {
        **_device("light.old_second", "light.sdm_second"),
        "id": "logical-second",
        "name": "Second lamp",
    }
    plan = build_yaml_migration_plan(
        _discovery(_span("light.old_lamp"), _span("light.old_second", start=40, end=56)),
        [_device("light.old_lamp"), second],
    )

    assert plan["ready"] == 2
    assert {item["logical_device_id"] for item in plan["items"]} == {
        "logical-lamp", "logical-second"
    }



def test_plan_exposes_dynamic_reference_locations_without_template_contents():
    discovery = _discovery(_span())
    discovery["dynamic_fields"] = [
        {
            "path": "automations.yaml",
            "line": 25,
            "field": "automation[3].action[0].target.entity_id",
            "reason": "template_not_evaluated",
            "kind": "entity_reference",
            "literal_entity_id_hashes": [_entity_hash("light.old_lamp")],
        },
        {
            "path": "configuration.yaml",
            "line": 12,
            "field": "group.rolluiken.entities[0]",
            "reason": "blueprint_input_not_evaluated",
            "kind": "group_member",
        },
        {
            "path": "automations.yaml",
            "line": 30,
            "field": "automation[4].trigger[0].device_id",
            "reason": "template_not_evaluated",
            "kind": "device_reference",
        },
    ]

    plan = build_yaml_migration_plan(
        discovery,
        [_device("light.old_lamp")],
        logical_device_id="logical-lamp",
    )

    assert plan["unresolved_dynamic_references"] == 1
    # The group member is not attributable to this physical device and
    # therefore remains global scan uncertainty, not a per-device warning.
    assert plan["unscoped_dynamic_reference_count"] == 0
    assert plan["dynamic_references"] == [
        {
            "item_id": plan["dynamic_references"][0]["item_id"],
            "path": "automations.yaml",
            "line": 25,
            "field": "automation[3].action[0].target.entity_id",
            "kind": "entity_reference",
            "reason": "template_not_evaluated",
            "skipped": False,
        },
    ]


def test_dashboard_candidate_blocks_migration_until_safe_writer_exists():
    devices = [_device("light.old_lamp")]
    plan = build_yaml_migration_plan(_discovery(_span()), devices)
    inventory = {
        "scan_status": "complete",
        "references": [
            {"entity_id": "light.old_lamp", "dashboard_title": "Home",
             "view_title": "Keuken", "location": "cards[0].entity"},
            {"entity_id": "light.sdm_lamp", "dashboard_title": "Home",
             "view_title": "Keuken", "location": "cards[1].entity"},
        ],
    }
    guarded = add_dashboard_migration_safety(plan, inventory, devices)
    assert guarded["status"] == "review_required"
    assert guarded["ready"] == 1
    assert guarded["dashboard_blocked"] == 1
    assert guarded["blocked"] == 1
    assert guarded["dashboard_references"][0]["reason"] == (
        "dashboard_migration_not_supported"
    )


def test_incomplete_dashboard_scan_blocks_even_without_matching_candidate():
    devices = [_device("light.old_lamp")]
    plan = build_yaml_migration_plan(_discovery(_span()), devices)
    guarded = add_dashboard_migration_safety(
        plan, {"scan_status": "partial", "references": []}, devices
    )
    assert guarded["status"] == "review_required"
    assert guarded["dashboard_blocked"] == 1
    assert guarded["dashboard_blockers"][0]["reason"] == (
        "dashboard_scan_incomplete"
    )


def test_incomplete_dashboard_scan_exposes_skipped_dashboard_details():
    devices = [_device("light.old_lamp")]
    plan = build_yaml_migration_plan(_discovery(_span()), devices)
    skipped = {
        "url_path": "weergave",
        "title": "Weergave",
        "mode": "storage",
        "reason": "structure_too_deep",
    }

    guarded = add_dashboard_migration_safety(
        plan,
        {"scan_status": "partial", "references": [], "skipped": [skipped]},
        devices,
    )

    assert guarded["dashboard_scan_issues"] == [{
        **skipped,
        "scan_reason": "structure_too_deep",
        "reason": "dashboard_scan_incomplete",
        "status": "blocked",
    }]
    assert guarded["dashboard_blockers"][-1]["title"] == "Weergave"
    assert guarded["status"] == "review_required"


def test_dashboard_safety_is_scoped_to_selected_logical_device():
    second = _device("light.other_lamp", "light.sdm_other")
    second["id"] = "logical-second"
    devices = [_device("light.old_lamp"), second]
    plan = build_yaml_migration_plan(
        _discovery(_span()), devices, logical_device_id="logical-lamp"
    )
    guarded = add_dashboard_migration_safety(
        plan,
        {
            "scan_status": "complete",
            "references": [{"entity_id": "light.other_lamp", "dashboard_title": "Other"}],
            "dynamic_references": [{
                "dashboard_title": "Other",
                "entity_ids": ["light.other_lamp"],
                "location": "cards[0].content",
            }],
        },
        devices,
        logical_device_id="logical-lamp",
    )
    assert guarded["dashboard_blocked"] == 0
    assert guarded["dashboard_dynamic_references"] == []
    assert guarded["status"] == "ready_for_review"


def test_legacy_device_id_references_are_never_automatic_migration_candidates():
    discovery = _discovery()
    discovery["device_references"] = [{
        "device_id": "12345678-1234-5678-1234-567812345678",
        "path": "automations.yaml",
        "line": 4,
        "field": "automation[0].trigger[0].device_id",
        "kind": "device_reference",
    }]

    plan = build_yaml_migration_plan(
        discovery,
        [_device("light.old_lamp")],
    )

    assert plan["total"] == 0
    assert plan["ready"] == 0
    assert plan["blocked"] == 0
    assert plan["items"] == []


def test_manual_attention_inventory_never_changes_migration_progress():
    """Legacy device IDs and unlinked Zigbee refs are not entity migrations."""
    discovery = _discovery()
    discovery["device_references"] = [{
        "device_id": "12345678-1234-5678-1234-567812345678",
        "path": "automations.yaml",
        "line": 4,
        "field": "automation[0].trigger[0].device_id",
        "kind": "device_reference",
    }]
    discovery["zigbee_entity_references"] = [{
        "entity_id": "light.physical_unlinked",
        "path": "scripts.yaml",
        "line": 9,
        "field": "sequence[0].target.entity_id",
        "sdm_link_status": "zigbee_device_not_linked",
    }]

    plan = build_yaml_migration_plan(discovery, [_device("light.old_lamp")])

    assert plan["total"] == 0
    assert plan["ready"] == 0
    assert plan["blocked"] == 0
    assert plan["items"] == []


def test_partial_migration_keeps_other_devices_in_same_automation_visible():
    """A fresh per-device scan must still find the second physical reference."""
    first = _device(
        "cover.rolluik_synthetic_device_1",
        "cover.sdm_rolluik_synthetic_device_1",
    )
    second = {
        **_device("cover.rolluik_synthetic_device_2", "cover.sdm_rolluik_synthetic_device_2"),
        "id": "logical-synthetic_device-2",
        "name": "Test Cover 2",
    }
    devices = [first, second]
    initial_discovery = _discovery(
        {
            **_span("cover.rolluik_synthetic_device_1", start=20, end=43),
            "field": "automation[0].entity_id[0]",
            "line": 4,
        },
        {
            **_span("cover.rolluik_synthetic_device_2", start=48, end=71),
            "field": "automation[0].entity_id[1]",
            "line": 5,
        },
    )

    first_plan = build_yaml_migration_plan(
        initial_discovery,
        devices,
        logical_device_id="logical-lamp",
    )
    assert first_plan["ready"] == 1
    assert [item["entity_id"] for item in first_plan["items"]] == [
        "cover.rolluik_synthetic_device_1"
    ]

    # After the first transaction, a fresh YAML scan sees the new SDM entity
    # and the still-unmigrated second physical entity in the same automation.
    refreshed_discovery = _discovery(
        {
            **_span("cover.sdm_rolluik_synthetic_device_1", start=20, end=47),
            "field": "automation[0].entity_id[0]",
            "line": 4,
        },
        {
            **_span("cover.rolluik_synthetic_device_2", start=52, end=75),
            "field": "automation[0].entity_id[1]",
            "line": 5,
        },
    )

    first_after_refresh = build_yaml_migration_plan(
        refreshed_discovery,
        devices,
        logical_device_id="logical-lamp",
    )
    second_after_refresh = build_yaml_migration_plan(
        refreshed_discovery,
        devices,
        logical_device_id="logical-synthetic_device-2",
    )

    assert first_after_refresh["status"] == "nothing_to_migrate"
    assert first_after_refresh["ready"] == 0
    assert second_after_refresh["status"] == "ready_for_review"
    assert second_after_refresh["ready"] == 1
    assert second_after_refresh["items"][0]["entity_id"] == "cover.rolluik_synthetic_device_2"
    assert second_after_refresh["items"][0]["target_entity_id"] == "cover.sdm_rolluik_synthetic_device_2"





def test_partial_partition_ignores_only_its_original_source_mapping():
    original = _device("light.old_lamp", "light.sdm_original")
    child = {
        **_device("light.old_lamp", "light.sdm_partial"),
        "id": "partial-child-capability",
        "name": "Lamp (gedeeltelijke migratie)",
    }

    plan = build_yaml_migration_plan(
        _discovery(_span()),
        [original, child],
        logical_device_ids={"partial-child-capability"},
        ignore_logical_device_ids={"logical-lamp"},
    )

    assert plan["ready"] == 1
    assert plan["blocked"] == 0
    assert plan["items"][0]["target_entity_id"] == "light.sdm_partial"


def test_partial_partition_does_not_ignore_unrelated_ambiguous_source_mapping():
    original = _device("light.old_lamp", "light.sdm_original")
    child = {
        **_device("light.old_lamp", "light.sdm_partial"),
        "id": "partial-child-capability",
    }
    unrelated = {
        **_device("light.old_lamp", "light.sdm_other"),
        "id": "unrelated-device",
    }

    plan = build_yaml_migration_plan(
        _discovery(_span()),
        [original, child, unrelated],
        logical_device_ids={"partial-child-capability"},
        ignore_logical_device_ids={"logical-lamp"},
    )

    assert plan["ready"] == 0
    assert plan["blocked"] == 1
    assert plan["items"][0]["reason"] == "ambiguous_logical_target"


def test_explicit_partial_selection_allows_incomplete_scan_but_default_does_not():
    plan = build_yaml_migration_plan(
        _discovery(_span(), scan_status="partial"),
        [_device("light.old_lamp")],
    )

    with pytest.raises(
        ValueError, match="migration_reference_selection_global_blocker"
    ):
        select_yaml_migration_references(plan, [plan["items"][0]["item_id"]])

    selected = select_yaml_migration_references(
        plan,
        [plan["items"][0]["item_id"]],
        allow_incomplete_scan=True,
    )

    assert selected["yaml_selected"] == 1
    assert selected["ready"] == 1
    assert selected["scan_complete"] is False


def test_isolated_source_migration_defaults_to_all_safe_refs_on_incomplete_scan():
    plan = build_yaml_migration_plan(
        _discovery(_span(), scan_status="partial"),
        [_device("light.old_lamp")],
    )

    selected = select_yaml_migration_references(
        plan, allow_incomplete_scan=True
    )

    assert selected["yaml_selected"] == 1
    assert selected["yaml_selected_reference_ids"] == [
        plan["items"][0]["item_id"]
    ]
    assert selected["yaml_skipped_references"] == []
    assert selected["scan_complete"] is False


def test_yaml_reference_selection_changes_only_selected_duplicate_occurrence():
    discovery = _discovery(
        _span("light.old_lamp", start=10, end=24),
        {
            **_span("light.old_lamp", start=40, end=54),
            "field": "automation[1].action[0].target.entity_id",
            "line": 20,
        },
    )
    plan = build_yaml_migration_plan(
        discovery, [_device("light.old_lamp")], logical_device_id="logical-lamp"
    )
    assert plan["ready"] == 2
    assert plan["items"][0]["item_id"] != plan["items"][1]["item_id"]

    selected = select_yaml_migration_references(
        plan, [plan["items"][0]["item_id"]]
    )

    assert selected["ready"] == 1
    assert selected["yaml_ready"] == 2
    assert selected["yaml_selected"] == 1
    assert [item["item_id"] for item in selected["items"]] == [
        plan["items"][0]["item_id"]
    ]
    assert [item["item_id"] for item in selected["yaml_skipped_references"]] == [
        plan["items"][1]["item_id"]
    ]
    assert plan["items"] == selected["items"] + selected["yaml_skipped_references"]


def test_yaml_reference_selection_defaults_to_all_safe_items():
    plan = build_yaml_migration_plan(
        _discovery(_span()), [_device("light.old_lamp")]
    )

    selected = select_yaml_migration_references(plan)

    assert selected["yaml_selected"] == 1
    assert selected["yaml_skipped_references"] == []
    assert selected["items"] == plan["items"]


@pytest.mark.parametrize(
    ("selection", "error"),
    [
        (["unknown-reference"], "migration_reference_selection_stale"),
        (["same", "same"], "migration_reference_selection_duplicate"),
    ],
)
def test_yaml_reference_selection_rejects_stale_or_duplicate_ids(selection, error):
    plan = build_yaml_migration_plan(
        _discovery(_span()), [_device("light.old_lamp")]
    )
    if selection == ["same", "same"]:
        selection = [plan["items"][0]["item_id"]] * 2

    with pytest.raises(ValueError, match=error):
        select_yaml_migration_references(plan, selection)


def test_yaml_reference_selection_cannot_skip_incomplete_scan_or_dynamic_blocker():
    discovery = _discovery(_span(), scan_status="partial")
    plan = build_yaml_migration_plan(
        discovery, [_device("light.old_lamp")]
    )

    with pytest.raises(
        ValueError, match="migration_reference_selection_global_blocker"
    ):
        select_yaml_migration_references(plan, [])


def test_yaml_reference_selection_cannot_select_blocked_item():
    span = _span()
    span["tag"] = "!secret"
    plan = build_yaml_migration_plan(
        _discovery(span), [_device("light.old_lamp")]
    )

    with pytest.raises(
        ValueError, match="migration_reference_selection_not_safe"
    ):
        select_yaml_migration_references(
            plan, [plan["items"][0]["item_id"]]
        )

"""Regression tests for precise rollback dependency detection."""

from custom_components.smart_device_manager.overview import (
    _recovery_transactions_for_overview,
)


class _RecoveryStorage:
    def __init__(self, transactions):
        self._transactions = transactions

    def list_recovery_transactions(self):
        return [dict(item) for item in self._transactions]


def _reference(reference_type, source_id, target_id):
    return {
        "reference_type": reference_type,
        "source_id": source_id,
        "target_id": target_id,
    }


def _transaction(
    transaction_id,
    created_at,
    logical_name,
    *,
    references=None,
    mappings=None,
    items=None,
):
    metadata = {"logical_device_name": logical_name}
    if references is not None:
        metadata["rollback_reference_keys"] = references
    return {
        "id": transaction_id,
        "created_at": created_at,
        "status": "verified",
        "scope": ["automations.yaml"],
        "mappings": mappings or [],
        "items": items or [],
        "metadata": metadata,
    }


def test_different_device_id_references_in_same_yaml_file_are_independent():
    newer = _transaction(
        "newer",
        "2026-12-18T07:07:51+00:00",
        "Alarm gang beneden",
        references=[_reference("device_id", "physical-device-a", "sdm-device-a")],
    )
    older = _transaction(
        "older",
        "2026-12-17T22:38:35+00:00",
        "voordeur",
        references=[_reference("device_id", "physical-device-b", "sdm-device-b")],
    )

    result = _recovery_transactions_for_overview(
        _RecoveryStorage([newer, older])
    )

    assert result[0]["rollback_blocked_by_later"] is False
    assert result[1]["rollback_blocked_by_later"] is False
    assert result[1]["rollback_blocked_by"] == []


def test_same_typed_reference_still_requires_reverse_rollback_order():
    reference = _reference("device_id", "physical-device", "sdm-device")
    newer = _transaction(
        "newer",
        "2026-12-18T07:07:51+00:00",
        "Nieuwere migratie",
        references=[reference],
    )
    older = _transaction(
        "older",
        "2026-12-17T22:38:35+00:00",
        "Oudere migratie",
        references=[reference],
    )

    result = _recovery_transactions_for_overview(
        _RecoveryStorage([newer, older])
    )

    assert result[1]["rollback_blocked_by_later"] is True
    assert result[1]["rollback_blocked_by"] == ["Nieuwere migratie"]


def test_same_source_with_a_different_target_still_requires_reverse_order():
    newer = _transaction(
        "newer",
        "2026-12-18T07:07:51+00:00",
        "Nieuwere migratie",
        references=[_reference("device_id", "physical-device", "sdm-device-new")],
    )
    older = _transaction(
        "older",
        "2026-12-17T22:38:35+00:00",
        "Oudere migratie",
        references=[_reference("device_id", "physical-device", "sdm-device-old")],
    )

    result = _recovery_transactions_for_overview(
        _RecoveryStorage([newer, older])
    )

    assert result[1]["rollback_blocked_by_later"] is True


def test_identical_ids_with_different_reference_types_are_independent():
    newer = _transaction(
        "newer",
        "2026-12-18T07:07:51+00:00",
        "Device-ID migratie",
        references=[_reference("device_id", "same-id", "same-target")],
    )
    older = _transaction(
        "older",
        "2026-12-17T22:38:35+00:00",
        "Entity-ID migratie",
        references=[_reference("entity_id", "same-id", "same-target")],
    )

    result = _recovery_transactions_for_overview(
        _RecoveryStorage([newer, older])
    )

    assert result[1]["rollback_blocked_by_later"] is False


def test_new_transactions_with_no_reference_overlap_do_not_block_by_file():
    newer = _transaction(
        "newer",
        "2026-12-18T07:07:51+00:00",
        "Metadata migratie",
        references=[],
    )
    older = _transaction(
        "older",
        "2026-12-17T22:38:35+00:00",
        "Andere metadata migratie",
        references=[],
    )

    result = _recovery_transactions_for_overview(
        _RecoveryStorage([newer, older])
    )

    assert result[1]["rollback_blocked_by_later"] is False


def test_malformed_reference_metadata_uses_conservative_fallback():
    newer = _transaction(
        "newer",
        "2026-12-18T07:07:51+00:00",
        "Beschadigde metadata",
        references=[{"reference_type": "device_id", "source_id": "missing-target"}],
    )
    older = _transaction(
        "older",
        "2026-12-17T22:38:35+00:00",
        "Andere migratie",
        references=[],
    )

    result = _recovery_transactions_for_overview(
        _RecoveryStorage([newer, older])
    )

    assert result[1]["rollback_blocked_by_later"] is True


def test_legacy_manifest_allows_independent_device_references_in_same_yaml_file():
    newer = _transaction(
        "newer",
        "2026-12-18T07:07:51+00:00",
        "Alarm gang beneden",
        items=[{
            "path": "automations.yaml",
            "kind": "yaml_file",
            "rollback_references": [{
                "reference_type": "device_id",
                "entity_id": "physical-device-a",
                "target_entity_id": "sdm-device-a",
            }],
        }],
    )
    older = _transaction(
        "older",
        "2026-12-17T22:38:35+00:00",
        "voordeur",
        items=[{
            "path": "automations.yaml",
            "kind": "yaml_file",
            "rollback_references": [{
                "reference_type": "device_id",
                "entity_id": "physical-device-b",
                "target_entity_id": "sdm-device-b",
            }],
        }],
    )

    result = _recovery_transactions_for_overview(
        _RecoveryStorage([newer, older])
    )

    assert result[1]["rollback_blocked_by_later"] is False


def test_legacy_manifest_keeps_real_device_reference_dependency():
    newer = _transaction(
        "newer",
        "2026-12-18T07:07:51+00:00",
        "Nieuwere migratie",
        items=[{
            "path": "automations.yaml",
            "kind": "yaml_file",
            "rollback_references": [{
                "reference_type": "device_id",
                "entity_id": "physical-device",
                "target_entity_id": "sdm-device-new",
            }],
        }],
    )
    older = _transaction(
        "older",
        "2026-12-17T22:38:35+00:00",
        "Oudere migratie",
        items=[{
            "path": "automations.yaml",
            "kind": "yaml_file",
            "rollback_references": [{
                "reference_type": "device_id",
                "entity_id": "physical-device",
                "target_entity_id": "sdm-device-old",
            }],
        }],
    )

    result = _recovery_transactions_for_overview(
        _RecoveryStorage([newer, older])
    )

    assert result[1]["rollback_blocked_by_later"] is True


def test_legacy_manifest_with_missing_reference_data_keeps_safe_fallback():
    newer = _transaction(
        "newer",
        "2026-12-18T07:07:51+00:00",
        "Onvolledig manifest",
        items=[{"path": "automations.yaml", "kind": "yaml_file"}],
    )
    older = _transaction(
        "older",
        "2026-12-17T22:38:35+00:00",
        "Andere migratie",
        items=[{"path": "automations.yaml", "kind": "yaml_file"}],
    )

    result = _recovery_transactions_for_overview(
        _RecoveryStorage([newer, older])
    )

    assert result[1]["rollback_blocked_by_later"] is True


def test_legacy_transactions_without_reference_metadata_keep_safe_fallback():
    newer = _transaction(
        "newer",
        "2026-12-18T07:07:51+00:00",
        "Oudere SDM-versie",
    )
    older = _transaction(
        "older",
        "2026-12-17T22:38:35+00:00",
        "Legacy migratie",
    )

    result = _recovery_transactions_for_overview(
        _RecoveryStorage([newer, older])
    )

    assert result[1]["rollback_blocked_by_later"] is True

"""Recovery transaction storage mixin for Smart Device Manager."""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

RECOVERY_SCHEMA_VERSION = 1
_LOGGER = logging.getLogger(__name__)
# Keep explicitly retained recovery backup artifacts for 7 days after a verified rollback.
# The rollback audit record itself is retained until explicit user deletion.
RECOVERY_RETENTION_DAYS = 7


def _is_fully_verified_rollback(verification: Any) -> bool:
    """Return true only when every rollback component is explicitly complete."""
    if (
        not isinstance(verification, dict)
        or verification.get("success") is not True
    ):
        return False
    failed_files = verification.get("failed_files")
    if isinstance(failed_files, list) and failed_files:
        return False
    for collection_name in (
        "file_results",
        "component_results",
        "group_results",
        "dashboard_runtime_results",
        "automation_runtime_results",
    ):
        results = verification.get(collection_name)
        if not isinstance(results, list):
            continue
        if any(
            isinstance(item, dict)
            and item.get("status") in {"failed", "partial", "pending", "not_run"}
            for item in results
        ):
            return False

    # Older SDM builds could persist partial=True during progress journaling
    # and then leave that marker behind after all components had succeeded.
    # Reconcile that legacy marker only when the final, per-component journal
    # explicitly accounts for every component and every outcome is terminal.
    if verification.get("partial") is True:
        components = verification.get("component_results")
        if not isinstance(components, list) or not components:
            return False
        if any(
            not isinstance(item, dict)
            or item.get("status") not in {"restored", "skipped", "unchanged"}
            for item in components
        ):
            return False
    return True


def _is_terminal_rollback(transaction: Any) -> bool:
    """Return true when a rollback is durably complete and cannot be retried.

    Recovery artifacts are deleted only by the guarded cleanup operation, which
    requires a rolled_back transaction with full verification. That durable
    marker remains authoritative even though cleanup empties backup_ids while
    the historical manifest still references the deleted backup IDs.
    """
    if not isinstance(transaction, dict) or transaction.get("status") != "rolled_back":
        return False
    metadata = transaction.get("metadata")
    if isinstance(metadata, dict) and metadata.get("recovery_artifacts_deleted") is True:
        return True
    return _is_fully_verified_rollback(transaction.get("rollback_verification"))


TRANSACTION_STATUSES = {
    "preparing",
    "backed_up",
    "applying",
    "verified",
    "rollback_pending",
    "rolled_back",
    "failed",
}
TRANSACTION_TRANSITIONS = {
    "preparing": {"backed_up", "failed"},
    "backed_up": {"applying", "rollback_pending", "failed"},
    "applying": {"verified", "rollback_pending", "failed"},
    "verified": {"rollback_pending"},
    "rollback_pending": {"rolled_back", "failed"},
    # Legacy records may have been marked rolled_back despite a partial result.
    # They may re-enter rollback_pending, but a fully verified rollback is immutable.
    "rolled_back": {"rollback_pending"},
    "failed": {"rollback_pending"},
}


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _json_copy(payload: Any) -> Any:
    """Normaliseer payload naar strikt JSON en verbreek alle gedeelde referenties."""

    def _validate_object_keys(value: Any) -> None:
        if isinstance(value, dict):
            if any(not isinstance(key, str) for key in value):
                raise ValueError("JSON-objecten moeten tekstuele sleutels hebben")
            for nested in value.values():
                _validate_object_keys(nested)
        elif isinstance(value, (list, tuple)):
            for nested in value:
                _validate_object_keys(nested)

    try:
        _validate_object_keys(payload)
        encoded = json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
        return json.loads(encoded)
    except (TypeError, ValueError, RecursionError) as err:
        raise ValueError(
            "Back-upinhoud moet strikt JSON-compatibel zijn"
        ) from err


def _payload_checksum(payload: Any) -> str:
    """Maak een stabiele checksum van JSON-compatibele back-upinhoud."""
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class RecoveryStorageMixin:
    """Recovery transaction operations backed by the parent storage object."""

    async def async_prune_recovery_history(self) -> int:
        """Verwijder alleen herstelback-ups van oude, volledig geverifieerde rollbacks.

        De rollbacktransactie blijft als auditregistratie behouden. Actieve,
        gedeeltelijke, mislukte en niet-geverifieerde transacties worden nooit
        automatisch opgeschoond.
        """
        from datetime import timedelta

        cutoff = datetime.now(UTC) - timedelta(days=RECOVERY_RETENTION_DAYS)
        async with self._lock:
            updated = copy.deepcopy(self.data)
            recovery = updated.get("migration_recovery", {})
            transactions = recovery.get("transactions", {})
            backups = recovery.get("backups", {})
            if not isinstance(transactions, dict) or not isinstance(backups, dict):
                return 0

            changed = 0
            for transaction_id, transaction in transactions.items():
                if not isinstance(transaction, dict):
                    continue
                if (
                    transaction.get("id") != transaction_id
                    or transaction.get("status") != "rolled_back"
                    or not _is_fully_verified_rollback(
                        transaction.get("rollback_verification")
                    )
                ):
                    continue
                created_at = transaction.get("updated_at") or transaction.get("created_at")
                if not isinstance(created_at, str):
                    continue
                try:
                    timestamp = datetime.fromisoformat(created_at)
                except ValueError:
                    continue
                if timestamp.tzinfo is None:
                    continue

                metadata = transaction.get("metadata")
                if not isinstance(metadata, dict):
                    metadata = {}
                # Retry failed immediate cleanup on startup. Otherwise retain
                # artifacts for 7 days after rollback; legacy transactions
                # without a choice use the safe "keep" default.
                keep_choice = metadata.get("keep_recovery_files", True)
                if keep_choice is not False and timestamp >= cutoff:
                    continue

                backup_id_values = transaction.get("backup_ids", [])
                if not isinstance(backup_id_values, list):
                    continue
                owned_backup_ids = {
                    backup_id
                    for backup_id in backup_id_values
                    if isinstance(backup_id, str)
                    and backup_id
                    and isinstance(backups.get(backup_id), dict)
                    and backups[backup_id].get("transaction_id") == transaction_id
                }
                if not owned_backup_ids:
                    continue

                for backup_id in owned_backup_ids:
                    backups.pop(backup_id, None)

                transaction["backup_ids"] = [
                    backup_id
                    for backup_id in transaction.get("backup_ids", [])
                    if backup_id not in owned_backup_ids
                ]
                updated_metadata = copy.deepcopy(metadata)
                updated_metadata["recovery_artifacts_deleted"] = True
                updated_metadata["recovery_artifacts_pruned_at"] = _utc_now()
                transaction["metadata"] = updated_metadata
                transaction["updated_at"] = _utc_now()
                changed += 1

            if not changed:
                return 0

            await self._async_save_and_verify(updated)
            self.data = updated
            return changed

    def _recovery(self) -> dict[str, Any]:
        """Geef de herstelopslag terug en herstel ontbrekende secties."""
        recovery = self.data.setdefault("migration_recovery", {})
        recovery.setdefault("schema_version", RECOVERY_SCHEMA_VERSION)
        recovery.setdefault("transactions", {})
        recovery.setdefault("backups", {})
        return recovery

    def _transaction_backups_valid(self, transaction: dict[str, Any]) -> bool:
        """Controleer of alle gekoppelde back-ups bestaan en intact zijn."""
        backup_ids = transaction.get("backup_ids")
        if (
            not isinstance(backup_ids, list)
            or not backup_ids
            or any(not isinstance(backup_id, str) or not backup_id for backup_id in backup_ids)
            or len(set(backup_ids)) != len(backup_ids)
        ):
            return False

        recovery = self._recovery()
        transactions = recovery.get("transactions")
        transaction_id = transaction.get("id")
        if (
            not isinstance(transaction_id, str)
            or not transaction_id
            or not isinstance(transactions, dict)
            or transactions.get(transaction_id) is not transaction
        ):
            return False

        backups = recovery.get("backups")
        if not isinstance(backups, dict):
            return False
        for backup_id in backup_ids:
            backup = backups.get(backup_id)
            if not isinstance(backup, dict):
                return False
            if backup.get("id") != backup_id:
                return False
            if backup.get("transaction_id") != transaction_id:
                return False
            if "payload" not in backup or not backup.get("sha256"):
                return False
            try:
                if _payload_checksum(backup["payload"]) != backup["sha256"]:
                    return False
            except (TypeError, ValueError, RecursionError):
                return False
        return True

    def _transaction_items_valid(
        self, transaction: dict[str, Any], items: Any
    ) -> bool:
        """Controleer of elke back-up exact één herstelbaar bestand beschrijft."""
        backup_ids = transaction.get("backup_ids")
        if (
            not isinstance(items, list)
            or not items
            or not isinstance(backup_ids, list)
            or len(items) != len(backup_ids)
        ):
            return False
        seen_paths: set[str] = set()
        seen_backups: set[str] = set()
        for item in items:
            if not isinstance(item, dict):
                return False
            path = item.get("path")
            backup_id = item.get("backup_id")
            original_hash = item.get("original_sha256")
            migrated_hash = item.get("migrated_sha256")
            mode = item.get("mode")
            if (
                not isinstance(path, str)
                or not path
                or path in seen_paths
                or not isinstance(backup_id, str)
                or backup_id not in backup_ids
                or backup_id in seen_backups
                or not isinstance(original_hash, str)
                or len(original_hash) != 64
                or not isinstance(migrated_hash, str)
                or len(migrated_hash) != 64
                or not isinstance(mode, int)
                or isinstance(mode, bool)
                or mode < 0
                or mode > 0o777
            ):
                return False
            try:
                int(original_hash, 16)
                int(migrated_hash, 16)
            except ValueError:
                return False
            seen_paths.add(path)
            seen_backups.add(backup_id)
        return seen_backups == set(backup_ids)

    async def _async_persist_change(
        self, callback: Callable[[], Any], *, operation: str = "storage_mutation"
    ) -> Any:
        """Voer een wijziging atomair uit en meet lock- en opslagwachttijd."""
        total_started = time.perf_counter()
        lock_started = total_started
        _LOGGER.info("SDM storage mutation waiting for lock: %s", operation)
        async with self._lock:
            lock_acquired = time.perf_counter()
            _LOGGER.info(
                "SDM storage mutation lock acquired: %s wait_ms=%.1f",
                operation, (lock_acquired - lock_started) * 1000,
            )
            previous = copy.deepcopy(self.data)
            try:
                result = callback()
                await self._async_save_and_verify(operation=operation)
                _LOGGER.info(
                    "SDM storage mutation completed: %s total_ms=%.1f",
                    operation, (time.perf_counter() - total_started) * 1000,
                )
                return copy.deepcopy(result)
            except BaseException:
                # CancelledError is a BaseException. Restore the in-memory
                # snapshot before allowing cancellation to escape, otherwise
                # later storage writes could persist a change whose caller
                # believes was cancelled.
                self.data = previous
                _LOGGER.exception(
                    "SDM storage mutation failed: %s total_ms=%.1f",
                    operation, (time.perf_counter() - total_started) * 1000,
                )
                raise

    def snapshot_logical_device_migration_state(
        self, logical_ids: set[str], entity_ids: set[str]
    ) -> dict[str, Any]:
        """Capture migration/recovery records owned by one logical device.

        Match stable logical IDs first. For older records without complete
        metadata, match only the SDM target entity IDs; physical source IDs are
        deliberately excluded so their independent history is preserved.
        """
        logical_ids = {value for value in logical_ids if isinstance(value, str) and value}
        entity_ids = {value for value in entity_ids if isinstance(value, str) and value}
        recovery = self._recovery()
        transactions = recovery.get("transactions", {})
        backups = recovery.get("backups", {})
        selected: dict[str, Any] = {}

        if isinstance(transactions, dict):
            # Follow explicit partial-migration lineage so records created for
            # a child migration are cleaned with the originating logical device.
            changed = True
            while changed:
                changed = False
                for transaction_id, transaction in transactions.items():
                    if (
                        not isinstance(transaction_id, str)
                        or not isinstance(transaction, dict)
                        or transaction_id in selected
                    ):
                        continue
                    metadata = transaction.get("metadata", {})
                    metadata = metadata if isinstance(metadata, dict) else {}
                    related_ids = {
                        metadata.get(key)
                        for key in (
                            "logical_device_id",
                            "source_logical_id",
                            "partial_child_logical_id",
                            "partial_origin_parent_id",
                            "partial_origin_source_id",
                        )
                        if isinstance(metadata.get(key), str) and metadata.get(key)
                    }
                    mapping_targets: set[str] = set()
                    mappings = transaction.get("mappings", [])
                    if isinstance(mappings, list):
                        for mapping in mappings:
                            if not isinstance(mapping, dict):
                                continue
                            for key in ("sdm_entity_id", "target_entity_id", "logical_entity_id"):
                                value = mapping.get(key)
                                if isinstance(value, str) and value:
                                    mapping_targets.add(value)
                    if related_ids.intersection(logical_ids) or mapping_targets.intersection(entity_ids):
                        selected[transaction_id] = copy.deepcopy(transaction)
                        for related_id in related_ids:
                            if related_id not in logical_ids:
                                logical_ids.add(related_id)
                                changed = True

        selected_backup_ids: set[str] = set()
        for transaction in selected.values():
            backup_ids = transaction.get("backup_ids", [])
            if isinstance(backup_ids, list):
                selected_backup_ids.update(
                    value for value in backup_ids if isinstance(value, str) and value
                )
        selected_backups: dict[str, Any] = {}
        if isinstance(backups, dict):
            for backup_id, backup in backups.items():
                if not isinstance(backup_id, str) or not isinstance(backup, dict):
                    continue
                if (
                    backup_id in selected_backup_ids
                    or backup.get("transaction_id") in selected
                ):
                    selected_backups[backup_id] = copy.deepcopy(backup)

        capability = self.data.get("capability_reconciliation", {})
        capability = capability if isinstance(capability, dict) else {}
        snapshots = capability.get("snapshots", {})
        pending = capability.get("pending", {})
        snapshots = snapshots if isinstance(snapshots, dict) else {}
        pending = pending if isinstance(pending, dict) else {}
        # Migration and rollback events are part of the owned recovery history.
        # Remove only events whose reference points at a selected transaction.
        logbook = self.data.get("logbook", {})
        events = logbook.get("events", []) if isinstance(logbook, dict) else []
        selected_log_events = {
            event["id"]: copy.deepcopy(event)
            for event in events
            if isinstance(event, dict)
            and isinstance(event.get("id"), str)
            and event.get("reference") in selected
        } if isinstance(events, list) else {}
        return {
            "logical_ids": sorted(logical_ids),
            "transactions": selected,
            "backups": selected_backups,
            "capability_snapshots": {
                key: copy.deepcopy(snapshots[key]) for key in logical_ids if key in snapshots
            },
            "capability_pending": {
                key: copy.deepcopy(pending[key]) for key in logical_ids if key in pending
            },
            "logbook_events": selected_log_events,
        }

    async def async_remove_logical_device_migration_state(
        self, snapshot: dict[str, Any]
    ) -> dict[str, int]:
        """Remove the captured device-owned migration state as one Store write."""
        if not isinstance(snapshot, dict):
            raise ValueError("Ongeldige migratie-opruimingsmomentopname")
        transactions_snapshot = snapshot.get("transactions", {})
        backups_snapshot = snapshot.get("backups", {})
        capability_snapshots = snapshot.get("capability_snapshots", {})
        capability_pending = snapshot.get("capability_pending", {})
        logbook_events = snapshot.get("logbook_events", {})
        if not all(isinstance(value, dict) for value in (
            transactions_snapshot, backups_snapshot, capability_snapshots,
            capability_pending, logbook_events
        )):
            raise ValueError("Ongeldige migratie-opruimingsmomentopname")

        if not any((transactions_snapshot, backups_snapshot, capability_snapshots, capability_pending, logbook_events)):
            return {
                "transactions": 0, "backups": 0,
                "capability_snapshots": 0, "capability_pending": 0,
                "logbook_events": 0,
            }

        def _remove() -> dict[str, int]:
            recovery = self._recovery()
            transactions = recovery["transactions"]
            backups = recovery["backups"]
            for key, expected in transactions_snapshot.items():
                if transactions.get(key) != expected:
                    raise ValueError("Migratieherstelstatus is gewijzigd tijdens geforceerd verwijderen")
            for key, expected in backups_snapshot.items():
                if backups.get(key) != expected:
                    raise ValueError("Migratieback-up is gewijzigd tijdens geforceerd verwijderen")
            capability = self.data.setdefault(
                "capability_reconciliation",
                {"schema_version": 1, "snapshots": {}, "pending": {}},
            )
            snapshots = capability.setdefault("snapshots", {})
            pending = capability.setdefault("pending", {})
            for key, expected in capability_snapshots.items():
                if snapshots.get(key) != expected:
                    raise ValueError("Capability-snapshot is gewijzigd tijdens geforceerd verwijderen")
            for key, expected in capability_pending.items():
                if pending.get(key) != expected:
                    raise ValueError("Capability-herstelstatus is gewijzigd tijdens geforceerd verwijderen")
            logbook = self.data.setdefault("logbook", {"schema_version": 1, "events": []})
            events = logbook.setdefault("events", [])
            current_events = {
                event.get("id"): event for event in events if isinstance(event, dict)
            }
            for key, expected in logbook_events.items():
                if current_events.get(key) != expected:
                    raise ValueError("Migratielogboek is gewijzigd tijdens geforceerd verwijderen")

            for key in transactions_snapshot:
                transactions.pop(key, None)
            for key in backups_snapshot:
                backups.pop(key, None)
            for key in capability_snapshots:
                snapshots.pop(key, None)
            for key in capability_pending:
                pending.pop(key, None)
            if logbook_events:
                logbook["events"] = [
                    event for event in events
                    if not (isinstance(event, dict) and event.get("id") in logbook_events)
                ]
            return {
                "transactions": len(transactions_snapshot),
                "backups": len(backups_snapshot),
                "capability_snapshots": len(capability_snapshots),
                "capability_pending": len(capability_pending),
                "logbook_events": len(logbook_events),
            }

        return await self._async_persist_change(_remove)

    async def async_restore_logical_device_migration_state(
        self, snapshot: dict[str, Any]
    ) -> None:
        """Restore migration state if the surrounding device deletion aborts."""
        if not isinstance(snapshot, dict):
            raise ValueError("Ongeldige migratie-herstelmomentopname")
        transactions_snapshot = snapshot.get("transactions", {})
        backups_snapshot = snapshot.get("backups", {})
        capability_snapshots = snapshot.get("capability_snapshots", {})
        capability_pending = snapshot.get("capability_pending", {})
        logbook_events = snapshot.get("logbook_events", {})
        if not all(isinstance(value, dict) for value in (
            transactions_snapshot, backups_snapshot, capability_snapshots,
            capability_pending, logbook_events
        )):
            raise ValueError("Ongeldige migratie-herstelmomentopname")

        def _restore() -> None:
            recovery = self._recovery()
            transactions = recovery["transactions"]
            backups = recovery["backups"]
            capability = self.data.setdefault(
                "capability_reconciliation",
                {"schema_version": 1, "snapshots": {}, "pending": {}},
            )
            snapshots = capability.setdefault("snapshots", {})
            pending = capability.setdefault("pending", {})
            for target, saved in (
                (transactions, transactions_snapshot),
                (backups, backups_snapshot),
                (snapshots, capability_snapshots),
                (pending, capability_pending),
            ):
                for key, value in saved.items():
                    current = target.get(key)
                    if current is not None and current != value:
                        raise ValueError("Migratieherstelgegevens kunnen niet veilig worden teruggezet")
            transactions.update(copy.deepcopy(transactions_snapshot))
            backups.update(copy.deepcopy(backups_snapshot))
            snapshots.update(copy.deepcopy(capability_snapshots))
            pending.update(copy.deepcopy(capability_pending))
            if logbook_events:
                logbook = self.data.setdefault("logbook", {"schema_version": 1, "events": []})
                events = logbook.setdefault("events", [])
                existing_ids = {
                    event.get("id") for event in events if isinstance(event, dict)
                }
                events.extend(
                    copy.deepcopy(event)
                    for key, event in logbook_events.items()
                    if key not in existing_ids
                )
                events.sort(key=lambda event: str(event.get("created_at") or ""))

        await self._async_persist_change(_restore)

    async def async_create_recovery_transaction(
        self,
        *,
        scope: list[str],
        include_dashboards: bool,
        mappings: list[dict[str, Any]] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Maak een hersteltransactie vóór configuraties worden aangepast."""
        transaction_id = str(uuid4())
        now = _utc_now()
        record = {
            "id": transaction_id,
            "schema_version": RECOVERY_SCHEMA_VERSION,
            "created_at": now,
            "updated_at": now,
            "status": "preparing",
            "scope": copy.deepcopy(scope),
            "include_dashboards": bool(include_dashboards),
            "mappings": copy.deepcopy(mappings or []),
            "backup_ids": [],
            "items": [],
            "verification": None,
            "rollback_verification": None,
            "error": None,
            "metadata": copy.deepcopy(metadata or {}),
        }

        def _create() -> dict[str, Any]:
            transactions = self._recovery()["transactions"]
            transactions[transaction_id] = record
            self._append_log_event(
                event_type="migration",
                severity="info",
                title="Migratie gestart",
                message="SDM heeft een herstelbare migratietransactie aangemaakt.",
                logical_device_name=(
                    record["metadata"].get("logical_device_name")
                    if isinstance(record.get("metadata"), dict) else None
                ),
                reference=transaction_id,
            )
            return record

        return await self._async_persist_change(_create, operation="recovery_transaction_create")

    async def async_create_recovery_backup(
        self,
        transaction_id: str,
        *,
        backup_type: str,
        payload: Any,
        description: str = "",
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Bewaar een exacte JSON-kopie met checksum en koppel ze aan transactie."""
        # Normaliseer naar de exacte JSON-vorm die ook na opslag en herladen
        # terugkomt. Niet-JSON-waarden en NaN/Infinity worden vóór mutatie geweigerd.
        payload_copy = _json_copy(payload)
        checksum = _payload_checksum(payload_copy)
        backup_id = str(uuid4())
        record = {
            "id": backup_id,
            "transaction_id": transaction_id,
            "created_at": _utc_now(),
            "backup_type": backup_type,
            "description": description,
            "payload": payload_copy,
            "sha256": checksum,
            "metadata": copy.deepcopy(metadata or {}),
        }

        def _create() -> dict[str, Any]:
            recovery = self._recovery()
            transaction = recovery["transactions"].get(transaction_id)
            if transaction is None:
                raise KeyError(f"Onbekende SDM-hersteltransactie: {transaction_id}")
            if (
                not isinstance(transaction, dict)
                or transaction.get("id") != transaction_id
                or transaction.get("status") not in TRANSACTION_STATUSES
            ):
                raise ValueError("SDM-hersteltransactie is beschadigd")
            if transaction.get("status") != "preparing":
                raise ValueError(
                    "Back-ups kunnen alleen worden toegevoegd tijdens preparing"
                )
            recovery["backups"][backup_id] = record
            transaction["backup_ids"].append(backup_id)
            transaction["updated_at"] = _utc_now()
            # Een opgeslagen backup bewijst niet dat alle vereiste backups
            # klaar zijn. De workflow markeert backed_up pas expliciet.
            return record

        return await self._async_persist_change(_create, operation="recovery_backup_create")

    async def async_update_recovery_transaction(
        self, transaction_id: str, **changes: Any
    ) -> dict[str, Any]:
        """Werk een transactie bij met gecontroleerde statusovergangen."""
        if "status" in changes and changes["status"] not in TRANSACTION_STATUSES:
            raise ValueError(f"Ongeldige herstelstatus: {changes['status']}")
        # De oorspronkelijke scope en mapping zijn het auditspoor van de
        # beslissing en mogen na creatie niet herschreven worden.
        protected = {
            "id",
            "schema_version",
            "created_at",
            "updated_at",
            "scope",
            "include_dashboards",
            "mappings",
            "metadata",
            "backup_ids",
        }
        if protected.intersection(changes):
            raise ValueError("Vaste herstelvelden mogen niet gewijzigd worden")
        mutable_fields = {
            "status",
            "items",
            "verification",
            "rollback_verification",
            "error",
        }
        unsupported = set(changes) - mutable_fields
        if unsupported:
            raise ValueError(
                "Niet-ondersteunde herstelvelden: " + ", ".join(sorted(unsupported))
            )

        def _update() -> dict[str, Any]:
            transaction = self._recovery()["transactions"].get(transaction_id)
            if transaction is None:
                raise KeyError(f"Onbekende SDM-hersteltransactie: {transaction_id}")
            if (
                not isinstance(transaction, dict)
                or transaction.get("id") != transaction_id
                or transaction.get("status") not in TRANSACTION_STATUSES
            ):
                raise ValueError("SDM-hersteltransactie is beschadigd")
            if (
                transaction["status"] in {"verified", "rollback_pending", "rolled_back"}
                and "verification" in changes
                and changes["verification"] != transaction.get("verification")
            ):
                raise ValueError(
                    "Migratieverificatie kan na verified niet meer gewijzigd worden"
                )
            if (
                transaction["status"] == "rolled_back"
                and "rollback_verification" in changes
                and changes["rollback_verification"]
                != transaction.get("rollback_verification")
                and not (
                    changes.get("status") == "rollback_pending"
                    and not _is_fully_verified_rollback(
                        transaction.get("rollback_verification")
                    )
                )
            ):
                raise ValueError(
                    "Herstelverificatie kan na rolled_back niet meer gewijzigd worden"
                )

            requested_status = changes.get("status")
            if (
                requested_status == "rollback_pending"
                and transaction["status"] == "rolled_back"
                and _is_fully_verified_rollback(
                    transaction.get("rollback_verification")
                )
            ):
                raise ValueError("Een volledig geverifieerde rollback kan niet opnieuw worden geopend")
            if requested_status is not None and requested_status != transaction["status"]:
                allowed = TRANSACTION_TRANSITIONS.get(transaction["status"], set())
                if requested_status not in allowed:
                    raise ValueError(
                        f"Ongeldige herstelstatusovergang: "
                        f"{transaction['status']} -> {requested_status}"
                    )

            # Een migratie mag pas beginnen wanneer minstens één back-up
            # bestaat, alle gekoppelde records bij deze transactie horen en
            # iedere checksum nog overeenkomt. Controleer zowel bij het
            # vastleggen van backed_up als vlak vóór applying.
            if requested_status in {"backed_up", "applying"} and not (
                self._transaction_backups_valid(transaction)
            ):
                raise ValueError(
                    "Status backed_up/applying vereist een volledige, intacte back-upset"
                )

            # De bestandsmanifesten koppelen elke exacte back-up aan één pad en
            # twee inhoudshashes. Zonder volledig manifest kan niets veilig
            # worden hersteld. Na backed_up ligt deze set definitief vast.
            if requested_status == "backed_up" and not self._transaction_items_valid(
                transaction, changes.get("items", transaction.get("items"))
            ):
                raise ValueError(
                    "Status backed_up vereist een volledig, uniek herstelmanifest"
                )
            if "items" in changes and transaction.get("status") != "preparing":
                raise ValueError(
                    "Migratie-items kunnen na backed_up niet meer gewijzigd worden"
                )

            # Een eindstatus is alleen betrouwbaar als het bijbehorende
            # verificatieresultaat expliciet en succesvol is opgeslagen.
            verification = changes.get(
                "verification", transaction.get("verification")
            )
            rollback_verification = changes.get(
                "rollback_verification", transaction.get("rollback_verification")
            )
            if requested_status == "verified" and not (
                isinstance(verification, dict) and verification.get("success") is True
            ):
                raise ValueError(
                    "Status verified vereist verification met success: true"
                )
            if requested_status == "rolled_back" and not _is_fully_verified_rollback(
                rollback_verification
            ):
                raise ValueError(
                    "Status rolled_back vereist rollback_verification met success: true"
                )

            previous_status = transaction["status"]
            transaction.update(copy.deepcopy(changes))
            transaction["updated_at"] = _utc_now()
            if requested_status is not None and requested_status != previous_status:
                # rollback_pending is a normal recovery transition, not a failure.
                # Only a terminal failed status is logged as an error.
                severity = "error" if requested_status == "failed" else "info"
                event_type = (
                    "recovery" if requested_status in {"rollback_pending", "rolled_back"}
                    else "migration"
                )
                metadata = transaction.get("metadata", {})
                self._append_log_event(
                    event_type=event_type,
                    severity=severity,
                    title=f"Migratiestatus: {requested_status}",
                    message=f"SDM-transactie veranderde van {previous_status} naar {requested_status}.",
                    logical_device_name=(
                        metadata.get("logical_device_name")
                        if isinstance(metadata, dict) else None
                    ),
                    reference=transaction_id,
                )
            return transaction

        return await self._async_persist_change(_update, operation="recovery_transaction_update")

    async def async_set_preexisting_rollback_choice(
        self, transaction_id: str, restore: bool
    ) -> dict[str, Any]:
        """Persist the user's pre-existing-reference rollback choice exactly once."""
        if not isinstance(restore, bool):
            raise ValueError("Ongeldige keuze voor bestaande SDM-verwijzingen")

        def _set_choice() -> dict[str, Any]:
            transaction = self._recovery()["transactions"].get(transaction_id)
            if (
                not isinstance(transaction, dict)
                or transaction.get("id") != transaction_id
                or transaction.get("status")
                not in {
                    "backed_up",
                    "applying",
                    "verified",
                    "rollback_pending",
                    "failed",
                }
            ):
                raise ValueError("SDM-hersteltransactie is niet herstelbaar")
            metadata = transaction.get("metadata")
            if not isinstance(metadata, dict):
                raise ValueError("SDM-herstelmetadata is beschadigd")
            count = metadata.get("preexisting_sdm_reference_count", 0)
            if (
                not isinstance(count, int)
                or isinstance(count, bool)
                or count < 1
            ):
                raise ValueError("Geen bestaande SDM-verwijzingen geregistreerd")
            existing = metadata.get("restore_preexisting_sdm_references")
            if isinstance(existing, bool):
                if existing != restore:
                    raise ValueError("Keuze voor bestaande SDM-verwijzingen ligt al vast")
                return transaction
            updated_metadata = copy.deepcopy(metadata)
            updated_metadata["restore_preexisting_sdm_references"] = restore
            transaction["metadata"] = updated_metadata
            transaction["updated_at"] = _utc_now()
            return transaction

        return await self._async_persist_change(_set_choice)

    async def async_set_recovery_artifact_retention_choice(
        self, transaction_id: str, keep: bool
    ) -> dict[str, Any]:
        """Persist the per-transaction choice for recovery backup retention."""
        if not isinstance(keep, bool):
            raise ValueError("Ongeldige keuze voor bewaren van herstelbestanden")

        def _set_choice() -> dict[str, Any]:
            transaction = self._recovery()["transactions"].get(transaction_id)
            if (
                not isinstance(transaction, dict)
                or transaction.get("id") != transaction_id
                or transaction.get("status") not in {
                    "backed_up", "applying", "verified", "rollback_pending",
                    "failed", "rolled_back",
                }
            ):
                raise ValueError("SDM-hersteltransactie is niet beschikbaar")
            metadata = transaction.get("metadata")
            if not isinstance(metadata, dict):
                raise ValueError("SDM-herstelmetadata is beschadigd")
            existing = metadata.get("keep_recovery_files")
            if isinstance(existing, bool):
                if existing == keep:
                    return transaction
                # A previous retry may have selected deletion, but no backup
                # cleanup occurs until rollback succeeds. The logical-device
                # deletion flow can therefore upgrade that pending choice to
                # retention before the terminal rollback transition.
                if not (
                    keep is True
                    and not _is_fully_verified_rollback(
                        transaction.get("rollback_verification")
                    )
                ):
                    raise ValueError("Keuze voor bewaren van herstelbestanden ligt al vast")
            updated_metadata = copy.deepcopy(metadata)
            updated_metadata["keep_recovery_files"] = keep
            transaction["metadata"] = updated_metadata
            transaction["updated_at"] = _utc_now()
            return transaction

        return await self._async_persist_change(_set_choice)

    async def async_discard_recovery_backups_after_rollback(
        self, transaction_id: str
    ) -> int:
        """Delete only this transaction's backups after verified full rollback."""
        def _discard() -> int:
            recovery = self._recovery()
            transactions = recovery.get("transactions", {})
            backups = recovery.get("backups", {})
            transaction = transactions.get(transaction_id) if isinstance(transactions, dict) else None
            if (
                not isinstance(transaction, dict)
                or transaction.get("id") != transaction_id
                or transaction.get("status") != "rolled_back"
                or not _is_fully_verified_rollback(
                    transaction.get("rollback_verification")
                )
            ):
                raise ValueError("Herstelbestanden mogen pas na volledige rollback worden verwijderd")
            metadata = transaction.get("metadata", {})
            if not isinstance(metadata, dict) or metadata.get("keep_recovery_files", True) is not False:
                raise ValueError("Herstelbestanden zijn gemarkeerd om te bewaren")
            backup_ids = {
                value for value in transaction.get("backup_ids", [])
                if isinstance(value, str) and value
            }
            removed = 0
            if isinstance(backups, dict):
                for backup_id in backup_ids:
                    backup = backups.get(backup_id)
                    if isinstance(backup, dict) and backup.get("transaction_id") == transaction_id:
                        backups.pop(backup_id, None)
                        removed += 1
            transaction["backup_ids"] = []
            updated_metadata = copy.deepcopy(metadata)
            updated_metadata["recovery_artifacts_deleted"] = True
            transaction["metadata"] = updated_metadata
            transaction["updated_at"] = _utc_now()
            return removed

        return await self._async_persist_change(_discard)

    def get_recovery_transaction(self, transaction_id: str) -> dict[str, Any] | None:
        """Lees een hersteltransactie zonder interne opslagreferenties te lekken."""
        record = self._recovery()["transactions"].get(transaction_id)
        return (
            copy.deepcopy(record)
            if isinstance(record, dict) and record.get("id") == transaction_id
            else None
        )

    async def async_delete_recovery_transaction(self, transaction_id: str) -> dict[str, int]:
        """Discard inactive recovery history and its owned backups/events.

        Active or rollback-capable transactions are retained: deleting those
        records would destroy the only safe path to restore configuration.
        """
        def _delete() -> dict[str, int]:
            recovery = self._recovery()
            transactions = recovery.get("transactions", {})
            backups = recovery.get("backups", {})
            transaction = transactions.get(transaction_id) if isinstance(transactions, dict) else None
            if not isinstance(transaction, dict) or transaction.get("id") != transaction_id:
                raise KeyError(f"Onbekende SDM-hersteltransactie: {transaction_id}")
            if (
                transaction.get("status") != "rolled_back"
                or not _is_fully_verified_rollback(
                    transaction.get("rollback_verification")
                )
            ):
                raise ValueError(
                    "Alleen een volledig geverifieerde rollbackgeschiedenis kan worden verwijderd"
                )

            removed_backups = 0
            if isinstance(backups, dict):
                for backup_id, backup in list(backups.items()):
                    if (
                        isinstance(backup, dict)
                        and backup.get("transaction_id") == transaction_id
                    ):
                        backups.pop(backup_id, None)
                        removed_backups += 1
            transactions.pop(transaction_id, None)

            logbook = self.data.get("logbook", {})
            events = logbook.get("events", []) if isinstance(logbook, dict) else []
            removed_events = 0
            if isinstance(events, list) and isinstance(logbook, dict):
                retained = [
                    event for event in events
                    if not (isinstance(event, dict) and event.get("reference") == transaction_id)
                ]
                removed_events = len(events) - len(retained)
                logbook["events"] = retained
            return {
                "transactions": 1,
                "backups": removed_backups,
                "logbook_events": removed_events,
            }

        return await self._async_persist_change(_delete)

    def get_recovery_backup(self, backup_id: str) -> dict[str, Any] | None:
        """Lees een back-up en controleer de integriteit van de payload."""
        record = self._recovery()["backups"].get(backup_id)
        if record is None:
            return None
        result = copy.deepcopy(record)
        if not isinstance(result, dict):
            return {"integrity_valid": False, "record": result}
        try:
            recovery = self._recovery()
            transactions = recovery.get("transactions")
            transaction_id = result.get("transaction_id")
            transaction = (
                transactions.get(transaction_id)
                if isinstance(transactions, dict) and isinstance(transaction_id, str)
                else None
            )
            result["integrity_valid"] = (
                result.get("id") == backup_id
                and isinstance(transaction, dict)
                and transaction.get("id") == transaction_id
                and isinstance(transaction.get("backup_ids"), list)
                and backup_id in transaction["backup_ids"]
                and "payload" in result
                and bool(result.get("sha256"))
                and _payload_checksum(result["payload"]) == result["sha256"]
            )
        except (TypeError, ValueError, RecursionError):
            # Corrupt or non-standard JSON data must be reported as invalid,
            # not crash the recovery overview or the caller.
            result["integrity_valid"] = False
        return result

    async def async_reconcile_startup_recovery(self) -> dict[str, int]:
        """Reconcile only states whose durable outcome is already unambiguous.

        A preparing transaction is safe to mark failed because file application
        has not started. A rollback_pending transaction with complete successful
        verification is safe to finalize because all restore work is already
        proven complete. Other active states remain available for explicit,
        validated recovery.
        """
        def _reconcile() -> dict[str, int]:
            transactions = self._recovery().get("transactions", {})
            if not isinstance(transactions, dict):
                return {
                    "preparing_failed": 0,
                    "rollback_completed": 0,
                    "recovery_required": 0,
                }
            preparing_failed = 0
            rollback_completed = 0
            recovery_required = 0
            for transaction_id, transaction in transactions.items():
                if not isinstance(transaction, dict):
                    continue
                status = transaction.get("status")
                if status == "preparing" and transaction.get("id") == transaction_id:
                    transaction["status"] = "failed"
                    transaction["updated_at"] = _utc_now()
                    transaction["error"] = {
                        "reason": "interrupted_before_apply",
                        "detail": (
                            "SDM was restarted while preparing backups; "
                            "file application had not started."
                        ),
                    }
                    preparing_failed += 1
                elif (
                    status == "rollback_pending"
                    and transaction.get("id") == transaction_id
                    and _is_fully_verified_rollback(
                        transaction.get("rollback_verification")
                    )
                ):
                    # The final successful verification is journaled before
                    # the terminal status transition. If HA stops in that
                    # narrow window, finish the durable transaction at startup
                    # instead of exposing an already-completed rollback again.
                    transaction["status"] = "rolled_back"
                    transaction["updated_at"] = _utc_now()
                    transaction.pop("error", None)
                    rollback_completed += 1
                elif status in {
                    "backed_up", "applying", "verified", "rollback_pending"
                }:
                    recovery_required += 1
            if preparing_failed:
                self._append_log_event(
                    event_type="recovery",
                    severity="warning",
                    title="Onderbroken voorbereiding veilig afgesloten",
                    message=(
                        f"{preparing_failed} SDM-hersteltransactie(s) bleven achter "
                        "in preparing en zijn veilig als mislukt gemarkeerd."
                    ),
                )
            if rollback_completed:
                self._append_log_event(
                    event_type="recovery",
                    severity="info",
                    title="Voltooide rollback na herstart bevestigd",
                    message=(
                        f"{rollback_completed} SDM-hersteltransactie(s) hadden al "
                        "een volledige succesvolle rollbackverificatie. De eindstatus "
                        "is na de herstart veilig bevestigd."
                    ),
                )
            return {
                "preparing_failed": preparing_failed,
                "rollback_completed": rollback_completed,
                "recovery_required": recovery_required,
            }

        return await self._async_persist_change(_reconcile)

    def list_recovery_transactions(self) -> list[dict[str, Any]]:
        """Geef hersteltransacties terug, nieuwste eerst."""
        records = self._recovery()["transactions"].items()
        return sorted(
            (
                copy.deepcopy(item)
                for transaction_id, item in records
                if isinstance(item, dict) and item.get("id") == transaction_id
            ),
            key=lambda item: str(item.get("created_at") or ""),
            reverse=True,
        )

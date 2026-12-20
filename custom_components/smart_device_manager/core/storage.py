"""Persistente opslag voor Smart Device Manager."""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import logging
import time
from pathlib import Path
from typing import Any
from uuid import uuid4

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.storage import Store

from ..const import DEFAULT_STORAGE_DATA, STORAGE_KEY, STORAGE_VERSION
from .capability_reconciliation import compare_capability_snapshots
from .async_utils import async_add_executor_job_and_wait, async_wait_for_completion
from .storage_recovery import (
    RECOVERY_RETENTION_DAYS,
    RECOVERY_SCHEMA_VERSION,
    TRANSACTION_STATUSES,
    TRANSACTION_TRANSITIONS,
    RecoveryStorageMixin,
    _json_copy,
    _payload_checksum,
    _utc_now,
)


__all__ = [
    "SDMStorage",
    "RECOVERY_RETENTION_DAYS",
    "RECOVERY_SCHEMA_VERSION",
    "TRANSACTION_STATUSES",
    "TRANSACTION_TRANSITIONS",
]

_LOGGER = logging.getLogger(__name__)

class SDMStorage(RecoveryStorageMixin):
    """Kleine wrapper rond de Home Assistant Store.

    Recovery-records worden samen met de bestaande SDM-opslag bewaard. Elke
    mutatie wordt eerst in geheugen voorbereid en pas na een geslaagde Store-
    save als succesvol beschouwd. Bij een opslagfout wordt de vorige toestand
    teruggezet.
    """

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass
        self._store: Store[dict[str, Any]] = Store(
            hass,
            STORAGE_VERSION,
            STORAGE_KEY,
            private=True,
            atomic_writes=True,
        )
        self.data: dict[str, Any] = copy.deepcopy(DEFAULT_STORAGE_DATA)
        self._lock = asyncio.Lock()
        # Serialize complete YAML apply/rollback transactions, not just Store writes.
        self.migration_lock = asyncio.Lock()
        # Runtime-only marker: lets the panel distinguish an active rollback
        # from a failed transaction that is safe to retry.
        self.rollback_in_progress: dict[str, int] = {}

    async def _async_load_verified_store_data(self) -> Any:
        """Read the current Store envelope directly before trusting HA's cache.

        Home Assistant's Store manager can retain a file index from an earlier
        config directory. SDM owns this file and can safely use its verified
        on-disk envelope when the version and key match exactly.
        """
        def _read_envelope() -> Any:
            try:
                envelope = json.loads(
                    Path(self._store.path).read_text(encoding="utf-8")
                )
            except (OSError, UnicodeError, json.JSONDecodeError):
                return None
            if (
                not isinstance(envelope, dict)
                or envelope.get("version") != self._store.version
                or envelope.get("minor_version") != self._store.minor_version
                or envelope.get("key") != self._store.key
                or not isinstance(envelope.get("data"), dict)
            ):
                return None
            return envelope["data"]

        stored = await async_add_executor_job_and_wait(self._hass, _read_envelope)
        if stored is not None:
            return stored

        # Do not let a cache entry from a previous config directory mask the
        # missing or invalid on-disk envelope.
        io = getattr(self._store, "_io", None)
        invalidate_cache = getattr(io, "async_invalidate_cache", None)
        if callable(invalidate_cache):
            invalidate_cache()
        manager = getattr(self._store, "_manager", None)
        invalidate = getattr(manager, "async_invalidate", None)
        if callable(invalidate):
            invalidate(self._store.key)
        return await self._store.async_load()

    async def async_load(self) -> None:
        """Laad opgeslagen gegevens en vul nieuwe, optionele secties aan."""
        stored = await self._async_load_verified_store_data()
        if stored is None:
            await self.async_save()
            return
        merged = copy.deepcopy(DEFAULT_STORAGE_DATA)
        if isinstance(stored, dict):
            merged.update(stored)
        recovery = merged.get("migration_recovery")
        if not isinstance(recovery, dict):
            recovery = {}
        defaults = copy.deepcopy(DEFAULT_STORAGE_DATA["migration_recovery"])
        defaults.update(recovery)
        if not isinstance(defaults.get("transactions"), dict):
            defaults["transactions"] = {}
        if not isinstance(defaults.get("backups"), dict):
            defaults["backups"] = {}
        defaults["schema_version"] = RECOVERY_SCHEMA_VERSION
        merged["migration_recovery"] = defaults
        ignored_devices = merged.get("ignored_devices")
        if not isinstance(ignored_devices, dict):
            ignored_devices = {}
        merged["ignored_devices"] = {
            device_id: record
            for device_id, record in ignored_devices.items()
            if isinstance(device_id, str)
            and device_id
            and isinstance(record, dict)
            and isinstance(record.get("name"), str)
        }
        excluded_groups = merged.get("excluded_groups")
        if not isinstance(excluded_groups, dict):
            excluded_groups = {}
        merged["excluded_groups"] = {
            group_id: record
            for group_id, record in excluded_groups.items()
            if isinstance(group_id, str)
            and group_id
            and isinstance(record, dict)
            and isinstance(record.get("name"), str)
            and isinstance(record.get("group_type"), str)
        }
        manual_ignores = merged.get("manual_reference_ignores")
        if not isinstance(manual_ignores, dict):
            manual_ignores = {}
        merged["manual_reference_ignores"] = {
            reference_id: record
            for reference_id, record in manual_ignores.items()
            if isinstance(reference_id, str)
            and len(reference_id) == 64
            and isinstance(record, dict)
            and record.get("kind") in {"legacy_device", "unlinked_zigbee_entity"}
        }
        capability_data = merged.get("capability_reconciliation")
        if not isinstance(capability_data, dict):
            capability_data = {}
        capability_defaults = copy.deepcopy(
            DEFAULT_STORAGE_DATA["capability_reconciliation"]
        )
        capability_defaults.update(capability_data)
        if not isinstance(capability_defaults.get("snapshots"), dict):
            capability_defaults["snapshots"] = {}
        if not isinstance(capability_defaults.get("pending"), dict):
            capability_defaults["pending"] = {}
        capability_defaults["snapshots"] = {
            key: value
            for key, value in capability_defaults["snapshots"].items()
            if isinstance(key, str) and key and isinstance(value, dict)
        }
        capability_defaults["pending"] = {
            key: value
            for key, value in capability_defaults["pending"].items()
            if isinstance(key, str) and key and isinstance(value, dict)
        }
        capability_defaults["schema_version"] = 1
        merged["capability_reconciliation"] = capability_defaults
        logbook = merged.get("logbook")
        if not isinstance(logbook, dict):
            logbook = {}
        logbook_defaults = {"schema_version": 1, "events": []}
        logbook_defaults.update(logbook)
        if not isinstance(logbook_defaults.get("events"), list):
            logbook_defaults["events"] = []
        if not isinstance(logbook_defaults.get("active_issues"), list):
            logbook_defaults["active_issues"] = []
        logbook_defaults["active_issues"] = [
            key for key in logbook_defaults["active_issues"] if isinstance(key, str)
        ]
        logbook_defaults["events"] = [
            event for event in logbook_defaults["events"]
            if isinstance(event, dict)
            and isinstance(event.get("id"), str)
            and isinstance(event.get("created_at"), str)
        ][-500:]
        logbook_defaults["schema_version"] = 1
        merged["logbook"] = logbook_defaults
        deletion_records = merged.get("logical_delete_recovery")
        if not isinstance(deletion_records, dict):
            deletion_records = {}
        valid_deletion_records = {
            transaction_id: record
            for transaction_id, record in deletion_records.items()
            if isinstance(transaction_id, str)
            and isinstance(record, dict)
            and record.get("status") in {"prepared", "applying", "completed", "rolled_back", "partial_failure"}
        }
        if valid_deletion_records:
            merged["logical_delete_recovery"] = valid_deletion_records
        else:
            merged.pop("logical_delete_recovery", None)
        self.data = merged
        # Old, completed rollback records no longer need their recovery payloads.
        # Keep all verified migrations and every non-terminal/retryable state.
        pruned = 0
        try:
            pruned = await self.async_prune_recovery_history()
        except (OSError, HomeAssistantError):
            # Retention is optional housekeeping. A temporary disk failure must
            # not prevent SDM from loading otherwise intact recovery records.
            _LOGGER.warning(
                "Could not prune SDM recovery history; existing records are retained",
                exc_info=True,
            )
        # Pruning may have produced a newer in-memory snapshot; never write
        # the pre-prune merged value back over it.
        merged = self.data
        # A successful prune already persisted the fully normalized snapshot.
        # Otherwise persist additive schema defaults immediately.
        if merged != stored and not pruned:
            await self.async_save()

    async def _async_save_and_verify(
        self, data: dict[str, Any] | None = None, *, operation: str = "storage_save"
    ) -> None:
        """Commit a complete Store snapshot once persistence has started.

        Cancellation is deferred across the write and independent read-back
        verification. Once the atomic commit starts, finishing it is safer than
        returning with memory and disk representing different snapshots.
        """
        await async_wait_for_completion(
            self._async_save_and_verify_impl(data, operation=operation),
            propagate_cancellation=False,
        )

    async def _async_save_and_verify_impl(
        self, data: dict[str, Any] | None = None, *, operation: str = "storage_save"
    ) -> None:
        """Save SDM data and independently verify the on-disk Store envelope.

        Home Assistant's Store logs and consumes some WriteError exceptions
        instead of propagating them. A completed async_save() is therefore not
        proof that a recovery record reached disk.
        """
        save_started = time.perf_counter()
        _LOGGER.info("SDM storage save started: %s", operation)

        def _timed_executor_call(step: str, callback: Any, *args: Any) -> Any:
            worker_started = time.perf_counter()
            _LOGGER.info(
                "SDM storage executor worker started: operation=%s step=%s",
                operation, step,
            )
            try:
                result = callback(*args)
            except BaseException:
                _LOGGER.exception(
                    "SDM storage executor worker failed: operation=%s step=%s",
                    operation, step,
                )
                raise
            _LOGGER.info(
                "SDM storage executor worker completed: operation=%s step=%s duration_ms=%.1f",
                operation, step, (time.perf_counter() - worker_started) * 1000,
            )
            return result

        async def _async_executor_step(step: str, callback: Any, *args: Any) -> Any:
            queued_at = time.perf_counter()
            _LOGGER.info(
                "SDM storage executor queued: operation=%s step=%s",
                operation, step,
            )
            result = await async_add_executor_job_and_wait(
                self._hass, _timed_executor_call, step, callback, *args
            )
            _LOGGER.info(
                "SDM storage executor returned: operation=%s step=%s wait_ms=%.1f",
                operation, step, (time.perf_counter() - queued_at) * 1000,
            )
            return result

        expected_data = copy.deepcopy(self.data if data is None else data)
        expected_envelope = {
            "version": self._store.version,
            "minor_version": self._store.minor_version,
            "key": self._store.key,
            "data": expected_data,
        }

        # Store.async_save() may defer writes during shutdown and may consume
        # WriteError internally. Use Home Assistant's serializer and its
        # atomic file writer directly, then verify the actual file contents.
        io = getattr(self._store, "_io", None)
        invalidate = getattr(io, "async_invalidate_cache", None)
        if callable(invalidate):
            invalidate()
        else:
            manager = getattr(self._store, "_manager", None)
            invalidate = getattr(manager, "async_invalidate", None)
            if callable(invalidate):
                invalidate(self._store.key)

        prepare_data = getattr(self._store, "_prepare_data", None)
        writer = getattr(io, "_write", None)
        if callable(prepare_data) and callable(writer):
            mode, serialized = prepare_data(copy.deepcopy(expected_envelope))
            await _async_executor_step("store_file_write", writer, mode, serialized)
        else:
            # Home Assistant Core 2026.9.x uses _write_data; 2026.11.x uses
            # _prepare_data plus the _FileStoreIO writer.
            writer = getattr(self._store, "_write_data", None)
            if not callable(writer):
                raise OSError("sdm_storage_writer_unavailable")
            await _async_executor_step(
                "store_file_write", writer, copy.deepcopy(expected_envelope)
            )

        def _read_envelope() -> Any:
            try:
                return json.loads(Path(self._store.path).read_text(encoding="utf-8"))
            except (OSError, UnicodeError, json.JSONDecodeError) as err:
                raise OSError("sdm_storage_write_verification_failed") from err

        envelope = await _async_executor_step("store_file_readback", _read_envelope)
        if (
            not isinstance(envelope, dict)
            or envelope.get("version") != self._store.version
            or envelope.get("minor_version") != self._store.minor_version
            or envelope.get("key") != self._store.key
            or envelope.get("data") != expected_data
        ):
            raise OSError("sdm_storage_write_verification_failed")
        _LOGGER.info(
            "SDM storage save verified: %s total_ms=%.1f",
            operation, (time.perf_counter() - save_started) * 1000,
        )

    async def async_save(self) -> None:
        """Sla de huidige gegevens op en controleer de echte opslag."""
        async with self._lock:
            await self._async_save_and_verify()

    def list_ignored_devices(self) -> dict[str, dict[str, Any]]:
        """Geef de genegeerde fysieke apparaten terug zonder opslagreferenties te delen."""
        records = self.data.get("ignored_devices", {})
        if not isinstance(records, dict):
            return {}
        return {
            device_id: copy.deepcopy(record)
            for device_id, record in records.items()
            if isinstance(device_id, str) and isinstance(record, dict)
        }

    async def async_set_device_ignored(
        self, device_id: str, name: str, ignored: bool
    ) -> None:
        """Negeer een volledig Home Assistant-apparaat of herstel het."""
        if not isinstance(device_id, str) or not device_id.strip():
            raise ValueError("Ongeldig apparaat-ID")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Ongeldige apparaatnaam")

        # Build and persist a private candidate snapshot first. Publishing it
        # only after disk verification prevents concurrent readers (for example
        # replacement detection) from observing an uncommitted restore/ignore.
        async with self._lock:
            updated = copy.deepcopy(self.data)
            records = updated.setdefault("ignored_devices", {})
            if not isinstance(records, dict):
                records = {}
                updated["ignored_devices"] = records
            if ignored:
                records[device_id] = {
                    "name": name.strip(),
                    "device_id": device_id,
                }
            else:
                records.pop(device_id, None)

            await self._async_save_and_verify(updated)
            self.data = updated

    def list_excluded_groups(self) -> dict[str, dict[str, Any]]:
        """Geef alle expliciet uitgesloten UI-groepen terug."""
        records = self.data.get("excluded_groups", {})
        if not isinstance(records, dict):
            return {}
        return {
            group_id: copy.deepcopy(record)
            for group_id, record in records.items()
            if isinstance(group_id, str) and isinstance(record, dict)
        }

    async def async_set_group_excluded(
        self,
        group_id: str,
        name: str,
        group_type: str,
        entity_id: str | None,
        reason: str | None,
        excluded: bool,
    ) -> None:
        """Sla een expliciete groepsuitsluiting op of verwijder die."""
        if not isinstance(group_id, str) or not group_id.strip():
            raise ValueError("Ongeldig groeps-ID")
        if not isinstance(excluded, bool):
            raise ValueError("Ongeldige uitsluitingsstatus")
        if excluded and (
            not isinstance(name, str) or not name.strip()
            or not isinstance(group_type, str) or not group_type.strip()
        ):
            raise ValueError("Groepsnaam en groepstype zijn vereist")

        async with self._lock:
            updated = copy.deepcopy(self.data)
            records = updated.setdefault("excluded_groups", {})
            if not isinstance(records, dict):
                records = {}
                updated["excluded_groups"] = records
            if excluded:
                records[group_id] = {
                    "config_entry_id": group_id,
                    "name": name.strip(),
                    "group_type": group_type.strip(),
                    "entity_id": entity_id if isinstance(entity_id, str) else None,
                    "reason": reason.strip() if isinstance(reason, str) and reason.strip() else "user_excluded",
                    "excluded_at": _utc_now(),
                }
            else:
                records.pop(group_id, None)

            await self._async_save_and_verify(updated)
            self.data = updated

    def list_manual_reference_ignores(self) -> dict[str, dict[str, Any]]:
        """Geef expliciet overgeslagen YAML-verwijzingen terug."""
        records = self.data.get("manual_reference_ignores", {})
        if not isinstance(records, dict):
            return {}
        return {
            key: copy.deepcopy(value)
            for key, value in records.items()
            if isinstance(key, str) and isinstance(value, dict)
        }

    async def async_set_manual_reference_ignored(
        self, reference_id: str, details: dict[str, Any], ignored: bool
    ) -> None:
        """Bewaar of herstel een expliciete overslaankeuze voor één YAML-verwijzing."""
        if (
            not isinstance(reference_id, str)
            or len(reference_id) != 64
            or any(char not in "0123456789abcdef" for char in reference_id)
        ):
            raise ValueError("Ongeldige YAML-verwijzings-ID")
        if not isinstance(details, dict) or details.get("kind") not in {
            "legacy_device", "unlinked_zigbee_entity"
        }:
            raise ValueError("Ongeldig type YAML-verwijzing")
        if (
            not isinstance(details.get("path"), str)
            or not details["path"]
            or not isinstance(details.get("line"), int)
            or isinstance(details.get("line"), bool)
            or details["line"] < 1
            or not isinstance(details.get("field"), str)
            or not details["field"]
        ):
            raise ValueError("Onvolledige YAML-verwijzingslocatie")
        if not isinstance(ignored, bool):
            raise ValueError("Ongeldige overslaankeuze")

        async with self._lock:
            updated = copy.deepcopy(self.data)
            records = updated.setdefault("manual_reference_ignores", {})
            if not isinstance(records, dict):
                records = {}
                updated["manual_reference_ignores"] = records
            if ignored:
                records[reference_id] = {
                    "reference_id": reference_id,
                    "kind": details["kind"],
                    "path": details["path"][:500],
                    "line": details["line"],
                    "field": details["field"][:500],
                    "entity_id": (
                        details.get("entity_id")[:255]
                        if isinstance(details.get("entity_id"), str) else None
                    ),
                    "device_id": (
                        details.get("device_id")[:255]
                        if isinstance(details.get("device_id"), str) else None
                    ),
                    "ignored_at": _utc_now(),
                }
            else:
                records.pop(reference_id, None)
            await self._async_save_and_verify(updated)
            self.data = updated

    def get_capability_reconciliation(
        self, logical_id: str, *, include_snapshot: bool = True
    ) -> dict[str, Any]:
        """Geef de laatst bevestigde status en optioneel de volledige snapshot terug."""
        section = self.data.get("capability_reconciliation", {})
        snapshots = section.get("snapshots", {}) if isinstance(section, dict) else {}
        pending = section.get("pending", {}) if isinstance(section, dict) else {}
        snapshot = snapshots.get(logical_id) if isinstance(snapshots, dict) else None
        change = pending.get(logical_id) if isinstance(pending, dict) else None
        return {
            "status": "changed" if isinstance(change, dict) else (
                "baseline" if isinstance(snapshot, dict) else "not_initialized"
            ),
            "snapshot": (
                copy.deepcopy(snapshot)
                if include_snapshot and isinstance(snapshot, dict)
                else None
            ),
            "pending": copy.deepcopy(change) if isinstance(change, dict) else None,
        }

    async def async_reconcile_capability_snapshot(
        self, logical_id: str, snapshot: dict[str, Any]
    ) -> dict[str, Any]:
        """Vergelijk één complete snapshot en bewaar wijzigingen ter review."""
        if not isinstance(logical_id, str) or not logical_id.strip():
            raise ValueError("Ongeldig logisch apparaat-ID")
        return (
            await self.async_reconcile_capability_snapshots({logical_id: snapshot})
        )[logical_id]

    async def async_reconcile_capability_snapshots(
        self,
        snapshots_by_logical_id: dict[str, dict[str, Any]],
        *,
        include_snapshot: bool = True,
    ) -> dict[str, dict[str, Any]]:
        """Reconcileer meerdere apparaten; vermijd kopiëren/schrijven bij een no-op."""
        if not isinstance(snapshots_by_logical_id, dict):
            raise ValueError("Ongeldige capability-snapshots")

        safe_snapshots: dict[str, dict[str, Any]] = {}
        deferred_statuses: dict[str, str] = {}
        for logical_id, snapshot in snapshots_by_logical_id.items():
            if not isinstance(logical_id, str) or not logical_id.strip():
                raise ValueError("Ongeldig logisch apparaat-ID")
            safe_snapshot = _json_copy(snapshot)
            if not isinstance(safe_snapshot, dict):
                raise ValueError("Ongeldige capability-snapshot")
            current_status = safe_snapshot.get("status")
            if current_status != "available" or safe_snapshot.get("complete") is not True:
                deferred_statuses[logical_id] = (
                    current_status
                    if current_status in {"temporarily_unavailable", "source_missing"}
                    else "incomplete"
                )
                continue
            safe_snapshots[logical_id] = safe_snapshot

        if safe_snapshots:
            async with self._lock:
                section = self.data.get("capability_reconciliation", {})
                current_snapshots = (
                    section.get("snapshots", {}) if isinstance(section, dict) else {}
                )
                current_pending = (
                    section.get("pending", {}) if isinstance(section, dict) else {}
                )
                comparisons: dict[str, dict[str, Any]] = {}
                mutations: dict[str, str] = {}

                # First compare against the live baseline. Clone the complete
                # storage tree only if a baseline or review really changes.
                for logical_id, safe_snapshot in safe_snapshots.items():
                    previous = (
                        current_snapshots.get(logical_id)
                        if isinstance(current_snapshots, dict)
                        else None
                    )
                    comparison = compare_capability_snapshots(previous, safe_snapshot)
                    comparisons[logical_id] = comparison
                    status = comparison["status"]
                    existing_pending = (
                        current_pending.get(logical_id)
                        if isinstance(current_pending, dict)
                        else None
                    )
                    if status in {"baseline", "source_replaced"}:
                        mutations[logical_id] = status
                    elif status == "unchanged":
                        if isinstance(existing_pending, dict):
                            # The source returned to its confirmed baseline.
                            mutations[logical_id] = status
                    elif status == "changed":
                        if not (
                            isinstance(existing_pending, dict)
                            and existing_pending.get("current_snapshot") == safe_snapshot
                        ):
                            mutations[logical_id] = status

                if mutations:
                    updated = copy.deepcopy(self.data)
                    updated_section = updated.setdefault(
                        "capability_reconciliation",
                        {"schema_version": 1, "snapshots": {}, "pending": {}},
                    )
                    snapshots = updated_section.setdefault("snapshots", {})
                    pending = updated_section.setdefault("pending", {})
                    for logical_id, mutation in mutations.items():
                        safe_snapshot = safe_snapshots[logical_id]
                        comparison = comparisons[logical_id]
                        if mutation in {"baseline", "source_replaced", "unchanged"}:
                            snapshots[logical_id] = safe_snapshot
                            pending.pop(logical_id, None)
                        else:
                            existing_pending = pending.get(logical_id)
                            previous = (
                                current_snapshots.get(logical_id)
                                if isinstance(current_snapshots, dict)
                                else None
                            )
                            pending[logical_id] = {
                                "detected_at": (
                                    existing_pending.get("detected_at", _utc_now())
                                    if isinstance(existing_pending, dict)
                                    else _utc_now()
                                ),
                                "review_token": _payload_checksum(safe_snapshot),
                                "previous_snapshot": copy.deepcopy(previous),
                                "current_snapshot": safe_snapshot,
                                **comparison,
                            }

                    await self._async_save_and_verify(updated)
                    self.data = updated

        results: dict[str, dict[str, Any]] = {}
        for logical_id in snapshots_by_logical_id:
            result = self.get_capability_reconciliation(
                logical_id, include_snapshot=include_snapshot
            )
            if logical_id in deferred_statuses:
                result["status"] = deferred_statuses[logical_id]
            results[logical_id] = result
        return results

    async def async_acknowledge_capability_changes(
        self, logical_id: str, expected_snapshot: dict[str, Any] | None = None
    ) -> bool:
        """Bevestig een getoonde wijziging zonder entiteiten automatisch te wijzigen."""
        if not isinstance(logical_id, str) or not logical_id.strip():
            raise ValueError("Ongeldig logisch apparaat-ID")
        async with self._lock:
            updated = copy.deepcopy(self.data)
            section = updated.setdefault(
                "capability_reconciliation",
                {"schema_version": 1, "snapshots": {}, "pending": {}},
            )
            pending = section.setdefault("pending", {})
            change = pending.pop(logical_id, None)
            if not isinstance(change, dict):
                return False
            current = change.get("current_snapshot")
            if not isinstance(current, dict):
                raise ValueError("Capability-wijziging bevat geen geldige nieuwe snapshot")
            if expected_snapshot is not None and current != _json_copy(expected_snapshot):
                # The source changed after the user reviewed the panel. Keep the
                # pending change visible and require a fresh review.
                return False
            section.setdefault("snapshots", {})[logical_id] = copy.deepcopy(current)
            await self._async_save_and_verify(updated)
            self.data = updated
        return True

    async def async_create_logical_delete_recovery(
        self, parent_id: str, snapshot: dict[str, Any]
    ) -> str:
        """Persist a manual-recovery snapshot before irreversible logical deletion."""
        if not isinstance(parent_id, str) or not parent_id.strip():
            raise ValueError("Ongeldig logisch apparaat-ID")
        payload = _json_copy(snapshot)
        transaction_id = str(uuid4())

        def _create() -> str:
            records = self.data.setdefault("logical_delete_recovery", {})
            if not isinstance(records, dict):
                records = {}
                self.data["logical_delete_recovery"] = records
            records[transaction_id] = {
                "id": transaction_id,
                "parent_id": parent_id,
                "created_at": _utc_now(),
                "updated_at": _utc_now(),
                "status": "prepared",
                "reversible": False,
                "snapshot": payload,
                "error": None,
            }
            # Retain all unresolved/failed records. Bound only completed audit
            # records so this safety journal cannot grow without limit.
            completed = sorted(
                (
                    (key, value)
                    for key, value in records.items()
                    if isinstance(value, dict) and value.get("status") in {"completed", "rolled_back"}
                ),
                key=lambda pair: str(pair[1].get("created_at") or ""),
            )
            while len(records) > 100 and completed:
                old_id, _old_record = completed.pop(0)
                records.pop(old_id, None)
            return transaction_id

        return await self._async_persist_change(_create)

    async def async_update_logical_delete_recovery(
        self, transaction_id: str, *, status: str, error: str | None = None
    ) -> None:
        """Mark an irreversible deletion snapshot as completed or partially failed."""
        if status not in {"applying", "completed", "rolled_back", "partial_failure"}:
            raise ValueError("Ongeldige status voor verwijderingsherstel")

        def _update() -> None:
            records = self.data.setdefault("logical_delete_recovery", {})
            record = records.get(transaction_id) if isinstance(records, dict) else None
            if not isinstance(record, dict) or record.get("id") != transaction_id:
                raise ValueError("Herstelmomentopname voor verwijdering niet gevonden")
            current_status = record.get("status")
            allowed_previous = {
                "applying": {"prepared"},
                "completed": {"applying"},
                "rolled_back": {"applying", "completed"},
                "partial_failure": {
                    "prepared", "applying", "completed", "rolled_back", "partial_failure"
                },
            }[status]
            if current_status not in allowed_previous:
                raise ValueError("Verwijderingsherstelstatus kan niet worden gewijzigd")
            record["status"] = status
            record["updated_at"] = _utc_now()
            record["error"] = error[:300] if isinstance(error, str) and error else None
            # The migration-state snapshot is needed only while deletion can
            # still fail and require rollback. Keep the deletion audit record,
            # but do not retain deleted migration backups after a terminal result.
            if status in {"completed", "rolled_back"}:
                snapshot = record.get("snapshot")
                if isinstance(snapshot, dict):
                    snapshot.pop("migration_state", None)

        await self._async_persist_change(_update)

    def list_logical_delete_recovery(self) -> list[dict[str, Any]]:
        """Return deletion recovery metadata without exposing stored snapshots."""
        records = self.data.get("logical_delete_recovery", {})
        if not isinstance(records, dict):
            return []
        return [
            {
                key: value
                for key, value in record.items()
                if key != "snapshot"
            }
            for _transaction_id, record in sorted(
                records.items(),
                key=lambda pair: str(pair[1].get("created_at") or "")
                if isinstance(pair[1], dict) else "",
                reverse=True,
            )
            if isinstance(record, dict)
        ]

    def _append_log_event(
        self,
        *,
        event_type: str,
        severity: str,
        title: str,
        message: str,
        logical_device_name: str | None = None,
        reference: str | None = None,
    ) -> dict[str, Any]:
        """Voeg een gevalideerd event toe binnen een bestaande atomaire opslagmutatie."""
        logbook = self.data.setdefault(
            "logbook", {"schema_version": 1, "events": []}
        )
        events = logbook.setdefault("events", [])
        record = {
            "id": str(uuid4()),
            "created_at": _utc_now(),
            "event_type": event_type,
            "severity": severity,
            "title": title[:160],
            "message": message[:500],
            "logical_device_name": logical_device_name,
            "reference": reference,
        }
        events.append(record)
        del events[:-500]
        return record

    async def async_add_log_event(
        self,
        *,
        event_type: str,
        severity: str,
        title: str,
        message: str,
        logical_device_name: str | None = None,
        reference: str | None = None,
    ) -> dict[str, Any]:
        """Bewaar een begrensde, expliciete SDM-gebeurtenis zonder ruwe configuratie."""
        if event_type not in {"system", "migration", "recovery", "yaml_proposal"}:
            raise ValueError("Ongeldig SDM-logtype")
        if severity not in {"info", "warning", "error"}:
            raise ValueError("Ongeldig SDM-logniveau")
        for value in (title, message):
            if not isinstance(value, str) or not value.strip():
                raise ValueError("SDM-logtekst ontbreekt")
        record = {
            "id": str(uuid4()),
            "created_at": _utc_now(),
            "event_type": event_type,
            "severity": severity,
            "title": title.strip()[:160],
            "message": message.strip()[:500],
            "logical_device_name": (
                logical_device_name.strip()[:120]
                if isinstance(logical_device_name, str) and logical_device_name.strip()
                else None
            ),
            "reference": (
                reference.strip()[:200]
                if isinstance(reference, str) and reference.strip()
                else None
            ),
        }

        def _append() -> dict[str, Any]:
            logbook = self.data.setdefault(
                "logbook", {"schema_version": 1, "events": []}
            )
            events = logbook.setdefault("events", [])
            events.append(record)
            del events[:-500]
            return record

        return await self._async_persist_change(_append)

    async def async_sync_system_issues(
        self, issues: list[dict[str, Any]]
    ) -> None:
        """Log uitsluitend nieuwe en opgeloste SDM-diagnostische meldingen."""
        safe_issues: dict[str, dict[str, Any]] = {}
        for issue in issues:
            if not isinstance(issue, dict):
                continue
            code = issue.get("code")
            if not isinstance(code, str) or not code:
                continue
            device = issue.get("device") if isinstance(issue.get("device"), str) else ""
            source = issue.get("source") if isinstance(issue.get("source"), str) else ""
            key = "|".join((code, device, source))
            safe_issues[key] = {
                "code": code,
                "level": issue.get("level") if issue.get("level") in {"info", "warning", "error"} else "info",
                "device": device[:120],
                "source": source[:160],
            }

        labels = {
            "mqtt_unavailable": "Zigbee2MQTT niet beschikbaar",
            "z2m_offline": "Zigbee2MQTT bridge offline",
            "fallback_same_device": "Reservebron is hetzelfde apparaat",
            "entity_missing": "SDM-entiteit ontbreekt",
            "source_missing": "Fysieke bron ontbreekt",
            "no_source": "Geen beschikbare fysieke bron",
            "on_fallback": "SDM gebruikt de reservebron",
            "unsupported_devices": "Niet-ondersteunde Zigbee-apparaten",
        }

        def _sync() -> None:
            logbook = self.data.setdefault(
                "logbook", {"schema_version": 1, "events": [], "active_issues": []}
            )
            previous = set(logbook.get("active_issues", []))
            current = set(safe_issues)
            for key in sorted(current - previous):
                issue = safe_issues[key]
                label = labels.get(issue["code"], "SDM-diagnose")
                detail = issue["device"] or issue["source"]
                self._append_log_event(
                    event_type="system",
                    severity=issue["level"],
                    title=label,
                    message=(f"SDM detecteerde: {label}." + (f" Betrokken: {detail}." if detail else "")),
                    logical_device_name=issue["device"] or None,
                    reference=issue["code"],
                )
            for key in sorted(previous - current):
                parts = key.split("|", 2)
                code = parts[0]
                device = parts[1] if len(parts) > 1 else ""
                label = labels.get(code, "SDM-diagnose")
                self._append_log_event(
                    event_type="system",
                    severity="info",
                    title=f"Opgelost: {label}",
                    message=("SDM meldt dat deze situatie niet langer aanwezig is." + (f" Betrokken: {device}." if device else "")),
                    logical_device_name=device or None,
                    reference=code,
                )
            logbook["active_issues"] = sorted(current)

        if set(self.data.get("logbook", {}).get("active_issues", [])) != set(safe_issues):
            await self._async_persist_change(_sync)

    async def async_sync_yaml_proposal(self, plan: dict[str, Any]) -> None:
        """Registreer alleen wijzigingen in het YAML-voorstel, nooit YAML-inhoud."""
        items = plan.get("items", []) if isinstance(plan, dict) else []
        safe_items = [
            {
                "path": item.get("path"),
                "line": item.get("line"),
                "field": item.get("field"),
                "entity_id": item.get("entity_id"),
                "replacement": item.get("replacement"),
                "status": item.get("status"),
                "reason": item.get("reason"),
            }
            for item in items
            if isinstance(item, dict)
        ]
        yaml_reason_counts: dict[str, int] = {}
        for item in items:
            if not isinstance(item, dict) or item.get("status") != "blocked":
                continue
            reason = item.get("reason")
            reason = reason if isinstance(reason, str) and reason else "unknown"
            yaml_reason_counts[reason] = yaml_reason_counts.get(reason, 0) + 1
        yaml_blocked = sum(
            1 for item in items
            if isinstance(item, dict) and item.get("status") == "blocked"
        )
        dashboard_blocked = int(plan.get("dashboard_blocked") or 0)
        summary = {
            "status": plan.get("status", "unknown"),
            "items": safe_items,
            "blocked": int(plan.get("blocked") or 0),
            "ready": int(plan.get("ready") or 0),
            "yaml_blocked": yaml_blocked,
            "dashboard_blocked": dashboard_blocked,
            "other_blocked": max(
                0, int(plan.get("blocked") or 0) - yaml_blocked - dashboard_blocked
            ),
            "yaml_reason_counts": yaml_reason_counts,
        }
        fingerprint = hashlib.sha256(
            json.dumps(summary, sort_keys=True, ensure_ascii=False).encode("utf-8")
        ).hexdigest()
        has_proposal = bool(safe_items or summary["blocked"] or summary["ready"])

        def _sync() -> None:
            logbook = self.data.setdefault(
                "logbook", {"schema_version": 1, "events": [], "active_issues": []}
            )
            previous = logbook.get("yaml_proposal_fingerprint")
            if has_proposal and previous != fingerprint:
                self._append_log_event(
                    event_type="yaml_proposal",
                    severity="warning" if summary["blocked"] else "info",
                    title="YAML-migratievoorstel bijgewerkt",
                    message=(
                        f"SDM heeft een voorstel opgesteld: {summary['ready']} klaar voor controle, "
                        f"{summary['blocked']} geblokkeerd. "
                        f"Verdeling: YAML {summary['yaml_blocked']}, dashboards "
                        f"{summary['dashboard_blocked']}, overige "
                        f"{summary['other_blocked']}. "
                        + (
                            "YAML-redenen: "
                            + ", ".join(
                                f"{reason}={count}"
                                for reason, count in sorted(
                                    summary["yaml_reason_counts"].items(),
                                    key=lambda pair: (-pair[1], pair[0])
                                )[:5]
                            )
                            + ". "
                            if summary["yaml_reason_counts"] else ""
                        )
                        + "Er is niets automatisch aangepast."
                    ),
                    reference=fingerprint[:16],
                )
                logbook["yaml_proposal_fingerprint"] = fingerprint
            elif not has_proposal and previous:
                self._append_log_event(
                    event_type="yaml_proposal",
                    severity="info",
                    title="YAML-migratievoorstel niet langer actief",
                    message="SDM heeft geen openstaand YAML-migratievoorstel meer.",
                    reference=str(previous)[:16],
                )
                logbook["yaml_proposal_fingerprint"] = None

        logbook = self.data.get("logbook", {})
        previous = logbook.get("yaml_proposal_fingerprint") if isinstance(logbook, dict) else None
        if (has_proposal and previous != fingerprint) or (not has_proposal and previous):
            await self._async_persist_change(_sync)

    async def async_clear_log_events(self) -> int:
        """Wis uitsluitend de zichtbare logboekgebeurtenissen; behoud actieve diagnoses."""
        def _clear() -> int:
            logbook = self.data.setdefault(
                "logbook", {"schema_version": 1, "events": [], "active_issues": []}
            )
            events = logbook.get("events", [])
            removed = len(events) if isinstance(events, list) else 0
            logbook["events"] = []
            return removed

        return await self._async_persist_change(_clear)

    def list_log_events(self, limit: int = 500) -> list[dict[str, Any]]:
        """Geef uitsluitend expliciet geregistreerde SDM-gebeurtenissen terug."""
        logbook = self.data.get("logbook", {})
        events = logbook.get("events", []) if isinstance(logbook, dict) else []
        valid = [
            copy.deepcopy(event)
            for event in events
            if isinstance(event, dict)
            and isinstance(event.get("id"), str)
            and event.get("severity") in {"info", "warning", "error"}
        ]
        return list(reversed(valid[-max(1, min(int(limit), 500)):]))

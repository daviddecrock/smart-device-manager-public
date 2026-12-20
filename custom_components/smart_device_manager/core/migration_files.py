"""Safe filesystem operations for reversible YAML migrations.

This module owns validated snapshots, full-file preparation, atomic replacement,
and rollback restoration. Transaction orchestration remains in migration_execution.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import stat
import tempfile
import time
import yaml
from pathlib import Path, PurePosixPath
from typing import Any

from .migration_errors import MigrationFileError
from .rollback_current_source import (
    assess_current_source_compatibility,
    source_entity_capabilities,
    required_capabilities_for_action,
)
from .migration_rollback import (
    _dashboard_storage_config_sha256,
    _merge_dashboard_storage_config,
    _merge_yaml_rollback_text,
    _merge_yaml_rollback_text_by_entity_mapping,
    _merge_yaml_rollback_text_by_reference_paths,
    _revert_added_sdm_references,
)


def _sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


_LOGGER = logging.getLogger(__name__)

STALE_MIGRATION_TEMP_AGE_SECONDS = 24 * 60 * 60


def cleanup_stale_migration_temps(
    config_dir: str | Path,
    *,
    min_age_seconds: int = STALE_MIGRATION_TEMP_AGE_SECONDS,
) -> int:
    """Remove only old, regular SDM atomic-write leftovers under config_dir.

    A process killed before os.replace() can leave its uniquely named temporary
    file behind. Keep recent files untouched so a concurrent writer is never
    mistaken for an orphan; do not follow symlinked directories or files.
    """
    if (
        not isinstance(min_age_seconds, int)
        or isinstance(min_age_seconds, bool)
        or min_age_seconds < 0
    ):
        raise ValueError("min_age_seconds must be a non-negative integer")
    root = Path(config_dir).resolve(strict=True)
    cutoff = time.time() - min_age_seconds
    removed = 0
    for directory, dirnames, filenames in os.walk(root, followlinks=False):
        base = Path(directory)
        dirnames[:] = [
            name for name in dirnames
            if not (base / name).is_symlink()
        ]
        for name in filenames:
            if not (name.startswith(".sdm-migration-") and name.endswith(".tmp")):
                continue
            candidate = base / name
            try:
                info = candidate.lstat()
                if (
                    not stat.S_ISREG(info.st_mode)
                    or info.st_nlink != 1
                    or info.st_mtime > cutoff
                ):
                    continue
                candidate.unlink()
                removed += 1
            except FileNotFoundError:
                continue
            except OSError:
                # Cleanup is best-effort; the migration itself will still
                # perform its own path and content checks before writing.
                continue
    return removed


def _resolved_paths_equal(first: str | Path, second: str | Path) -> bool:
    """Compare resolved paths; call from an executor to avoid blocking the event loop."""
    return Path(first).resolve() == Path(second).resolve()


def _safe_file_path(config_dir: str | Path, relative_path: str) -> Path:
    """Resolve a config-relative regular file without traversing symlinks."""
    if not isinstance(relative_path, str) or not relative_path or "\\" in relative_path:
        raise MigrationFileError("invalid_relative_path")
    relative = PurePosixPath(relative_path)
    if relative.is_absolute() or any(part in {"", ".", ".."} for part in relative.parts):
        raise MigrationFileError("path_outside_config")

    root = Path(config_dir).resolve(strict=True)
    candidate = root
    for part in relative.parts:
        candidate = candidate / part
        try:
            info = candidate.lstat()
        except FileNotFoundError as err:
            raise MigrationFileError("file_unavailable") from err
        if stat.S_ISLNK(info.st_mode):
            raise MigrationFileError("symlink_path_excluded")
    try:
        candidate.relative_to(root)
    except ValueError as err:
        raise MigrationFileError("path_outside_config") from err
    info = candidate.stat(follow_symlinks=False)
    if not stat.S_ISREG(info.st_mode):
        raise MigrationFileError("file_not_regular")
    if info.st_nlink > 1:
        raise MigrationFileError("hardlink_file_excluded")
    return candidate


def _invalidate_dashboard_store_cache(store: Any) -> None:
    """Invalidate Home Assistant's Store cache across supported Core versions."""
    io = getattr(store, "_io", None)
    invalidate_cache = getattr(io, "async_invalidate_cache", None)
    if callable(invalidate_cache):
        invalidate_cache()
    manager = getattr(store, "_manager", None)
    invalidate = getattr(manager, "async_invalidate", None)
    if callable(invalidate):
        invalidate(store.key)


def _read_safe_snapshot_with_path(
    config_dir: str | Path, relative_path: str
) -> tuple[Path, bytes, int]:
    """Resolve and read a validated snapshot, retaining its path for identity checks."""
    path = _safe_file_path(config_dir, relative_path)
    content, mode = _read_snapshot(path)
    return path, content, mode


def _read_safe_snapshot(
    config_dir: str | Path, relative_path: str
) -> tuple[bytes, int]:
    """Resolve and read a validated SDM file snapshot in an executor."""
    _path, content, mode = _read_safe_snapshot_with_path(
        config_dir, relative_path
    )
    return content, mode


def _read_snapshot(path: Path) -> tuple[bytes, int]:
    """Read one regular file and reject identity or content changes mid-read."""
    descriptor: int | None = None
    try:
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(path, flags)
        before = os.fstat(descriptor)
        if not stat.S_ISREG(before.st_mode) or before.st_nlink > 1:
            raise MigrationFileError("file_identity_not_safe")
        path_before = path.stat(follow_symlinks=False)
        if not os.path.samestat(before, path_before):
            raise MigrationFileError("file_changed_during_read")
        chunks: list[bytes] = []
        while True:
            chunk = os.read(descriptor, 65536)
            if not chunk:
                break
            chunks.append(chunk)
        content = b"".join(chunks)
        after = os.fstat(descriptor)
        path_after = path.stat(follow_symlinks=False)
        if (
            not os.path.samestat(before, after)
            or not os.path.samestat(after, path_after)
            or before.st_size != after.st_size
            or before.st_mtime_ns != after.st_mtime_ns
            or before.st_ctime_ns != after.st_ctime_ns
            or len(content) != after.st_size
        ):
            raise MigrationFileError("file_changed_during_read")
        return content, stat.S_IMODE(after.st_mode)
    except OSError as err:
        raise MigrationFileError("file_read_error") from err
    finally:
        if descriptor is not None:
            os.close(descriptor)


def prepare_yaml_file_changes(
    config_dir: str | Path, plan_items: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Build full-file before/after snapshots; never write to disk."""
    grouped: dict[str, list[dict[str, Any]]] = {}
    for item in plan_items:
        if not isinstance(item, dict) or item.get("status") != "ready":
            raise MigrationFileError("plan_contains_non_ready_item")
        relative_path = item.get("path")
        if not isinstance(relative_path, str) or not relative_path:
            raise MigrationFileError("invalid_relative_path")
        grouped.setdefault(relative_path, []).append(item)

    prepared: list[dict[str, Any]] = []
    for relative_path in sorted(grouped):
        path = _safe_file_path(config_dir, relative_path)
        raw, mode = _read_snapshot(path)
        try:
            original = raw.decode("utf-8")
        except UnicodeDecodeError as err:
            raise MigrationFileError("file_not_utf8") from err

        replacements = sorted(
            grouped[relative_path], key=lambda item: item["start_index"]
        )
        previous_end = -1
        migrated = original
        prepared_replacements: list[tuple[int, int, str]] = []
        for item in replacements:
            start = item.get("start_index")
            end = item.get("end_index")
            source = item.get("entity_id")
            replacement = item.get("replacement")
            style = item.get("style")
            if (
                not isinstance(start, int)
                or not isinstance(end, int)
                or start < 0
                or end <= start
                or end > len(original)
                or start < previous_end
                or not isinstance(source, str)
                or not isinstance(replacement, str)
            ):
                raise MigrationFileError("stale_or_overlapping_source_span")

            source_span = original[start:end]
            replacement_span = replacement
            if source_span == source:
                pass
            elif source_span in {f"'{source}'", f'"{source}"'}:
                pass
            elif style in {"|", ">"}:
                # Preserve the original block indicator, indentation and
                # chomping modifiers. Only replace a single exact scalar
                # value, then parse both versions to prove their meaning.
                try:
                    parsed_source = yaml.safe_load(source_span)
                    if (
                        parsed_source != source
                        or source_span.count(source) != 1
                        or replacement != item.get("target_entity_id")
                    ):
                        raise MigrationFileError("stale_or_overlapping_source_span")
                    replacement_span = source_span.replace(source, replacement, 1)
                    parsed_replacement = yaml.safe_load(replacement_span)
                    if parsed_replacement != replacement:
                        raise MigrationFileError("migrated_yaml_invalid")
                except (yaml.YAMLError, RecursionError) as err:
                    raise MigrationFileError("stale_or_overlapping_source_span") from err
            else:
                raise MigrationFileError("stale_or_overlapping_source_span")

            prepared_replacements.append((start, end, replacement_span))
            previous_end = end

        # Apply from right to left so earlier offsets remain valid.
        for start, end, replacement_span in reversed(prepared_replacements):
            migrated = migrated[:start] + replacement_span + migrated[end:]
        try:
            yaml.compose(migrated, Loader=yaml.SafeLoader)
        except (yaml.YAMLError, RecursionError) as err:
            raise MigrationFileError("migrated_yaml_invalid") from err
        migrated_bytes = migrated.encode("utf-8")
        prepared.append(
            {
                "path": relative_path,
                "original_text": original,
                "migrated_text": migrated,
                "original_sha256": _sha256(raw),
                "migrated_sha256": _sha256(migrated_bytes),
                "mode": mode,
            }
        )
    if not prepared:
        raise MigrationFileError("empty_migration")
    return prepared


def _atomic_replace(
    path: Path, content: bytes, mode: int, expected_current_sha256: str
) -> None:
    """Replace one file atomically only while its current bytes match expectation."""
    current, _ = _read_snapshot(path)
    if _sha256(current) != expected_current_sha256:
        raise MigrationFileError("file_changed_since_preflight")

    descriptor, temporary_name = tempfile.mkstemp(
        prefix=".sdm-migration-", suffix=".tmp", dir=path.parent
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, mode)
        # Re-check immediately before replacement; never overwrite later edits.
        current, _ = _read_snapshot(path)
        if _sha256(current) != expected_current_sha256:
            raise MigrationFileError("file_changed_before_replace")
        os.replace(temporary, path)
        directory_fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass


def apply_prepared_yaml_changes(
    config_dir: str | Path, prepared: list[dict[str, Any]]
) -> dict[str, Any]:
    """Preflight every file, then atomically replace each complete YAML file."""
    paths: list[tuple[Path, dict[str, Any]]] = []
    for item in prepared:
        path = _safe_file_path(config_dir, item["path"])
        current, _ = _read_snapshot(path)
        if _sha256(current) != item["original_sha256"]:
            raise MigrationFileError("file_changed_after_backup")
        paths.append((path, item))

    written: list[str] = []
    for path, item in paths:
        write_started = time.perf_counter()
        _LOGGER.info(
            "SDM migration file replacement started: path=%s",
            item["path"],
        )
        try:
            _atomic_replace(
                path,
                item["migrated_text"].encode("utf-8"),
                item["mode"],
                item["original_sha256"],
            )
        except BaseException:
            _LOGGER.exception(
                "SDM migration file replacement failed: path=%s duration_ms=%.1f",
                item["path"], (time.perf_counter() - write_started) * 1000,
            )
            raise
        _LOGGER.info(
            "SDM migration file replacement completed: path=%s duration_ms=%.1f",
            item["path"], (time.perf_counter() - write_started) * 1000,
        )
        written.append(item["path"])

    for path, item in paths:
        current, _ = _read_snapshot(path)
        if _sha256(current) != item["migrated_sha256"]:
            raise MigrationFileError("post_write_verification_failed")
    return {"success": True, "written_files": written}


def _yaml_reference_root_item_exists(
    text: str, reference: dict[str, Any]
) -> bool | None:
    """Return whether the referenced YAML root item still exists; None if unknown."""
    root_item_id = reference.get("root_item_id")
    if not isinstance(root_item_id, str) or not root_item_id:
        return True
    try:
        root = yaml.safe_load(text)
    except (yaml.YAMLError, RecursionError):
        return None
    if isinstance(root, list):
        return any(
            isinstance(item, dict) and item.get("id") == root_item_id
            for item in root
        )
    if isinstance(root, dict):
        return root_item_id in root or root.get("id") == root_item_id
    return None


def _reference_action_capabilities(
    text: str, field: Any
) -> tuple[set[str] | None, str]:
    """Resolve the current service action for a YAML entity/device reference."""
    if not isinstance(field, str) or not field:
        return None, "entity"
    parts: list[str | int] = []
    # Match bracketed list indexes before plain mapping keys. Otherwise
    # the generic key alternative consumes the digits in "[0]" as a string,
    # causing traversal to stop before the action and incorrectly classifying
    # every indexed automation action as having unknown capabilities.
    for match in re.finditer(r"\[(\d+)\]|([A-Za-z0-9_-]+)", field):
        token = match.group(1) if match.group(1) is not None else match.group(2)
        parts.append(int(token) if match.group(1) is not None else token)
    if not parts:
        return None, "entity"
    try:
        root = yaml.safe_load(text)
    except (yaml.YAMLError, RecursionError):
        return None, "action" if "action" in field else "entity"

    value: Any = root
    ancestors: list[dict[str, Any]] = []
    for part in parts:
        if isinstance(value, dict):
            if "action" in value and isinstance(value.get("action"), str):
                ancestors.append(value)
            if "service" in value and isinstance(value.get("service"), str):
                ancestors.append(value)
            if (
                isinstance(value.get("domain"), str)
                and isinstance(value.get("type"), str)
            ):
                ancestors.append(value)
            if not isinstance(part, str) or part not in value:
                break
            value = value[part]
        elif isinstance(value, list):
            if not isinstance(part, int) or part < 0 or part >= len(value):
                break
            value = value[part]
        else:
            break
    device_action_services = {
        ("cover", "open"): "open_cover",
        ("cover", "close"): "close_cover",
        ("cover", "stop"): "stop_cover",
        ("cover", "set_position"): "set_cover_position",
        ("cover", "open_tilt"): "open_cover_tilt",
        ("cover", "close_tilt"): "close_cover_tilt",
        ("cover", "stop_tilt"): "stop_cover_tilt",
        ("cover", "set_tilt_position"): "set_cover_tilt_position",
        ("light", "turn_on"): "turn_on",
        ("light", "turn_off"): "turn_off",
        ("light", "toggle"): "toggle",
        ("switch", "turn_on"): "turn_on",
        ("switch", "turn_off"): "turn_off",
        ("switch", "toggle"): "toggle",
        ("climate", "set_temperature"): "set_temperature",
    }
    for action in reversed(ancestors):
        required = required_capabilities_for_action(action)
        if required is not None:
            return required, "action"
        domain = action.get("domain")
        action_type = action.get("type")
        if isinstance(domain, str) and isinstance(action_type, str):
            service_name = device_action_services.get((domain, action_type))
            if service_name is None:
                return None, "action"
            device_action = {
                "action": f"{domain}.{service_name}",
                "data": {
                    key: value
                    for key, value in action.items()
                    if key not in {"domain", "type", "device_id", "entity_id"}
                },
            }
            return required_capabilities_for_action(device_action), "action"
        return None, "action"
    if "action" in field.casefold():
        return None, "action"
    return None, "entity"


def _prepare_current_source_reference(
    reference: dict[str, Any],
    current_source_inventory: dict[str, dict[str, Any]],
    source_capability_snapshots: dict[str, Any],
) -> dict[str, Any] | None:
    """Set a safe current-source restore target or mark the reference for review."""
    reference_type = reference.get("reference_type", "entity_id")
    logical_entity_id = reference.get("target_entity_name")
    if not isinstance(logical_entity_id, str) or not logical_entity_id:
        if reference_type in {"entity_id", "entity_registry_id"}:
            logical_entity_id = reference.get("target_entity_id")
    source_entity_id = reference.get("source_entity_name")
    if not isinstance(source_entity_id, str) or not source_entity_id:
        source_entity_id = (
            reference.get("restore_entity_id")
            if reference.get("preexisting") is True
            else reference.get("entity_id")
        )

    current = (
        current_source_inventory.get(logical_entity_id)
        if isinstance(logical_entity_id, str)
        else None
    )
    original_snapshot = (
        source_capability_snapshots.get(source_entity_id)
        if isinstance(source_entity_id, str)
        else None
    )
    current_snapshot = current.get("snapshot") if isinstance(current, dict) else None
    required_value = reference.get("required_capabilities")
    required = (
        set(required_value)
        if isinstance(required_value, list)
        and all(isinstance(item, str) for item in required_value)
        else None
    )
    reference_kind = reference.get("reference_kind", "entity")
    if required is None and reference_kind != "action":
        source_capabilities = source_entity_capabilities(original_snapshot)
        base_capabilities = {
            "light", "switch", "cover", "climate", "fan", "lock",
            "motion", "contact", "temperature", "humidity", "power",
            "energy", "illuminance", "pressure", "sensor", "binary_sensor",
        }
        required = (
            source_capabilities.intersection(base_capabilities)
            if source_capabilities is not None
            else None
        )
    assessment = assess_current_source_compatibility(
        original_snapshot,
        current_snapshot,
        required_capabilities=required,
        reference_kind=reference_kind,
        require_complete=reference_type == "device_id",
    )
    target_key = {
        "device_id": "device_id",
        "entity_registry_id": "entity_registry_id",
    }.get(reference_type, "entity_id")
    restore_target = current.get(target_key) if isinstance(current, dict) else None
    if (
        assessment.get("status") == "compatible"
        and isinstance(restore_target, str)
        and restore_target
    ):
        reference["restore_entity_id"] = restore_target
        reference["current_source_entity_id"] = current.get("entity_id")
        reference["current_source_compatibility"] = "compatible"
        return None

    reason = assessment.get("reason") or "rollback_current_source_target_unavailable"
    if assessment.get("status") == "compatible":
        reason = "rollback_current_source_target_unavailable"
    reference["rollback_action"] = "skip"
    reference["rollback_skip_reason"] = reason
    reference["rollback_missing_capabilities"] = assessment.get(
        "missing_capabilities", []
    )
    reference["rollback_original_value"] = assessment.get("original")
    reference["rollback_current_value"] = assessment.get("current")
    reference["manual_review"] = True
    reference["current_source_entity_id"] = (
        current.get("entity_id") if isinstance(current, dict) else None
    )
    path = reference.get("path")
    automation_id = reference.get("root_item_id")
    edit_url = None
    if (
        isinstance(path, str)
        and PurePosixPath(path).name == "automations.yaml"
        and isinstance(automation_id, str)
        and automation_id
    ):
        edit_url = f"/config/automation/edit/{automation_id}"
    if isinstance(automation_id, str) and automation_id:
        reference["automation_id"] = automation_id
    if edit_url:
        reference["edit_url"] = edit_url
    return {
        "item_id": reference.get("item_id"),
        "path": path,
        "field": reference.get("field") or reference.get("location"),
        "entity_id": reference.get("entity_id"),
        "target_entity_id": reference.get("target_entity_id"),
        "current_source_entity_id": reference.get("current_source_entity_id"),
        "automation_id": automation_id,
        **({"edit_url": edit_url} if edit_url else {}),
        "status": "skipped",
        "reason": reason,
        "missing_capabilities": assessment.get("missing_capabilities", []),
        "original_value": assessment.get("original"),
        "current_value": assessment.get("current"),
        "manual_review": True,
    }


def restore_yaml_backups(
    config_dir: str | Path,
    files: list[dict[str, Any]],
    revert_added_sdm_references: bool = False,
    mappings: list[dict[str, str]] | None = None,
    previous_file_results: list[dict[str, Any]] | None = None,
    restore_preexisting_sdm_references: bool = False,
    keep_current_source: bool = False,
    current_source_inventory: dict[str, dict[str, Any]] | None = None,
    source_capability_snapshots: dict[str, Any] | None = None,
    manual_source_mappings: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Restore each file independently and report every partial outcome."""
    file_paths = [item.get("path") for item in files]
    if len(file_paths) != len(set(file_paths)):
        raise MigrationFileError("duplicate_transaction_path")

    restored: list[str] = []
    already_original: list[str] = []
    already_restored: list[str] = []
    merged_files: list[str] = []
    previous_by_path = {
        entry["path"]: entry
        for entry in (previous_file_results or [])
        if isinstance(entry, dict) and isinstance(entry.get("path"), str)
    }
    previous_successes = {
        path: entry
        for path, entry in previous_by_path.items()
        if entry.get("status") in {"restored", "already_original", "already_restored"}
        and isinstance(entry.get("result_sha256"), str)
    }
    failed_files: list[dict[str, Any]] = []
    file_results: list[dict[str, Any]] = []

    for item in files:
        file_path = item.get("path", "<unknown>")
        previous = previous_by_path.get(file_path)
        if (
            item.get("kind") == "dashboard_storage"
            and isinstance(previous, dict)
            and previous.get("status") == "skipped"
            and previous.get("reason")
            == "dashboard_storage_file_missing_manual_backup_required"
        ):
            # Once a storage dashboard file was absent during rollback, SDM
            # must never recreate it from its migration backup. Even if the
            # user later restores it from a Home Assistant backup, leave it
            # untouched and retain the explicit manual-recovery outcome.
            file_results.append({
                "path": file_path,
                "status": "skipped",
                "reason": "dashboard_storage_file_missing_manual_backup_required",
            })
            continue
        try:
            path = _safe_file_path(config_dir, item["path"])
            original = item["original_text"].encode("utf-8")
            if _sha256(original) != item["original_sha256"]:
                raise MigrationFileError("backup_checksum_mismatch")
            current, _ = _read_snapshot(path)
            current_hash = _sha256(current)
            previous = previous_successes.get(item["path"])
            if previous is not None and current_hash == previous["result_sha256"]:
                already_restored.append(item["path"])
                file_result = {
                    "path": item["path"],
                    "status": "already_restored",
                    "result_sha256": current_hash,
                }
                if isinstance(previous.get("reference_results"), list):
                    file_result["reference_results"] = previous["reference_results"]
                file_results.append(file_result)
                continue
            # A file that is already byte-for-byte original needs no per-reference
            # merge unless the user explicitly chose to restore pre-existing SDM
            # references too; those references are part of the original snapshot.
            preexisting_references = item.get("preexisting_sdm_references")
            has_preexisting_references = (
                isinstance(preexisting_references, list)
                and bool(preexisting_references)
            )
            if (
                current_hash == item["original_sha256"]
                and not keep_current_source
                and not (
                    restore_preexisting_sdm_references
                    and has_preexisting_references
                )
            ):
                already_original.append(item["path"])
                file_result = {
                    "path": item["path"],
                    "status": "already_original",
                    "result_sha256": current_hash,
                }
                if has_preexisting_references:
                    file_result["reference_results"] = [
                        {
                            key: reference[key]
                            for key in (
                                "item_id", "field", "entity_id",
                                "target_entity_id", "restore_entity_id",
                            )
                            if key in reference
                        } | {"status": "preserved", "preexisting": True}
                        for reference in preexisting_references
                    ]
                file_results.append(file_result)
                continue

            rollback_references = [
                dict(reference)
                for reference in (item.get("rollback_references") or [])
                if isinstance(reference, dict)
            ]
            if restore_preexisting_sdm_references:
                preexisting_references = item.get("preexisting_sdm_references")
                if isinstance(preexisting_references, list):
                    rollback_references.extend(
                        dict(reference)
                        for reference in preexisting_references
                        if isinstance(reference, dict)
                    )
            current_source_manual_items: list[dict[str, Any]] = []
            if (
                keep_current_source
                and revert_added_sdm_references
                and item.get("kind", "yaml_file") in {"yaml_file", "yaml_dashboard"}
            ):
                current_text_for_added = current.decode("utf-8", errors="replace")
                for mapping in manual_source_mappings or []:
                    target = mapping.get("sdm_entity_id")
                    source = mapping.get("original_entity_id")
                    if (
                        not isinstance(target, str) or not target
                        or not isinstance(source, str) or not source
                    ):
                        continue
                    target_count = len(re.findall(
                        rf"(?<![A-Za-z0-9_]){re.escape(target)}(?![A-Za-z0-9_])",
                        current_text_for_added,
                    ))
                    tracked_count = sum(
                        1 for reference in rollback_references
                        if reference.get("target_entity_id") == target
                    )
                    additional_count = target_count - tracked_count
                    if additional_count <= 0:
                        continue
                    synthetic_id = hashlib.sha256(
                        f"{item.get('path')}:{target}:current-source".encode("utf-8")
                    ).hexdigest()[:16]
                    rollback_references.append({
                        "item_id": synthetic_id,
                        "path": item.get("path"),
                        "field": "additional SDM reference (exact path not in migration snapshot)",
                        "entity_id": source,
                        "target_entity_id": target,
                        "current_source_entity_id": mapping.get(
                            "current_source_entity_id"
                        ),
                        "rollback_action": "skip",
                        "rollback_skip_reason": mapping.get(
                            "reason",
                            "rollback_current_source_manual_review_required",
                        ),
                        "rollback_missing_capabilities": mapping.get(
                            "missing_capabilities", []
                        ),
                        "additional_count": additional_count,
                        "manual_review": True,
                    })
            if keep_current_source:
                for reference in rollback_references:
                    if item.get("kind", "yaml_file") in {"yaml_file", "yaml_dashboard"}:
                        # Path may already contain the filename from the
                        # migration manifest; rollback requires the YAML field path.
                        reference["path"] = reference.get("field")
                    else:
                        reference.setdefault("path", item.get("path"))
                    if item.get("kind") in {"yaml_file", "yaml_dashboard"}:
                        root_exists = _yaml_reference_root_item_exists(
                            current.decode("utf-8", errors="replace"), reference
                        )
                        if root_exists is False:
                            # The user deleted this automation/script. The normal
                            # rollback path records skipped_deleted and never recreates it.
                            continue
                        required_capabilities, reference_kind = (
                            _reference_action_capabilities(
                                current.decode("utf-8", errors="replace"),
                                reference.get("field"),
                            )
                        )
                        # Persist capabilities in the list format consumed by
                        # _prepare_current_source_reference. The parser returns
                        # a set for efficient comparisons; assigning it directly
                        # makes the compatibility check treat it as unknown.
                        reference["required_capabilities"] = (
                            sorted(required_capabilities)
                            if required_capabilities is not None
                            else None
                        )
                        reference["reference_kind"] = reference_kind
                    manual_item = _prepare_current_source_reference(
                        reference,
                        current_source_inventory or {},
                        source_capability_snapshots or {},
                    )
                    if manual_item is not None:
                        current_source_manual_items.append(manual_item)
            if (
                item.get("kind", "yaml_file") in {"yaml_file", "yaml_dashboard"}
                and rollback_references
            ):
                try:
                    current_text = current.decode("utf-8")
                except UnicodeDecodeError as err:
                    raise MigrationFileError("rollback_conflict_file_changed") from err
                previous_result = previous_by_path.get(item["path"], {})
                merged_text, reference_results = (
                    _merge_yaml_rollback_text_by_reference_paths(
                        original.decode("utf-8"),
                        item.get("migrated_text", ""),
                        current_text,
                        rollback_references,
                        previous_result.get("reference_results", []),
                    )
                )
                if restore_preexisting_sdm_references and has_preexisting_references:
                    preexisting_by_id = {
                        reference["item_id"]: reference
                        for reference in preexisting_references
                        if isinstance(reference, dict)
                        and isinstance(reference.get("item_id"), str)
                    }
                    for reference_result in reference_results:
                        manifest_reference = preexisting_by_id.get(
                            reference_result.get("item_id")
                        )
                        if manifest_reference is not None:
                            reference_result["preexisting"] = True
                            reference_result["restore_entity_id"] = manifest_reference.get(
                                "restore_entity_id"
                            )
                            reference_result["reference_type"] = manifest_reference.get(
                                "reference_type"
                            )
                if (
                    not restore_preexisting_sdm_references
                    and has_preexisting_references
                ):
                    reference_results.extend(
                        {
                            key: reference[key]
                            for key in (
                                "item_id", "field", "entity_id",
                                "target_entity_id", "restore_entity_id",
                            )
                            if key in reference
                        } | {"status": "preserved", "preexisting": True}
                        for reference in preexisting_references
                    )
                if revert_added_sdm_references:
                    merged_text, _ = _revert_added_sdm_references(
                        item.get("migrated_text", ""), merged_text, mappings or []
                    )
                restore_bytes = merged_text.encode("utf-8")
                target_hash = _sha256(restore_bytes)
                if target_hash != current_hash:
                    _atomic_replace(path, restore_bytes, item["mode"], current_hash)
                    current_after, _ = _read_snapshot(path)
                    if _sha256(current_after) != target_hash:
                        raise MigrationFileError("rollback_verification_failed")
                failed_references = [
                    reference for reference in reference_results
                    if reference.get("status") == "failed"
                    or (
                        reference.get("status") == "skipped"
                        and reference.get("manual_review") is True
                    )
                ]
                restored_references = [
                    reference for reference in reference_results
                    if reference.get("status") in {"restored", "already_restored"}
                ]
                if failed_references:
                    if any(reference.get("status") == "restored" for reference in restored_references):
                        restored.append(item["path"])
                        if target_hash != item["original_sha256"]:
                            merged_files.append(item["path"])
                    elif restored_references:
                        already_restored.append(item["path"])
                    failure_details = {
                        "failed_references": failed_references,
                        "restored_reference_ids": [
                            reference["item_id"] for reference in restored_references
                            if isinstance(reference.get("item_id"), str)
                        ],
                    }
                    failed_files.append({
                        "path": item["path"],
                        "reason": "rollback_partial_restore",
                        "details": failure_details,
                    })
                    file_results.append({
                        "path": item["path"],
                        "status": "partial" if restored_references else "failed",
                        "reason": "rollback_partial_restore",
                        "reference_results": reference_results,
                        "result_sha256": target_hash,
                        "details": failure_details,
                    })
                else:
                    if target_hash == current_hash:
                        already_restored.append(item["path"])
                        file_status = "already_restored"
                    else:
                        restored.append(item["path"])
                        if target_hash != item["original_sha256"]:
                            merged_files.append(item["path"])
                        file_status = "restored"
                    file_results.append({
                        "path": item["path"],
                        "status": file_status,
                        "reference_results": reference_results,
                        "result_sha256": target_hash,
                    })
                continue

            restore_bytes = original
            if current_hash != item["migrated_sha256"] or (
                keep_current_source
                and item.get("kind") == "dashboard_storage"
                and rollback_references
            ):
                if item.get("kind", "yaml_file") in {"yaml_file", "yaml_dashboard"}:
                    try:
                        current_text = current.decode("utf-8")
                    except UnicodeDecodeError as err:
                        raise MigrationFileError("rollback_conflict_file_changed") from err
                    merged_text = None
                    if item.get("kind", "yaml_file") == "yaml_file":
                        merged_text = _merge_yaml_rollback_text_by_entity_mapping(
                            item["original_text"],
                            item.get("migrated_text", ""),
                            current_text,
                            mappings or [],
                            revert_added_sdm_references=revert_added_sdm_references,
                        )
                    if merged_text is None:
                        if PurePosixPath(item["path"]).name == "automations.yaml":
                            # Automation rollback must never fall back to a
                            # whole-file diff. A deleted or independently
                            # edited automation is outside this device's
                            # rollback scope; only stable-ID, entity-mapping
                            # recovery may change this file.
                            raise MigrationFileError(
                                "rollback_automation_reference_scope_unavailable",
                                details={
                                    "path": item["path"],
                                    "mapping_count": len(mappings or []),
                                },
                            )
                        if (
                            revert_added_sdm_references
                            and item.get("kind", "yaml_file") == "yaml_file"
                        ):
                            current_text, _reverted_count = _revert_added_sdm_references(
                                item.get("migrated_text", ""),
                                current_text,
                                mappings or [],
                            )
                        merged_text = _merge_yaml_rollback_text(
                            item["original_text"], item.get("migrated_text", ""), current_text
                        )
                    if merged_text is None:
                        raise MigrationFileError(
                            "rollback_conflict_file_changed",
                            details={
                                "path": item["path"],
                                "original_sha256": item["original_sha256"],
                                "expected_migrated_sha256": item["migrated_sha256"],
                                "current_sha256": current_hash,
                                "current_matches_original": False,
                                "merge_conflict": True,
                            },
                        )
                    restore_bytes = merged_text.encode("utf-8")
                elif item.get("kind") == "dashboard_storage":
                    try:
                        original_envelope = json.loads(item["original_text"])
                        current_envelope = json.loads(current.decode("utf-8"))
                        original_config = original_envelope["data"]["config"]
                        current_config = current_envelope["data"]["config"]
                        if isinstance(item.get("rollback_references"), list):
                            dashboard_manual_results: list[dict[str, Any]] = []
                            merged_config = _merge_dashboard_storage_config(
                                original_config,
                                current_config,
                                rollback_references,
                                item.get("migrated_config_sha256", ""),
                                dashboard_manual_results,
                            )
                            current_source_manual_items = dashboard_manual_results
                            current_envelope["data"]["config"] = merged_config
                            restore_bytes = json.dumps(
                                current_envelope, ensure_ascii=False, separators=(",", ":")
                            ).encode("utf-8")
                        else:
                            # Legacy transactions lack path-level references. They
                            # can only be restored when the complete config is
                            # still exactly the SDM-migrated config.
                            current_config_hash = _dashboard_storage_config_sha256(current)
                            expected_config_hash = item.get("migrated_config_sha256")
                            if not expected_config_hash or current_config_hash != expected_config_hash:
                                raise MigrationFileError("rollback_conflict_file_changed")
                    except (UnicodeDecodeError, TypeError, ValueError, KeyError) as err:
                        if isinstance(err, MigrationFileError):
                            raise
                        raise MigrationFileError("rollback_conflict_file_changed") from err
                else:
                    raise MigrationFileError(
                        "rollback_conflict_file_changed",
                        details={
                            "path": item["path"],
                            "original_sha256": item["original_sha256"],
                            "expected_migrated_sha256": item["migrated_sha256"],
                            "current_sha256": current_hash,
                            "current_matches_original": False,
                        },
                    )

            target_hash = _sha256(restore_bytes)
            _atomic_replace(path, restore_bytes, item["mode"], current_hash)
            current_after, _ = _read_snapshot(path)
            if _sha256(current_after) != target_hash:
                raise MigrationFileError("rollback_verification_failed")
            restored.append(item["path"])
            if target_hash != item["original_sha256"]:
                merged_files.append(item["path"])
            if current_source_manual_items:
                failure_details = {
                    "manual_review_items": current_source_manual_items,
                }
                failed_files.append({
                    "path": item["path"],
                    "reason": "rollback_manual_review_required",
                    "details": failure_details,
                })
                file_results.append({
                    "path": item["path"],
                    "status": "partial",
                    "reason": "rollback_manual_review_required",
                    "reference_results": current_source_manual_items,
                    "details": failure_details,
                    "result_sha256": target_hash,
                })
            else:
                file_results.append({
                    "path": item["path"],
                    "status": "restored",
                    "merged": target_hash != item["original_sha256"],
                    "result_sha256": target_hash,
                })
        except MigrationFileError as err:
            reason = str(err) or type(err).__name__
            if reason == "file_unavailable" and item.get("kind") == "dashboard_storage":
                # A missing .storage dashboard is intentionally not restored
                # from SDM's migration backup. Recovery, if needed, belongs
                # to the user's Home Assistant backup.
                file_results.append({
                    "path": file_path,
                    "status": "skipped",
                    "reason": "dashboard_storage_file_missing_manual_backup_required",
                })
                continue
            details = (
                err.details
                if isinstance(err, MigrationFileError) and err.details
                else None
            )
            failure = {"path": file_path, "reason": reason}
            if details is not None:
                failure["details"] = details
            failed_files.append(failure)
            file_results.append({
                "path": file_path,
                "status": "failed",
                "reason": reason,
                **({"details": details} if details is not None else {}),
            })

    success = not failed_files
    return {
        "success": success,
        "partial": bool(failed_files and (restored or already_original or already_restored)),
        "restored_files": restored,
        "already_original": already_original,
        "already_restored": already_restored,
        "merged_files": merged_files,
        "failed_files": failed_files,
        "file_results": file_results,
    }

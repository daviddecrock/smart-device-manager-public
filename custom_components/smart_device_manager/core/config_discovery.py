"""Read-only discovery of YAML files in a Home Assistant config directory.

This module deliberately discovers files without assuming a fixed layout.
It does not parse or modify YAML; active include resolution is handled by a
separate discovery layer.
"""

from __future__ import annotations

import os
import stat
import time
from pathlib import Path
from typing import Any

from homeassistant.core import HomeAssistant

YAML_SUFFIXES = frozenset({".yaml", ".yml"})
SENSITIVE_FILENAMES = frozenset({"secrets.yaml", "secrets.yml"})
PRUNED_DIRECTORIES = frozenset({".storage", ".git", "__pycache__"})

DEFAULT_MAX_FILES = 10_000
DEFAULT_MAX_FILE_SIZE = 2 * 1024 * 1024
DEFAULT_MAX_DEPTH = 32
DEFAULT_MAX_DIRECTORIES = 20_000
DEFAULT_MAX_DIRECTORY_ENTRIES = 100_000
DEFAULT_MAX_SCAN_SECONDS = 30.0


def discover_yaml_files(
    config_dir: str | Path,
    *,
    max_files: int = DEFAULT_MAX_FILES,
    max_file_size: int = DEFAULT_MAX_FILE_SIZE,
    max_depth: int = DEFAULT_MAX_DEPTH,
    max_directories: int = DEFAULT_MAX_DIRECTORIES,
    max_directory_entries: int = DEFAULT_MAX_DIRECTORY_ENTRIES,
    max_scan_seconds: float = DEFAULT_MAX_SCAN_SECONDS,
) -> dict[str, Any]:
    """Discover YAML files without following symlinks or reading contents.

    Files are reported as discovered, not necessarily active. Hidden paths,
    Home Assistant internal directories, and secret files are excluded.
    Limits are explicit in the result; a limited scan is never marked complete.
    """
    root = Path(config_dir).resolve()
    result: dict[str, Any] = {
        "files": [],
        "skipped": [],
        "errors": [],
        "limits": {
            "max_files": max_files,
            "max_file_size": max_file_size,
            "max_depth": max_depth,
            "max_directories": max_directories,
            "max_directory_entries": max_directory_entries,
            "max_scan_seconds": max_scan_seconds,
        },
    }

    if not root.is_dir():
        result["errors"].append(
            {"path": ".", "reason": "config_directory_unavailable"}
        )
        result["scan_status"] = "partial"
        result["summary"] = _summary(result)
        return result

    truncated = False
    visited_directories = 0
    visited_entries = 0
    started_at = time.monotonic()

    def time_limit_reached() -> bool:
        return time.monotonic() - started_at >= max_scan_seconds

    pending: list[tuple[Path, int]] = [(root, 0)]
    stop_scan = False
    while pending and not stop_scan:
        current_path, depth = pending.pop()
        relative_dir = current_path.relative_to(root)
        relative_label = relative_dir.as_posix() or "."

        if time_limit_reached():
            result["skipped"].append(
                {"path": relative_label, "reason": "maximum_scan_time_reached_scan_truncated"}
            )
            truncated = True
            break
        if visited_directories >= max_directories:
            result["skipped"].append(
                {"path": relative_label, "reason": "maximum_directory_count_reached_scan_truncated"}
            )
            truncated = True
            break
        visited_directories += 1

        directory_fd: int | None = None
        entries: list[tuple[str, os.stat_result | None]] = []
        limit_reached = False
        try:
            flags = (
                os.O_RDONLY
                | getattr(os, "O_BINARY", 0)
                | getattr(os, "O_NONBLOCK", 0)
                | getattr(os, "O_DIRECTORY", 0)
            )
            nofollow = getattr(os, "O_NOFOLLOW", None)
            if nofollow is not None:
                flags |= nofollow
            directory_fd = os.open(current_path, flags)
            before = os.fstat(directory_fd)
            if not stat.S_ISDIR(before.st_mode):
                result["skipped"].append(
                    {"path": relative_label, "reason": "directory_changed_during_scan"}
                )
                truncated = True
                continue
            try:
                path_before = current_path.stat(follow_symlinks=False)
            except FileNotFoundError:
                result["skipped"].append(
                    {"path": relative_label, "reason": "directory_changed_during_scan"}
                )
                truncated = True
                continue
            if not os.path.samestat(before, path_before):
                result["skipped"].append(
                    {"path": relative_label, "reason": "directory_changed_during_scan"}
                )
                truncated = True
                continue

            try:
                iterator_context = os.scandir(directory_fd)
            except (TypeError, NotImplementedError):
                iterator_context = os.scandir(current_path)
            with iterator_context as iterator:
                for entry in iterator:
                    if time_limit_reached():
                        result["skipped"].append(
                            {"path": relative_label, "reason": "maximum_scan_time_reached_scan_truncated"}
                        )
                        truncated = True
                        limit_reached = True
                        stop_scan = True
                        break
                    if visited_entries >= max_directory_entries:
                        result["skipped"].append(
                            {"path": relative_label, "reason": "maximum_directory_entry_count_reached_scan_truncated"}
                        )
                        truncated = True
                        limit_reached = True
                        stop_scan = True
                        break
                    visited_entries += 1
                    try:
                        try:
                            entry_stat = os.stat(
                                entry.name,
                                dir_fd=directory_fd,
                                follow_symlinks=False,
                            )
                        except (TypeError, NotImplementedError):
                            entry_stat = entry.stat(follow_symlinks=False)
                        entries.append((entry.name, entry_stat))
                    except OSError:
                        entries.append((entry.name, None))

            after = os.fstat(directory_fd)
            try:
                path_after = current_path.stat(follow_symlinks=False)
            except FileNotFoundError:
                result["skipped"].append(
                    {"path": relative_label, "reason": "directory_changed_during_scan"}
                )
                truncated = True
                continue
            if (
                not os.path.samestat(before, after)
                or not os.path.samestat(after, path_after)
                or before.st_mtime_ns != after.st_mtime_ns
                or before.st_ctime_ns != after.st_ctime_ns
            ):
                result["skipped"].append(
                    {"path": relative_label, "reason": "directory_changed_during_scan"}
                )
                truncated = True
                continue
        except OSError:
            result["errors"].append(
                {"path": relative_label, "reason": "directory_read_error"}
            )
            continue
        finally:
            if directory_fd is not None:
                try:
                    os.close(directory_fd)
                except OSError:
                    pass

        child_directories: list[tuple[Path, int]] = []
        for filename, entry_stat in sorted(entries, key=lambda item: item[0]):
            path = current_path / filename
            relative_path = path.relative_to(root).as_posix()
            if entry_stat is None:
                result["errors"].append(
                    {"path": relative_path, "reason": "file_stat_error"}
                )
                continue
            mode = entry_stat.st_mode
            if stat.S_ISDIR(mode) and filename in PRUNED_DIRECTORIES:
                result["skipped"].append(
                    {"path": relative_path, "reason": "internal_directory_excluded"}
                )
                continue
            if filename.startswith("."):
                reason = (
                    "hidden_directory_excluded"
                    if stat.S_ISDIR(mode)
                    else "hidden_file_excluded"
                )
                result["skipped"].append(
                    {"path": relative_path, "reason": reason}
                )
                continue
            if stat.S_ISLNK(mode):
                reason = (
                    "symlink_file_excluded"
                    if path.suffix.lower() in YAML_SUFFIXES
                    else "symlink_directory_excluded"
                )
                result["skipped"].append(
                    {"path": relative_path, "reason": reason}
                )
                continue
            if stat.S_ISDIR(mode):
                if depth >= max_depth:
                    result["skipped"].append(
                        {"path": relative_path, "reason": "maximum_depth_exceeded"}
                    )
                    truncated = True
                else:
                    child_directories.append((path, depth + 1))
                continue
            if path.suffix.lower() not in YAML_SUFFIXES:
                continue
            if not stat.S_ISREG(mode):
                result["skipped"].append(
                    {"path": relative_path, "reason": "non_regular_file_excluded"}
                )
                continue
            try:
                current_stat = path.stat(follow_symlinks=False)
            except OSError:
                result["skipped"].append(
                    {"path": relative_path, "reason": "file_changed_during_scan"}
                )
                truncated = True
                continue
            if (
                not os.path.samestat(entry_stat, current_stat)
                or entry_stat.st_size != current_stat.st_size
                or entry_stat.st_mtime_ns != current_stat.st_mtime_ns
                or entry_stat.st_ctime_ns != current_stat.st_ctime_ns
            ):
                result["skipped"].append(
                    {"path": relative_path, "reason": "file_changed_during_scan"}
                )
                truncated = True
                continue
            if filename.lower() in SENSITIVE_FILENAMES:
                result["skipped"].append(
                    {"path": relative_path, "reason": "sensitive_file_excluded"}
                )
                continue
            if len(result["files"]) >= max_files:
                result["skipped"].append(
                    {"path": relative_label, "reason": "maximum_file_count_reached_scan_truncated"}
                )
                truncated = True
                stop_scan = True
                break

            size = entry_stat.st_size
            too_large = size > max_file_size
            result["files"].append(
                {
                    "path": relative_path,
                    "size_bytes": size,
                    "status": "discovered_unconfirmed",
                    "eligible_for_parse": not too_large,
                }
            )
            if too_large:
                result["skipped"].append(
                    {
                        "path": relative_path,
                        "reason": "maximum_file_size_exceeded",
                        "size_bytes": size,
                    }
                )
                truncated = True

        pending.extend(reversed(sorted(child_directories, key=lambda item: item[0].as_posix())))
        if limit_reached:
            break

    result["files"].sort(key=lambda item: item["path"])
    result["scan_status"] = (
        "partial" if truncated or result["errors"] else "complete"
    )
    result["summary"] = _summary(result)
    return result


def _safe_relative(path: Path, root: Path) -> str:
    """Return a safe relative path for diagnostics."""
    try:
        return path.resolve().relative_to(root).as_posix()
    except (OSError, ValueError):
        return "."


def _summary(result: dict[str, Any]) -> dict[str, int]:
    """Return counts only; never include configuration contents."""
    return {
        "files_discovered": len(result["files"]),
        "files_skipped": len(result["skipped"]),
        "errors": len(result["errors"]),
    }


async def async_discover_yaml_files(hass: HomeAssistant) -> dict[str, Any]:
    """Discover YAML files off the event loop."""
    return await hass.async_add_executor_job(
        discover_yaml_files, hass.config.config_dir
    )

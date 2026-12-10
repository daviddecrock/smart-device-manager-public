"""Secret-safe discovery of the reachable Home Assistant YAML include graph.

This module composes YAML syntax trees without constructing values. In
particular, !secret and !env_var are never evaluated. Only include directives
are interpreted, and no configuration values are returned.
"""

from __future__ import annotations

import errno
import os
import stat
from pathlib import Path
from typing import Any

import yaml
from homeassistant.core import HomeAssistant

# Prefer LibYAML's C-backed safe loader when available. It preserves the
# SafeLoader tag policy while avoiding the much slower pure-Python parser on
# large automation/package files. Keep the safe Python loader as fallback.
_YAML_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


INCLUDE_DIRECTIVES = frozenset(
    {
        "!include",
        "!include_dir_list",
        "!include_dir_named",
        "!include_dir_merge_list",
        "!include_dir_merge_named",
    }
)
DIRECTORY_DIRECTIVES = frozenset(
    {
        "!include_dir_list",
        "!include_dir_named",
        "!include_dir_merge_list",
        "!include_dir_merge_named",
    }
)
DEFAULT_MAX_FILES = 10_000
DEFAULT_MAX_DIRECTORIES = 10_000
DEFAULT_MAX_DIRECTORY_ENTRIES = 100_000
DEFAULT_MAX_FILE_SIZE = 2 * 1024 * 1024
DEFAULT_MAX_TOTAL_SIZE = 20 * 1024 * 1024
DEFAULT_MAX_DEPTH = 32
DEFAULT_MAX_NODES_PER_FILE = 50_000
DEFAULT_MAX_TOTAL_NODES = 250_000


def discover_yaml_include_graph(
    config_dir: str | Path,
    *,
    root_filename: str = "configuration.yaml",
    max_files: int = DEFAULT_MAX_FILES,
    max_directories: int = DEFAULT_MAX_DIRECTORIES,
    max_directory_entries: int = DEFAULT_MAX_DIRECTORY_ENTRIES,
    max_file_size: int = DEFAULT_MAX_FILE_SIZE,
    max_total_size: int = DEFAULT_MAX_TOTAL_SIZE,
    max_depth: int = DEFAULT_MAX_DEPTH,
    max_nodes_per_file: int = DEFAULT_MAX_NODES_PER_FILE,
    max_total_nodes: int = DEFAULT_MAX_TOTAL_NODES,
    retain_parsed_documents: bool = False,
) -> dict[str, Any]:
    """Discover YAML files reachable from configuration.yaml.

    YAML is composed into syntax nodes; constructors are never run. This
    prevents !secret and !env_var from reading or exposing sensitive values.
    The result contains paths, include edges, line numbers, and safe reasons
    only. It does not construct Home Assistant's effective configuration.
    """
    root = Path(config_dir).resolve()
    root_file = root / root_filename
    result: dict[str, Any] = {
        "root_file": _relative_path(root_file, root),
        "reachable_files": [],
        "include_edges": [],
        "skipped": [],
        "errors": [],
        # Internal request-local AST cache. Removed before the overview is
        # returned to the frontend; never persisted across overview requests.
        "_parsed_documents": {},
        "_parsed_document_sizes": {},
        "_document_errors": {},
        "limits": {
            "max_files": max_files,
            "max_directories": max_directories,
            "max_directory_entries": max_directory_entries,
            "max_file_size": max_file_size,
            "max_total_size": max_total_size,
            "max_depth": max_depth,
            "max_nodes_per_file": max_nodes_per_file,
            "max_total_nodes": max_total_nodes,
        },
    }
    reachable_paths: set[str] = set()
    parsed_paths: set[str] = set()
    recursion_stack: set[str] = set()
    total_size = 0
    total_nodes = 0
    directory_candidates_seen = 0
    directory_count_seen = 0
    directory_entries_seen = 0
    truncated = False

    def add_error(path: Path, reason: str, line: int | None = None) -> None:
        entry: dict[str, Any] = {
            "path": _relative_path(path, root),
            "reason": reason,
        }
        if line is not None:
            entry["line"] = line
        result["errors"].append(entry)

    def add_skipped(path: Path, reason: str, line: int | None = None) -> None:
        entry: dict[str, Any] = {
            "path": _relative_path(path, root),
            "reason": reason,
        }
        if line is not None:
            entry["line"] = line
        result["skipped"].append(entry)

    def safe_candidate(
        parent: Path, value: str, source: Path, line: int
    ) -> Path | None:
        candidate = Path(os.path.join(str(parent), value))
        if not candidate.is_absolute():
            candidate = root / candidate
        # Check the lexical path before resolving so a symlink cannot hide
        # an intermediate path component.
        try:
            lexical = Path(os.path.abspath(candidate))
            lexical.relative_to(root)
        except ValueError:
            add_error(source, "include_path_outside_config", line)
            return None

        current = root
        for part in lexical.relative_to(root).parts:
            current = current / part
            if current.is_symlink():
                add_skipped(source, "include_path_uses_symlink", line)
                return None

        resolved = lexical.resolve()
        try:
            resolved.relative_to(root)
        except ValueError:
            add_error(source, "include_path_outside_config", line)
            return None
        return resolved

    def directory_files(directory: Path, source: Path, line: int) -> list[Path]:
        """Return bounded HA-style directory include candidates without links."""
        nonlocal directory_candidates_seen, directory_count_seen
        nonlocal directory_entries_seen, truncated
        if not directory.exists():
            add_error(source, "include_directory_missing", line)
            return []
        if directory.is_symlink() or not directory.is_dir():
            add_error(source, "include_directory_unavailable", line)
            return []

        found: list[Path] = []
        pending: list[tuple[Path, int]] = [(directory, 0)]
        while pending:
            current_path, directory_depth = pending.pop()
            if directory_count_seen >= max_directories:
                add_error(source, "maximum_include_directory_count_reached", line)
                truncated = True
                break
            directory_count_seen += 1

            directory_fd: int | None = None
            entries: list[tuple[str, int | None]] = []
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
                    add_skipped(source, "include_directory_changed_during_scan", line)
                    continue
                try:
                    path_before = current_path.stat(follow_symlinks=False)
                except FileNotFoundError:
                    add_skipped(source, "include_directory_changed_during_scan", line)
                    continue
                if not os.path.samestat(before, path_before):
                    add_skipped(source, "include_directory_changed_during_scan", line)
                    continue

                try:
                    iterator_context = os.scandir(directory_fd)
                except (TypeError, NotImplementedError):
                    # Some non-POSIX runtimes do not accept directory
                    # descriptors in scandir. The before/after identity
                    # checks below still prevent accepting a replaced path.
                    iterator_context = os.scandir(current_path)
                with iterator_context as iterator:
                    for entry in iterator:
                        if directory_entries_seen >= max_directory_entries:
                            add_error(
                                source,
                                "maximum_include_directory_entry_count_reached",
                                line,
                            )
                            truncated = True
                            pending.clear()
                            break
                        directory_entries_seen += 1
                        try:
                            entry_stat = entry.stat(follow_symlinks=False)
                            entries.append((entry.name, entry_stat.st_mode))
                        except OSError:
                            entries.append((entry.name, None))

                after = os.fstat(directory_fd)
                try:
                    path_after = current_path.stat(follow_symlinks=False)
                except FileNotFoundError:
                    add_skipped(source, "include_directory_changed_during_scan", line)
                    continue
                if (
                    not os.path.samestat(before, after)
                    or not os.path.samestat(after, path_after)
                    or before.st_mtime_ns != after.st_mtime_ns
                    or before.st_ctime_ns != after.st_ctime_ns
                ):
                    add_skipped(source, "include_directory_changed_during_scan", line)
                    continue
            except FileNotFoundError:
                add_error(source, "include_directory_missing", line)
                continue
            except OSError:
                add_error(source, "include_directory_read_error", line)
                continue
            finally:
                if directory_fd is not None:
                    os.close(directory_fd)

            child_directories: list[tuple[Path, int]] = []
            for entry_name, entry_mode in entries:
                if entry_name.startswith("."):
                    continue
                candidate = current_path / entry_name
                if entry_mode is None:
                    add_error(source, "include_directory_entry_unavailable", line)
                    continue
                if stat.S_ISLNK(entry_mode):
                    add_skipped(source, "include_directory_contains_symlink", line)
                    continue
                if stat.S_ISDIR(entry_mode):
                    if directory_depth >= max_depth:
                        add_error(
                            source, "maximum_include_directory_depth_exceeded", line
                        )
                        truncated = True
                        continue
                    child_directories.append((candidate, directory_depth + 1))
                elif entry_name.endswith(".yaml") and entry_name != "secrets.yaml":
                    if not stat.S_ISREG(entry_mode):
                        add_skipped(candidate, "included_file_not_regular")
                        continue
                    if directory_candidates_seen >= max_files:
                        add_error(
                            source, "maximum_directory_include_file_count_reached", line
                        )
                        truncated = True
                        pending.clear()
                        child_directories.clear()
                        break
                    found.append(candidate)
                    directory_candidates_seen += 1

            pending.extend(reversed(child_directories))
            if truncated:
                break

        return sorted(found, key=lambda item: item.as_posix())

    def walk_file(path: Path, depth: int) -> None:
        nonlocal total_size, total_nodes, truncated
        relative = _relative_path(path, root)

        if relative in recursion_stack:
            add_error(path, "include_cycle")
            return
        if relative in parsed_paths:
            return
        if depth > max_depth:
            add_error(path, "maximum_include_depth_exceeded")
            truncated = True
            return
        if len(parsed_paths) >= max_files:
            add_error(path, "maximum_reachable_file_count_reached")
            truncated = True
            return
        if total_nodes >= max_total_nodes:
            add_error(path, "maximum_total_yaml_node_count_exceeded")
            truncated = True
            return

        try:
            path.relative_to(root)
        except ValueError:
            add_error(path, "include_path_outside_config")
            return

        if path.is_symlink():
            add_skipped(path, "symlink_file_excluded")
            return

        # Open without following a final-component symlink. Read a bounded
        # snapshot from the descriptor so a growing file cannot bypass limits.
        file_descriptor: int | None = None
        try:
            flags = (
                os.O_RDONLY
                | getattr(os, "O_BINARY", 0)
                | getattr(os, "O_NONBLOCK", 0)
            )
            nofollow = getattr(os, "O_NOFOLLOW", None)
            if nofollow is not None:
                flags |= nofollow
            file_descriptor = os.open(path, flags)
            before = os.fstat(file_descriptor)
            if not stat.S_ISREG(before.st_mode):
                add_skipped(path, "included_file_not_regular")
                return
            try:
                path_stat = path.stat(follow_symlinks=False)
            except FileNotFoundError:
                add_skipped(path, "included_file_changed_during_read")
                return
            if not os.path.samestat(before, path_stat):
                add_skipped(path, "included_file_changed_or_symlinked")
                return
            if before.st_nlink > 1:
                add_skipped(path, "included_file_has_multiple_links")
                return

            chunks: list[bytes] = []
            remaining_budget = max_total_size - total_size
            if remaining_budget < 0:
                add_error(path, "maximum_total_yaml_size_exceeded")
                truncated = True
                return
            read_limit = min(max_file_size, remaining_budget)
            remaining = read_limit + 1
            while remaining:
                chunk = os.read(file_descriptor, min(64 * 1024, remaining))
                if not chunk:
                    break
                chunks.append(chunk)
                remaining -= len(chunk)
            file_bytes = b"".join(chunks)
            after = os.fstat(file_descriptor)
            try:
                after_path_stat = path.stat(follow_symlinks=False)
            except FileNotFoundError:
                add_skipped(path, "included_file_changed_during_read")
                return
            if (
                not os.path.samestat(after, after_path_stat)
                or before.st_size != after.st_size
                or before.st_mtime_ns != after.st_mtime_ns
                or before.st_ctime_ns != after.st_ctime_ns
            ):
                add_skipped(path, "included_file_changed_during_read")
                return
        except FileNotFoundError:
            add_error(path, "included_file_missing")
            return
        except OSError as error:
            if getattr(error, "errno", None) == errno.ELOOP:
                add_skipped(path, "included_file_changed_or_symlinked")
            else:
                add_error(path, "included_file_unavailable")
            return
        finally:
            if file_descriptor is not None:
                os.close(file_descriptor)

        if len(file_bytes) > max_file_size:
            add_error(path, "maximum_file_size_exceeded")
            truncated = True
            return
        size = len(file_bytes)
        if total_size + size > max_total_size:
            add_error(path, "maximum_total_yaml_size_exceeded")
            truncated = True
            return

        total_size += size
        result["_parsed_document_sizes"][relative] = size
        reachable_paths.add(relative)
        parsed_paths.add(relative)
        recursion_stack.add(relative)

        try:
            source_text = file_bytes.decode("utf-8")
            file_nodes = 0
            for event in yaml.parse(source_text, Loader=_YAML_LOADER):
                if isinstance(
                    event,
                    (
                        yaml.events.ScalarEvent,
                        yaml.events.SequenceStartEvent,
                        yaml.events.MappingStartEvent,
                    ),
                ):
                    if file_nodes >= max_nodes_per_file:
                        add_error(path, "yaml_complexity_limit_exceeded")
                        result["_document_errors"][relative] = {
                            "path": relative,
                            "reason": "yaml_complexity_limit_exceeded",
                        }
                        truncated = True
                        recursion_stack.remove(relative)
                        return
                    if total_nodes >= max_total_nodes:
                        add_error(path, "maximum_total_yaml_node_count_exceeded")
                        result["_document_errors"][relative] = {
                            "path": relative,
                            "reason": "maximum_total_yaml_node_count_exceeded",
                        }
                        truncated = True
                        recursion_stack.remove(relative)
                        return
                    file_nodes += 1
                    total_nodes += 1
            root_node = yaml.compose(source_text, Loader=_YAML_LOADER)
        except UnicodeError:
            add_error(path, "yaml_encoding_error")
            result["_document_errors"][relative] = {
                "path": relative,
                "reason": "yaml_encoding_error",
            }
            recursion_stack.remove(relative)
            return
        except yaml.YAMLError as error:
            mark = getattr(error, "problem_mark", None)
            error_item = {"path": relative, "reason": "yaml_parse_error"}
            if mark is not None:
                error_item["line"] = mark.line + 1
            result["_document_errors"][relative] = error_item
            add_error(path, "yaml_parse_error", mark.line + 1 if mark else None)
            recursion_stack.remove(relative)
            return
        except RecursionError:
            add_error(path, "yaml_nesting_limit_exceeded")
            result["_document_errors"][relative] = {
                "path": relative,
                "reason": "yaml_nesting_limit_exceeded",
            }
            recursion_stack.remove(relative)
            return
        except OSError:
            add_error(path, "yaml_file_read_error")
            recursion_stack.remove(relative)
            return
        # Reuse this exact, identity-checked YAML snapshot in the reference
        # and blueprint passes later in the same overview request.
        result["_parsed_documents"][relative] = root_node
        if root_node is None:
            recursion_stack.remove(relative)
            return

        include_nodes: list[yaml.nodes.Node] = []
        visited_nodes: set[int] = set()
        pending_nodes: list[yaml.nodes.Node] = [root_node]
        while pending_nodes:
            node = pending_nodes.pop()
            node_id = id(node)
            if node_id in visited_nodes:
                continue
            visited_nodes.add(node_id)
            if node.tag in INCLUDE_DIRECTIVES:
                include_nodes.append(node)
                continue
            if isinstance(node, yaml.nodes.MappingNode):
                children = [
                    child
                    for key_node, value_node in node.value
                    for child in (key_node, value_node)
                ]
                pending_nodes.extend(reversed(children))
            elif isinstance(node, yaml.nodes.SequenceNode):
                pending_nodes.extend(reversed(node.value))

        for include_node in include_nodes:
            line = include_node.start_mark.line + 1
            directive = include_node.tag
            if not isinstance(include_node, yaml.nodes.ScalarNode):
                add_error(path, "include_directive_not_scalar", line)
                continue

            target = safe_candidate(path.parent, include_node.value, path, line)
            if target is None:
                continue

            if directive in DIRECTORY_DIRECTIVES:
                candidates = directory_files(target, path, line)
            else:
                candidates = [target]

            for candidate in candidates:
                result["include_edges"].append(
                    {
                        "source": relative,
                        "target": _relative_path(candidate, root),
                        "directive": directive,
                        "line": line,
                    }
                )
                walk_file(candidate, depth + 1)

        recursion_stack.remove(relative)

    if not root.is_dir():
        add_error(root, "config_directory_unavailable")
    else:
        walk_file(root_file, 0)

    result["reachable_files"] = [
        {"path": path, "status": "reachable_from_root"}
        for path in sorted(reachable_paths)
    ]
    result["include_edges"].sort(
        key=lambda edge: (edge["source"], edge["line"], edge["target"])
    )
    result["errors"].sort(
        key=lambda item: (item["path"], item.get("line", 0), item["reason"])
    )
    result["skipped"].sort(
        key=lambda item: (item["path"], item.get("line", 0), item["reason"])
    )
    result["scan_status"] = (
        "partial" if result["errors"] or result["skipped"] or truncated else "complete"
    )
    result["summary"] = {
        "reachable_files": len(result["reachable_files"]),
        "include_edges": len(result["include_edges"]),
        "errors": len(result["errors"]),
        "skipped": len(result["skipped"]),
        "total_bytes_read": total_size,
        "total_yaml_nodes": total_nodes,
    }
    if not retain_parsed_documents:
        # Keep the public discovery result secret-safe and serializable.
        for internal_key in (
            "_parsed_documents",
            "_parsed_document_sizes",
            "_document_errors",
        ):
            result.pop(internal_key, None)
    return result


def _relative_path(path: Path, root: Path) -> str:
    """Return a config-relative path without exposing absolute paths."""
    try:
        return Path(os.path.abspath(path)).relative_to(root).as_posix()
    except (OSError, ValueError):
        return "."


async def async_discover_yaml_include_graph(
    hass: HomeAssistant,
) -> dict[str, Any]:
    """Discover reachable YAML includes outside the Home Assistant event loop."""
    config_dir = hass.config.config_dir
    return await hass.async_add_executor_job(
        lambda: discover_yaml_include_graph(
            config_dir, retain_parsed_documents=True
        )
    )

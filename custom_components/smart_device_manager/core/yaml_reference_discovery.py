"""Secret-safe extraction of static entity references from reachable YAML.

Only explicit entity_id/entity_ids fields and directly declared group member
lists are considered. YAML is composed into syntax nodes; constructors
(including !secret and !env_var) are never run. Template expressions are
reported as dynamic and are never evaluated.
"""

from __future__ import annotations

import hashlib
import os
import stat
from pathlib import Path
import re
import uuid
from typing import Any

import yaml

_ENTITY_ID_RE = re.compile(r"^[a-z_][a-z0-9_]*\.[a-z0-9_]+$")
_ENTITY_ID_IN_TEXT_RE = re.compile(
    r"(?<![A-Za-z0-9_])([a-z_][a-z0-9_]*\.[a-z0-9_]+)(?![A-Za-z0-9_])"
)
_ENTITY_FIELDS = frozenset({"entity_id", "entity_ids"})
_DEVICE_FIELDS = frozenset({"device_id", "device_ids"})


def _is_device_action_field(location: str) -> bool:
    """Identify entity_id fields nested in an action, excluding triggers and conditions."""
    normalized = location.casefold()
    if any(token in normalized for token in (
        ".trigger[", ".triggers[", ".condition[", ".conditions[",
        ".data.", ".variables.", ".metadata.",
    )):
        return False
    # Automations have an action/action-list ancestor. Script sequences do not;
    # they need a separate script.reload path and must remain blocked here.
    return ".action[" in normalized or ".actions[" in normalized


_MAX_YAML_NODES_PER_FILE = 50_000


class _YamlComplexityLimitExceeded(Exception):
    """Raised when parsing or traversing a YAML document exceeds its budget."""


def _read_yaml_file_safely(
    path: Path,
    *,
    max_file_size: int,
    remaining_total_size: int,
) -> tuple[bytes | None, str | None]:
    """Read one regular YAML file through a bounded, identity-checked descriptor."""
    descriptor: int | None = None
    try:
        flags = (
            os.O_RDONLY
            | getattr(os, "O_BINARY", 0)
            | getattr(os, "O_NONBLOCK", 0)
        )
        nofollow = getattr(os, "O_NOFOLLOW", None)
        if nofollow is not None:
            flags |= nofollow
        descriptor = os.open(path, flags)
        before = os.fstat(descriptor)
        if not stat.S_ISREG(before.st_mode):
            return None, "included_file_not_regular"
        if before.st_nlink > 1:
            return None, "include_file_hardlink_excluded"
        if before.st_size > max_file_size:
            return None, "maximum_file_size_exceeded"
        if before.st_size > remaining_total_size:
            return None, "maximum_total_yaml_size_exceeded"

        path_before = path.stat(follow_symlinks=False)
        if (
            not os.path.samestat(before, path_before)
            or before.st_size != path_before.st_size
            or before.st_mtime_ns != path_before.st_mtime_ns
            or before.st_ctime_ns != path_before.st_ctime_ns
        ):
            return None, "yaml_file_changed_during_read"

        read_limit = min(max_file_size, remaining_total_size)
        chunks: list[bytes] = []
        total = 0
        while total <= read_limit:
            chunk = os.read(descriptor, min(65536, read_limit + 1 - total))
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
            if total > read_limit:
                break
        content = b"".join(chunks)
        if len(content) > max_file_size:
            return None, "maximum_file_size_exceeded"
        if len(content) > remaining_total_size:
            return None, "maximum_total_yaml_size_exceeded"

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
            return None, "yaml_file_changed_during_read"
        return content, None
    except FileNotFoundError:
        return None, "file_unavailable"
    except OSError:
        return None, "yaml_file_read_error"
    finally:
        if descriptor is not None:
            try:
                os.close(descriptor)
            except OSError:
                pass


def discover_yaml_entity_references(
    config_dir: str | Path,
    include_graph: dict[str, Any],
) -> dict[str, Any]:
    """Extract conservative entity references from files reachable from root."""
    root = Path(config_dir).resolve()
    result: dict[str, Any] = {
        "references": [],
        "source_spans": [],
        "device_references": [],
        "device_trigger_references": [],
        "entity_registry_references": [],
        "dynamic_fields": [],
        "template_fields": [],
        "errors": [],
        "classification": "static_yaml_references_not_runtime_confirmed",
        "device_references_classification": (
            "device_registry_ids_not_entity_references_or_runtime_confirmed"
        ),
    }
    seen_refs: set[tuple[str, str, int, str]] = set()
    seen_device_refs: set[tuple[str, str, int, str]] = set()
    seen_device_trigger_refs: set[tuple[str, str, int, str]] = set()
    seen_entity_registry_refs: set[tuple[str, str, int, str]] = set()
    seen_dynamic: set[tuple[str, int, str]] = set()
    seen_templates: set[tuple[str, int, str]] = set()
    total_size = 0
    max_file_size = 2 * 1024 * 1024
    max_total_size = 20 * 1024 * 1024
    max_files = 10_000
    max_nodes_per_file = _MAX_YAML_NODES_PER_FILE
    # These ASTs are private to one overview request and are never serialized.
    parsed_documents = include_graph.get("_parsed_documents", {})
    parsed_document_sizes = include_graph.get("_parsed_document_sizes", {})
    document_errors = include_graph.get("_document_errors", {})

    reachable_files = include_graph.get("reachable_files", [])
    if len(reachable_files) > max_files:
        result["errors"].append({"path": ".", "reason": "maximum_reachable_file_count_exceeded"})
        reachable_files = reachable_files[:max_files]

    for file_info in reachable_files:
        relative = file_info.get("path")
        if not isinstance(relative, str):
            continue
        lexical_path = Path(os.path.abspath(root / relative))
        try:
            lexical_path.relative_to(root)
        except ValueError:
            result["errors"].append({"path": relative, "reason": "path_outside_config"})
            continue
        current = root
        symlink_found = False
        for part in lexical_path.relative_to(root).parts:
            current = current / part
            if current.is_symlink():
                symlink_found = True
                break
        if symlink_found:
            result["errors"].append({"path": relative, "reason": "symlink_file_excluded"})
            continue
        try:
            path = lexical_path.resolve(strict=True)
            path.relative_to(root)
        except (OSError, ValueError):
            result["errors"].append({"path": relative, "reason": "file_unavailable"})
            continue

        if relative in parsed_documents:
            # The include-graph pass already read, validated and composed this
            # exact file snapshot. Reuse it; do not read or parse the file again.
            document = parsed_documents[relative]
            size = parsed_document_sizes.get(relative, 0)
            if size > max_file_size:
                result["errors"].append(
                    {"path": relative, "reason": "maximum_file_size_exceeded"}
                )
                continue
            if total_size + size > max_total_size:
                result["errors"].append(
                    {"path": relative, "reason": "maximum_total_yaml_size_exceeded"}
                )
                continue
            total_size += size
        elif relative in document_errors:
            # Parse/complexity failures are already known from the include
            # graph. Preserve the diagnostic and byte accounting without
            # reopening the same file.
            size = parsed_document_sizes.get(relative, 0)
            if total_size + size > max_total_size:
                result["errors"].append(
                    {"path": relative, "reason": "maximum_total_yaml_size_exceeded"}
                )
            else:
                total_size += size
                result["errors"].append(dict(document_errors[relative]))
            continue
        else:
            # Blueprint files outside the active include graph are parsed once
            # here and added to the shared request-local cache for later reuse.
            content, read_error = _read_yaml_file_safely(
                path,
                max_file_size=max_file_size,
                remaining_total_size=max_total_size - total_size,
            )
            if read_error is not None:
                error_item = {"path": relative, "reason": read_error}
                result["errors"].append(error_item)
                document_errors[relative] = error_item
                continue
            if content is None:
                result["errors"].append({"path": relative, "reason": "file_read_failed"})
                continue
            total_size += len(content)
            parsed_document_sizes[relative] = len(content)

            try:
                source_text = content.decode("utf-8")
                node_count = 0
                for event in yaml.parse(source_text, Loader=yaml.SafeLoader):
                    if isinstance(
                        event,
                        (
                            yaml.events.ScalarEvent,
                            yaml.events.SequenceStartEvent,
                            yaml.events.MappingStartEvent,
                        ),
                    ):
                        node_count += 1
                        if node_count > max_nodes_per_file:
                            raise _YamlComplexityLimitExceeded
                document = yaml.compose(source_text, Loader=yaml.SafeLoader)
            except UnicodeError:
                error_item = {"path": relative, "reason": "yaml_file_read_error"}
                result["errors"].append(error_item)
                document_errors[relative] = error_item
                continue
            except _YamlComplexityLimitExceeded:
                error_item = {
                    "path": relative,
                    "reason": "yaml_complexity_limit_exceeded",
                }
                result["errors"].append(error_item)
                document_errors[relative] = error_item
                continue
            except yaml.YAMLError as error:
                mark = getattr(error, "problem_mark", None)
                item: dict[str, Any] = {
                    "path": relative,
                    "reason": "yaml_parse_error",
                }
                if mark is not None:
                    item["line"] = mark.line + 1
                result["errors"].append(item)
                document_errors[relative] = item
                continue
            except RecursionError:
                error_item = {
                    "path": relative,
                    "reason": "yaml_nesting_limit_exceeded",
                }
                result["errors"].append(error_item)
                document_errors[relative] = error_item
                continue

            parsed_documents[relative] = document
            parsed_document_sizes[relative] = len(content)

        if document is None:
            continue

        # Traverse iteratively. YAML aliases form a graph, not necessarily a
        # tree: an alias may point backwards or even create a cycle. Track the
        # current ancestry to stop cycles while retaining distinct alias paths.
        def walk_iteratively(
            root_node: yaml.nodes.Node,
            relative: str = relative,
            seen_templates: set[tuple[str, int, str]] = seen_templates,
            seen_dynamic: set[tuple[str, int, str]] = seen_dynamic,
            seen_device_refs: set[tuple[str, str, int, str]] = seen_device_refs,
            seen_device_trigger_refs: set[tuple[str, str, int, str]] = seen_device_trigger_refs,
            seen_refs: set[tuple[str, str, int, str]] = seen_refs,
        ) -> None:
            nonlocal traversal_visits
            stack: list[
                tuple[yaml.nodes.Node, str | None, str, frozenset[int]]
            ] = [(root_node, None, "", frozenset())]
            while stack:
                node, field, location, ancestors = stack.pop()
                node_id = id(node)
                if node_id in ancestors:
                    continue
                traversal_visits += 1
                if traversal_visits > max_nodes_per_file:
                    raise _YamlComplexityLimitExceeded
                next_ancestors = ancestors | {node_id}

                if isinstance(node, yaml.nodes.MappingNode):
                    # Recognize complete Home Assistant device-trigger mappings.
                    # Every scalar span is retained for one reviewed transaction.
                    if re.search(r"(?:^|\.)(?:trigger|triggers)\[\d+\]$", location):
                        mapping_fields: dict[str, yaml.nodes.Node] = {}
                        duplicate_fields: set[str] = set()
                        for key_node, value_node in node.value:
                            if not isinstance(key_node, yaml.nodes.ScalarNode):
                                continue
                            key = key_node.value
                            if not isinstance(key, str):
                                continue
                            if key in mapping_fields:
                                duplicate_fields.add(key)
                            mapping_fields[key] = value_node
                        platform_node = mapping_fields.get("trigger")
                        if not (
                            isinstance(platform_node, yaml.nodes.ScalarNode)
                            and platform_node.value == "device"
                        ):
                            platform_node = mapping_fields.get("platform")
                        device_node = mapping_fields.get("device_id")
                        if (
                            isinstance(platform_node, yaml.nodes.ScalarNode)
                            and platform_node.tag == "tag:yaml.org,2002:str"
                            and platform_node.value == "device"
                            and isinstance(device_node, yaml.nodes.ScalarNode)
                            and device_node.tag == "tag:yaml.org,2002:str"
                        ):
                            try:
                                uuid.UUID(device_node.value)
                            except (ValueError, AttributeError):
                                pass
                            else:
                                field_spans: dict[str, dict[str, Any]] = {}
                                complete = not duplicate_fields
                                for field_name in ("device_id", "domain", "type", "subtype"):
                                    field_node = mapping_fields.get(field_name)
                                    if (
                                        not isinstance(field_node, yaml.nodes.ScalarNode)
                                        or field_node.tag != "tag:yaml.org,2002:str"
                                        or not field_node.value
                                        or "{{" in field_node.value
                                        or "{%" in field_node.value
                                        or "{#" in field_node.value
                                    ):
                                        complete = False
                                        continue
                                    field_spans[field_name] = {
                                        "value": field_node.value,
                                        "start_index": field_node.start_mark.index,
                                        "end_index": field_node.end_mark.index,
                                        "style": field_node.style,
                                        "tag": field_node.tag,
                                        "line": field_node.start_mark.line + 1,
                                    }
                                trigger_key = (
                                    device_node.value,
                                    relative,
                                    device_node.start_mark.line + 1,
                                    location,
                                )
                                if trigger_key not in seen_device_trigger_refs:
                                    seen_device_trigger_refs.add(trigger_key)
                                    result["device_trigger_references"].append({
                                        "device_id": device_node.value,
                                        "path": relative,
                                        "line": device_node.start_mark.line + 1,
                                        "field": f"{location}.device_id",
                                        "platform": "device",
                                        "fields": field_spans,
                                        "complete": complete and len(field_spans) == 4,
                                        "kind": "device_trigger_reference",
                                    })
                    children = []
                    for key_node, value_node in node.value:
                        key = (
                            key_node.value
                            if isinstance(key_node, yaml.nodes.ScalarNode)
                            else None
                        )
                        next_location = (
                            f"{location}.{key}" if location and key
                            else str(key or location)
                        )
                        children.append(
                            (
                                value_node,
                                key if isinstance(key, str) else None,
                                next_location,
                                next_ancestors,
                            )
                        )
                    stack.extend(reversed(children))
                elif isinstance(node, yaml.nodes.SequenceNode):
                    children = [
                        (child, field, f"{location}[{index}]", next_ancestors)
                        for index, child in enumerate(node.value)
                    ]
                    stack.extend(reversed(children))
                elif isinstance(node, yaml.nodes.ScalarNode):
                    line = node.start_mark.line + 1
                    value = node.value
                    if "{{" in value or "{%" in value or "{#" in value:
                        template_key = (relative, line, location)
                        if template_key not in seen_templates:
                            seen_templates.add(template_key)
                            result["template_fields"].append({
                                "path": relative,
                                "line": line,
                                "field": location,
                                "reason": "template_not_evaluated",
                            })
                    is_group_member = re.fullmatch(
                        r"group\.[^.]+\.entities(?:\[\d+\])*", location
                    ) is not None
                    is_device_reference = field in _DEVICE_FIELDS
                    if (
                        field not in _ENTITY_FIELDS
                        and not is_group_member
                        and not is_device_reference
                    ):
                        continue

                    reference_kind = "group_member" if is_group_member else "static"
                    if node.tag == "!input":
                        key = (relative, line, location)
                        if key not in seen_dynamic:
                            seen_dynamic.add(key)
                            dynamic_item = {
                                "path": relative,
                                "line": line,
                                "field": location,
                                "reason": "blueprint_input_not_evaluated",
                            }
                            if is_group_member:
                                dynamic_item["kind"] = "group_member"
                            elif is_device_reference:
                                dynamic_item["kind"] = "device_reference"
                            else:
                                dynamic_item["kind"] = "entity_reference"
                            result["dynamic_fields"].append(dynamic_item)
                        continue

                    if "{{" in value or "{%" in value or "{#" in value:
                        key = (relative, line, location)
                        if key not in seen_dynamic:
                            seen_dynamic.add(key)
                            dynamic_item = {
                                "path": relative,
                                "line": line,
                                "field": location,
                                "reason": "template_not_evaluated",
                                # Keep fingerprints only; never expose template source.
                                **(
                                    {}
                                    if is_device_reference
                                    else {
                                        "literal_entity_id_hashes": sorted({
                                            hashlib.sha256(entity_id.encode("utf-8")).hexdigest()
                                            for entity_id in _ENTITY_ID_IN_TEXT_RE.findall(value)
                                        })
                                    }
                                ),
                            }
                            if is_group_member:
                                dynamic_item["kind"] = "group_member"
                            elif is_device_reference:
                                dynamic_item["kind"] = "device_reference"
                            else:
                                dynamic_item["kind"] = "entity_reference"
                            result["dynamic_fields"].append(dynamic_item)
                        continue

                    if field in _ENTITY_FIELDS and _is_device_action_field(location):
                        try:
                            uuid.UUID(value)
                        except (ValueError, AttributeError):
                            pass
                        else:
                            key = (value, relative, line, location)
                            if key not in seen_entity_registry_refs:
                                seen_entity_registry_refs.add(key)
                                result["entity_registry_references"].append({
                                    "entity_registry_id": value,
                                    "path": relative,
                                    "line": line,
                                    "field": location,
                                    "start_index": node.start_mark.index,
                                    "end_index": node.end_mark.index,
                                    "style": node.style,
                                    "tag": node.tag,
                                    "kind": "entity_registry_reference",
                                })
                            continue

                    if is_device_reference:
                        try:
                            uuid.UUID(value)
                        except (ValueError, AttributeError):
                            continue
                        key = (value, relative, line, location)
                        if key not in seen_device_refs:
                            seen_device_refs.add(key)
                            result["device_references"].append({
                                "device_id": value,
                                "path": relative,
                                "line": line,
                                "field": location,
                                "start_index": node.start_mark.index,
                                "end_index": node.end_mark.index,
                                "style": node.style,
                                "tag": node.tag,
                                "kind": "device_reference",
                            })
                        continue

                    if _ENTITY_ID_RE.fullmatch(value):
                        key = (value, relative, line, location)
                        if key not in seen_refs:
                            seen_refs.add(key)
                            result["references"].append({
                                "entity_id": value,
                                "path": relative,
                                "line": line,
                                "field": location,
                                "kind": reference_kind,
                            })
                            result["source_spans"].append({
                                "entity_id": value,
                                "path": relative,
                                "line": line,
                                "field": location,
                                "start_index": node.start_mark.index,
                                "end_index": node.end_mark.index,
                                "style": node.style,
                                "tag": node.tag,
                            })

        # Each file is atomic: a complexity or nesting failure discards every
        # candidate collected from that file, then scanning continues.
        reference_count = len(result["references"])
        span_count = len(result["source_spans"])
        device_reference_count = len(result["device_references"])
        device_trigger_reference_count = len(result["device_trigger_references"])
        entity_registry_reference_count = len(result["entity_registry_references"])
        dynamic_count = len(result["dynamic_fields"])
        template_count = len(result["template_fields"])
        traversal_visits = 0
        try:
            walk_iteratively(document)
        except (_YamlComplexityLimitExceeded, RecursionError):
            del result["references"][reference_count:]
            del result["source_spans"][span_count:]
            del result["device_references"][device_reference_count:]
            del result["device_trigger_references"][device_trigger_reference_count:]
            del result["entity_registry_references"][entity_registry_reference_count:]
            del result["dynamic_fields"][dynamic_count:]
            del result["template_fields"][template_count:]
            seen_refs = {
                (item["entity_id"], item["path"], item["line"], item["field"])
                for item in result["references"]
            }
            seen_device_refs = {
                (item["device_id"], item["path"], item["line"], item["field"])
                for item in result["device_references"]
            }
            seen_device_trigger_refs = {
                (item["device_id"], item["path"], item["line"], item["field"])
                for item in result["device_trigger_references"]
            }
            seen_entity_registry_refs.clear()
            seen_entity_registry_refs.update({
                (item["entity_registry_id"], item["path"], item["line"], item["field"])
                for item in result["entity_registry_references"]
            })
            seen_dynamic = {
                (item["path"], item["line"], item["field"])
                for item in result["dynamic_fields"]
            }
            seen_templates = {
                (item["path"], item["line"], item["field"])
                for item in result["template_fields"]
            }
            reason = (
                "yaml_complexity_limit_exceeded"
                if traversal_visits > max_nodes_per_file
                else "yaml_nesting_limit_exceeded"
            )
            result["errors"].append({"path": relative, "reason": reason})

    result["references"].sort(
        key=lambda item: (item["entity_id"], item["path"], item["line"], item["field"])
    )
    result["device_references"].sort(
        key=lambda item: (item["device_id"], item["path"], item["line"], item["field"])
    )
    result["device_trigger_references"].sort(
        key=lambda item: (item["path"], item["line"], item["field"])
    )
    result["entity_registry_references"].sort(
        key=lambda item: (
            item["entity_registry_id"], item["path"], item["line"], item["field"]
        )
    )
    result["dynamic_fields"].sort(
        key=lambda item: (item["path"], item["line"], item["field"])
    )
    result["template_fields"].sort(
        key=lambda item: (item["path"], item["line"], item["field"])
    )
    result["errors"].sort(key=lambda item: (item["path"], item["reason"]))
    result["summary"] = {
        "static_references": len(result["references"]),
        "device_references": len(result["device_references"]),
        "device_trigger_references": len(result["device_trigger_references"]),
        "entity_registry_references": len(result["entity_registry_references"]),
        "dynamic_fields": len(result["dynamic_fields"]),
        "template_fields": len(result["template_fields"]),
        "errors": len(result["errors"]),
        "total_bytes_read": total_size,
    }
    result["scan_status"] = (
        "partial"
        if result["errors"] or include_graph.get("scan_status") != "complete"
        else "complete"
    )
    return result


async def async_discover_yaml_entity_references(
    hass: Any, include_graph: dict[str, Any]
) -> dict[str, Any]:
    """Run bounded YAML reference discovery outside the Home Assistant event loop."""
    return await hass.async_add_executor_job(
        discover_yaml_entity_references, hass.config.config_dir, include_graph
    )


def discover_blueprint_references(
    config_dir: str | Path,
    directory_scan: dict[str, Any],
    include_graph: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Discover static references in blueprint YAML without claiming activation."""
    blueprint_files = [
        item
        for item in directory_scan.get("files", [])
        if isinstance(item.get("path"), str)
        and item["path"].startswith("blueprints/")
    ]
    result: dict[str, Any] = {
        "files": [
            {"path": item["path"], "status": "discovered_unconfirmed"}
            for item in blueprint_files
        ],
        "references": [],
        "device_references": [],
        "dynamic_fields": [],
        "errors": [],
        "classification": (
            "discovered_blueprint_yaml_not_proof_of_loaded_or_instantiated_blueprints"
        ),
        "scan_status": "not_present",
        "summary": {
            "blueprint_files": len(blueprint_files),
            "static_references": 0,
            "device_references": 0,
            "dynamic_fields": 0,
            "errors": 0,
            "total_bytes_read": 0,
        },
    }

    if not blueprint_files:
        if directory_scan.get("scan_status") != "complete":
            result["scan_status"] = "partial"
        return result

    blueprint_graph: dict[str, Any] = {
        "reachable_files": blueprint_files,
        "scan_status": directory_scan.get("scan_status", "partial"),
    }
    if include_graph is not None:
        for key in (
            "_parsed_documents",
            "_parsed_document_sizes",
            "_document_errors",
        ):
            if key in include_graph:
                # Share the mutable request-local maps so blueprint files that
                # are not active are parsed once and can be reused if needed.
                blueprint_graph[key] = include_graph[key]
    parsed = discover_yaml_entity_references(config_dir, blueprint_graph)
    result.update(parsed)
    result["files"] = [
        {"path": item["path"], "status": "discovered_unconfirmed"}
        for item in blueprint_files
    ]
    result["classification"] = (
        "discovered_blueprint_yaml_not_proof_of_loaded_or_instantiated_blueprints"
    )
    result["references_classification"] = (
        "static_blueprint_references_not_runtime_confirmed"
    )
    result["summary"]["blueprint_files"] = len(blueprint_files)
    return result


async def async_discover_blueprint_references(
    hass: Any,
    directory_scan: dict[str, Any],
    include_graph: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Parse discovered blueprint YAML off the Home Assistant event loop."""
    return await hass.async_add_executor_job(
        discover_blueprint_references,
        hass.config.config_dir,
        directory_scan,
        include_graph,
    )


"""Pure rollback algorithms for YAML, dashboard and group migrations."""

from __future__ import annotations

import difflib
import hashlib
import json
import re
from typing import Any

import yaml

from .migration_errors import MigrationFileError


def _sha256(content: bytes) -> str:
    """Return the SHA-256 digest for migration snapshots."""
    return hashlib.sha256(content).hexdigest()


def _yaml_root_item_ids_by_line(lines: list[str]) -> dict[int, str]:
    """Map each line in a root-level YAML list item to its stable string ID."""
    starts: list[tuple[int, str]] = []
    for index, line in enumerate(lines):
        match = re.match(r"^-\s+id\s*:\s*(.*?)\s*(?:#.*)?$", line.rstrip("\r\n"))
        if match is None or not match.group(1):
            continue
        try:
            value = yaml.safe_load(match.group(1))
        except yaml.YAMLError:
            continue
        if isinstance(value, str) and value:
            starts.append((index, value))

    result: dict[int, str] = {}
    for position, (start, item_id) in enumerate(starts):
        end = starts[position + 1][0] if position + 1 < len(starts) else len(lines)
        for line_index in range(start, end):
            result[line_index] = item_id
    return result


def _replacement_is_new_yaml_items(
    previous_lines: list[str], replacement_lines: list[str]
) -> bool:
    """Identify a replaced block as deleted YAML list items plus newly-added items."""
    previous_ids = set(_yaml_root_item_ids_by_line(previous_lines).values())
    replacement_ids = set(_yaml_root_item_ids_by_line(replacement_lines).values())
    return bool(previous_ids and replacement_ids and previous_ids.isdisjoint(replacement_ids))


def _merge_yaml_rollback_text(
    original_text: str, migrated_text: str, current_text: str
) -> str | None:
    """Undo SDM's exact line-local replacements while preserving later edits.

    Migration replaces entity IDs without changing YAML line boundaries. Diffing
    whole YAML documents character-by-character is pathological for repetitive
    automation files (SequenceMatcher with autojunk=False can take minutes).
    Compare corresponding lines instead, then map changed lines by occurrence
    order. If a changed line itself was edited or its occurrences became
    ambiguous, fail closed rather than overwriting user content.
    """
    if current_text == migrated_text:
        return original_text

    original_lines = original_text.splitlines(keepends=True)
    migrated_lines = migrated_text.splitlines(keepends=True)
    current_lines = current_text.splitlines(keepends=True)
    if len(original_lines) != len(migrated_lines):
        return None

    current_offsets: list[int] = []
    offset = 0
    for line in current_lines:
        current_offsets.append(offset)
        offset += len(line)

    # Keep occurrence order so duplicate entity references remain independently
    # reversible without running a quadratic full-document diff.
    migrated_occurrence_rank: list[int] = []
    migrated_counts: dict[str, int] = {}
    for line in migrated_lines:
        rank = migrated_counts.get(line, 0)
        migrated_occurrence_rank.append(rank)
        migrated_counts[line] = rank + 1

    current_positions: dict[str, list[int]] = {}
    for index, line in enumerate(current_lines):
        current_positions.setdefault(line, []).append(index)
    migrated_item_ids_by_line = _yaml_root_item_ids_by_line(migrated_lines)
    current_item_ids_by_line = _yaml_root_item_ids_by_line(current_lines)
    # Count each root list item once, not every line belonging to that item.
    migrated_id_counts: dict[str, int] = {}
    current_id_counts: dict[str, int] = {}
    for index, item_id in migrated_item_ids_by_line.items():
        if migrated_lines[index].startswith("- id:"):
            migrated_id_counts[item_id] = migrated_id_counts.get(item_id, 0) + 1
    for index, item_id in current_item_ids_by_line.items():
        if current_lines[index].startswith("- id:"):
            current_id_counts[item_id] = current_id_counts.get(item_id, 0) + 1
    # Stable automation IDs are useful only when unique. Synthetic/legacy YAML
    # and some hand-written files may repeat IDs; in that case fall back to the
    # established occurrence-based matcher instead of treating duplicates as
    # distinct transaction identities.
    migrated_item_ids_by_line = {
        index: item_id
        for index, item_id in migrated_item_ids_by_line.items()
        if migrated_id_counts[item_id] == 1
    }
    current_item_ids_by_line = {
        index: item_id
        for index, item_id in current_item_ids_by_line.items()
        if current_id_counts[item_id] == 1
    }
    current_item_ids = set(current_item_ids_by_line.values())
    migrated_item_line_ranks: dict[tuple[str, str], int] = {}
    migrated_item_line_counts: dict[tuple[str, str], int] = {}
    current_item_positions: dict[tuple[str, str], list[int]] = {}
    for index, line in enumerate(migrated_lines):
        item_id = migrated_item_ids_by_line.get(index)
        if item_id is not None:
            key = (item_id, line)
            migrated_item_line_ranks[key] = migrated_item_line_counts.get(key, 0)
            migrated_item_line_counts[key] = migrated_item_line_counts.get(key, 0) + 1
    for index, line in enumerate(current_lines):
        item_id = current_item_ids_by_line.get(index)
        if item_id is not None:
            current_item_positions.setdefault((item_id, line), []).append(index)

    # First align the migrated document with the current document. This
    # distinguishes SDM's original occurrences from identical references that
    # a user may have added later (including a new automation inserted before
    # the migrated one). The line-level matcher is linear for normal YAML and
    # keeps the large repetitive-file case bounded through its autojunk mode.
    aligned_current_lines: dict[int, int] = {}
    alignment_opcodes: list[tuple[str, int, int, int, int]] = []
    if current_lines != migrated_lines:
        matcher = difflib.SequenceMatcher(
            a=migrated_lines, b=current_lines, autojunk=True
        )
        alignment_opcodes = matcher.get_opcodes()
        for block in matcher.get_matching_blocks():
            for relative_index in range(block.size):
                aligned_current_lines[block.a + relative_index] = (
                    block.b + relative_index
                )

    replacements: list[tuple[int, int, str]] = []
    skipped_deleted_lines = 0
    for line_index, (old_line, new_line) in enumerate(
        zip(original_lines, migrated_lines, strict=True)
    ):
        if old_line == new_line:
            continue

        # Entity IDs are line-local YAML scalars. Keep the detailed character
        # diff bounded to this one line, retaining the short-island coalescing
        # needed for IDs whose text shares coincidental characters.
        line_opcodes = difflib.SequenceMatcher(
            a=old_line, b=new_line, autojunk=False
        ).get_opcodes()
        clusters: list[list[int]] = []
        active: list[int] | None = None
        for tag, old_start, old_end, new_start, new_end in line_opcodes:
            if tag == "equal":
                if active is not None and old_end - old_start <= 8:
                    active[1] = old_end
                    active[3] = new_end
                else:
                    if active is not None:
                        clusters.append(active)
                        active = None
                continue
            if active is None:
                active = [old_start, old_end, new_start, new_end]
            elif active[1] == old_start and active[3] == new_start:
                active[1] = old_end
                active[3] = new_end
            else:
                clusters.append(active)
                active = [old_start, old_end, new_start, new_end]
        if active is not None:
            clusters.append(active)

        matching_positions = current_positions.get(new_line, [])
        # Prefer the sequence alignment when it can identify this exact
        # migrated line. It remains correct when a user inserts another
        # automation containing the same SDM entity reference. Fall back to
        # occurrence order only when the number of identical lines is
        # unchanged; otherwise the location is ambiguous and rollback fails
        # closed rather than changing a newly-added reference.
        migrated_item_id = migrated_item_ids_by_line.get(line_index)
        current_line_index = aligned_current_lines.get(line_index)
        # Repeated entity_id lines can be identical across automations. Never
        # let the line matcher bind a deleted automation's reference to a new
        # automation that happens to contain the same SDM entity.
        if (
            current_line_index is not None
            and migrated_item_id is not None
            and current_item_ids_by_line.get(current_line_index) != migrated_item_id
        ):
            current_line_index = None
        if current_line_index is None:
            # A user may delete an entire migrated automation after migration.
            # Never recreate it during rollback. A replace is safe only when
            # stable root YAML item IDs prove different items were added.
            deleted_or_replaced_by_new_item = bool(
                migrated_item_id and migrated_item_id not in current_item_ids
            )
            # When a unique stable ID still exists, the automation is still
            # present even if SequenceMatcher aligned its repeated lines with
            # another item. Resolve it by item ID below; do not infer deletion
            # from a line-level delete opcode.
            if migrated_item_id is None:
                for tag, old_start, old_end, new_start, new_end in alignment_opcodes:
                    if old_start <= line_index < old_end:
                        if tag == "delete":
                            deleted_or_replaced_by_new_item = True
                        elif tag == "replace" and _replacement_is_new_yaml_items(
                            migrated_lines[old_start:old_end],
                            current_lines[new_start:new_end],
                        ):
                            deleted_or_replaced_by_new_item = True
                        break
            if deleted_or_replaced_by_new_item:
                skipped_deleted_lines += 1
                continue
            if migrated_item_id is not None:
                key = (migrated_item_id, new_line)
                scoped_positions = current_item_positions.get(key, [])
                expected_count = migrated_item_line_counts.get(key, 0)
                rank = migrated_item_line_ranks[key]
                if len(scoped_positions) > expected_count:
                    return None
                if rank >= len(scoped_positions):
                    # The automation still exists, but this exact migrated
                    # reference line was removed after migration. Do not
                    # recreate user-deleted actions or references.
                    skipped_deleted_lines += 1
                    continue
                current_line_index = scoped_positions[rank]
            else:
                if len(matching_positions) != migrated_counts[new_line]:
                    return None
                current_line_index = matching_positions[
                    migrated_occurrence_rank[line_index]
                ]
        if current_line_index >= len(current_lines) or current_lines[current_line_index] != new_line:
            return None
        for old_start, old_end, new_start, new_end in clusters:
            # Insertion-only changes (such as adding "sdm_") are valid. A
            # deletion-only span cannot be mapped safely.
            if new_start == new_end:
                return None
            changed_span = new_line[new_start:new_end]
            current_start = current_offsets[current_line_index] + new_start
            current_end = current_start + len(changed_span)
            if current_text[current_start:current_end] != changed_span:
                return None
            replacements.append(
                (
                    current_start,
                    current_end,
                    old_line[old_start:old_end],
                )
            )

    if not replacements:
        # All migrated lines may have been deliberately deleted by the user.
        # The correct rollback is a verified no-op on this file.
        return current_text if skipped_deleted_lines else None
    merged = current_text
    previous_start = len(current_text) + 1
    for start, end, replacement_text in sorted(replacements, reverse=True):
        if end > previous_start:
            return None
        merged = merged[:start] + replacement_text + merged[end:]
        previous_start = start
    try:
        yaml.compose(merged, Loader=yaml.SafeLoader)
    except (yaml.YAMLError, RecursionError):
        return None
    return merged




def _merge_yaml_rollback_text_by_reference_paths(
    original_text: str,
    migrated_text: str,
    current_text: str,
    references: list[dict[str, Any]],
    previous_reference_results: list[dict[str, Any]] | None = None,
) -> tuple[str, list[dict[str, Any]]]:
    """Restore only the recorded YAML scalar paths, preserving unrelated edits."""
    def parse(text: str, *, allow_empty: bool = False) -> yaml.nodes.Node:
        try:
            document = yaml.compose(text, Loader=yaml.SafeLoader)
            if document is None and allow_empty:
                # Home Assistant permits a user to remove every automation.
                # Model that empty file as an empty sequence so each recorded
                # reference can be classified as deleted without recreating it.
                document = yaml.compose("[]", Loader=yaml.SafeLoader)
        except (yaml.YAMLError, RecursionError) as err:
            raise MigrationFileError("rollback_yaml_merge_invalid") from err
        if document is None:
            raise MigrationFileError("rollback_yaml_merge_invalid")
        return document

    def path_parts(value: str) -> list[str | int] | None:
        if not isinstance(value, str) or not value:
            return None
        parts: list[str | int] = []
        matches = list(re.finditer(r"([A-Za-z0-9_-]+)|\[(\d+)\]", value))
        if not matches:
            return None
        for match in matches:
            parts.append(match.group(1) if match.group(1) is not None else int(match.group(2)))
        normalized = ""
        for part in parts:
            normalized += f"[{part}]" if isinstance(part, int) else (
                f".{part}" if normalized else part
            )
        return parts if normalized == value else None

    def node_at(root: yaml.nodes.Node, parts: list[str | int]) -> yaml.nodes.Node | None:
        node = root
        for part in parts:
            if isinstance(part, int):
                if not isinstance(node, yaml.nodes.SequenceNode) or part >= len(node.value):
                    return None
                node = node.value[part]
                continue
            if not isinstance(node, yaml.nodes.MappingNode):
                return None
            matches = [
                value_node
                for key_node, value_node in node.value
                if isinstance(key_node, yaml.nodes.ScalarNode) and key_node.value == part
            ]
            if len(matches) != 1:
                return None
            node = matches[0]
        return node

    def root_item_scalar(
        root: yaml.nodes.Node, index: int, key: str
    ) -> str | None:
        if not isinstance(root, yaml.nodes.SequenceNode) or index >= len(root.value):
            return None
        item = root.value[index]
        if not isinstance(item, yaml.nodes.MappingNode):
            return None
        matches = [
            value_node
            for key_node, value_node in item.value
            if isinstance(key_node, yaml.nodes.ScalarNode)
            and key_node.value == key
        ]
        if (
            len(matches) == 1
            and isinstance(matches[0], yaml.nodes.ScalarNode)
            and matches[0].tag == "tag:yaml.org,2002:str"
        ):
            return matches[0].value
        return None

    def replacement(value: str, style: str | None) -> str:
        if style == "'":
            return "'" + value.replace("'", "''") + "'"
        if style == '"':
            return json.dumps(value, ensure_ascii=False)
        return value

    original_root = parse(original_text)
    migrated_root = parse(migrated_text)
    current_root = parse(current_text, allow_empty=True)
    previous = {
        item.get("item_id"): item.get("status")
        for item in (previous_reference_results or [])
        if isinstance(item, dict) and isinstance(item.get("item_id"), str)
    }

    prepared: list[dict[str, Any]] = []
    results: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    field_counts: dict[str, int] = {}
    for reference in references:
        reference_path = (
            reference.get("path", reference.get("field"))
            if isinstance(reference, dict)
            else None
        )
        if isinstance(reference_path, str):
            field_counts[reference_path] = field_counts.get(reference_path, 0) + 1
    for reference in references:
        if not isinstance(reference, dict):
            raise MigrationFileError("transaction_manifest_invalid")
        item_id = reference.get("item_id")
        field = reference.get("field")
        reference_path = reference.get("path", field)
        source = reference.get("entity_id")
        target = reference.get("target_entity_id")
        restore_value = reference.get("restore_entity_id", source)
        if (
            not isinstance(item_id, str) or not item_id
            or not isinstance(field, str) or not field
            or not isinstance(source, str) or not source
            or not isinstance(target, str) or not target
            or not isinstance(restore_value, str) or not restore_value
        ):
            raise MigrationFileError("transaction_manifest_invalid")
        if item_id in seen_ids:
            raise MigrationFileError("transaction_manifest_invalid")
        seen_ids.add(item_id)
        result = {
            "item_id": item_id,
            "field": field,
            "entity_id": source,
            "target_entity_id": target,
            **(
                {"restore_entity_id": restore_value, "preexisting": True}
                if "restore_entity_id" in reference else {}
            ),
        }
        if reference.get("rollback_action") == "skip":
            result.update(
                status="skipped",
                reason=reference.get(
                    "rollback_skip_reason",
                    "rollback_current_source_manual_review_required",
                ),
                manual_review=True,
                current_source_entity_id=reference.get("current_source_entity_id"),
                missing_capabilities=reference.get("rollback_missing_capabilities", []),
                original_value=reference.get("rollback_original_value"),
                current_value=reference.get("rollback_current_value"),
                automation_id=reference.get("automation_id") or reference.get("root_item_id"),
                edit_url=reference.get("edit_url"),
                additional_count=reference.get("additional_count"),
            )
            results.append(result)
            continue
        parts = path_parts(reference_path)
        if parts is None:
            result.update(status="failed", reason="rollback_reference_path_invalid")
            results.append(result)
            continue
        if field_counts.get(reference_path, 0) > 1:
            result.update(status="failed", reason="rollback_reference_path_ambiguous")
            results.append(result)
            continue
        original_node = node_at(original_root, parts)
        migrated_node = node_at(migrated_root, parts)

        # Root-list positions are not stable: Home Assistant moves list items
        # when an automation is deleted. Resolve the current item by its
        # persisted automation ID before following the remaining scalar path.
        current_parts = parts
        root_item_id = reference.get("root_item_id")
        # Older recovery transactions did not persist root_item_id. Derive it
        # from their immutable original snapshot so pending recoveries also
        # benefit from stable-ID matching after the integration is upgraded.
        if (
            not isinstance(root_item_id, str)
            and parts
            and isinstance(parts[0], int)
        ):
            root_item_id = root_item_scalar(original_root, parts[0], "id")
        if isinstance(root_item_id, str) and root_item_id:
            result["automation_id"] = root_item_id
        if (
            parts
            and isinstance(parts[0], int)
            and isinstance(original_root, yaml.nodes.SequenceNode)
            and not (isinstance(root_item_id, str) and root_item_id)
        ):
            # A position is not a safe identity. If the original root item had
            # no stable ID, do not risk restoring into a different item after
            # list edits; report the ambiguity instead.
            result.update(
                status="failed",
                reason="rollback_reference_automation_identity_missing",
            )
            results.append(result)
            continue
        if (
            isinstance(root_item_id, str)
            and root_item_id
            and parts
            and isinstance(parts[0], int)
        ):
            if not isinstance(current_root, yaml.nodes.SequenceNode):
                result.update(
                    status="failed",
                    reason="rollback_reference_root_structure_changed",
                )
                results.append(result)
                continue
            matching_indexes: list[int] = []
            for index, root_item in enumerate(current_root.value):
                if not isinstance(root_item, yaml.nodes.MappingNode):
                    continue
                id_nodes = [
                    value_node
                    for key_node, value_node in root_item.value
                    if isinstance(key_node, yaml.nodes.ScalarNode)
                    and key_node.value == "id"
                ]
                if (
                    len(id_nodes) == 1
                    and isinstance(id_nodes[0], yaml.nodes.ScalarNode)
                    and id_nodes[0].tag == "tag:yaml.org,2002:str"
                    and id_nodes[0].value == root_item_id
                ):
                    matching_indexes.append(index)
            if not matching_indexes:
                original_alias = root_item_scalar(original_root, parts[0], "alias")
                if original_alias:
                    result["automation_name"] = original_alias
                result.update(
                    status="skipped_deleted",
                    reason="rollback_reference_automation_deleted",
                )
                results.append(result)
                continue
            if len(matching_indexes) > 1:
                result.update(
                    status="failed",
                    reason="rollback_reference_automation_id_ambiguous",
                )
                results.append(result)
                continue
            current_parts = [matching_indexes[0], *parts[1:]]
            current_alias = root_item_scalar(current_root, matching_indexes[0], "alias")
            if current_alias:
                result["automation_name"] = current_alias

        current_node = node_at(current_root, current_parts)
        if not all(
            isinstance(node, yaml.nodes.ScalarNode)
            and node.tag == "tag:yaml.org,2002:str"
            for node in (original_node, migrated_node)
        ):
            result.update(status="failed", reason="rollback_reference_path_missing")
            results.append(result)
            continue
        if current_node is None and isinstance(root_item_id, str) and root_item_id:
            result.update(
                status="skipped_deleted",
                reason="rollback_reference_removed_after_migration",
            )
            results.append(result)
            continue
        if not (
            isinstance(current_node, yaml.nodes.ScalarNode)
            and current_node.tag == "tag:yaml.org,2002:str"
        ):
            result.update(status="failed", reason="rollback_reference_path_missing")
            results.append(result)
            continue
        if original_node.value != source or migrated_node.value != target:
            result.update(status="failed", reason="rollback_reference_snapshot_mismatch")
            results.append(result)
            continue
        if current_node.value == restore_value:
            result.update(status="already_restored")
            results.append(result)
            continue
        if current_node.value == source and restore_value != source:
            prepared.append({
                **result,
                "start": current_node.start_mark.index,
                "end": current_node.end_mark.index,
                "replacement": replacement(restore_value, current_node.style),
            })
            continue
        if current_node.value != target:
            result.update(status="failed", reason="rollback_reference_conflict_changed")
            results.append(result)
            continue
        if previous.get(item_id) in {"restored", "already_restored"}:
            result.update(status="failed", reason="rollback_reference_changed_after_partial")
            results.append(result)
            continue
        prepared.append({
            **result,
            "start": current_node.start_mark.index,
            "end": current_node.end_mark.index,
            "replacement": replacement(restore_value, current_node.style),
        })

    # Aliases or duplicate paths can resolve to the same YAML scalar. Fail
    # closed for every overlapping reference rather than applying two writes.
    overlaps: set[str] = set()
    for index, left in enumerate(prepared):
        for right in prepared[index + 1:]:
            if left["start"] < right["end"] and right["start"] < left["end"]:
                overlaps.add(left["item_id"])
                overlaps.add(right["item_id"])
    if overlaps:
        retained: list[dict[str, Any]] = []
        for item in prepared:
            if item["item_id"] in overlaps:
                results.append({
                    key: item[key]
                    for key in ("item_id", "field", "entity_id", "target_entity_id")
                } | {
                    "status": "failed",
                    "reason": "rollback_reference_path_ambiguous",
                })
            else:
                retained.append(item)
        prepared = retained

    updated = current_text
    for item in sorted(prepared, key=lambda value: value["start"], reverse=True):
        updated = (
            updated[:item["start"]]
            + item["replacement"]
            + updated[item["end"]:]
        )
        results.append({
            key: item[key]
            for key in ("item_id", "field", "entity_id", "target_entity_id")
        } | {"status": "restored"})

    if updated.strip():
        try:
            yaml.compose(updated, Loader=yaml.SafeLoader)
        except (yaml.YAMLError, RecursionError) as err:
            raise MigrationFileError("rollback_yaml_merge_invalid") from err
    results.sort(key=lambda item: str(item.get("item_id") or ""))
    return updated, results

def _merge_yaml_rollback_text_by_entity_mapping(
    original_text: str,
    migrated_text: str,
    current_text: str,
    mappings: list[dict[str, str]],
    *,
    revert_added_sdm_references: bool = False,
) -> str | None:
    """Undo mapped entity replacements per stable root YAML item.

    This remains deterministic when Home Assistant changes an entity_id scalar
    into a list, or when another migration/user edit adds references to the
    same automation. Existing references and unrelated YAML content are kept.
    Extra post-migration references are kept unless explicitly requested.
    Return None when stable root item IDs are unavailable.
    """
    if not mappings or current_text == migrated_text:
        return None

    def item_lines(
        text: str, *, allow_empty: bool = False,
    ) -> tuple[
        list[str], dict[str, list[int]], dict[str, list[int]]
    ] | None:
        lines = text.splitlines(keepends=True)
        line_ids = _yaml_root_item_ids_by_line(lines)
        starts = [
            (index, item_id)
            for index, item_id in line_ids.items()
            if re.match(r"^-\s+id\s*:", lines[index])
        ]
        if not starts:
            if allow_empty and not text.strip():
                return lines, {}, {}
            return None
        counts: dict[str, int] = {}
        for _index, item_id in starts:
            counts[item_id] = counts.get(item_id, 0) + 1
        ambiguous_ids = {
            item_id for item_id, count in counts.items() if count != 1
        }
        grouped: dict[str, list[int]] = {}
        ambiguous: dict[str, list[int]] = {}
        for index, item_id in line_ids.items():
            target = ambiguous if item_id in ambiguous_ids else grouped
            target.setdefault(item_id, []).append(index)
        return lines, grouped, ambiguous

    original = item_lines(original_text)
    migrated = item_lines(migrated_text)
    current = item_lines(current_text, allow_empty=True)
    if original is None or migrated is None or current is None:
        return None
    original_lines, original_items, original_ambiguous = original
    migrated_lines, migrated_items, migrated_ambiguous = migrated
    current_lines, current_items, current_ambiguous = current
    if set(original_items) != set(migrated_items):
        raise MigrationFileError("rollback_yaml_snapshot_identity_mismatch")

    compiled: list[tuple[str, str, str, re.Pattern[str]]] = []
    seen_targets: dict[str, tuple[str, str]] = {}
    for mapping in mappings:
        if not isinstance(mapping, dict):
            raise MigrationFileError("transaction_manifest_invalid")
        source = mapping.get("original_entity_id")
        target = mapping.get("sdm_entity_id")
        restore = mapping.get("restore_entity_id", source)
        if (
            not isinstance(source, str) or not source
            or not isinstance(target, str) or not target
            or not isinstance(restore, str) or not restore
        ):
            raise MigrationFileError("transaction_manifest_invalid")
        identity = (source, restore)
        if target in seen_targets and seen_targets[target] != identity:
            raise MigrationFileError("rollback_new_sdm_reference_ambiguous")
        seen_targets[target] = identity
        compiled.append((source, target, restore, re.compile(
            rf"(?<![A-Za-z0-9_]){re.escape(target)}(?![A-Za-z0-9_])"
        )))

    # Duplicate legacy automation IDs cannot identify an individual item.
    # They are safe to ignore only when this transaction did not change any
    # mapped source/target count inside them. If the user asks to revert added
    # references, a post-migration addition in an ambiguous item fails closed.
    for item_id in (
        set(original_ambiguous) | set(migrated_ambiguous) | set(current_ambiguous)
    ):
        old_indices = original_ambiguous.get(item_id, [])
        migrated_indices = migrated_ambiguous.get(item_id, [])
        current_indices = current_ambiguous.get(item_id, [])
        for source, _target, _restore, target_pattern in compiled:
            source_pattern = re.compile(
                rf"(?<![A-Za-z0-9_]){re.escape(source)}(?![A-Za-z0-9_])"
            )
            old_source_count = sum(
                len(source_pattern.findall(original_lines[index]))
                for index in old_indices
            )
            migrated_source_count = sum(
                len(source_pattern.findall(migrated_lines[index]))
                for index in migrated_indices
            )
            old_target_count = sum(
                len(target_pattern.findall(original_lines[index]))
                for index in old_indices
            )
            migrated_target_count = sum(
                len(target_pattern.findall(migrated_lines[index]))
                for index in migrated_indices
            )
            current_target_count = sum(
                len(target_pattern.findall(current_lines[index]))
                for index in current_indices
            )
            if (
                old_source_count != migrated_source_count
                or old_target_count != migrated_target_count
                or (
                    revert_added_sdm_references
                    and current_target_count > migrated_target_count
                )
            ):
                raise MigrationFileError("rollback_yaml_item_identity_ambiguous")

    replacements: dict[int, list[tuple[int, int, str]]] = {}
    for item_id, current_indices in current_items.items():
        migrated_indices = migrated_items.get(item_id)
        original_indices = original_items.get(item_id)
        is_new_item = migrated_indices is None
        if is_new_item and not revert_added_sdm_references:
            continue
        for source, target, restore, pattern in compiled:
            original_count = 0
            migrated_count = 0
            if original_indices is not None and migrated_indices is not None:
                original_count = sum(
                    len(pattern.findall(original_lines[index]))
                    for index in original_indices
                )
                migrated_count = sum(
                    len(pattern.findall(migrated_lines[index]))
                    for index in migrated_indices
                )
            migrated_additions = migrated_count - original_count
            source_pattern = re.compile(
                rf"(?<![A-Za-z0-9_]){re.escape(source)}(?![A-Za-z0-9_])"
            )
            original_source_count = sum(
                len(source_pattern.findall(original_lines[index]))
                for index in (original_indices or [])
            )
            if migrated_additions < 0 or migrated_additions > original_source_count:
                raise MigrationFileError("rollback_yaml_snapshot_mapping_mismatch")
            current_matches: list[tuple[int, re.Match[str]]] = []
            for index in current_indices:
                current_matches.extend(
                    (index, match) for match in pattern.finditer(current_lines[index])
                )
            preserve_count = min(original_count, len(current_matches))
            replace_limit = (
                len(current_matches)
                if revert_added_sdm_references
                else min(len(current_matches), original_count + migrated_additions)
            )
            # If a user added another reference to this same automation after
            # migration, occurrence order is not a safe identity. Anchor each
            # migrated occurrence to its immediately preceding YAML line
            # (for example, the action service line). A distinct inserted
            # action is therefore preserved, while indistinguishable duplicate
            # actions fail closed instead of guessing.
            if (
                not revert_added_sdm_references
                and migrated_additions > 0
                and len(current_matches) > replace_limit
                and original_indices is not None
                and len(original_indices) == len(migrated_indices or [])
            ):
                migrated_contexts: list[str] = []
                for position, migrated_index in enumerate(migrated_indices or []):
                    original_index = original_indices[position]
                    old_count = len(pattern.findall(original_lines[original_index]))
                    new_matches = list(pattern.finditer(migrated_lines[migrated_index]))
                    for _match in new_matches[old_count:]:
                        previous_index = migrated_index - 1
                        if (
                            previous_index < 0
                            or previous_index not in migrated_indices
                        ):
                            raise MigrationFileError(
                                "rollback_yaml_item_reference_ambiguous",
                                details={"item_id": item_id, "sdm_entity_id": target},
                            )
                        migrated_contexts.append(migrated_lines[previous_index])
                if len(migrated_contexts) != migrated_additions:
                    raise MigrationFileError(
                        "rollback_yaml_item_reference_ambiguous",
                        details={"item_id": item_id, "sdm_entity_id": target},
                    )

                selected: list[tuple[int, re.Match[str]]] = []
                for context_line in migrated_contexts:
                    candidates = [
                        (index, match)
                        for index, match in current_matches
                        if index > 0
                        and index - 1 in current_indices
                        and current_lines[index - 1] == context_line
                    ]
                    if len(candidates) != 1:
                        raise MigrationFileError(
                            "rollback_yaml_item_reference_ambiguous",
                            details={
                                "item_id": item_id,
                                "sdm_entity_id": target,
                                "matching_contexts": len(candidates),
                            },
                        )
                    selected.extend(candidates)
                if len({
                    (index, match.start(), match.end())
                    for index, match in selected
                }) != len(selected):
                    raise MigrationFileError(
                        "rollback_yaml_item_reference_ambiguous",
                        details={"item_id": item_id, "sdm_entity_id": target},
                    )
                for index, match in selected:
                    replacements.setdefault(index, []).append(
                        (match.start(), match.end(), restore)
                    )
                continue

            for index, match in current_matches[preserve_count:replace_limit]:
                replacements.setdefault(index, []).append(
                    (match.start(), match.end(), restore)
                )

    updated = list(current_lines)
    for index, spans in replacements.items():
        line = updated[index]
        for start, end, replacement in sorted(spans, reverse=True):
            line = line[:start] + replacement + line[end:]
        updated[index] = line
    merged = "".join(updated)
    try:
        yaml.compose(merged, Loader=yaml.SafeLoader)
    except (yaml.YAMLError, RecursionError) as err:
        raise MigrationFileError("rollback_yaml_merge_invalid") from err
    return merged

def _revert_added_sdm_references(
    migrated_text: str,
    current_text: str,
    mappings: list[dict[str, str]],
) -> tuple[str, int]:
    """Restore mapped references moved or added by edits after migration.

    Stable automation IDs distinguish retained items from newly-created ones.
    In retained items, exact unchanged reference lines are left for the normal
    three-way merge. References moved to edited YAML lines (including a scalar
    entity_id converted to a list) are restored in place.
    """
    if current_text == migrated_text or not mappings:
        return current_text, 0
    if any(not isinstance(mapping, dict) for mapping in mappings):
        raise MigrationFileError("transaction_manifest_invalid")

    targets: dict[str, str] = {}
    originals: dict[str, str] = {}
    patterns: dict[str, re.Pattern[str]] = {}
    extended_patterns: dict[str, re.Pattern[str]] = {}
    for mapping in mappings:
        target = mapping.get("sdm_entity_id")
        original = mapping.get("original_entity_id")
        restore = mapping.get("restore_entity_id", original)
        if (
            not isinstance(target, str) or not target
            or not isinstance(original, str) or not original
            or not isinstance(restore, str) or not restore
        ):
            raise MigrationFileError("transaction_manifest_invalid")
        if target in originals and originals[target] != original:
            raise MigrationFileError("rollback_new_sdm_reference_ambiguous")
        originals[target] = original
        targets[target] = restore
        patterns[target] = re.compile(
            rf"(?<![A-Za-z0-9_]){re.escape(target)}(?![A-Za-z0-9_])"
        )
        extended_patterns[target] = re.compile(
            rf"(?<![A-Za-z0-9_]){re.escape(target)}[A-Za-z0-9_]+"
        )

    migrated_lines = migrated_text.splitlines(keepends=True)
    current_lines = current_text.splitlines(keepends=True)
    migrated_line_ids = _yaml_root_item_ids_by_line(migrated_lines)
    current_line_ids = _yaml_root_item_ids_by_line(current_lines)
    migrated_item_ids = set(migrated_line_ids.values())

    def unique_items(
        lines: list[str], line_ids: dict[int, str]
    ) -> dict[str, list[int]]:
        counts: dict[str, int] = {}
        for index, item_id in line_ids.items():
            if re.match(r"^-\s+id\s*:", lines[index]):
                counts[item_id] = counts.get(item_id, 0) + 1
        result: dict[str, list[int]] = {}
        for index, item_id in line_ids.items():
            if counts.get(item_id) == 1:
                result.setdefault(item_id, []).append(index)
        return result

    migrated_items = unique_items(migrated_lines, migrated_line_ids)
    current_items = unique_items(current_lines, current_line_ids)
    spans_by_line: dict[int, list[tuple[int, int, str]]] = {}
    inserted_lines: set[int] = set()

    for item_id, indices in current_items.items():
        if item_id not in migrated_item_ids:
            inserted_lines.update(indices)
            continue
        old_indices = migrated_items.get(item_id)
        if old_indices is None:
            continue
        for target, pattern in patterns.items():
            old_reference_lines: dict[str, int] = {}
            for old_index in old_indices:
                old_line = migrated_lines[old_index]
                old_matches = list(pattern.finditer(old_line))
                if old_matches:
                    old_reference_lines[old_line] = len(old_matches)
            if any(
                extended_patterns[target].search(current_lines[line_index])
                for line_index in indices
            ) and old_reference_lines:
                raise MigrationFileError("rollback_new_sdm_reference_ambiguous")

            for line_index in indices:
                line = current_lines[line_index]
                matches = list(pattern.finditer(line))
                if not matches:
                    continue
                unchanged_count = old_reference_lines.get(line, 0)
                if unchanged_count:
                    # An inline YAML list can add another identical entity on
                    # the same line. Preserve only the migrated occurrences.
                    for match in matches[unchanged_count:]:
                        spans_by_line.setdefault(line_index, []).append(
                            (match.start(), match.end(), targets[target])
                        )
                    old_reference_lines[line] = max(
                        0, unchanged_count - min(len(matches), unchanged_count)
                    )
                    continue
                # A mapped reference on a changed line has moved or been added.
                # Revert it here; the original unchanged line, if any, remains
                # for the normal three-way merge.
                for match in matches:
                    spans_by_line.setdefault(line_index, []).append(
                        (match.start(), match.end(), targets[target])
                    )

    matcher = difflib.SequenceMatcher(
        a=migrated_lines, b=current_lines, autojunk=True
    )
    for tag, a1, a2, b1, b2 in matcher.get_opcodes():
        if tag == "insert":
            inserted_lines.update(range(b1, b2))
        elif tag == "replace":
            original_lines = migrated_lines[a1:a2]
            changed_lines = current_lines[b1:b2]
            if _replacement_is_new_yaml_items(original_lines, changed_lines):
                inserted_lines.update(range(b1, b2))
                continue
            known_indices = {
                index for indices in current_items.values() for index in indices
            }
            uncertain_lines = [
                current_lines[index] for index in range(b1, b2)
                if index not in inserted_lines and index not in known_indices
            ]
            changed_text = "".join(uncertain_lines)
            original_text = "".join(original_lines)
            for target, pattern in patterns.items():
                if pattern.search(changed_text) or (
                    pattern.search(original_text)
                    and extended_patterns[target].search(changed_text)
                ):
                    raise MigrationFileError("rollback_new_sdm_reference_ambiguous")

    updated = list(current_lines)
    changed = 0
    for index in sorted(inserted_lines):
        line = updated[index]
        for target, pattern in patterns.items():
            line, count = pattern.subn(
                lambda _match, original=targets[target]: original, line
            )
            changed += count
        updated[index] = line

    for index, spans in spans_by_line.items():
        if index in inserted_lines:
            continue
        line = updated[index]
        for span_start, span_end, original in sorted(spans, reverse=True):
            line = line[:span_start] + original + line[span_end:]
            changed += 1
        updated[index] = line

    merged = "".join(updated)
    try:
        yaml.compose(merged, Loader=yaml.SafeLoader)
    except (yaml.YAMLError, RecursionError) as err:
        raise MigrationFileError("rollback_new_sdm_reference_invalid_yaml") from err
    return merged, changed


def _dashboard_storage_config_sha256(text: str | bytes) -> str | None:
    """Hash the Lovelace config, ignoring Home Assistant envelope formatting."""
    try:
        raw = text.decode("utf-8") if isinstance(text, bytes) else text
        envelope = json.loads(raw)
        config = envelope.get("data", {}).get("config")
        if not isinstance(config, (dict, list)):
            return None
        canonical = json.dumps(
            config, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        )
    except (UnicodeDecodeError, TypeError, ValueError, AttributeError):
        return None
    return _sha256(canonical.encode("utf-8"))

def _dashboard_path_parts(location: str) -> list[str | int] | None:
    """Parse a discovered Lovelace location without evaluating expressions."""
    if not isinstance(location, str) or not location:
        return None
    parts: list[str | int] = []
    # Card-mod selector keys such as ``mushroom-shape-icon$`` are valid
    # mapping keys and must remain addressable during rollback validation.
    for match in re.finditer(r"([A-Za-z0-9_$-]+)|\[(\d+)\]", location):
        token = match.group(1) if match.group(1) is not None else match.group(2)
        parts.append(int(token) if match.group(2) is not None else token)
    if not parts or "".join(
        f"[{part}]" if isinstance(part, int) else (("." if index else "") + part)
        for index, part in enumerate(parts)
    ) != location:
        return None
    return parts


def _dashboard_value_at_path(config: Any, parts: list[str | int]) -> Any:
    value = config
    for part in parts:
        if isinstance(part, int):
            if not isinstance(value, list) or part >= len(value):
                raise MigrationFileError("dashboard_rollback_reference_missing")
        elif not isinstance(value, dict) or part not in value:
            raise MigrationFileError("dashboard_rollback_reference_missing")
        value = value[part]
    return value


def _dashboard_set_path(config: Any, parts: list[str | int], value: Any) -> None:
    parent = _dashboard_value_at_path(config, parts[:-1])
    final = parts[-1]
    if isinstance(final, int):
        if not isinstance(parent, list) or final >= len(parent):
            raise MigrationFileError("dashboard_rollback_reference_missing")
    elif not isinstance(parent, dict) or final not in parent:
        raise MigrationFileError("dashboard_rollback_reference_missing")
    parent[final] = value


def _merge_dashboard_storage_config(
    original_config: Any,
    current_config: Any,
    references: list[dict[str, Any]],
    expected_migrated_config_sha256: str,
    manual_review_results: list[dict[str, Any]] | None = None,
) -> Any:
    """Undo only SDM entity fields, retaining independent card/dashboard edits."""
    from copy import deepcopy

    if not isinstance(references, list) or not references:
        raise MigrationFileError("dashboard_rollback_references_missing")
    expected_migrated_config = deepcopy(original_config)
    merged = deepcopy(current_config)
    for reference in references:
        if not isinstance(reference, dict):
            raise MigrationFileError("dashboard_rollback_reference_invalid")
        parts = _dashboard_path_parts(reference.get("location"))
        source = reference.get("entity_id")
        target = reference.get("target_entity_id")
        if parts is None or not isinstance(source, str) or not isinstance(target, str):
            raise MigrationFileError("dashboard_rollback_reference_invalid")
        original_value = _dashboard_value_at_path(original_config, parts)
        current_value = _dashboard_value_at_path(merged, parts)
        if original_value != source:
            raise MigrationFileError("dashboard_rollback_snapshot_mismatch")
        # Validate the complete migrated snapshot even for references that
        # require manual review. Otherwise a skipped reference makes the
        # expected digest incomplete and blocks safe partial dashboard rollback.
        _dashboard_set_path(expected_migrated_config, parts, target)
        if reference.get("rollback_action") == "skip":
            if manual_review_results is not None:
                manual_review_results.append({
                    "item_id": reference.get("item_id"),
                    "field": reference.get("location"),
                    "entity_id": source,
                    "target_entity_id": target,
                    "current_source_entity_id": reference.get("current_source_entity_id"),
                    "status": "skipped",
                    "reason": reference.get(
                        "rollback_skip_reason",
                        "rollback_current_source_manual_review_required",
                    ),
                    "manual_review": True,
                    "missing_capabilities": reference.get(
                        "rollback_missing_capabilities", []
                    ),
                    "original_value": reference.get("rollback_original_value"),
                    "current_value": reference.get("rollback_current_value"),
                })
            continue
        restore_value = reference.get("restore_entity_id", source)
        if not isinstance(restore_value, str) or not restore_value:
            raise MigrationFileError("dashboard_rollback_reference_invalid")
        if current_value == target or (
            current_value == source and restore_value != source
        ):
            _dashboard_set_path(merged, parts, restore_value)
        elif current_value != restore_value:
            raise MigrationFileError(
                "rollback_conflict_file_changed",
                details={"location": reference.get("location"), "source": source, "target": target},
            )
    canonical_migrated = json.dumps(
        expected_migrated_config,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    if _sha256(canonical_migrated.encode("utf-8")) != expected_migrated_config_sha256:
        raise MigrationFileError("dashboard_rollback_snapshot_mismatch")
    return merged


def _merge_group_members_rollback(
    original_members: list[str], migrated_members: list[str], current_members: list[str]
) -> list[str] | None:
    """Reverse SDM's exact group member-list edits while preserving other members."""
    if original_members == current_members:
        return list(original_members)
    if migrated_members == current_members:
        return list(original_members)
    already_restored = difflib.SequenceMatcher(
        a=original_members, b=current_members, autojunk=False
    )
    migration_only_members = {
        member for member in migrated_members if member not in original_members
    }
    if (
        not migration_only_members.intersection(current_members)
        and any(block.size == len(original_members) for block in already_restored.get_matching_blocks())
    ):
        return list(current_members)
    matcher = difflib.SequenceMatcher(
        a=original_members, b=migrated_members, autojunk=False
    )
    current_matcher = difflib.SequenceMatcher(
        a=migrated_members, b=current_members, autojunk=False
    )
    blocks = current_matcher.get_matching_blocks()
    replacements: list[tuple[int, int, list[str]]] = []
    for tag, old_start, old_end, new_start, new_end in matcher.get_opcodes():
        if tag == "equal":
            continue
        if new_start == new_end:
            left = [
                block for block in blocks
                if block.size and block.a + block.size == new_start
            ]
            right = [
                block for block in blocks
                if block.size and block.a == new_end
            ]
            if left and right:
                boundaries = {
                    block.b + block.size for block in left
                } & {block.b for block in right}
                if len(boundaries) != 1:
                    return None
                current_start = boundaries.pop()
            elif right and new_start == 0 and right[0].b == 0:
                current_start = 0
            elif (
                left
                and new_end == len(migrated_members)
                and left[-1].b + left[-1].size == len(current_members)
            ):
                current_start = len(current_members)
            else:
                return None
            replacements.append((
                current_start, current_start,
                original_members[old_start:old_end],
            ))
            continue
        matches = [
            (block.a, block.b) for block in blocks
            if block.a <= new_start and block.a + block.size >= new_end
        ]
        if len(matches) != 1:
            return None
        block_start, current_block_start = matches[0]
        current_start = current_block_start + new_start - block_start
        current_end = current_start + new_end - new_start
        if current_members[current_start:current_end] != migrated_members[new_start:new_end]:
            return None
        replacements.append((current_start, current_end, original_members[old_start:old_end]))
    merged = list(current_members)
    previous_start = len(merged) + 1
    for start, end, replacement in sorted(replacements, reverse=True):
        if end > previous_start:
            return None
        merged[start:end] = replacement
        previous_start = start
    return merged


def _merge_group_members_current_source(
    current_options: dict[str, Any],
    references: list[dict[str, Any]],
    group_label: str,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Retarget only verified group members and preserve every other live option."""
    from copy import deepcopy

    merged = deepcopy(current_options)
    members = merged.get("entities")
    if not isinstance(members, list) or any(
        not isinstance(value, str) for value in members
    ):
        raise MigrationFileError("group_rollback_snapshot_invalid")

    manual_items: list[dict[str, Any]] = []
    for reference in references:
        member_index = reference.get("member_index")
        source = reference.get("source_entity_id") or reference.get("entity_id")
        target = reference.get("target_entity_id")
        restore = reference.get("restore_entity_id")
        if (
            not isinstance(member_index, int)
            or isinstance(member_index, bool)
            or member_index < 0
            or member_index >= len(members)
        ):
            manual_items.append({
                "path": group_label,
                "field": f"entities[{member_index}]",
                "entity_id": source,
                "target_entity_id": target,
                "status": "skipped",
                "reason": "rollback_reference_conflict_changed",
                "manual_review": True,
            })
            continue

        if reference.get("rollback_action") == "skip" or reference.get(
            "manual_review"
        ) is True:
            manual_item = reference.get("manual_review_item")
            if isinstance(manual_item, dict):
                manual_items.append(manual_item)
            else:
                manual_items.append({
                    "path": group_label,
                    "field": f"entities[{member_index}]",
                    "entity_id": source,
                    "target_entity_id": target,
                    "current_source_entity_id": reference.get(
                        "current_source_entity_id"
                    ),
                    "status": "skipped",
                    "reason": reference.get(
                        "rollback_skip_reason",
                        "rollback_current_source_manual_review_required",
                    ),
                    "missing_capabilities": reference.get(
                        "rollback_missing_capabilities", []
                    ),
                    "manual_review": True,
                })
            continue

        current_member = members[member_index]
        if (
            isinstance(restore, str)
            and restore
            and current_member in {source, target, restore}
        ):
            members[member_index] = restore
            continue

        manual_items.append({
            "path": group_label,
            "field": f"entities[{member_index}]",
            "entity_id": source,
            "target_entity_id": target,
            "current_source_entity_id": restore,
            "status": "skipped",
            "reason": "rollback_reference_conflict_changed",
            "manual_review": True,
        })

    return merged, manual_items


def _merge_group_rollback_options(
    original_options: dict[str, Any],
    migrated_options: dict[str, Any],
    current_options: dict[str, Any],
) -> dict[str, Any]:
    """Restore SDM's group membership change without replacing other options."""
    from copy import deepcopy

    original_members = original_options.get("entities")
    migrated_members = migrated_options.get("entities")
    current_members = current_options.get("entities")
    if not all(
        isinstance(value, list) and all(isinstance(member, str) for member in value)
        for value in (original_members, migrated_members, current_members)
    ):
        raise MigrationFileError("group_rollback_members_invalid")
    # If none of SDM's migrated members remains, the live list may have been
    # replaced manually. Do not interpret that as deletion of every migrated
    # member and silently accept the new list as a successful rollback.
    if (
        current_members != original_members
        and current_members != migrated_members
        and set(current_members).isdisjoint(
            set(migrated_members) - set(original_members)
        )
    ):
        raise MigrationFileError("group_rollback_conflict_changed")
    merged_members = _merge_group_members_rollback(
        original_members, migrated_members, current_members
    )
    if merged_members is None:
        raise MigrationFileError("group_rollback_conflict_changed")
    merged = deepcopy(current_options)
    merged["entities"] = merged_members
    return merged

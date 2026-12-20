"""Resolve bounded dashboard entity scopes without rendering Jinja templates."""
from __future__ import annotations

from collections.abc import Mapping
import re
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity import entity_sources

_ENTITY_ID_VALUE_RE = re.compile(r"^[a-z][a-z0-9_]*\.[a-z0-9_]+$")
_DEFAULT_MAX_SCOPE_ENTITIES = 10_000


def entity_ids_in_attribute_value(value: Any) -> set[str]:
    """Collect exact entity-ID values from nested attributes without rendering.

    Attribute text can mention entity IDs in descriptions, examples or diagnostic
    strings. Those mentions are not references. Only complete scalar values are
    treated as entity IDs; structured mappings and sequences are still traversed.
    """
    found: set[str] = set()
    pending = [value]
    while pending:
        current = pending.pop()
        if isinstance(current, str):
            if _ENTITY_ID_VALUE_RE.fullmatch(current):
                found.add(current)
        elif isinstance(current, Mapping):
            pending.extend(current.keys())
            pending.extend(current.values())
        elif isinstance(current, (list, tuple, set)):
            pending.extend(current)
    return found


def integration_scope_entity_ids(
    hass: HomeAssistant,
    integration_domain: str,
    *,
    max_entities: int = _DEFAULT_MAX_SCOPE_ENTITIES,
    root_attribute_filters: Mapping[str, str] | None = None,
    root_entity_domain: str | None = None,
) -> tuple[set[str], bool]:
    """Resolve integration_entities(domain) and transitive entity IDs in attributes.

    The first level is the entity-registry scope used by integration_entities().
    When root_attribute_filters are supplied, restrict that first level to the
    unique integration entity whose state attributes match every exact filter.
    Attribute values can themselves contain entity IDs whose state attributes are
    read by a template, so follow those references transitively. A missing or
    ambiguous filtered root, missing root scope or traversal-limit hit is
    incomplete and must remain fail-closed.
    """
    if (
        not isinstance(integration_domain, str)
        or not re.fullmatch(r"[a-z][a-z0-9_]*", integration_domain)
        or not isinstance(max_entities, int)
        or isinstance(max_entities, bool)
        or max_entities < 1
        or (
            root_entity_domain is not None
            and (
                not isinstance(root_entity_domain, str)
                or not re.fullmatch(r"[a-z][a-z0-9_]*", root_entity_domain)
            )
        )
    ):
        return set(), False

    registry = er.async_get(hass)

    # Mirror Home Assistant's integration_entities() exactly. It first treats
    # the argument as a config-entry title; only when no entries match does it
    # fall back to active entity_sources whose platform domain matches. Looking
    # at every registry entry with platform == domain is not equivalent: stale,
    # disabled or unloaded entries can be present in the registry but are not
    # returned by integration_entities(), creating false duplicate roots.
    entry_entity_ids = {
        item.entity_id
        for entry in hass.config_entries.async_entries()
        if entry.title == integration_domain
        for item in er.async_entries_for_config_entry(registry, entry.entry_id)
        if isinstance(getattr(item, "entity_id", None), str)
    }
    if entry_entity_ids:
        integration_entity_ids = entry_entity_ids
    else:
        integration_entity_ids = {
            entity_id
            for entity_id, info in entity_sources(hass).items()
            if isinstance(entity_id, str)
            and isinstance(info, Mapping)
            and info.get("domain") == integration_domain
        }
    if root_entity_domain is not None:
        # Match a selector such as select('search', '^sensor\\.').
        integration_entity_ids = {
            entity_id
            for entity_id in integration_entity_ids
            if entity_id.startswith(f"{root_entity_domain}.")
        }
    if not integration_entity_ids:
        return set(), False

    if root_attribute_filters is None:
        roots = integration_entity_ids
    else:
        if (
            not isinstance(root_attribute_filters, Mapping)
            or not root_attribute_filters
            or any(
                not isinstance(key, str)
                or not key
                or not isinstance(value, str)
                or not value
                for key, value in root_attribute_filters.items()
            )
        ):
            return set(), False
        matching_roots = {
            entity_id
            for entity_id in integration_entity_ids
            if (
                (state := hass.states.get(entity_id)) is not None
                and all(
                    state.attributes.get(key) == value
                    for key, value in root_attribute_filters.items()
                )
            )
        }
        # The Jinja selector must resolve exactly one helper. Zero or multiple
        # matches means the live scope cannot be proven equivalent.
        if len(matching_roots) != 1:
            return set(), False
        roots = matching_roots

    resolved: set[str] = set()
    visited: set[str] = set()
    pending = list(roots)
    while pending:
        entity_id = pending.pop()
        if entity_id in visited:
            continue
        if len(visited) >= max_entities:
            return resolved, False
        visited.add(entity_id)
        resolved.add(entity_id)
        state = hass.states.get(entity_id)
        if state is None:
            continue
        for referenced_id in entity_ids_in_attribute_value(state.attributes):
            resolved.add(referenced_id)
            if len(resolved) > max_entities:
                return resolved, False
            if (
                referenced_id not in visited
                and hass.states.get(referenced_id) is not None
            ):
                pending.append(referenced_id)

    return resolved, True

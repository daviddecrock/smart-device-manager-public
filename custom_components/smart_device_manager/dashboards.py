"""Zoekt entiteiten in je dashboards (alleen lezen).

Doorzoekt de opgeslagen of YAML-configuratie van elk dashboard, inclusief
sjablonen en code in kaarten (bijvoorbeeld custom:button-card). Dashboards die
automatisch worden gegenereerd (strategieën) hebben geen vaste kaarten en
worden overgeslagen.
"""

from __future__ import annotations

from collections import defaultdict
import logging
import re
import time
from typing import Any, Iterator

from jinja2 import Environment, nodes

from homeassistant.core import HomeAssistant
from homeassistant.components.lovelace.const import ConfigNotFound

_LOGGER = logging.getLogger(__name__)

try:  # pragma: no cover - afhankelijk van de Home Assistant-versie
    from homeassistant.components.lovelace.const import LOVELACE_DATA
except ImportError:  # pragma: no cover
    LOVELACE_DATA = None  # type: ignore[assignment]

_CARD_CONTAINERS = ("cards", "card", "elements", "badges", "header", "footer", "rows")
_ENTITY_ID_CANDIDATE_RE = re.compile(r"(?<![A-Za-z0-9_.])([a-z][a-z0-9_]*\.[a-z0-9_]+)(?![A-Za-z0-9_])")
# In HA templates, states.<domain>.<object_id> is an entity lookup, not an
# entity ID beginning with the reserved word "states". Capture the actual ID.
_DYNAMIC_STATES_ENTITY_ID_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:hass\.)?states\.([a-z][a-z0-9_]*\.[a-z0-9_]+)(?![A-Za-z0-9_])"
)
_DYNAMIC_STATES_BRACKET_ID_RE = re.compile(
    r"\bstates\s*\[\s*['\"]([a-z][a-z0-9_]*\.[a-z0-9_]+)['\"]\s*\]"
)
_JINJA_STATES_DOT_ID_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:hass\.)?states\.([a-z][a-z0-9_]*\.[a-z0-9_]+)"
    r"(?=\.(?:state|attributes|last_changed|last_updated|context)\b)"
)
# These helpers can resolve an entity at runtime. A template/code marker alone
# (for example a templated title using now()) is not an entity reference.
_DYNAMIC_STATE_ACCESS_MARKERS = (
    "states[",
    "states.",
    "states(",
    "is_state(",
    "is_state_attr(",
    "state_attr(",
    "has_value(",
    "expand(",
    "| expand",
    "device_entities(",
    "device_attr(",
    "area_entities(",
    "area_devices(",
    "integration_entities(",
    "label_entities(",
    "floor_entities(",
    "config_entry_entities(",
    "hass.states",
)
_MAX_DASHBOARD_REFERENCES = 20_000
_MAX_DASHBOARD_NODES = 250_000
_MAX_DASHBOARD_DEPTH = 128

_JINJA_ENTITY_FUNCTIONS = frozenset({
    "states", "is_state", "is_state_attr", "state_attr", "has_value",
})
_ENTITY_ID_RE = re.compile(r"^[a-z][a-z0-9_]*\.[a-z0-9_]+$")
_JINJA_ENVIRONMENT = Environment(extensions=["jinja2.ext.loopcontrols"])
_JINJA_ENTITY_FUNCTION_CALL_RE = re.compile(
    r"\b(?:states|is_state|is_state_attr|state_attr|has_value)\s*\("
)


def _static_jinja_entity_references(
    source: str,
    card: dict[str, Any] | None,
    *,
    parsed_tree: nodes.Template | None = None,
    parse_attempted: bool = False,
) -> tuple[list[tuple[str, int, int]], bool]:
    """Resolve provable Jinja entity arguments without rendering the template."""
    if not parse_attempted:
        try:
            parsed_tree = _JINJA_ENVIRONMENT.parse(source)
        except Exception:  # noqa: BLE001 - malformed/HA-specific syntax is unsafe
            parsed_tree = None
    if parsed_tree is None:
        return [], any(name in source for name in _JINJA_ENTITY_FUNCTIONS)
    tree = parsed_tree

    lines = source.splitlines(keepends=True)
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + len(line))
    bindings: dict[str, tuple[str, int, int] | None] = {}
    found: list[tuple[str, int, int]] = []
    literal_cursors: dict[tuple[int, str], int] = defaultdict(int)
    unresolved = False

    def const_value(node: nodes.Node) -> tuple[str, int, int] | None:
        if isinstance(node, nodes.Const) and isinstance(node.value, str):
            line = max(1, getattr(node, "lineno", 1))
            # Jinja AST nodes expose a line number, but no source column. The
            # environment attribute is the parser environment, not an offset.
            # Locate the matching string token on the source line instead.
            raw_line = lines[line - 1] if line <= len(lines) else ""
            matches = [
                match for match in re.finditer(r"(['\"])(.*?)\1", raw_line)
                if match.group(2) == node.value
            ]
            cursor_key = (line, node.value)
            cursor = literal_cursors[cursor_key]
            if cursor < len(matches):
                match = matches[cursor]
                literal_cursors[cursor_key] += 1
                start = offsets[line - 1] + match.start(2)
                return node.value, start, start + len(node.value)
            return node.value, -1, -1
        if isinstance(node, nodes.Name):
            return bindings.get(node.name)
        if isinstance(node, nodes.Getattr) and isinstance(node.node, nodes.Name):
            if node.node.name == "config" and node.attr == "entity" and card:
                value = card.get("entity")
                if isinstance(value, str) and _ENTITY_ID_RE.fullmatch(value):
                    # The field is independently discovered at its exact card path.
                    return value, -2, -2
        return None

    for assign in tree.find_all(nodes.Assign):
        if isinstance(assign.target, nodes.Name):
            value = const_value(assign.node)
            bindings[assign.target.name] = value if value and _ENTITY_ID_RE.fullmatch(value[0]) else None
            if value and value[1] >= 0 and _ENTITY_ID_RE.fullmatch(value[0]):
                found.append(value)

    for call in tree.find_all(nodes.Call):
        if isinstance(call.node, nodes.Name) and call.node.name in _JINJA_ENTITY_FUNCTIONS:
            if not call.args:
                unresolved = True
                continue
            resolved = const_value(call.args[0])
            if resolved and _ENTITY_ID_RE.fullmatch(resolved[0]):
                if resolved[1] >= 0:
                    found.append(resolved)
                elif resolved[1] != -2:
                    unresolved = True
            else:
                # Only a literal, a proven alias, or known card context can
                # establish the entity. Concatenations, filters, namespace
                # expressions and unknown names are not safe to migrate.
                unresolved = True

    # Jinja also exposes states.<domain>.<object_id> as a direct entity
    # lookup. Capture only the entity portion, not the following state field.
    for match in _JINJA_STATES_DOT_ID_RE.finditer(source):
        entity_id = match.group(1)
        found.append((entity_id, match.start(1), match.end(1)))
    if "{{" in source or "{%" in source:
        for match in _DYNAMIC_STATES_BRACKET_ID_RE.finditer(source):
            entity_id = match.group(1)
            start = match.start(1)
            found.append((entity_id, start, start + len(entity_id)))

    unique = list(dict.fromkeys(found))
    return unique, unresolved


def _jinja_dynamic_scope_details(
    source: str,
    card: dict[str, Any] | None = None,
    *,
    parsed_tree: nodes.Template | None = None,
    parse_attempted: bool = False,
) -> tuple[list[str], bool, bool]:
    """Return integration scopes proven to feed dynamic entity/state lookups.

    Provenance follows filters, aliases, conditional values, loop variables and
    namespace attributes. Conditions do not taint the value produced by a
    conditional expression; only its possible result branches do.
    """
    if not parse_attempted:
        try:
            parsed_tree = _JINJA_ENVIRONMENT.parse(source)
        except Exception:  # noqa: BLE001 - malformed templates cannot prove scope
            parsed_tree = None
    if parsed_tree is None:
        return [], True, False
    tree = parsed_tree

    Origin = tuple[frozenset[str], bool]
    bindings: dict[str, Origin] = {}
    constants: dict[str, Any] = {}
    namespace_roots: set[str] = set()
    namespace_keys: set[str] = set()
    observed_domains: set[str] = set()
    opaque_collection = False
    opaque_lookup = False

    def merge(origins: list[Origin]) -> Origin:
        if not origins:
            return frozenset(), True
        return (
            frozenset().union(*(origin[0] for origin in origins)),
            all(origin[1] for origin in origins),
        )

    def constant_value(node: nodes.Node, scope: dict[str, Any]) -> tuple[bool, Any]:
        if isinstance(node, nodes.Const):
            return True, node.value
        if isinstance(node, nodes.Name):
            return (True, scope[node.name]) if node.name in scope else (False, None)
        if isinstance(node, nodes.Getattr):
            if (
                isinstance(node.node, nodes.Name)
                and node.node.name == "config"
                and node.attr == "entity"
                and card
            ):
                value = card.get("entity")
                if isinstance(value, str) and _ENTITY_ID_RE.fullmatch(value):
                    return True, value
            return False, None
        if isinstance(node, nodes.List):
            values = [constant_value(item, scope) for item in node.items]
            return (True, [value for _known, value in values]) if all(
                known for known, _value in values
            ) else (False, None)
        if isinstance(node, nodes.Tuple):
            values = [constant_value(item, scope) for item in node.items]
            return (True, tuple(value for _known, value in values)) if all(
                known for known, _value in values
            ) else (False, None)
        if isinstance(node, nodes.Dict):
            values = [
                (constant_value(item.key, scope), constant_value(item.value, scope))
                for item in node.items
            ]
            if all(key_known and value_known for (key_known, _key), (value_known, _value) in values):
                return True, {
                    key_value: value_value
                    for (_key_known, key_value), (_value_known, value_value) in values
                }
            return False, None
        if isinstance(node, nodes.Not):
            known, value = constant_value(node.node, scope)
            return (True, not value) if known else (False, None)
        if isinstance(node, nodes.And):
            left_known, left = constant_value(node.left, scope)
            if left_known and not left:
                return True, False
            right_known, right = constant_value(node.right, scope)
            return (True, bool(left and right)) if left_known and right_known else (False, None)
        if isinstance(node, nodes.Or):
            left_known, left = constant_value(node.left, scope)
            if left_known and left:
                return True, True
            right_known, right = constant_value(node.right, scope)
            return (True, bool(left or right)) if left_known and right_known else (False, None)
        if isinstance(node, nodes.Compare):
            known, current = constant_value(node.expr, scope)
            if not known:
                return False, None
            for operand in node.ops:
                right_known, right = constant_value(operand.expr, scope)
                if not right_known:
                    return False, None
                try:
                    if operand.op == "eq":
                        matched = current == right
                    elif operand.op == "ne":
                        matched = current != right
                    elif operand.op == "in":
                        matched = current in right
                    elif operand.op == "notin":
                        matched = current not in right
                    elif operand.op == "gt":
                        matched = current > right
                    elif operand.op == "gteq":
                        matched = current >= right
                    elif operand.op == "lt":
                        matched = current < right
                    elif operand.op == "lteq":
                        matched = current <= right
                    else:
                        return False, None
                except (KeyError, TypeError, ValueError):
                    return False, None
                if not matched:
                    return True, False
                current = right
            return True, True
        if isinstance(node, nodes.CondExpr):
            known, condition = constant_value(node.test, scope)
            return constant_value(node.expr1 if condition else node.expr2, scope) if known else (False, None)
        if isinstance(node, nodes.Filter):
            known, value = constant_value(node.node, scope)
            if known and node.name == "default" and node.args:
                boolean = len(node.args) > 1 and constant_value(node.args[1], scope) == (True, True)
                if boolean and not value:
                    return constant_value(node.args[0], scope)
            return known, value
        if isinstance(node, nodes.Getitem):
            known, value = constant_value(node.node, scope)
            key_known, key_value = constant_value(node.arg, scope)
            if known and key_known:
                try:
                    return True, value[key_value]
                except (KeyError, IndexError, TypeError):
                    return False, None
        return False, None

    def value_origin(
        node: nodes.Node,
        scope: dict[str, Origin],
        const_scope: dict[str, Any],
    ) -> Origin:
        if isinstance(node, nodes.Const):
            return frozenset(), True
        if isinstance(node, (nodes.List, nodes.Tuple, nodes.Dict)):
            return merge([
                value_origin(child, scope, const_scope)
                for child in node.iter_child_nodes()
            ])
        if isinstance(node, nodes.CondExpr):
            known, condition = constant_value(node.test, const_scope)
            if known:
                return value_origin(
                    node.expr1 if condition else node.expr2, scope, const_scope
                )
            return merge([
                value_origin(node.expr1, scope, const_scope),
                value_origin(node.expr2, scope, const_scope),
            ])
        if isinstance(node, nodes.Name):
            return scope.get(node.name, (frozenset(), False))
        if isinstance(node, nodes.Getattr):
            key = _jinja_binding_key(node)
            if key is not None and key in scope:
                return scope[key]
            if (
                isinstance(node.node, nodes.Name)
                and node.node.name == "config"
                and node.attr == "entity"
            ):
                known, value = constant_value(node, const_scope)
                if known and isinstance(value, str) and _ENTITY_ID_RE.fullmatch(value):
                    return frozenset(), True
            return value_origin(node.node, scope, const_scope)
        if isinstance(node, nodes.Getitem):
            if (
                isinstance(node.node, nodes.Name)
                and node.node.name == "states"
            ) or (
                isinstance(node.node, nodes.Getattr)
                and isinstance(node.node.node, nodes.Name)
                and node.node.node.name == "hass"
                and node.node.attr == "states"
            ):
                known, entity_id = constant_value(node.arg, const_scope)
                if known and isinstance(entity_id, str) and _ENTITY_ID_RE.fullmatch(entity_id):
                    return frozenset(), True
                return value_origin(node.arg, scope, const_scope)
            return value_origin(node.node, scope, const_scope)
        if isinstance(node, nodes.Call):
            if isinstance(node.node, nodes.Name):
                function = node.node.name
                if function == "integration_entities":
                    known, domain = (
                        constant_value(node.args[0], const_scope)
                        if node.args else (False, None)
                    )
                    if (
                        known
                        and isinstance(domain, str)
                        and re.fullmatch(r"[a-z][a-z0-9_]*", domain)
                    ):
                        return frozenset({domain.lower()}), True
                    return frozenset(), False
                if function in _JINJA_ENTITY_FUNCTIONS:
                    if node.args:
                        argument = node.args[0]
                        known, entity_id = constant_value(argument, const_scope)
                        if known and isinstance(entity_id, str) and _ENTITY_ID_RE.fullmatch(entity_id):
                            return frozenset(), True
                        origin = value_origin(argument, scope, const_scope)
                        return origin[0], bool(origin[0]) and origin[1]
                    return frozenset(), False
                if function == "namespace":
                    return frozenset(), True
            return merge([
                value_origin(child, scope, const_scope)
                for child in node.iter_child_nodes()
            ])
        if isinstance(node, nodes.Filter):
            return value_origin(node.node, scope, const_scope)
        children = [
            value_origin(child, scope, const_scope)
            for child in node.iter_child_nodes()
        ]
        return merge(children) if children else (frozenset(), False)

    def observe(
        node: nodes.Node,
        scope: dict[str, Origin],
        const_scope: dict[str, Any],
    ) -> None:
        nonlocal opaque_collection, opaque_lookup
        if isinstance(node, nodes.Getitem) and (
            (isinstance(node.node, nodes.Name) and node.node.name == "states")
            or (
                isinstance(node.node, nodes.Getattr)
                and isinstance(node.node.node, nodes.Name)
                and node.node.node.name == "hass"
                and node.node.attr == "states"
            )
        ):
            known, entity_id = constant_value(node.arg, const_scope)
            if not (known and isinstance(entity_id, str) and _ENTITY_ID_RE.fullmatch(entity_id)):
                origin = value_origin(node.arg, scope, const_scope)
                if origin[0] and origin[1]:
                    observed_domains.update(origin[0])
                else:
                    opaque_lookup = True
        if isinstance(node, nodes.CondExpr):
            known, condition = constant_value(node.test, const_scope)
            if known:
                observe(
                    node.expr1 if condition else node.expr2, scope, const_scope
                )
            else:
                observe(node.test, scope, const_scope)
                observe(node.expr1, scope, const_scope)
                observe(node.expr2, scope, const_scope)
            return
        if isinstance(node, nodes.Call) and isinstance(node.node, nodes.Name):
            function = node.node.name
            if function == "integration_entities":
                known, domain = (
                    constant_value(node.args[0], const_scope)
                    if node.args else (False, None)
                )
                if not known or not isinstance(domain, str) or not re.fullmatch(
                    r"[a-z][a-z0-9_]*", domain
                ):
                    opaque_collection = True
            elif function in _JINJA_ENTITY_FUNCTIONS:
                if node.args:
                    argument = node.args[0]
                    known, entity_id = constant_value(argument, const_scope)
                    if known and isinstance(entity_id, str) and _ENTITY_ID_RE.fullmatch(entity_id):
                        pass
                    else:
                        origin = value_origin(argument, scope, const_scope)
                        if origin[0] and origin[1]:
                            observed_domains.update(origin[0])
                        else:
                            opaque_lookup = True
                else:
                    opaque_lookup = True
            elif function in {
                "expand", "device_entities", "area_entities", "area_devices",
                "label_entities", "floor_entities", "config_entry_entities",
            }:
                origin = (
                    value_origin(node.args[0], scope, const_scope)
                    if node.args else (frozenset(), False)
                )
                if origin[0] and origin[1]:
                    observed_domains.update(origin[0])
                else:
                    opaque_collection = True
        elif isinstance(node, nodes.Filter) and node.name == "expand":
            origin = value_origin(node.node, scope, const_scope)
            if origin[0] and origin[1]:
                observed_domains.update(origin[0])
            else:
                opaque_collection = True
        for child in node.iter_child_nodes():
            observe(child, scope, const_scope)

    def process(
        statements: list[nodes.Node],
        scope: dict[str, Origin],
        const_scope: dict[str, Any],
    ) -> None:
        for statement in statements:
            if isinstance(statement, nodes.Assign):
                is_namespace = (
                    isinstance(statement.node, nodes.Call)
                    and isinstance(statement.node.node, nodes.Name)
                    and statement.node.node.name == "namespace"
                    and isinstance(statement.target, nodes.Name)
                )
                if is_namespace:
                    root = statement.target.name
                    namespace_roots.add(root)
                    scope[root] = (frozenset(), True)
                    for keyword in statement.node.kwargs:
                        key = f"{root}.{keyword.key}"
                        scope[key] = value_origin(keyword.value, scope, const_scope)
                        namespace_keys.add(key)
                        known, value = constant_value(keyword.value, const_scope)
                        if known:
                            const_scope[key] = value
                        else:
                            const_scope.pop(key, None)
                else:
                    origin = value_origin(statement.node, scope, const_scope)
                    key = _jinja_binding_key(statement.target)
                    if key is not None:
                        scope[key] = origin
                    if isinstance(statement.target, (nodes.NSRef, nodes.Getattr)):
                        if key is not None:
                            namespace_keys.add(key)
                            root = key.split(".", 1)[0]
                            if root in namespace_roots:
                                namespace_keys.add(key)
                if isinstance(statement.target, nodes.Name):
                    known, value = constant_value(statement.node, const_scope)
                    if known:
                        const_scope[statement.target.name] = value
                    else:
                        const_scope.pop(statement.target.name, None)
                observe(statement.node, scope, const_scope)
            elif isinstance(statement, nodes.For):
                observe(statement.iter, scope, const_scope)
                loop_scope = dict(scope)
                loop_constants = dict(const_scope)
                loop_origin = value_origin(statement.iter, scope, const_scope)
                target_key = _jinja_binding_key(statement.target)
                if target_key is not None:
                    loop_scope[target_key] = loop_origin
                if isinstance(statement.target, nodes.Name):
                    loop_constants.pop(statement.target.name, None)
                process(statement.body, loop_scope, loop_constants)
                else_scope = dict(scope)
                else_constants = dict(const_scope)
                process(statement.else_, else_scope, else_constants)
                for key in namespace_keys:
                    if key in namespace_roots or key.split(".", 1)[0] not in namespace_roots:
                        continue
                    origins = [
                        candidate[key]
                        for candidate in (scope, loop_scope, else_scope)
                        if key in candidate
                    ]
                    if origins:
                        scope[key] = merge(origins)
            elif isinstance(statement, nodes.If):
                observe(statement.test, scope, const_scope)
                known, condition = constant_value(statement.test, const_scope)
                if known:
                    process(
                        statement.body if condition else statement.else_,
                        scope,
                        const_scope,
                    )
                else:
                    left, right = dict(scope), dict(scope)
                    left_constants, right_constants = dict(const_scope), dict(const_scope)
                    process(statement.body, left, left_constants)
                    process(statement.else_, right, right_constants)
                    for key in left.keys() | right.keys():
                        if key in left and key in right:
                            scope[key] = merge([left[key], right[key]])
                        else:
                            scope.pop(key, None)
                    for key in left_constants.keys() | right_constants.keys():
                        if key in left_constants and key in right_constants and left_constants[key] == right_constants[key]:
                            const_scope[key] = left_constants[key]
                        else:
                            const_scope.pop(key, None)
            else:
                observe(statement, scope, const_scope)

    process(tree.body, bindings, constants)
    domains = sorted(observed_domains)
    scope_is_unbounded = opaque_collection or len(domains) > 1
    if scope_is_unbounded:
        return [], True, opaque_lookup
    if opaque_lookup:
        # A collection elsewhere in the template cannot attribute an opaque
        # state lookup. Keep it dynamic, but remove every inferred scope.
        return [], False, True
    return domains, False, False


def _jinja_dynamic_scope(
    source: str,
    card: dict[str, Any] | None = None,
) -> tuple[list[str], bool]:
    """Compatibility wrapper returning only bounded-domain and collection state."""
    domains, unbounded, _opaque_lookup = _jinja_dynamic_scope_details(source, card)
    return domains, unbounded

def _jinja_bounded_integration_scopes(
    source: str,
    domains: list[str],
    *,
    parsed_tree: nodes.Template | None = None,
    parse_attempted: bool = False,
) -> list[dict[str, Any]]:
    """Extract an exact helper selector from a constant integration lookup.

    A bounded integration collection can still be much broader than the helper
    actually selected by a dashboard. Narrow it only when the dashboard_helper
    assignment itself is a single, statically bounded integration_entities()
    filter chain containing both the helper purpose and lookup-key predicates.
    """
    if len(domains) != 1:
        return []
    if not parse_attempted:
        try:
            parsed_tree = _JINJA_ENVIRONMENT.parse(source)
        except Exception:  # noqa: BLE001 - malformed templates cannot prove a selector
            parsed_tree = None
    if parsed_tree is None:
        return []
    tree = parsed_tree

    constants: dict[str, Any] = {}

    def constant_value(node: nodes.Node) -> tuple[bool, Any]:
        if isinstance(node, nodes.Const):
            return True, node.value
        if isinstance(node, nodes.Name):
            return (True, constants[node.name]) if node.name in constants else (False, None)
        if isinstance(node, nodes.Concat):
            parts = [constant_value(child) for child in node.nodes]
            if all(known and isinstance(value, str) for known, value in parts):
                return True, "".join(value for _known, value in parts)
        if isinstance(node, nodes.Add):
            left_known, left = constant_value(node.left)
            right_known, right = constant_value(node.right)
            if left_known and right_known and isinstance(left, str) and isinstance(right, str):
                return True, left + right
        return False, None

    for statement in tree.body:
        if isinstance(statement, nodes.Assign) and isinstance(statement.target, nodes.Name):
            known, value = constant_value(statement.node)
            if known:
                constants[statement.target.name] = value
            else:
                constants.pop(statement.target.name, None)

    integration_calls = [
        call
        for call in tree.find_all(nodes.Call)
        if isinstance(call.node, nodes.Name)
        and call.node.name == "integration_entities"
    ]
    if len(integration_calls) != 1:
        return []

    matching_assignments: list[tuple[str, str]] = []
    for statement in tree.find_all(nodes.Assign):
        if not (
            isinstance(statement.target, nodes.Name)
            and statement.target.name == "dashboard_helper"
        ):
            continue
        chain: list[nodes.Filter] = []
        current: nodes.Node = statement.node
        while isinstance(current, nodes.Filter):
            chain.append(current)
            current = current.node
        if not (
            isinstance(current, nodes.Call)
            and isinstance(current.node, nodes.Name)
            and current.node.name == "integration_entities"
            and len(current.args) == 1
            and constant_value(current.args[0]) == (True, domains[0])
            and sum(filter_node.name == "expand" for filter_node in chain) == 1
        ):
            continue

        purpose_matches = [
            filter_node
            for filter_node in chain
            if (
                filter_node.name == "selectattr"
                and len(filter_node.args) >= 3
                and constant_value(filter_node.args[0]) == (True, "attributes.purpose")
                and constant_value(filter_node.args[1]) == (True, "eq")
                and constant_value(filter_node.args[2]) == (True, "purpose_dashboard_helper")
            )
        ]
        lookup_keys = {
            value
            for filter_node in chain
            if (
                filter_node.name == "selectattr"
                and len(filter_node.args) >= 3
                and constant_value(filter_node.args[0]) == (True, "attributes.dashboard_lookup_key")
                and constant_value(filter_node.args[1]) == (True, "eq")
            )
            for known, value in [constant_value(filter_node.args[2])]
            if known and isinstance(value, str) and value
        }
        # The real ChoreOps selector first restricts integration_entities()
        # with select('search', '^sensor\\.'). That filter is part of the
        # executable scope, not presentation syntax, so preserve it instead of
        # resolving every integration entity that happens to share the helper
        # attributes.
        select_filters = [
            filter_node for filter_node in chain if filter_node.name == "select"
        ]
        selected_entity_domains = {
            match.group(1)
            for filter_node in select_filters
            if len(filter_node.args) >= 2
            and constant_value(filter_node.args[0]) == (True, "search")
            for known, pattern in [constant_value(filter_node.args[1])]
            if known and isinstance(pattern, str)
            for match in [re.fullmatch(r"\^([a-z][a-z0-9_]*)\\\.", pattern)]
            if match
        }
        if (
            purpose_matches
            and len(lookup_keys) == 1
            and len(select_filters) == 1
            and len(selected_entity_domains) == 1
        ):
            matching_assignments.append((
                next(iter(lookup_keys)),
                next(iter(selected_entity_domains)),
            ))

    if len(matching_assignments) != 1:
        return []

    lookup_key, entity_domain = matching_assignments[0]
    return [{
        "domain": domains[0],
        "root_entity_domain": entity_domain,
        "root_attribute_filters": {
            "purpose": "purpose_dashboard_helper",
            "dashboard_lookup_key": lookup_key,
        },
    }]


def _jinja_binding_key(node: nodes.Node) -> str | None:
    """Name the simple variable or namespace attribute assigned by Jinja."""
    if isinstance(node, nodes.Name):
        return node.name
    if isinstance(node, nodes.NSRef):
        return f"{node.name}.{node.attr}"
    if isinstance(node, nodes.Getattr):
        parent = _jinja_binding_key(node.node)
        return f"{parent}.{node.attr}" if parent is not None else None
    return None


class _DashboardStructureLimitExceeded(Exception):
    """Raised when a dashboard exceeds safe traversal bounds."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _iter_dashboard_strings(
    root: Any, budget: list[int] | None = None
) -> Iterator[tuple[str, str, dict[str, Any] | None]]:
    """Yield strings and card context using bounded iterative traversal."""
    pending: list[tuple[Any, str, dict[str, Any] | None, int]] = [(root, "", None, 0)]
    node_budget = budget if budget is not None else [0]
    while pending:
        node, path, card, depth = pending.pop()
        node_budget[0] += 1
        if node_budget[0] > _MAX_DASHBOARD_NODES:
            raise _DashboardStructureLimitExceeded("structure_node_limit_exceeded")
        if depth > _MAX_DASHBOARD_DEPTH:
            raise _DashboardStructureLimitExceeded("structure_too_deep")
        if isinstance(node, dict):
            current = card
            node_type = node.get("type")
            if isinstance(node_type, str) and any(part in path for part in _CARD_CONTAINERS):
                current = {
                    "type": node_type,
                    "name": str(node.get("name") or node.get("title") or ""),
                    "entity": node.get("entity"),
                }
            if node_budget[0] + len(pending) + len(node) > _MAX_DASHBOARD_NODES:
                raise _DashboardStructureLimitExceeded("structure_node_limit_exceeded")
            for key, value in reversed(list(node.items())):
                child_path = f"{path}.{key}" if path else str(key)
                pending.append((value, child_path, current, depth + 1))
        elif isinstance(node, list):
            if node_budget[0] + len(pending) + len(node) > _MAX_DASHBOARD_NODES:
                raise _DashboardStructureLimitExceeded("structure_node_limit_exceeded")
            for index in range(len(node) - 1, -1, -1):
                pending.append((node[index], f"{path}[{index}]", card, depth + 1))
        elif isinstance(node, str):
            yield node, path, card



def _scan_dashboard_config(
    config: dict[str, Any],
    url_path: str | None,
    title: str,
    mode: str,
    pattern: re.Pattern[str],
) -> dict[str, list[dict[str, Any]]]:
    """Scan one already-loaded dashboard away from the Home Assistant event loop."""
    hits: dict[str, list[dict[str, Any]]] = defaultdict(list)
    seen: set[tuple[str, str]] = set()
    node_budget = [0]

    for index, view in enumerate(config["views"]):
        if not isinstance(view, dict):
            continue
        view_title = str(view.get("title") or view.get("path") or index + 1)

        def emit(
            entity_id: str,
            location: str,
            card: dict[str, Any] | None,
            in_code: bool,
            *,
            _view: dict[str, Any] = view,
            _index: int = index,
            _view_title: str = view_title,
        ) -> None:
            key = (entity_id, f"{_index}:{location}")
            if key in seen:
                return
            seen.add(key)
            hits[entity_id].append(
                {
                    "dashboard": url_path,
                    "dashboard_title": title,
                    "mode": mode,
                    "view_index": _index,
                    "view_title": _view_title,
                    "location": location,
                    "card_type": card["type"] if card else None,
                    "card_name": card["name"] if card else "",
                    "in_code": in_code,
                    "edit": _edit_url(url_path, _view, _index),
                }
            )

        _walk(view, "", None, pattern, emit, node_budget)

    return dict(hits)


def _discover_dashboard_config_references(
    config: dict[str, Any],
    url_path: str | None,
    title: str,
    mode: str,
    max_references: int,
    pattern: re.Pattern[str] | None = None,
    dashboard_hits: dict[str, list[dict[str, Any]]] | None = None,
    scan_metrics: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], bool]:
    """Inventariseer verwijzingen en bekende entiteiten in één boomdoorloop."""
    scan_started = time.perf_counter()
    references: list[dict[str, Any]] = []
    dynamic_references: list[dict[str, Any]] = []
    seen: set[tuple[str, str, int, str]] = set()
    dynamic_seen: set[tuple[int, str]] = set()
    match_seen: set[tuple[str, str]] = set()
    node_budget = [0]
    truncated = False

    for index, view in enumerate(config["views"]):
        if not isinstance(view, dict):
            continue
        view_title = str(view.get("title") or view.get("path") or index + 1)

        for node, location, card in _iter_dashboard_strings(view, node_budget):
            if scan_metrics is not None:
                scan_metrics["dashboard_strings_scanned"] = (
                    scan_metrics.get("dashboard_strings_scanned", 0) + 1
                )
            static_template_refs: list[tuple[str, int, int]] = []
            template_unresolved = False
            has_jinja = "{{" in node or "{%" in node
            lowered = node.lower()
            state_markers = any(
                marker in lowered for marker in _DYNAMIC_STATE_ACCESS_MARKERS
            )
            needs_static_jinja = has_jinja and (
                _JINJA_ENTITY_FUNCTION_CALL_RE.search(node) is not None
                or _JINJA_STATES_DOT_ID_RE.search(node) is not None
                or _DYNAMIC_STATES_BRACKET_ID_RE.search(node) is not None
            )
            needs_dynamic_scope = has_jinja and state_markers
            jinja_tree: nodes.Template | None = None
            jinja_parse_attempted = False
            if has_jinja and scan_metrics is not None:
                scan_metrics["jinja_templates_seen"] = (
                    scan_metrics.get("jinja_templates_seen", 0) + 1
                )
            if needs_static_jinja or needs_dynamic_scope:
                jinja_parse_attempted = True
                parse_started = time.perf_counter()
                try:
                    jinja_tree = _JINJA_ENVIRONMENT.parse(node)
                except Exception:  # noqa: BLE001 - malformed/HA-specific syntax is unsafe
                    jinja_tree = None
                if scan_metrics is not None:
                    scan_metrics["jinja_ast_parse_count"] = (
                        scan_metrics.get("jinja_ast_parse_count", 0) + 1
                    )
                    scan_metrics["jinja_ast_parse_ms"] = (
                        scan_metrics.get("jinja_ast_parse_ms", 0.0)
                        + (time.perf_counter() - parse_started) * 1000
                    )
            if needs_static_jinja:
                static_template_refs, template_unresolved = (
                    _static_jinja_entity_references(
                        node,
                        card,
                        parsed_tree=jinja_tree,
                        parse_attempted=jinja_parse_attempted,
                    )
                )
            # Bekende entiteiten en algemene kandidaten worden tijdens
            # dezelfde boomdoorloop gevonden. De exacte matcher blijft apart:
            # templates zoals states.switch.entity_id bevatten overlappende
            # puntnotatie die de algemene kandidaat-regex anders kan afvangen.
            if pattern is not None and dashboard_hits is not None:
                for match in pattern.finditer(node):
                    entity_id = match.group(1)
                    match_key = (entity_id, f"{index}:{location}")
                    if match_key in match_seen:
                        continue
                    match_seen.add(match_key)
                    dashboard_hits.setdefault(entity_id, []).append(
                        {
                            "dashboard": url_path,
                            "dashboard_title": title,
                            "mode": mode,
                            "view_index": index,
                            "view_title": view_title,
                            "location": location,
                            "card_type": card["type"] if card else None,
                            "card_name": card["name"] if card else "",
                            "in_code": node.strip() != entity_id,
                            "edit": _edit_url(url_path, view, index),
                        }
                    )

            candidate_matches = list(_ENTITY_ID_CANDIDATE_RE.finditer(node))
            # ``config.entity`` is a template expression, not an entity ID.
            candidate_matches = [
                match for match in candidate_matches
                # ``config`` in card templates is context data (for example
                # config.entity or config.icon_color), not an HA entity domain.
                if not match.group(1).startswith("config.")
            ]
            # The generic dotted-token matcher sees "states.sensor" first in
            # states.sensor.example.state and therefore misses the overlapping
            # real entity ID. Normalize both states.<domain>.<object_id> and
            # hass.states.<domain>.<object_id> into the actual entity IDs.
            states_entity_matches = list(_DYNAMIC_STATES_ENTITY_ID_RE.finditer(node))
            candidate_entity_ids = {
                match.group(1)
                for match in candidate_matches
                if not any(
                    match.start() < states_match.end()
                    and states_match.start() < match.end()
                    for states_match in states_entity_matches
                )
            }
            candidate_entity_ids.update(
                match.group(1) for match in states_entity_matches
            )
            candidate_entity_ids.update(item[0] for item in static_template_refs)
            javascript_entity_ids, javascript_unresolved = (
                _static_javascript_entity_references(node)
                if not has_jinja else (set(), False)
            )
            resolved_dynamic_entity_ids = {
                match.group(1) for match in states_entity_matches
            }
            resolved_dynamic_entity_ids.update(
                match.group(1) for match in _DYNAMIC_STATES_BRACKET_ID_RE.finditer(node)
            )
            resolved_dynamic_entity_ids.update(
                entity_id for entity_id, _start, _end in static_template_refs
            )
            resolved_dynamic_entity_ids.update(javascript_entity_ids)
            # Only dynamic expressions that can resolve Home Assistant
            # state/entity data are relevant to logical-device deletion.
            # Templated labels, timestamps and presentation text are not.
            bounded_integration_domains, unbounded_scope, opaque_lookup = (
                _jinja_dynamic_scope_details(
                    node,
                    card,
                    parsed_tree=jinja_tree,
                    parse_attempted=jinja_parse_attempted,
                )
                if needs_dynamic_scope else ([], False, False)
            )
            # A Jinja state lookup whose entity argument and provenance are
            # statically known is a reference, not an unresolved blocker.
            # Collection helpers remain runtime-dependent even when bounded
            # to an integration. JavaScript helpers are attributed only when
            # computed states[key] reads are called with literal entity IDs.
            if not has_jinja and javascript_unresolved:
                opaque_lookup = True
            dynamic = template_unresolved or (
                state_markers
                and (
                    not has_jinja
                    or bool(bounded_integration_domains)
                    or unbounded_scope
                    or opaque_lookup
                )
            )
            if not has_jinja and any(
                marker in lowered
                for marker in (
                    "expand(",
                    "device_entities(",
                    "area_entities(",
                    "area_devices(",
                    "integration_entities(",
                    "label_entities(",
                    "floor_entities(",
                    "config_entry_entities(",
                )
            ):
                unbounded_scope = True
            if dynamic:
                dynamic_key = (index, location)
                if dynamic_key not in dynamic_seen:
                    dynamic_seen.add(dynamic_key)
                    if len(references) + len(dynamic_references) >= max_references:
                        truncated = True
                    else:
                        dynamic_references.append(
                            {
                                "dashboard": url_path,
                                "dashboard_title": title,
                                "mode": mode,
                                "view_index": index,
                                "view_title": view_title,
                                "location": location,
                                "card_type": card["type"] if card else None,
                                "card_name": card["name"] if card else "",
                                "reason": "dashboard_dynamic_template_or_code",
                                "classification": "dynamic_dashboard_reference_not_evaluated",
                                "entity_ids": sorted(resolved_dynamic_entity_ids),
                                "bounded_integration_domains": bounded_integration_domains,
                                "bounded_integration_scopes": _jinja_bounded_integration_scopes(
                                    node,
                                    bounded_integration_domains,
                                    parsed_tree=jinja_tree,
                                    parse_attempted=jinja_parse_attempted,
                                ),
                                "unbounded": unbounded_scope,
                                "opaque_lookup": opaque_lookup,
                                "edit": _edit_url(url_path, view, index),
                            }
                        )

            static_by_id: dict[str, list[tuple[int, int]]] = defaultdict(list)
            for entity_id, start, end in static_template_refs:
                static_by_id[entity_id].append((start, end))

            for entity_id in sorted(candidate_entity_ids):
                key = (str(url_path), str(index), location, entity_id)
                static_spans = static_by_id.get(entity_id, [])
                if key in seen and not static_spans:
                    continue
                seen.add(key)
                occurrences = static_spans or [None]
                for span in occurrences:
                    occurrence_key = (*key, span)
                    if occurrence_key in seen:
                        continue
                    seen.add(occurrence_key)
                    if len(references) + len(dynamic_references) >= max_references:
                        truncated = True
                        continue
                    item = {
                        "entity_id": entity_id,
                        "dashboard": url_path,
                        "dashboard_title": title,
                        "mode": mode,
                        "view_index": index,
                        "view_title": view_title,
                        "location": location,
                        "card_type": card["type"] if card else None,
                        "card_name": card["name"] if card else "",
                        "in_code": node.strip() != entity_id,
                        "classification": (
                            "candidate_text_or_configuration_not_executable_usage_confirmation"
                        ),
                        "edit": _edit_url(url_path, view, index),
                    }
                    if span is not None:
                        item.update(in_code=True, template_start=span[0], template_end=span[1], template_static=True)
                        item["reference_id"] = f"{location}:{span[0]}:{span[1]}:{entity_id}"
                    references.append(item)

    if scan_metrics is not None:
        scan_metrics["dashboard_nodes_visited"] = (
            scan_metrics.get("dashboard_nodes_visited", 0) + node_budget[0]
        )
        scan_metrics["dashboard_scan_cpu_ms"] = (
            scan_metrics.get("dashboard_scan_cpu_ms", 0.0)
            + (time.perf_counter() - scan_started) * 1000
        )
        scan_metrics["dashboard_candidate_references"] = (
            scan_metrics.get("dashboard_candidate_references", 0)
            + len(references) + len(dynamic_references)
        )
    return references, dynamic_references, truncated


def _static_javascript_entity_references(source: str) -> tuple[set[str], bool]:
    """Resolve literal entity IDs passed through simple button-card JS helpers."""
    entity_ids: set[str] = set()
    unresolved = False
    entity_pattern = re.compile(r"^[a-z][a-z0-9_]*\.[a-z0-9_]+$")
    access_pattern = re.compile(r"\bstates\s*\[\s*(?:(['\"])(.*?)\1|([A-Za-z_$][\w$]*))\s*\]")
    declaration_pattern = re.compile(
        r"\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*\(([^)]*)\)\s*=>"
    )

    def function_end(start: int) -> int:
        while start < len(source) and source[start].isspace():
            start += 1
        if start >= len(source):
            return start
        if source[start] != "{":
            end = source.find(";", start)
            return len(source) if end < 0 else end + 1
        depth = 0
        quote: str | None = None
        escaped = False
        index = start
        while index < len(source):
            char = source[index]
            if quote is not None:
                if escaped:
                    escaped = False
                elif char == "\\":
                    escaped = True
                elif char == quote:
                    quote = None
            elif char in ("'", '"') or char == chr(96):
                quote = char
            elif char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0:
                    return index + 1
            index += 1
        return len(source)

    functions: dict[str, dict[str, Any]] = {}
    ranges: list[tuple[int, int, str]] = []
    for match in declaration_pattern.finditer(source):
        name = match.group(1)
        params = [part.strip() for part in match.group(2).split(",")]
        params = [part for part in params if re.fullmatch(r"[A-Za-z_$][\w$]*", part)]
        end = function_end(match.end())
        body = source[match.end():end]
        functions[name] = {
            "params": params, "body": body, "start": match.start(),
            "end": end, "required": set(),
        }
        ranges.append((match.start(), end, name))

    def inside_function(position: int) -> bool:
        return any(start <= position < end for start, end, _name in ranges)

    for match in access_pattern.finditer(source):
        if match.group(2) is not None:
            if entity_pattern.fullmatch(match.group(2)):
                entity_ids.add(match.group(2))
            continue
        key = match.group(3)
        owner = next(
            (
                item for item in functions.values()
                if item["start"] <= match.start() < item["end"]
                and key in item["params"]
            ),
            None,
        )
        if owner is None:
            unresolved = True
        else:
            owner["required"].add(owner["params"].index(key))

    def call_arguments(text: str, function_name: str):
        pattern = re.compile(r"\b" + re.escape(function_name) + r"\s*\(")
        for match in pattern.finditer(text):
            start = match.end()
            depth = 1
            quote: str | None = None
            escaped = False
            index = start
            while index < len(text) and depth:
                char = text[index]
                if quote is not None:
                    if escaped:
                        escaped = False
                    elif char == "\\":
                        escaped = True
                    elif char == quote:
                        quote = None
                elif char in ("'", '"') or char == chr(96):
                    quote = char
                elif char == "(":
                    depth += 1
                elif char == ")":
                    depth -= 1
                index += 1
            raw = text[start:index - 1]
            args: list[str] = []
            cursor = 0
            nested = 0
            quote = None
            escaped = False
            for offset, char in enumerate(raw):
                if quote is not None:
                    if escaped:
                        escaped = False
                    elif char == "\\":
                        escaped = True
                    elif char == quote:
                        quote = None
                elif char in ("'", '"') or char == chr(96):
                    quote = char
                elif char in "([{":
                    nested += 1
                elif char in ")]}":
                    nested -= 1
                elif char == "," and nested == 0:
                    args.append(raw[cursor:offset].strip())
                    cursor = offset + 1
            args.append(raw[cursor:].strip())
            yield match.start(), args

    changed = True
    while changed:
        changed = False
        for caller in functions.values():
            for callee_name, callee in functions.items():
                for _position, args in call_arguments(caller["body"], callee_name):
                    for index in callee["required"]:
                        if index >= len(args):
                            unresolved = True
                            continue
                        argument = args[index]
                        literal = re.fullmatch(r"(['\"])(.*?)\1", argument)
                        if literal and entity_pattern.fullmatch(literal.group(2)):
                            entity_ids.add(literal.group(2))
                        elif argument in caller["params"]:
                            param_index = caller["params"].index(argument)
                            if param_index not in caller["required"]:
                                caller["required"].add(param_index)
                                changed = True
                        else:
                            unresolved = True

    for name, function in functions.items():
        for position, args in call_arguments(source, name):
            if inside_function(position):
                continue
            for index in function["required"]:
                if index >= len(args):
                    unresolved = True
                    continue
                argument = args[index]
                literal = re.fullmatch(r"(['\"])(.*?)\1", argument)
                if literal and entity_pattern.fullmatch(literal.group(2)):
                    entity_ids.add(literal.group(2))
                else:
                    unresolved = True

    return entity_ids, unresolved

def _compile(entity_ids: set[str]) -> re.Pattern[str] | None:
    if not entity_ids:
        return None
    ordered = sorted(entity_ids, key=len, reverse=True)
    pattern = "|".join(re.escape(eid) for eid in ordered)
    return re.compile(rf"(?<!\w)({pattern})(?!\w)")


def _view_segment(view: dict[str, Any], index: int) -> str:
    return str(view.get("path") or index)


def _edit_url(url_path: str | None, view: dict[str, Any], index: int) -> str:
    base = "/lovelace" if url_path is None else f"/{url_path}"
    return f"{base}/{_view_segment(view, index)}?edit=1"


def _walk(
    node: Any,
    path: str,
    card: dict[str, Any] | None,
    pattern: re.Pattern[str],
    emit: Any,
    budget: list[int] | None = None,
) -> None:
    """Find known entity IDs in a dashboard using bounded traversal."""
    for value, location, current_card in _iter_dashboard_strings(node, budget):
        full_location = f"{path}.{location}" if path and location else path or location
        for match in pattern.finditer(value):
            emit(match.group(1), full_location, current_card or card, value.strip() != match.group(1))


def _empty_dashboard_discovery(*, unavailable: bool = False) -> dict[str, Any]:
    """Maak een consistent leeg resultaat voor de dashboardinventarisatie."""
    result: dict[str, Any] = {
        "references": [],
        "dynamic_references": [],
        "scanned": [],
        "skipped": [],
        "scan_status": "unavailable" if unavailable else "complete",
        "classification": (
            "lovelace_runtime_api_unavailable_dashboard_inventory_not_performed"
            if unavailable
            else "dashboard_entity_id_candidates_not_proof_of_executable_references"
        ),
        "summary": {
            "dashboards_scanned": 0,
            "dashboards_skipped": 0,
            "entity_id_candidates": 0,
            "dynamic_references": 0,
            "truncated": False,
        },
    }
    return result


async def async_inventory_dashboards(
    hass: HomeAssistant,
    entity_ids: set[str],
    *,
    refresh_yaml: bool = False,
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, Any], dict[str, Any]]:
    """Laad elk dashboard één keer en maak beide overzichten in één traversal."""
    hits: dict[str, list[dict[str, Any]]] = defaultdict(list)
    info: dict[str, Any] = {"scanned": [], "skipped": []}
    performance: dict[str, Any] = {
        "dashboards_considered": 0,
        "dashboard_load_ms": 0.0,
        "dashboard_scan_executor_ms": 0.0,
        "dashboard_scan_cpu_ms": 0.0,
        "dashboard_nodes_visited": 0,
        "dashboard_strings_scanned": 0,
        "dashboard_candidate_references": 0,
        "jinja_templates_seen": 0,
        "jinja_ast_parse_count": 0,
        "jinja_ast_parse_ms": 0.0,
    }
    discovery = _empty_dashboard_discovery()
    data = hass.data.get(LOVELACE_DATA) if LOVELACE_DATA is not None else None
    if data is None:
        discovery = _empty_dashboard_discovery(unavailable=True)
        return hits, info, discovery

    pattern = _compile(entity_ids)
    for url_path, dashboard in data.dashboards.items():
        performance["dashboards_considered"] += 1
        meta = getattr(dashboard, "config", None) or {}
        title = meta.get("title") or (
            "Overzicht" if url_path is None else str(url_path)
        )
        mode = getattr(dashboard, "mode", "storage")
        entry = {"url_path": url_path, "title": title, "mode": mode}
        load_started = time.perf_counter()
        try:
            if refresh_yaml and mode == "yaml":
                await dashboard.async_load(True)
            config = await dashboard.async_load(False)
        except ConfigNotFound:
            if mode == "storage" and not hass.config.recovery_mode:
                info.setdefault("auto_generated", []).append(entry)
                discovery.setdefault("auto_generated", []).append(entry)
                continue
            skipped = {
                **entry,
                "reason": "load_error",
                "error_type": "ConfigNotFound",
            }
            info["skipped"].append(skipped)
            discovery["skipped"].append(skipped.copy())
            continue
        except Exception as err:  # noqa: BLE001 - one dashboard must not abort discovery
            _LOGGER.warning("Skipping dashboard %s after load failure", url_path, exc_info=True)
            skipped = {
                **entry,
                "reason": "load_error",
                "error_type": type(err).__name__,
            }
            info["skipped"].append(skipped)
            discovery["skipped"].append(skipped.copy())
            continue
        finally:
            performance["dashboard_load_ms"] += (
                time.perf_counter() - load_started
            ) * 1000

        if not isinstance(config, dict):
            skipped = {**entry, "reason": "invalid_dashboard_config"}
            info["skipped"].append(skipped)
            discovery["skipped"].append(skipped.copy())
            continue
        if config.get("strategy"):
            # Inspect the strategy options themselves for explicitly named
            # entities or dynamic state access. The generated cards adapt to
            # the registry, but a strategy may still contain fixed options.
            strategy_config = {
                "views": [{"title": title, "cards": [config["strategy"]]}]
            }
            dashboard_hits: dict[str, list[dict[str, Any]]] = defaultdict(list)
            remaining = max(
                0,
                _MAX_DASHBOARD_REFERENCES
                - len(discovery["references"])
                - len(discovery["dynamic_references"]),
            )
            scan_started = time.perf_counter()
            try:
                strategy_references, strategy_dynamic, truncated = (
                    await hass.async_add_executor_job(
                        _discover_dashboard_config_references,
                        strategy_config,
                        url_path,
                        title,
                        mode,
                        remaining,
                        pattern,
                        dashboard_hits,
                        performance,
                    )
                )
            except _DashboardStructureLimitExceeded as error:
                skipped = {**entry, "reason": error.reason}
                info["skipped"].append(skipped)
                discovery["skipped"].append(skipped.copy())
                continue
            finally:
                performance["dashboard_scan_executor_ms"] += (
                    time.perf_counter() - scan_started
                ) * 1000
            for entity_id, items in dashboard_hits.items():
                hits[entity_id].extend(items)
            discovery["references"].extend(strategy_references)
            discovery["dynamic_references"].extend(strategy_dynamic)
            if truncated:
                discovery["summary"]["truncated"] = True
                discovery["scan_status"] = "partial"
            info.setdefault("auto_generated", []).append(entry)
            discovery.setdefault("auto_generated", []).append(entry.copy())
            continue
        if not config.get("views"):
            # A successfully loaded dashboard with no views has no references.
            info["scanned"].append(entry)
            discovery["scanned"].append(entry.copy())
            continue

        remaining = max(
            0,
            _MAX_DASHBOARD_REFERENCES
            - len(discovery["references"])
            - len(discovery["dynamic_references"]),
        )
        dashboard_hits: dict[str, list[dict[str, Any]]] = defaultdict(list)
        scan_started = time.perf_counter()
        try:
            dashboard_references, dynamic_references, truncated = (
                await hass.async_add_executor_job(
                    _discover_dashboard_config_references,
                    config,
                    url_path,
                    title,
                    mode,
                    remaining,
                    pattern,
                    dashboard_hits,
                    performance,
                )
            )
        except _DashboardStructureLimitExceeded as error:
            skipped = {**entry, "reason": error.reason}
            info["skipped"].append(skipped)
            discovery["skipped"].append(skipped.copy())
            continue
        finally:
            performance["dashboard_scan_executor_ms"] += (
                time.perf_counter() - scan_started
            ) * 1000

        info["scanned"].append(entry)
        discovery["scanned"].append(entry.copy())
        for entity_id, items in dashboard_hits.items():
            hits[entity_id].extend(items)
        discovery["references"].extend(dashboard_references)
        discovery["dynamic_references"].extend(dynamic_references)
        if truncated:
            discovery["summary"]["truncated"] = True
            discovery["scan_status"] = "partial"

    discovery["summary"].update(
        {
            "dashboards_scanned": len(discovery["scanned"]),
            "dashboards_skipped": len(discovery["skipped"]),
            "entity_id_candidates": len(discovery["references"]),
            "dynamic_references": len(discovery["dynamic_references"]),
        }
    )
    if discovery["skipped"] and discovery["scan_status"] == "complete":
        discovery["scan_status"] = "partial"
    performance["dashboards_scanned"] = len(discovery["scanned"])
    performance["dashboards_skipped"] = len(discovery["skipped"])
    performance["dashboard_load_ms"] = round(performance["dashboard_load_ms"], 1)
    performance["dashboard_scan_executor_ms"] = round(
        performance["dashboard_scan_executor_ms"], 1
    )
    performance["dashboard_scan_cpu_ms"] = round(
        performance["dashboard_scan_cpu_ms"], 1
    )
    performance["jinja_ast_parse_ms"] = round(performance["jinja_ast_parse_ms"], 1)
    discovery["performance"] = performance
    return hits, info, discovery


async def async_scan_dashboards(
    hass: HomeAssistant, entity_ids: set[str]
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, Any]]:
    """Geef treffers per entiteit en dashboardscanstatus terug."""
    if not entity_ids:
        return defaultdict(list), {"scanned": [], "skipped": []}
    hits, info, _discovery = await async_inventory_dashboards(hass, entity_ids)
    return hits, info


async def async_discover_dashboard_entity_references(
    hass: HomeAssistant,
) -> dict[str, Any]:
    """Geef de volledige dashboardinventarisatie terug."""
    _hits, _info, discovery = await async_inventory_dashboards(hass, set())
    return discovery

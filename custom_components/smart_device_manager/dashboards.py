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
from typing import Any, Iterator

from homeassistant.core import HomeAssistant
from homeassistant.components.lovelace.const import ConfigNotFound

_LOGGER = logging.getLogger(__name__)

try:  # pragma: no cover - afhankelijk van de Home Assistant-versie
    from homeassistant.components.lovelace.const import LOVELACE_DATA
except ImportError:  # pragma: no cover
    LOVELACE_DATA = None  # type: ignore[assignment]

_CARD_CONTAINERS = ("cards", "card", "elements", "badges", "header", "footer", "rows")
_ENTITY_ID_CANDIDATE_RE = re.compile(r"(?<![A-Za-z0-9_])([a-z][a-z0-9_]*\.[a-z0-9_]+)(?![A-Za-z0-9_])")
# In HA templates, states.<domain>.<object_id> is an entity lookup, not an
# entity ID beginning with the reserved word "states". Capture the actual ID.
_BOUNDED_INTEGRATION_ASSIGNMENT_RE = re.compile(
    r"\bset\s+[a-z_][a-z0-9_]*\s*=\s*integration_entities"
    r"\(\s*['\"]([a-z][a-z0-9_]*)['\"]\s*\)",
    re.IGNORECASE,
)
_DYNAMIC_STATES_ENTITY_ID_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:hass\.)?states\.([a-z][a-z0-9_]*\.[a-z0-9_]+)(?![A-Za-z0-9_])"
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
                current = {"type": node_type, "name": str(node.get("name") or node.get("title") or "")}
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
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], bool]:
    """Inventariseer verwijzingen en bekende entiteiten in één boomdoorloop."""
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
            lowered = node.lower()
            # Only dynamic expressions that can resolve Home Assistant
            # state/entity data are relevant to logical-device deletion.
            # Templated labels, timestamps and presentation text are not.
            dynamic = any(
                marker in lowered for marker in _DYNAMIC_STATE_ACCESS_MARKERS
            )
            # ChoreOps and similar integrations may expose a dynamic entity
            # collection that is nevertheless bounded to one integration.
            # Recognize only the explicit Jinja assignment pipeline
            # integration_entities('domain') | ... | expand; arbitrary expand
            # and other collection helpers remain unbounded.
            bounded_matches = list(_BOUNDED_INTEGRATION_ASSIGNMENT_RE.finditer(node))
            bounded_integration_domains = sorted({
                match.group(1).lower() for match in bounded_matches
            })
            integration_lookup_count = len(
                re.findall(r"\bintegration_entities\s*\(", lowered)
            )
            expand_count = len(re.findall(r"\|\s*expand\b", lowered))
            other_dynamic_collections = any(
                marker in lowered
                for marker in (
                    "device_entities(",
                    "area_entities(",
                    "area_devices(",
                    "label_entities(",
                    "floor_entities(",
                    "config_entry_entities(",
                )
            )
            # ChoreOps' shared-admin dashboard pattern has two independent
            # lookups in the same integration/config-entry scope. The second
            # lookup resolves the shared helper; its user_dashboard_helpers
            # attribute then supplies the entity IDs consumed by the third
            # expand. Only accept this complete, recognizable provenance
            # chain. Multiple integration/expand calls alone are not enough.
            admin_selector_lookup = re.search(
                r"\bset\s+admin_selector_eid\s*=\s*integration_entities"
                r"\s*\(\s*['\"]([a-z][a-z0-9_]*)['\"]\s*\)"
                r".*?purpose_system_dashboard_admin_user",
                lowered,
                re.DOTALL,
            )
            shared_admin_lookup = re.search(
                r"\bset\s+shared_admin_helper_eid\s*=\s*integration_entities"
                r"\s*\(\s*['\"]([a-z][a-z0-9_]*)['\"]\s*\)"
                r".*?purpose_system_dashboard_helper",
                lowered,
                re.DOTALL,
            )
            user_helpers_attribute = re.search(
                r"\bset\s+user_dashboard_helpers\s*=\s*state_attr"
                r"\s*\(\s*shared_admin_helper_eid\s*,"
                r"\s*['\"]user_dashboard_helpers['\"]\s*\)",
                lowered,
            )
            helper_mapping_loop = re.search(
                r"\bfor\s+helper_pair\s+in\s+user_dashboard_helpers"
                r"\s*\|\s*dictsort\b",
                lowered,
            )
            helper_mapping_append = re.search(
                r"\bset\s+helper_entity_ids\.values\s*=\s*"
                r"helper_entity_ids\.values\s*\+\s*\[\s*helper_pair\[1\]\s*\]",
                lowered,
            )
            helper_mapping_expand = re.search(
                r"\bset\s+helper_sensor_entities\s*=\s*"
                r"helper_entity_ids\.values\s*\|\s*expand\b",
                lowered,
            )
            shared_admin_helper_chain = (
                len(bounded_matches) == 2
                and integration_lookup_count == 2
                and len(bounded_integration_domains) == 1
                and expand_count == 3
                and admin_selector_lookup is not None
                and shared_admin_lookup is not None
                and admin_selector_lookup.group(1).lower()
                == shared_admin_lookup.group(1).lower()
                and user_helpers_attribute is not None
                and helper_mapping_loop is not None
                and helper_mapping_append is not None
                and helper_mapping_expand is not None
                and not other_dynamic_collections
            )
            bounded_integration_scope = (
                (
                    len(bounded_matches) == 1
                    and integration_lookup_count == 1
                    and expand_count == 1
                )
                or shared_admin_helper_chain
            ) and not other_dynamic_collections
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
                                "entity_ids": sorted(candidate_entity_ids),
                                "bounded_integration_domains": (
                                    bounded_integration_domains
                                    if bounded_integration_scope else []
                                ),
                                "unbounded": (
                                    any(
                                        marker in lowered
                                        for marker in (
                                            "expand(",
                                            "| expand",
                                            "device_entities(",
                                            "area_entities(",
                                            "area_devices(",
                                            "integration_entities(",
                                            "label_entities(",
                                            "floor_entities(",
                                            "config_entry_entities(",
                                        )
                                    )
                                    and not bounded_integration_scope
                                ),
                                "edit": _edit_url(url_path, view, index),
                            }
                        )

            for entity_id in sorted(candidate_entity_ids):
                key = (str(url_path), str(index), location, entity_id)
                if key in seen:
                    continue
                seen.add(key)
                if len(references) + len(dynamic_references) >= max_references:
                    truncated = True
                    continue
                references.append(
                    {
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
                )

    return references, dynamic_references, truncated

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
    discovery = _empty_dashboard_discovery()
    data = hass.data.get(LOVELACE_DATA) if LOVELACE_DATA is not None else None
    if data is None:
        discovery = _empty_dashboard_discovery(unavailable=True)
        return hits, info, discovery

    pattern = _compile(entity_ids)
    for url_path, dashboard in data.dashboards.items():
        meta = getattr(dashboard, "config", None) or {}
        title = meta.get("title") or (
            "Overzicht" if url_path is None else str(url_path)
        )
        mode = getattr(dashboard, "mode", "storage")
        entry = {"url_path": url_path, "title": title, "mode": mode}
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
                    )
                )
            except _DashboardStructureLimitExceeded as error:
                skipped = {**entry, "reason": error.reason}
                info["skipped"].append(skipped)
                discovery["skipped"].append(skipped.copy())
                continue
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
                )
            )
        except _DashboardStructureLimitExceeded as error:
            skipped = {**entry, "reason": error.reason}
            info["skipped"].append(skipped)
            discovery["skipped"].append(skipped.copy())
            continue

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

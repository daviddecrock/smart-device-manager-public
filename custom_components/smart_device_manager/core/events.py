"""Hulpfuncties voor logische knoppen (geen Home Assistant-code)."""

from __future__ import annotations


def parse_event_map(text: str | None) -> tuple[dict[str, str], bool]:
    """Lees regels als 'bron=logisch'. Geeft (vertaling, geldig) terug."""
    mapping: dict[str, str] = {}
    if text is None:
        return mapping, True
    if not isinstance(text, str):
        return mapping, False
    valid = True
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.count("=") != 1:
            valid = False
            continue
        source, target = (part.strip() for part in line.split("="))
        if not source or not target:
            valid = False
            continue
        mapping[source] = target
    return mapping, valid


def event_types_for(
    actions_per_source: list[list[str]], mapping: dict[str, str]
) -> list[str]:
    """Alle logische actienamen, in volgorde en zonder dubbels."""
    types: list[str] = []
    for actions in actions_per_source:
        for action in actions:
            event_type = mapping.get(action, action)
            if event_type not in types:
                types.append(event_type)
    return types

"""Shared exceptions for SDM migration operations."""

from __future__ import annotations

from typing import Any


class MigrationFileError(ValueError):
    """A YAML migration file failed a safety precondition."""

    def __init__(self, reason: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(reason)
        self.details = details or {}

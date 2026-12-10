"""Translated, user-facing WebSocket errors for SDM."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.translation import async_get_translations

from .const import DOMAIN


_ERROR_TRANSLATIONS = {
    "not_loaded": "integration_not_loaded",
    "device_not_found": "logical_device_not_found",
    "not_found": "logical_device_not_found",
    "stale_proposal": "source_changed",
    "candidate_not_valid": "replacement_unavailable",
    "parent_replacement_blocked": "replacement_blocked",
    "missing_capabilities_require_choice": "missing_capabilities_choice",
    "missing_capabilities_changed": "missing_capabilities_changed",
    "migration_not_safe": "migration_not_safe",
    "migration_failed": "migration_failed",
    "migration_rollback_blocked": "rollback_blocked",
    "migration_rollback_failed": "rollback_failed",
    # Missing static translations intentionally fall back to diagnostic details.
    "whole_replacement_source_device_mismatch": "whole_replacement_source_device_mismatch",
    "whole_replacement_old_device_unknown": "whole_replacement_old_device_unknown",
}


async def async_send_translated_error(
    hass: HomeAssistant,
    connection: Any,
    message_id: int,
    error_code: str,
    fallback_message: str,
) -> None:
    """Send an SDM WebSocket error in the connected user's Home Assistant language."""
    translation_key = _ERROR_TRANSLATIONS.get(error_code)
    message = None
    if translation_key:
        user = getattr(connection, "user", None)
        language = getattr(user, "language", None) or hass.config.language or "en"
        translations = await async_get_translations(
            hass, language, "exceptions", {DOMAIN}
        )
        translation_path = (
            f"component.{DOMAIN}.exceptions.{translation_key}.message"
        )
        message = translations.get(translation_path)
        if not message and language != "en":
            translations = await async_get_translations(
                hass, "en", "exceptions", {DOMAIN}
            )
            message = translations.get(translation_path)
    # Unknown/internal operation codes intentionally retain the supplied
    # diagnostic detail instead of being replaced by a generic translation.
    connection.send_error(
        message_id,
        error_code,
        message or fallback_message or "The operation could not be completed.",
    )

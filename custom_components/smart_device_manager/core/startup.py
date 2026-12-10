"""One startup grace period shared across SDM config-entry reloads."""

from __future__ import annotations

import time
from typing import Any

from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import callback

from ..const import DOMAIN

STARTUP_GRACE_PERIOD_SECONDS = 180
_STARTUP_COMPLETED_AT = "startup_completed_monotonic"

_RECOVERY_RECONCILED = "recovery_startup_reconciled"


async def async_reconcile_recovery_once(hass: Any, storage: Any) -> dict[str, int]:
    """Reconcile persisted recovery state once per HA process, not per SDM reload."""
    integration_data = hass.data.setdefault(DOMAIN, {})
    if integration_data.get(_RECOVERY_RECONCILED) is True:
        return {"preparing_failed": 0, "recovery_required": 0}
    result = await storage.async_reconcile_startup_recovery()
    # Set only after the durable reconciliation succeeds, so a failed save can retry.
    integration_data[_RECOVERY_RECONCILED] = True
    return result



def async_initialize_startup_window(hass: Any) -> None:
    """Initialize the HA-startup clock once for this Home Assistant process."""
    integration_data = hass.data.setdefault(DOMAIN, {})
    if _STARTUP_COMPLETED_AT in integration_data:
        return

    if hass.is_running:
        # SDM was loaded after HA startup; treat the grace period as elapsed.
        integration_data[_STARTUP_COMPLETED_AT] = (
            time.monotonic() - STARTUP_GRACE_PERIOD_SECONDS
        )
        return

    # None means HA has not fired its started event yet.
    integration_data[_STARTUP_COMPLETED_AT] = None

    @callback
    def _mark_home_assistant_started(_event: Any) -> None:
        if integration_data.get(_STARTUP_COMPLETED_AT) is None:
            integration_data[_STARTUP_COMPLETED_AT] = time.monotonic()

    hass.bus.async_listen_once(
        EVENT_HOMEASSISTANT_STARTED, _mark_home_assistant_started
    )


def startup_sources_initializing(hass: Any) -> bool:
    """Return whether the first 180 seconds after HA startup are still active."""
    integration_data = hass.data.get(DOMAIN, {})
    if (
        not isinstance(integration_data, dict)
        or _STARTUP_COMPLETED_AT not in integration_data
    ):
        return False

    started_at = integration_data[_STARTUP_COMPLETED_AT]
    if started_at is None:
        return True

    return time.monotonic() - started_at < STARTUP_GRACE_PERIOD_SECONDS


def startup_grace_remaining_seconds(hass: Any) -> int:
    """Return the remaining startup grace period, rounded up to whole seconds."""
    integration_data = hass.data.get(DOMAIN, {})
    if not isinstance(integration_data, dict) or _STARTUP_COMPLETED_AT not in integration_data:
        return 0

    started_at = integration_data[_STARTUP_COMPLETED_AT]
    if started_at is None:
        return STARTUP_GRACE_PERIOD_SECONDS

    remaining = STARTUP_GRACE_PERIOD_SECONDS - (time.monotonic() - started_at)
    return max(0, int(remaining + 0.999))

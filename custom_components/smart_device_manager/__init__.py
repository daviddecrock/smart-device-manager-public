"""Smart Device Manager: centrale beheerlaag bovenop Home Assistant."""

from __future__ import annotations

import voluptuous as vol

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .adapters.zigbee2mqtt import Zigbee2MqttAdapter
from .api import async_register_api
from .const import CONF_BASE_TOPIC, DEFAULT_BASE_TOPIC, DOMAIN
from .coordinator import SDMConfigEntry, SDMCoordinator, SDMRuntimeData
from .core.storage import SDMStorage
from .core.async_utils import async_add_executor_job_and_wait
from .core.migration_files import cleanup_stale_migration_temps
from .core.startup import (
    async_initialize_startup_window,
    async_reconcile_recovery_once,
)
from .panel import async_register_panel, async_unregister_panel
from .usage import entity_usage, logical_devices_usage

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.CLIMATE,
    Platform.COVER,
    Platform.EVENT,
    Platform.FAN,
    Platform.LIGHT,
    Platform.LOCK,
    Platform.SENSOR,
    Platform.SWITCH,
]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Registreer de acties van Smart Device Manager."""

    async def _where_used(call: ServiceCall) -> dict:
        entity_id = call.data.get("entity_id")
        if entity_id:
            return entity_usage(hass, entity_id)
        for entry in hass.config_entries.async_entries(DOMAIN):
            if entry.state is ConfigEntryState.LOADED:
                return {"logische_apparaten": logical_devices_usage(hass, entry)}
        return {"logische_apparaten": []}

    hass.services.async_register(
        DOMAIN,
        "where_used",
        _where_used,
        schema=vol.Schema({vol.Optional("entity_id"): cv.entity_id}),
        supports_response=SupportsResponse.ONLY,
    )
    async_register_api(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: SDMConfigEntry) -> bool:
    """Zet Smart Device Manager op."""
    # This clock lives outside entry runtime data, so an SDM reload cannot
    # restart the grace period. Loading SDM after HA startup adds no delay.
    async_initialize_startup_window(hass)
    storage = SDMStorage(hass)
    await storage.async_load()
    # Close only pre-apply transactions; later states remain visible for validated recovery.
    await async_reconcile_recovery_once(hass, storage)
    # Recover disk space after a process was killed before atomic rename.
    await async_add_executor_job_and_wait(
        hass, cleanup_stale_migration_temps, hass.config.config_dir
    )

    coordinator = SDMCoordinator(hass, entry)
    # Cancel any pending debounced registry refresh when this entry unloads.
    entry.async_on_unload(coordinator.async_shutdown)
    await coordinator.async_config_entry_first_refresh()
    coordinator.async_start_listening()

    zigbee = Zigbee2MqttAdapter(
        hass,
        entry.options.get(CONF_BASE_TOPIC, DEFAULT_BASE_TOPIC),
        coordinator.async_update_listeners,
    )
    # Registreer opruiming vóór de start: ook bij een mislukte setup moet
    # de adapter veilig kunnen worden afgebroken.
    entry.async_on_unload(zigbee.async_stop)
    await zigbee.async_start()

    entry.runtime_data = SDMRuntimeData(
        coordinator=coordinator, storage=storage, zigbee=zigbee
    )

    # Herlaad automatisch wanneer de opties (basistopic) wijzigen.
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    await async_register_panel(hass)
    await storage.async_add_log_event(
        event_type="system",
        severity="info",
        title="SDM gestart",
        message="De Smart Device Manager-integratie is geladen.",
    )
    return True


async def _async_options_updated(hass: HomeAssistant, entry: SDMConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: SDMConfigEntry) -> bool:
    """Ruim platforms op; behoud het paneel tijdens een gewone reload."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    # A config-entry reload also calls async_unload_entry. Removing the panel
    # here creates a window where HA cannot resolve the current panel route and
    # redirects the user to the default dashboard. Only a deliberate disable
    # should remove it here; normal reloads (including options/update listeners
    # and manual reloads) keep the process-wide panel registration intact.
    if unloaded and entry.disabled_by is not None:
        async_unregister_panel(hass)
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: SDMConfigEntry) -> None:
    """Verwijder het paneel wanneer de SDM-configuratie definitief wordt verwijderd."""
    async_unregister_panel(hass)

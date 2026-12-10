"""Registratie van het beheerpaneel in de zijbalk."""

from __future__ import annotations

from pathlib import Path

from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant

from .const import DOMAIN, VERSION

URL_BASE = "/smart_device_manager_static"
PANEL_PATH = "smart-device-manager"
FRONTEND_DIR = Path(__file__).parent / "frontend"


async def async_register_panel(hass: HomeAssistant) -> None:
    """Voeg het paneel toe (eenmalig), als de frontend beschikbaar is."""
    http = getattr(hass, "http", None)
    if http is None or "frontend" not in hass.config.components:
        return
    store = hass.data.setdefault(DOMAIN, {})
    if not store.get("static_registered"):
        await http.async_register_static_paths(
            [StaticPathConfig(URL_BASE, str(FRONTEND_DIR), cache_headers=False)]
        )
        store["static_registered"] = True
    if not store.get("panel_registered"):
        await panel_custom.async_register_panel(
            hass,
            frontend_url_path=PANEL_PATH,
            webcomponent_name="sdm-panel",
            sidebar_title="Smart Device Manager",
            sidebar_icon="mdi:home-automation",
            module_url=f"{URL_BASE}/sdm-panel.js?v={VERSION}",
            require_admin=True,
            config={"logo": f"{URL_BASE}/logo.png?v={VERSION}", "version": VERSION},
        )
        store["panel_registered"] = True


def async_unregister_panel(hass: HomeAssistant) -> None:
    store = hass.data.get(DOMAIN, {})
    if store.get("panel_registered"):
        frontend.async_remove_panel(hass, PANEL_PATH, warn_if_unknown=False)
        store["panel_registered"] = False

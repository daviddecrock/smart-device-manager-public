import importlib
import inspect
import importlib.util
import sys
from pathlib import Path

import pytest


# Home Assistant 2026.9.2 predates the new pytest-homeassistant package.
# Its matching custom-component test package exposes the same helpers under
# pytest_homeassistant_custom_component; alias only the common helper module
# so the tests can use one import path across both supported HA test versions.
if importlib.util.find_spec("pytest_homeassistant") is None:
    legacy_package = importlib.import_module("pytest_homeassistant_custom_component")
    sys.modules["pytest_homeassistant"] = legacy_package
    sys.modules["pytest_homeassistant.common"] = importlib.import_module(
        "pytest_homeassistant_custom_component.common"
    )


def set_writable_ha_config_dir(hass, path: Path) -> None:
    """Set an isolated config directory and keep HA's Store cache in sync."""
    from homeassistant.helpers.storage import get_internal_store_manager

    target = Path(path)
    target.mkdir(parents=True, exist_ok=True)
    hass.config.config_dir = str(target)
    manager = get_internal_store_manager(hass)
    manager._storage_path = target / ".storage"
    manager._files = None
    manager._data_preload.clear()
    manager._invalidated.clear()



@pytest.fixture(autouse=True)
def writable_ha_config_dir(request, tmp_path_factory):
    """Give each HA test an isolated writable config and Store directory."""
    # enable_custom_integrations is autouse and may pull in hass indirectly.
    # Only isolate the HA config when the test itself explicitly requests hass.
    if "hass" not in inspect.signature(request.function).parameters:
        return
    hass = request.getfixturevalue("hass")
    source = Path(hass.config.config_dir)
    target = tmp_path_factory.mktemp("ha-config")
    if source.is_dir():
        import shutil

        shutil.copytree(
            source,
            target,
            dirs_exist_ok=True,
            ignore=shutil.ignore_patterns(".storage"),
        )
    set_writable_ha_config_dir(hass, target)


@pytest.fixture(autouse=True)
def no_mqtt():
    """Geen echte MQTT-broker in de tests."""
    from unittest.mock import patch

    with patch(
        "custom_components.smart_device_manager.adapters.zigbee2mqtt.mqtt.async_wait_for_mqtt_client",
        return_value=False,
    ):
        yield


@pytest.fixture(autouse=True)
def enable_custom_integrations_compat(enable_custom_integrations):
    """Enable custom integration loading with the legacy HA test harness."""
    yield

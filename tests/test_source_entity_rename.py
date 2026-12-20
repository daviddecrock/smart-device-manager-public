"""Regression tests for durable Home Assistant entity_id rename detection."""

from unittest.mock import AsyncMock

from homeassistant.config_entries import ConfigSubentryData
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry

from custom_components.smart_device_manager.const import (
    CONF_SOURCE_PRIMARY,
    DOMAIN,
)
from custom_components.smart_device_manager.coordinator import SDMCoordinator


def _logical_subentry(source_entity_id: str) -> ConfigSubentryData:
    return ConfigSubentryData(
        data={
            "name": "Living temperatuur",
            "type": "temperature",
            CONF_SOURCE_PRIMARY: source_entity_id,
        },
        subentry_type="logical_device",
        title="Living temperatuur",
        unique_id=None,
    )


async def test_entity_registry_rename_is_persisted_as_pending_without_retargeting(
    hass: HomeAssistant,
    monkeypatch,
) -> None:
    registry = er.async_get(hass)
    old = registry.async_get_or_create(
        "sensor",
        "mqtt",
        "living_temperature",
        suggested_object_id="living_temperature",
    )
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Smart Device Manager",
        data={},
        subentries_data=[_logical_subentry(old.entity_id)],
    )
    entry.add_to_hass(hass)

    coordinator = SDMCoordinator(hass, entry)
    # These tests cover registry reconciliation, not coordinator refresh timing.
    monkeypatch.setattr(coordinator, "async_request_refresh", AsyncMock())
    coordinator.async_start_listening()

    registry.async_update_entity(
        old.entity_id,
        new_entity_id="sensor.living_temperature_new",
    )
    await hass.async_block_till_done()

    updated = entry.subentries[next(iter(entry.subentries))]
    assert updated.data[CONF_SOURCE_PRIMARY] == old.entity_id
    assert updated.data["_sdm_pending_source_renames"] == {
        "primary": {
            "old_entity_id": old.entity_id,
            "new_entity_id": "sensor.living_temperature_new",
            "registry_entry_id": old.id,
            "source_role": "primary",
        }
    }


async def test_entity_registry_rename_does_not_create_proposal_for_unlinked_entity(
    hass: HomeAssistant,
    monkeypatch,
) -> None:
    registry = er.async_get(hass)
    old = registry.async_get_or_create(
        "sensor",
        "mqtt",
        "unlinked_temperature",
        suggested_object_id="unlinked_temperature",
    )
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Smart Device Manager",
        data={},
        subentries_data=[_logical_subentry("sensor.some_other_entity")],
    )
    entry.add_to_hass(hass)

    coordinator = SDMCoordinator(hass, entry)
    # Avoid scheduling the debounced refresh; this test targets registry events.
    monkeypatch.setattr(coordinator, "async_request_refresh", AsyncMock())
    coordinator.async_start_listening()

    registry.async_update_entity(
        old.entity_id,
        new_entity_id="sensor.unlinked_temperature_new",
    )
    await hass.async_block_till_done()

    updated = entry.subentries[next(iter(entry.subentries))]
    assert CONF_SOURCE_PRIMARY in updated.data
    assert updated.data[CONF_SOURCE_PRIMARY] == "sensor.some_other_entity"
    assert "_sdm_pending_source_renames" not in updated.data


async def test_entity_rename_while_sdm_unloaded_is_recovered_by_registry_identity(
    hass: HomeAssistant,
) -> None:
    registry = er.async_get(hass)
    old = registry.async_get_or_create(
        "sensor",
        "mqtt",
        "living_temperature",
        suggested_object_id="living_temperature",
    )
    subentry = _logical_subentry(old.entity_id)
    subentry["data"]["_sdm_source_registry_ids"] = {"primary": old.id}
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Smart Device Manager",
        data={},
        subentries_data=[subentry],
    )
    entry.add_to_hass(hass)

    # Home Assistant renames the entity before SDM starts listening.
    registry.async_update_entity(
        old.entity_id,
        new_entity_id="sensor.living_temperature_after_restart",
    )
    coordinator = SDMCoordinator(hass, entry)
    coordinator.async_start_listening()
    await hass.async_block_till_done()

    updated = entry.subentries[next(iter(entry.subentries))]
    assert updated.data[CONF_SOURCE_PRIMARY] == old.entity_id
    assert updated.data["_sdm_pending_source_renames"] == {
        "primary": {
            "old_entity_id": old.entity_id,
            "new_entity_id": "sensor.living_temperature_after_restart",
            "registry_entry_id": old.id,
            "source_role": "primary",
        }
    }

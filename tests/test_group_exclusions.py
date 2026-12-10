"""Persistence tests for reversible UI-created group exclusions."""

from homeassistant.core import HomeAssistant

from custom_components.smart_device_manager.core.storage import SDMStorage


async def test_group_exclusions_persist_and_can_be_reincluded(
    hass: HomeAssistant,
) -> None:
    storage = SDMStorage(hass)
    await storage.async_load()

    await storage.async_set_group_excluded(
        "group-entry-1",
        "Garage verlichting",
        "light",
        "light.garage_verlichting",
        "user_excluded",
        True,
    )
    record = storage.list_excluded_groups()["group-entry-1"]
    assert record["name"] == "Garage verlichting"
    assert record["group_type"] == "light"
    assert record["entity_id"] == "light.garage_verlichting"
    assert record["reason"] == "user_excluded"
    assert record["excluded_at"]

    reloaded = SDMStorage(hass)
    await reloaded.async_load()
    assert reloaded.list_excluded_groups() == storage.list_excluded_groups()

    await reloaded.async_set_group_excluded(
        "group-entry-1", "", "", None, None, False
    )
    assert reloaded.list_excluded_groups() == {}

    verified = SDMStorage(hass)
    await verified.async_load()
    assert verified.list_excluded_groups() == {}


async def test_group_exclusion_rejects_invalid_metadata(
    hass: HomeAssistant,
) -> None:
    storage = SDMStorage(hass)
    await storage.async_load()

    try:
        await storage.async_set_group_excluded(
            "group-entry-2", "", "light", None, None, True
        )
    except ValueError:
        pass
    else:
        raise AssertionError("Invalid group metadata must be rejected")

    assert storage.list_excluded_groups() == {}

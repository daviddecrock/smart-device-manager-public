from types import SimpleNamespace

import pytest

from custom_components.smart_device_manager.config_flow import (
    _linked_physical_device_ids,
)
from custom_components.smart_device_manager.const import (
    CONF_SOURCE_FALLBACK,
    CONF_SOURCE_PRIMARY,
    SUBENTRY_LOGICAL_DEVICE,
)


class FakeEntityRegistry:
    def __init__(self, entities):
        self.entities = entities

    def async_get(self, entity_id):
        return self.entities.get(entity_id)


def _subentry(
    *, primary=None, fallback=None, subentry_type=SUBENTRY_LOGICAL_DEVICE
):
    return SimpleNamespace(
        subentry_type=subentry_type,
        data={
            CONF_SOURCE_PRIMARY: primary,
            CONF_SOURCE_FALLBACK: fallback,
        },
    )


@pytest.mark.parametrize(
    "subentries",
    [
        [_subentry(primary="light.device_main")],
        [_subentry(fallback="sensor.device_temperature")],
        [
            _subentry(primary="light.device_main"),
            _subentry(primary="sensor.device_temperature"),
        ],
    ],
)
def test_any_linked_source_excludes_its_entire_physical_device(subentries):
    registry = FakeEntityRegistry(
        {
            "light.device_main": SimpleNamespace(device_id="physical-device"),
            "sensor.device_temperature": SimpleNamespace(device_id="physical-device"),
        }
    )
    entry = SimpleNamespace(
        subentries={
            str(index): item for index, item in enumerate(subentries)
        }
    )

    assert _linked_physical_device_ids(registry, entry) == {"physical-device"}


def test_unlinked_and_non_logical_subentries_do_not_exclude_device():
    registry = FakeEntityRegistry(
        {
            "light.device_main": SimpleNamespace(device_id="physical-device"),
        }
    )
    entry = SimpleNamespace(
        subentries={
            "unrelated": _subentry(
                primary="light.device_main",
                subentry_type="unrelated",
            ),
            "empty": _subentry(),
        }
    )

    assert _linked_physical_device_ids(registry, entry) == set()


def test_linked_source_without_physical_device_does_not_exclude_other_devices():
    registry = FakeEntityRegistry(
        {"light.orphan": SimpleNamespace(device_id=None)}
    )
    entry = SimpleNamespace(
        subentries={"logical": _subentry(primary="light.orphan")}
    )

    assert _linked_physical_device_ids(registry, entry) == set()

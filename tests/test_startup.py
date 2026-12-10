from types import SimpleNamespace

from custom_components.smart_device_manager.core import startup as startup_module
from custom_components.smart_device_manager.core.startup import (
    STARTUP_GRACE_PERIOD_SECONDS,
    async_initialize_startup_window,
    startup_sources_initializing,
    startup_grace_remaining_seconds,
)
from custom_components.smart_device_manager.overview import _issues


class _FakeBus:
    def __init__(self):
        self.listener = None
        self.event = None

    def async_listen_once(self, event, listener):
        self.event = event
        self.listener = listener


def test_startup_grace_period_starts_once_and_survives_entry_reload(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(startup_module.time, "monotonic", lambda: now[0])
    hass = SimpleNamespace(data={}, is_running=False, bus=_FakeBus())

    async_initialize_startup_window(hass)

    assert startup_sources_initializing(hass) is True
    assert hass.bus.listener is not None

    # Home Assistant startup completion starts the one shared 180-second clock.
    hass.bus.listener(None)
    assert startup_sources_initializing(hass) is True

    now[0] += STARTUP_GRACE_PERIOD_SECONDS - 1
    assert startup_sources_initializing(hass) is True

    # Simulate an SDM config-entry reload: initialization must not reset time.
    async_initialize_startup_window(hass)
    now[0] += 1
    assert startup_sources_initializing(hass) is False


def test_sdm_loaded_after_home_assistant_start_has_no_grace_period(monkeypatch):
    now = [500.0]
    monkeypatch.setattr(startup_module.time, "monotonic", lambda: now[0])
    hass = SimpleNamespace(data={}, is_running=True, bus=_FakeBus())

    async_initialize_startup_window(hass)

    assert hass.bus.listener is None
    assert startup_sources_initializing(hass) is False


def test_startup_grace_period_replaces_transient_source_errors_with_info():
    logical = [
        {
            "name": "Test Cover 1",
            "platform": "cover",
            "entity_id": "cover.sdm_rolluik_synthetic_device_1",
            "sources": [
                {
                    "id": "cover.rolluik_synthetic_device_1",
                    "exists": False,
                    "available": False,
                    "suspended": False,
                }
            ],
        }
    ]
    zigbee_summary = {
        "mqtt_available": True,
        "bridge_state": "online",
        "unsupported": [],
    }

    initializing = _issues(logical, zigbee_summary, sources_initializing=True)
    codes = [issue["code"] for issue in initializing]
    assert codes == ["sources_initializing"]
    assert initializing[0]["level"] == "info"
    assert initializing[0]["count"] == 1

    after_grace = _issues(logical, zigbee_summary, sources_initializing=False)
    codes = [issue["code"] for issue in after_grace]
    assert "source_missing" in codes
    assert "no_source" in codes


def test_startup_grace_remaining_reports_actual_deadline(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(startup_module.time, "monotonic", lambda: now[0])
    hass = SimpleNamespace(
        data={},
        is_running=False,
        bus=_FakeBus(),
    )
    async_initialize_startup_window(hass)
    hass.bus.listener(None)

    assert startup_grace_remaining_seconds(hass) == STARTUP_GRACE_PERIOD_SECONDS

    now[0] += 37.2
    assert startup_grace_remaining_seconds(hass) == STARTUP_GRACE_PERIOD_SECONDS - 37

    now[0] += STARTUP_GRACE_PERIOD_SECONDS
    assert startup_grace_remaining_seconds(hass) == 0


def test_startup_grace_remaining_is_full_until_home_assistant_starts():
    hass = SimpleNamespace(
        data={},
        is_running=False,
        bus=_FakeBus(),
    )
    async_initialize_startup_window(hass)

    assert startup_grace_remaining_seconds(hass) == STARTUP_GRACE_PERIOD_SECONDS


async def test_recovery_reconciliation_runs_once_across_sdm_reload():
    from custom_components.smart_device_manager.core.startup import (
        async_reconcile_recovery_once,
    )

    class _Storage:
        def __init__(self):
            self.calls = 0

        async def async_reconcile_startup_recovery(self):
            self.calls += 1
            return {"preparing_failed": 1, "recovery_required": 2}

    hass = SimpleNamespace(data={})
    storage = _Storage()

    first = await async_reconcile_recovery_once(hass, storage)
    second = await async_reconcile_recovery_once(hass, storage)

    assert first == {"preparing_failed": 1, "recovery_required": 2}
    assert second == {"preparing_failed": 0, "recovery_required": 0}
    assert storage.calls == 1


async def test_recovery_reconciliation_can_retry_after_storage_failure():
    from custom_components.smart_device_manager.core.startup import (
        async_reconcile_recovery_once,
    )

    class _Storage:
        def __init__(self):
            self.calls = 0

        async def async_reconcile_startup_recovery(self):
            self.calls += 1
            if self.calls == 1:
                raise OSError("simulated durable storage failure")
            return {"preparing_failed": 1, "recovery_required": 0}

    hass = SimpleNamespace(data={})
    storage = _Storage()

    try:
        await async_reconcile_recovery_once(hass, storage)
    except OSError:
        pass
    else:
        raise AssertionError("storage failure should propagate")

    result = await async_reconcile_recovery_once(hass, storage)
    assert result == {"preparing_failed": 1, "recovery_required": 0}
    assert storage.calls == 2

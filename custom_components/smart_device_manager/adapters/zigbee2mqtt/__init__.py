"""Zigbee2MQTT-adapter: leest apparaten via de bestaande MQTT-integratie van Home Assistant."""

from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import Callable
from datetime import datetime, timedelta
import json
import logging
from typing import Any

from homeassistant.components import mqtt
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.util import dt as dt_util

from .parser import parse_devices, parse_state
from .topics import build_device_topic, normalize_base_topic

_LOGGER = logging.getLogger(__name__)


class Zigbee2MqttAdapter:
    """Luistert (alleen lezen) naar de Zigbee2MQTT-bridge."""

    def __init__(
        self, hass: HomeAssistant, base_topic: str, on_update: Callable[[], None]
    ) -> None:
        self._hass = hass
        self.base_topic = normalize_base_topic(base_topic or "zigbee2mqtt")
        self._on_update = on_update
        self._unsubscribers: list[Callable[[], None]] = []
        self._device_subscriptions: dict[
            int, tuple[str, Callable[[Any], None], Callable[[], None] | None]
        ] = {}
        self._device_subscriptions_in_flight: set[int] = set()
        self._next_subscription_id = 0
        self._retry_unsub: Callable[[], None] | None = None
        self._stopped = False
        self._subscriptions_ready = False
        self._mqtt_connection_state: bool | None = None
        self._connection_unsub: Callable[[], None] | None = None
        self._start_lock = asyncio.Lock()
        self._device_retry_lock = asyncio.Lock()

        self.mqtt_available = False
        self.bridge_state: str | None = None
        self.version: str | None = None
        self.coordinator_type: str | None = None
        self.devices: dict[str, dict[str, Any]] = {}
        # Pas na de eerste geldige bridge/devices-lijst mogen ontbrekende
        # apparaten als werkelijk verdwenen worden beschouwd.
        self.devices_received = False
        # Na een onderbreking accepteren we pas weer gebeurtenissen nadat
        # een nieuwe, niet-retained bridge/devices-lijst is ontvangen.
        self.inventory_refresh_required = False
        self.availability: dict[str, str] = {}
        self.availability_last_changed: dict[str, datetime] = {}

    # ---------- levenscyclus ----------
    async def async_start(self) -> None:
        """Start zodra de MQTT-integratie beschikbaar is."""
        async with self._start_lock:
            if self._stopped or self._subscriptions_ready:
                return

            # Volg ook verbindingen die wegvallen nadat de adapter is gestart.
            # Home Assistant herstelt de geregistreerde MQTT-abonnementen zelf.
            if self._connection_unsub is None:
                try:
                    self._connection_unsub = mqtt.async_subscribe_connection_status(
                        self._hass, self._handle_mqtt_connection
                    )
                except Exception:
                    # Een fout in de HA-MQTT-statuslistener mag de volledige
                    # SDM-config-entry niet laten mislukken. De periodieke
                    # retry probeert ook deze registratie opnieuw.
                    _LOGGER.exception(
                        "MQTT-verbindingslistener voor Zigbee2MQTT kon niet "
                        "worden geregistreerd; SDM probeert dit opnieuw"
                    )
                    self._schedule_retry()
                    return

            try:
                mqtt_ready = await mqtt.async_wait_for_mqtt_client(self._hass)
            except Exception:
                # Ook een fout in de HA-MQTT-wachtfunctie mag de volledige
                # SDM-config-entry niet laten mislukken.
                _LOGGER.exception(
                    "Beschikbaarheid van MQTT voor Zigbee2MQTT kon niet "
                    "worden gecontroleerd; SDM probeert dit opnieuw"
                )
                self._schedule_retry()
                return

            if not mqtt_ready:
                if self._retry_unsub is None:
                    _LOGGER.warning(
                        "MQTT-integratie nog niet beschikbaar; "
                        "Zigbee2MQTT-adapter probeert dit automatisch opnieuw"
                    )
                self._schedule_retry()
                return

            try:
                await self._async_subscribe_all()
            except Exception:
                self._async_unsubscribe_all()
                _LOGGER.exception(
                    "MQTT-abonnementen voor Zigbee2MQTT konden niet worden "
                    "geregistreerd; SDM probeert dit automatisch opnieuw"
                )
                self._schedule_retry()
                return

            if self._stopped:
                self._async_unsubscribe_all()
                return

            # async_wait_for_mqtt_client bevestigt dat de HA-integratie
            # geladen is, niet dat de broker op dit moment verbonden is.
            # Synchroniseer daarom met de actuele clientstatus; bij testopstellingen
            # zonder echte MQTT-client blijft de callbackstatus leidend.
            try:
                connection_state = mqtt.is_connected(self._hass)
            except Exception:
                # De subscriptions zijn al actief. Een fout bij alleen het
                # opvragen van de status mag SDM niet laten crashen; de
                # connection listener blijft de status verder bijwerken.
                _LOGGER.exception(
                    "MQTT-verbindingsstatus voor Zigbee2MQTT kon niet "
                    "worden gelezen; statuslistener blijft actief"
                )
                connection_state = None

            self._subscriptions_ready = True
            if (
                connection_state is not None
                and connection_state != self._mqtt_connection_state
            ):
                # Verwerk ook een disconnect die tijdens het registreren van
                # de abonnementen plaatsvond, via dezelfde invalidatielogica.
                self._handle_mqtt_connection(connection_state)
            else:
                was_available = self.mqtt_available
                self.mqtt_available = self._mqtt_connection_state is not False
                if self.mqtt_available != was_available:
                    self._on_update()
            self._remove_retry()
            _LOGGER.debug(
                "Zigbee2MQTT-adapter gestart op basistopic %s", self.base_topic
            )

    @callback
    def _schedule_retry(self) -> None:
        """Controleer periodiek of MQTT later beschikbaar is gekomen."""
        if self._retry_unsub is not None or self._stopped:
            return

        self._retry_unsub = async_track_time_interval(
            self._hass,
            self._async_retry_start,
            timedelta(seconds=30),
        )

    @callback
    def _async_retry_start(self, _now: datetime) -> None:
        """Herstart de adapter of probeer openstaande apparaatabonnementen opnieuw."""
        if self._stopped:
            return
        if not self._subscriptions_ready:
            self._hass.async_create_task(self.async_start())
        elif self.mqtt_available:
            self._hass.async_create_task(self._async_retry_device_subscriptions())

    async def _async_retry_device_subscriptions(self) -> None:
        """Probeer mislukte apparaatabonnementen opnieuw te registreren."""
        async with self._device_retry_lock:
            if self._stopped or not self.mqtt_available:
                return

            for subscription_id, (name, handler, unsubscribe) in list(
                self._device_subscriptions.items()
            ):
                if self._stopped:
                    return

                # Een apparaat kan verwijderd zijn terwijl een eerdere
                # MQTT-herstelpoging nog bezig was.
                current = self._device_subscriptions.get(subscription_id)
                if (
                    current is None
                    or current[2] is not None
                    or subscription_id in self._device_subscriptions_in_flight
                ):
                    continue

                self._device_subscriptions_in_flight.add(subscription_id)
                try:
                    unsubscribe = await mqtt.async_subscribe(
                        self._hass, build_device_topic(self.base_topic, name), handler, 0
                    )
                except Exception:
                    _LOGGER.exception(
                        "MQTT-abonnement voor Zigbee2MQTT-apparaat %s is mislukt; "
                        "SDM probeert dit automatisch opnieuw",
                        name,
                    )
                    continue
                else:
                    current = self._device_subscriptions.get(subscription_id)
                    if (
                        self._stopped
                        or current is None
                        or current[2] is not None
                    ):
                        unsubscribe()
                        continue

                    self._device_subscriptions[subscription_id] = (
                        name,
                        handler,
                        unsubscribe,
                    )
                finally:
                    self._device_subscriptions_in_flight.discard(subscription_id)

            if any(
                unsubscribe is None
                and subscription_id not in self._device_subscriptions_in_flight
                for subscription_id, (_, _, unsubscribe)
                in self._device_subscriptions.items()
            ):
                # Ook een door de reconnect-callback gestarte herstelpoging
                # moet blijven proberen wanneer de broker nog instabiel is.
                self._schedule_retry()
            else:
                self._remove_retry()

    @callback
    def _remove_retry(self) -> None:
        if self._retry_unsub is not None:
            self._retry_unsub()
            self._retry_unsub = None

    async def _async_subscribe_all(self) -> None:
        """Registreer bridge- en reeds aangemelde apparaattopics."""
        base = self.base_topic
        topics = {
            f"{base}/bridge/state": self._handle_bridge_state,
            f"{base}/bridge/info": self._handle_bridge_info,
            f"{base}/bridge/devices": self._handle_bridge_devices,
            f"{base}/+/availability": self._handle_availability,
        }
        for topic, handler in topics.items():
            if self._stopped:
                return
            unsubscribe = await mqtt.async_subscribe(self._hass, topic, handler, 0)
            if self._stopped:
                unsubscribe()
                return
            self._unsubscribers.append(unsubscribe)

        # Verwerk alle apparaten die tijdens het opstarten zijn aangemeld.
        # Een nieuwe aanmelding kan binnenkomen terwijl een MQTT-subscribe await.
        while True:
            pending_subscriptions = [
                (subscription_id, name, handler)
                for subscription_id, (name, handler, unsubscribe) in
                self._device_subscriptions.items()
                if unsubscribe is None
            ]
            if not pending_subscriptions or self._stopped:
                return

            for subscription_id, name, handler in pending_subscriptions:
                if self._stopped:
                    return
                current = self._device_subscriptions.get(subscription_id)
                if current is None or current[2] is not None:
                    continue

                unsubscribe = await mqtt.async_subscribe(
                    self._hass, build_device_topic(base, name), handler, 0
                )
                if self._stopped or subscription_id not in self._device_subscriptions:
                    unsubscribe()
                    continue
                self._device_subscriptions[subscription_id] = (
                    name,
                    handler,
                    unsubscribe,
                )

    async def async_subscribe_device(
        self, friendly_name: str, handler: Callable[[Any], None]
    ) -> Callable[[], None]:
        """Registreer een knop, ook als MQTT nog niet beschikbaar is."""
        if self._stopped:
            return lambda: None

        try:
            topic = build_device_topic(self.base_topic, friendly_name)
        except ValueError:
            _LOGGER.warning(
                "Knopabonnement geweigerd voor ongeldige Zigbee2MQTT-apparaatnaam"
            )
            return lambda: None

        self._next_subscription_id += 1
        subscription_id = self._next_subscription_id
        self._device_subscriptions[subscription_id] = (
            friendly_name,
            handler,
            None,
        )

        if self.mqtt_available and not self._stopped:
            self._device_subscriptions_in_flight.add(subscription_id)
            try:
                unsubscribe = await mqtt.async_subscribe(
                    self._hass, topic, handler, 0
                )
            except Exception:
                _LOGGER.exception(
                    "MQTT-abonnement voor Zigbee2MQTT-apparaat %s is mislukt; "
                    "SDM probeert dit automatisch opnieuw",
                    friendly_name,
                )
                self._schedule_retry()
            else:
                if self._stopped or subscription_id not in self._device_subscriptions:
                    unsubscribe()
                    self._device_subscriptions.pop(subscription_id, None)
                    return lambda: None

                self._device_subscriptions[subscription_id] = (
                    friendly_name,
                    handler,
                    unsubscribe,
                )
            finally:
                self._device_subscriptions_in_flight.discard(subscription_id)

        @callback
        def _unsubscribe_device() -> None:
            subscription = self._device_subscriptions.pop(subscription_id, None)
            if subscription is not None and subscription[2] is not None:
                subscription[2]()

        return _unsubscribe_device

    @callback
    def _async_unsubscribe_all(self) -> None:
        """Maak alle actieve MQTT-abonnementen ongedaan."""
        if self._connection_unsub is not None:
            self._connection_unsub()
            self._connection_unsub = None

        for unsubscribe in self._unsubscribers:
            unsubscribe()
        self._unsubscribers.clear()

        for subscription_id, (name, handler, unsubscribe) in list(
            self._device_subscriptions.items()
        ):
            if unsubscribe is not None:
                unsubscribe()
            self._device_subscriptions[subscription_id] = (name, handler, None)

        self._subscriptions_ready = False
        self.mqtt_available = False

    @callback
    def _handle_mqtt_connection(self, connected: bool) -> None:
        """Werk de verbindingsstatus bij zonder abonnementen dubbel te registreren."""
        if self._stopped:
            return

        was_connected = self._mqtt_connection_state is True
        self._mqtt_connection_state = connected
        available = connected and self._subscriptions_ready
        state_changed = self.mqtt_available != available

        if not connected:
            # Na een echte verbinding die wegvalt moet altijd opnieuw worden
            # gesynchroniseerd, ook als de eerste apparatenlijst nog ontbrak.
            if was_connected or self.devices_received:
                state_changed = True
                self.inventory_refresh_required = True
            self.devices_received = False
            # Statussen die tijdens de brokerstoring niet bijgewerkt konden
            # worden, mogen na herstel niet als actuele apparaatstatus gelden.
            if self.bridge_state is not None or self.availability:
                self.bridge_state = None
                self.availability.clear()
                self.availability_last_changed.clear()
                state_changed = True

        if self.mqtt_available != available:
            self.mqtt_available = available
        if state_changed:
            self._on_update()

        # Knoppen die tijdens een MQTT-storing zijn toegevoegd, hebben nog
        # geen abonnement. Activeer die zodra de verbinding terugkomt.
        if connected and not self._subscriptions_ready:
            # MQTT kan pas na SDM beschikbaar worden. Start dan meteen in
            # plaats van te wachten op de periodieke controle van 30 seconden.
            self._hass.async_create_task(self.async_start())
        elif connected and self._device_subscriptions:
            self._hass.async_create_task(self._async_retry_device_subscriptions())

    @callback
    def async_stop(self) -> None:
        """Stop alle abonnementen en wachtende listeners."""
        self._stopped = True
        self._remove_retry()
        self._async_unsubscribe_all()
        self._device_subscriptions.clear()

    # ---------- berichten ----------
    @staticmethod
    def _json(payload: Any) -> Any:
        try:
            return json.loads(payload)
        except (TypeError, ValueError):
            return payload

    @callback
    def _handle_bridge_state(self, msg: Any) -> None:
        # Laat geen vertraagde brokerberichten een offline inventaris bijwerken.
        if self._mqtt_connection_state is False:
            return
        state = parse_state(self._json(msg.payload))
        if state == self.bridge_state:
            return
        self.bridge_state = state
        if state == "offline":
            # Na bridge-uitval is een verse apparatenlijst vereist, ook wanneer
            # de eerste inventaris vóór de storing nog niet was aangekomen.
            self.inventory_refresh_required = True
            self.devices_received = False
            self.availability.clear()
            self.availability_last_changed.clear()
        self._on_update()

    @callback
    def _handle_bridge_info(self, msg: Any) -> None:
        # Laat geen vertraagde brokerberichten een offline inventaris bijwerken.
        if self._mqtt_connection_state is False:
            return
        data = self._json(msg.payload)
        if isinstance(data, dict):
            version = data.get("version")
            changed = self.version != version
            self.version = version
            coordinator = data.get("coordinator")
            if isinstance(coordinator, dict):
                coordinator_type = coordinator.get("type")
                changed = changed or self.coordinator_type != coordinator_type
                self.coordinator_type = coordinator_type
            if changed:
                self._on_update()

    @callback
    def _handle_bridge_devices(self, msg: Any) -> None:
        # Laat geen vertraagde brokerberichten een offline inventaris bijwerken.
        if self._mqtt_connection_state is False:
            return
        # Zigbee2MQTT publiceert bridge/devices als retained snapshot. Na een
        # MQTT-clientreconnect kan dit de enige actuele inventaris zijn zolang
        # de bridge zelf online bleef. Een expliciete bridge-offline status
        # blijft wel doorslaggevend: die inventaris mag nooit worden hergebruikt.
        if self.bridge_state == "offline":
            return

        data = self._json(msg.payload)
        if isinstance(data, list):
            devices = parse_devices(data)
            changed = (
                devices != self.devices
                or not self.devices_received
                or self.inventory_refresh_required
            )
            self.devices = devices
            self.devices_received = True
            self.inventory_refresh_required = False
            if changed:
                self._on_update()

    @callback
    def _handle_availability(self, msg: Any) -> None:
        # Laat geen vertraagde brokerberichten een offline inventaris bijwerken.
        if self._mqtt_connection_state is False:
            return
        # Topic: <base>/<friendly_name>/availability
        name = msg.topic[len(self.base_topic) + 1 : -len("/availability")]
        if name == "bridge":
            return
        state = parse_state(self._json(msg.payload))
        if state and self.availability.get(name) != state:
            self.availability_last_changed[name] = dt_util.utcnow()
            self.availability[name] = state
            self._on_update()

    # ---------- uitlezen ----------
    @property
    def real_devices(self) -> list[dict[str, Any]]:
        """Alle apparaten behalve de coördinator zelf."""
        return [d for d in self.devices.values() if d["type"] != "Coordinator"]

    @property
    def inventory_current(self) -> bool:
        """Of de apparatenlijst bij de huidige broker- en bridgestatus hoort."""
        return (
            self.devices_received
            and not self.inventory_refresh_required
            and self.mqtt_available
            and self.bridge_state != "offline"
        )

    def summary(self) -> dict[str, Any]:
        """Beknopt overzicht voor sensoren en diagnostiek."""
        devices = self.real_devices
        capability_counts: Counter[str] = Counter()
        for device in devices:
            capability_counts.update(device["capabilities"])
        offline = sorted(
            name for name, state in self.availability.items() if state == "offline"
        )
        inventory_received = self.inventory_current
        return {
            "mqtt_available": self.mqtt_available,
            "inventory_received": inventory_received,
            "base_topic": self.base_topic,
            "bridge_state": self.bridge_state,
            "version": self.version,
            "coordinator_type": self.coordinator_type,
            "device_count": len(devices) if inventory_received else None,
            "per_type": dict(Counter(d["type"] for d in devices)) if inventory_received else {},
            "per_kind": dict(Counter(d["kind"] for d in devices).most_common()) if inventory_received else {},
            "per_capability": dict(capability_counts.most_common()) if inventory_received else {},
            "unsupported": sorted(
                d["friendly_name"] for d in devices if not d["supported"]
            ) if inventory_received else [],
            "offline": offline if inventory_received else [],
        }

    def devices_overview(self) -> list[dict[str, Any]]:
        """Lijst van actuele apparaten; verberg verouderde data na disconnect."""
        if not self.inventory_current:
            return []
        result = []
        for device in sorted(self.real_devices, key=lambda d: str(d["friendly_name"])):
            entry = dict(device)
            entry["availability"] = self.availability.get(device["friendly_name"])
            result.append(entry)
        return result

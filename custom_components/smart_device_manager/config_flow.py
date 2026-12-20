"""Configuratiestroom: toevoegen en logische apparaten beheren."""

from __future__ import annotations

import logging
from types import MappingProxyType
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentry,
    ConfigSubentryFlow,
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.const import CONF_NAME
from homeassistant.core import callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.selector import (
    EntitySelector,
    EntitySelectorConfig,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
)

from .adapters.home_assistant.capabilities import (
    build_device_capability_snapshot_for_device,
)
from .adapters.zigbee2mqtt.topics import (
    MQTTTopicValidationError,
    build_device_topic,
    normalize_base_topic,
)
from .const import (
    CONF_BASE_TOPIC,
    CONF_CAPABILITY_REMOVED,
    CONF_CREATE_ENERGY_HISTORY,
    CONF_ENERGY_HISTORY_SOURCES,
    CONF_EVENT_MAP,
    CONF_EVENT_TYPES,
    CONF_HIDE_SOURCE_ENTITY,
    CONF_LOGICAL_DEVICE_ORIGIN_ID,
    CONF_LOGICAL_DEVICE_PARENT_ID,
    CONF_LOGICAL_TYPE,
    CONF_PARTIAL_MIGRATION_DEVICE,
    CONF_SOURCE_FALLBACK,
    CONF_SOURCE_PRIMARY,
    CONF_SOURCE_SIGNATURE,
    DEFAULT_BASE_TOPIC,
    DOMAIN,
    LOGICAL_TYPES,
    NAME,
    SUBENTRY_LOGICAL_DEVICE,
)
from .core.events import event_types_for, parse_event_map
from .core.replacement_detection import _source_signature
from .core.source_visibility import sync_source_entity_visibility

_LOGGER = logging.getLogger(__name__)


def _validate_base_topic(value: str | None) -> str:
    """Validate and normalize the MQTT topic root entered by the user."""
    return normalize_base_topic(value)


def _linked_physical_device_ids(entity_registry, entry) -> set[str]:
    """Return physical devices with at least one source already linked to SDM."""
    linked_device_ids: set[str] = set()
    for subentry in entry.subentries.values():
        if subentry.subentry_type != SUBENTRY_LOGICAL_DEVICE:
            continue
        for source in (
            subentry.data.get(CONF_SOURCE_PRIMARY),
            subentry.data.get(CONF_SOURCE_FALLBACK),
        ):
            if not source:
                continue
            entity = entity_registry.async_get(source)
            if entity is not None and entity.device_id:
                linked_device_ids.add(entity.device_id)
    return linked_device_ids


class SmartDeviceManagerConfigFlow(ConfigFlow, domain=DOMAIN):
    """Eenvoudige bevestigingsstap."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return SmartDeviceManagerOptionsFlow()

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        return {SUBENTRY_LOGICAL_DEVICE: LogicalDeviceSubentryFlow}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(title=NAME, data={})
        return self.async_show_form(step_id="user")


class SmartDeviceManagerOptionsFlow(OptionsFlow):
    """Instellingen: MQTT-basistopic van Zigbee2MQTT."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        current = self.config_entry.options.get(CONF_BASE_TOPIC, DEFAULT_BASE_TOPIC)
        if user_input is not None:
            try:
                normalized_topic = _validate_base_topic(user_input.get(CONF_BASE_TOPIC))
            except MQTTTopicValidationError as err:
                errors["base"] = err.translation_key
            else:
                return self.async_create_entry(
                    data={**user_input, CONF_BASE_TOPIC: normalized_topic}
                )
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {vol.Required(CONF_BASE_TOPIC, default=current): str}
            ),
            errors=errors,
        )


def _same_physical_device(
    hass,
    primary: str | None,
    fallback: str | None,
    button_devices: dict[str, dict[str, Any]] | None = None,
) -> bool:
    """Return True only when Home Assistant can identify both sources as one device."""
    if not primary or not fallback:
        return False

    if button_devices is not None:
        primary_device_id = button_devices.get(primary, {}).get("ieee_address")
        fallback_device_id = button_devices.get(fallback, {}).get("ieee_address")
    else:
        registry = er.async_get(hass)
        primary_entry = registry.async_get(primary)
        fallback_entry = registry.async_get(fallback)
        primary_device_id = primary_entry.device_id if primary_entry else None
        fallback_device_id = fallback_entry.device_id if fallback_entry else None

    # Missing registry identity is not proof that two entities share a device.
    return bool(primary_device_id and fallback_device_id and primary_device_id == fallback_device_id)


def _is_preservable_energy_source(hass, entity_id: str | None) -> bool:
    """Only offer preservation for cumulative energy meters with supported units."""
    if not entity_id:
        return False
    state = hass.states.get(entity_id)
    return bool(
        state is not None
        and state.attributes.get("device_class") == "energy"
        and state.attributes.get("state_class") in ("total", "total_increasing")
        and state.attributes.get("unit_of_measurement") in ("Wh", "kWh", "MWh")
    )


class _EnergyHistorySelectSelector(SelectSelector):
    """Accept scalar values from older or inconsistent HA form frontends.

    The selector remains a multi-select in the frontend. Normalizing a single
    selected entity to a one-item list keeps the config flow contract stable.
    """

    def __call__(self, value: Any) -> list[str]:
        if isinstance(value, str):
            value = [value]
        return super().__call__(value)


def _source_schema(
    type_key: str,
    include_name: bool,
    button_options: list[SelectOptionDict] | None = None,
    offer_energy_history: bool = True,
) -> vol.Schema:
    """Formulier voor de bronnen van een logisch apparaat."""
    info = LOGICAL_TYPES[type_key]
    if type_key == "button":
        select = SelectSelector(
            SelectSelectorConfig(
                options=button_options or [], mode=SelectSelectorMode.DROPDOWN
            )
        )
        button_fields: dict[Any, Any] = {}
        if include_name:
            button_fields[vol.Required(CONF_NAME)] = str
        button_fields[vol.Required(CONF_SOURCE_PRIMARY)] = select
        button_fields[vol.Optional(CONF_EVENT_MAP)] = TextSelector(
            TextSelectorConfig(multiline=True)
        )
        return vol.Schema(button_fields)
    config_kwargs: dict[str, Any] = {"domain": info["domains"]}
    if info["device_class"]:
        config_kwargs["device_class"] = info["device_class"]
    fields: dict[Any, Any] = {}
    if include_name:
        fields[vol.Required(CONF_NAME)] = str
    fields[vol.Required(CONF_SOURCE_PRIMARY)] = EntitySelector(
        EntitySelectorConfig(**config_kwargs)
    )
    if info["fallback"]:
        fields[vol.Optional(CONF_SOURCE_FALLBACK)] = EntitySelector(
            EntitySelectorConfig(**config_kwargs)
        )
    if type_key == "energy" and offer_energy_history:
        fields[vol.Optional(CONF_CREATE_ENERGY_HISTORY, default=False)] = bool
    return vol.Schema(fields)


class LogicalDeviceSubentryFlow(ConfigSubentryFlow):
    """Logisch apparaat toevoegen of de koppeling wijzigen."""

    _base: dict[str, Any] | None = None
    _device_id: str | None = None
    _device_name: str | None = None
    _device_snapshot: dict[str, Any] | None = None
    _device_parent_id: str | None = None
    _device_parent_name: str | None = None
    _button_device_ieee: str | None = None

    def _button_devices(self) -> list[dict[str, Any]]:
        """Zigbee-apparaten met acties (knoppen), uit de Zigbee2MQTT-adapter."""
        runtime = getattr(self._get_entry(), "runtime_data", None)
        if runtime is None or not runtime.zigbee.inventory_current:
            # Een gecachte apparatenlijst mag tijdens een storing niet als
            # geldige bronkeuze voor nieuwe of gewijzigde knoppen dienen.
            return []
        devices = []
        for device in runtime.zigbee.real_devices:
            if not device.get("actions"):
                continue
            try:
                build_device_topic(
                    runtime.zigbee.base_topic, device.get("friendly_name")
                )
            except ValueError:
                # Een ongeldige topicnaam mag niet als knopbron aangeboden worden.
                continue
            devices.append(device)
        return devices

    def _button_options(self) -> list[SelectOptionDict]:
        return [
            SelectOptionDict(
                value=d["friendly_name"],
                label=f"{d['friendly_name']} ({', '.join(d['actions'])})",
            )
            for d in sorted(self._button_devices(), key=lambda d: d["friendly_name"])
        ]

    def _logical_parent_options(self) -> list[SelectOptionDict]:
        """Offer existing logical devices as explicit parents for extra capabilities."""
        groups: dict[str, list[Any]] = {}
        entry = self._get_entry()
        for subentry_id, subentry in entry.subentries.items():
            if subentry.subentry_type != SUBENTRY_LOGICAL_DEVICE:
                continue
            parent_id = subentry.data.get(CONF_LOGICAL_DEVICE_PARENT_ID) or subentry_id
            groups.setdefault(parent_id, [])
            if not subentry.data.get(CONF_CAPABILITY_REMOVED):
                groups[parent_id].append(subentry)
        options = []
        for parent_id, members in groups.items():
            parent = entry.subentries.get(parent_id) or members[0]
            name = parent.data.get("name", parent.title)
            label = f"{name} ({len(members)} functies)" if len(members) > 1 else name
            options.append(SelectOptionDict(value=parent_id, label=label))
        return sorted(options, key=lambda option: option["label"].casefold())

    def _validate_button(
        self,
        user_input: dict[str, Any],
        existing_event_types: list[str] | None = None,
    ) -> dict[str, str]:
        errors: dict[str, str] = {}
        devices = {d["friendly_name"]: d for d in self._button_devices()}
        primary = user_input.get(CONF_SOURCE_PRIMARY)
        mapping, valid = parse_event_map(user_input.get(CONF_EVENT_MAP))
        if not valid:
            errors[CONF_EVENT_MAP] = "bad_event_map"
            return errors
        device = devices.get(primary)
        known = set(device.get("actions", [])) if device else set()
        if any(source not in known for source in mapping):
            errors[CONF_EVENT_MAP] = "unknown_action"
        if existing_event_types is not None and any(
            target not in existing_event_types for target in mapping.values()
        ):
            errors[CONF_EVENT_MAP] = "unknown_action"
        return errors

    def _with_source_signature(self, data: dict[str, Any]) -> dict[str, Any]:
        """Persist source identity metadata so later replacements remain matchable."""
        if data.get(CONF_LOGICAL_TYPE) == "button":
            source_id = data.get(CONF_SOURCE_PRIMARY)
            device = next(
                (item for item in self._button_devices()
                 if item.get("friendly_name") == source_id),
                None,
            )
            ieee_address = device.get("ieee_address") if device else None
            if not isinstance(ieee_address, str) or not ieee_address:
                return data
            signature = {
                "zigbee_ieee_address": ieee_address,
                "manufacturer": device.get("vendor"),
                "model": device.get("model"),
            }
            return {**data, CONF_SOURCE_SIGNATURE: signature}
        source_id = data.get(CONF_SOURCE_PRIMARY)
        if not isinstance(source_id, str):
            return data
        signature = _source_signature(self.hass, source_id)
        if not signature:
            return data
        if isinstance(signature.get("device"), tuple):
            signature["device"] = list(signature["device"])
        return {**data, CONF_SOURCE_SIGNATURE: signature}

    def _with_event_types(
        self,
        data: dict[str, Any],
        existing_event_types: list[str] | None = None,
    ) -> dict[str, Any]:
        """Behoud bij bronvervanging de bestaande logische eventcontracten."""
        if existing_event_types is not None:
            return {
                **data,
                CONF_EVENT_TYPES: list(dict.fromkeys(
                    value for value in existing_event_types
                    if isinstance(value, str) and value
                )),
            }
        devices = {d["friendly_name"]: d for d in self._button_devices()}
        mapping, _ = parse_event_map(data.get(CONF_EVENT_MAP))
        device = devices.get(data.get(CONF_SOURCE_PRIMARY))
        actions = [device.get("actions", [])] if device else []
        return {**data, CONF_EVENT_TYPES: event_types_for(actions, mapping)}

    def _validate(
        self,
        type_key: str,
        user_input: dict[str, Any],
        existing_event_types: list[str] | None = None,
    ) -> dict[str, str]:
        if type_key == "button":
            return self._validate_button(user_input, existing_event_types)
        errors: dict[str, str] = {}
        primary = user_input.get(CONF_SOURCE_PRIMARY)
        if primary:
            registered = er.async_get(self.hass).async_get(primary)
            if registered is not None and registered.platform == DOMAIN:
                errors[CONF_SOURCE_PRIMARY] = "own_entity"
        return errors

    @staticmethod
    def _clean(user_input: dict[str, Any]) -> dict[str, Any]:
        return {key: value for key, value in user_input.items() if value}

    def _device_options(self) -> list[SelectOptionDict]:
        """List physical HA devices that expose at least one supported entity."""
        device_registry = dr.async_get(self.hass)
        entity_registry = er.async_get(self.hass)
        entry = self._get_entry()
        linked_device_ids = _linked_physical_device_ids(entity_registry, entry)
        supported_by_device: dict[str, int] = {}
        for item in entity_registry.entities.values():
            if (
                item.device_id is None
                or item.platform == DOMAIN
                or item.disabled_by is not None
                or item.entity_category is not None
            ):
                continue
            if self._logical_type_for_entity(
                item.domain,
                item.device_class or getattr(item, "original_device_class", None),
            ):
                supported_by_device[item.device_id] = (
                    supported_by_device.get(item.device_id, 0) + 1
                )

        options: list[SelectOptionDict] = []
        for device in device_registry.devices:
            # Adding a physical device is an all-capabilities operation. Once
            # any source has been linked (including a separate-source child),
            # the remaining capabilities must not be offered as a new device.
            if device.id in linked_device_ids:
                continue
            count = supported_by_device.get(device.id, 0)
            if not count:
                continue
            name = device.name_by_user or device.name or (
                "Unknown device"
                if self.hass.config.language.startswith("en")
                else "Onbekend apparaat"
            )
            details = " ".join(
                part for part in (device.manufacturer, device.model) if part
            )
            suffix = "entities" if self.hass.config.language.startswith("en") else "entiteiten"
            label = (
                f"{name} · {details} ({count} {suffix})"
                if details
                else f"{name} ({count} {suffix})"
            )
            options.append(SelectOptionDict(value=device.id, label=label))
        # Zigbee2MQTT-knoppen hebben geen gewone HA-entiteiten, maar horen
        # wel thuis in de automatische selectie van fysieke apparaten.
        linked_button_ieees: set[str] = set()
        current_buttons = {
            item.get("friendly_name"): item for item in self._button_devices()
        }
        for subentry in entry.subentries.values():
            if subentry.data.get(CONF_LOGICAL_TYPE) != "button":
                continue
            signature = subentry.data.get(CONF_SOURCE_SIGNATURE) or {}
            ieee = signature.get("zigbee_ieee_address")
            if isinstance(ieee, str) and ieee:
                linked_button_ieees.add(ieee)
            else:
                current = current_buttons.get(subentry.data.get(CONF_SOURCE_PRIMARY))
                if current and isinstance(current.get("ieee_address"), str):
                    linked_button_ieees.add(current["ieee_address"])

        for button in current_buttons.values():
            ieee = button.get("ieee_address")
            name = button.get("friendly_name")
            if (
                not isinstance(ieee, str) or not ieee
                or not isinstance(name, str) or not name
                or ieee in linked_button_ieees
            ):
                continue
            details = " · ".join(
                part for part in (button.get("vendor"), button.get("model")) if part
            )
            suffix = "knop" if not self.hass.config.language.startswith("en") else "button"
            label = f"{name} · {details} ({suffix})" if details else f"{name} ({suffix})"
            options.append(SelectOptionDict(value=f"zigbee_button:{ieee}", label=label))
        return sorted(options, key=lambda option: option["label"].casefold())

    @staticmethod
    def _logical_type_for_entity(domain: str, device_class: str | None) -> str | None:
        """Map one supported HA entity to the closest SDM logical capability."""
        direct = {
            "light": "light",
            "switch": "switch",
            "cover": "cover",
            "climate": "climate",
            "fan": "fan",
            "lock": "lock",
            "binary_sensor": "binary_sensor",
        }
        if domain in direct:
            return direct[domain]
        if domain == "sensor":
            if device_class in {"temperature", "humidity", "power", "energy"}:
                return device_class
            return "sensor"
        return None

    def _create_device_subentries(
        self,
        device_id: str,
        device_name: str,
        snapshot: dict[str, Any],
        preserve_energy_sources: set[str] | None = None,
    ) -> dict[str, ConfigSubentry]:
        """Build one parent and all discovered capability subentries in memory."""
        discovered: list[tuple[dict[str, Any], str]] = []
        for entity in snapshot["entities"]:
            type_key = self._logical_type_for_entity(
                entity["domain"], entity.get("device_class")
            )
            if type_key is not None:
                discovered.append((entity, type_key))

        if not discovered:
            return {}

        # A useful primary capability becomes the stable parent anchor.
        priority = {
            "light": 0, "switch": 1, "cover": 2, "climate": 3,
            "fan": 4, "lock": 5, "binary_sensor": 6,
            "temperature": 7, "humidity": 8, "power": 9,
            "energy": 10, "sensor": 11,
        }
        discovered.sort(
            key=lambda item: (
                priority.get(item[1], 99),
                item[0]["entity_id"],
            )
        )

        suffixes: dict[str, int] = {}
        records: list[tuple[dict[str, Any], str, str]] = []
        for entity, type_key in discovered:
            entity_name = str(entity.get("name") or entity["entity_id"])
            suffix = entity_name
            if suffix.casefold().startswith(device_name.casefold()):
                suffix = suffix[len(device_name):].strip(" -_")
            if not suffix:
                suffix = LOGICAL_TYPES[type_key]["label"]
            key = suffix.casefold()
            suffixes[key] = suffixes.get(key, 0) + 1
            if suffixes[key] > 1:
                suffix = f"{suffix} {suffixes[key]}"
            records.append((entity, type_key, suffix))

        root_entity, root_type, _root_suffix = records[0]
        root_data = self._with_source_signature(
            {
                CONF_NAME: device_name,
                CONF_LOGICAL_TYPE: root_type,
                CONF_SOURCE_PRIMARY: root_entity["entity_id"],
            }
        )
        if root_type == "energy" and root_entity["entity_id"] in (preserve_energy_sources or set()):
            root_data[CONF_CREATE_ENERGY_HISTORY] = True
        root = ConfigSubentry(
            data=MappingProxyType(root_data),
            subentry_type=SUBENTRY_LOGICAL_DEVICE,
            title=device_name,
            unique_id=f"ha_device:{device_id}",
        )
        result = {root.subentry_id: root}

        for entity, type_key, suffix in records[1:]:
            name = f"{device_name} {suffix}"
            data = self._with_source_signature(
                {
                    CONF_NAME: name,
                    CONF_LOGICAL_TYPE: type_key,
                    CONF_SOURCE_PRIMARY: entity["entity_id"],
                    CONF_LOGICAL_DEVICE_PARENT_ID: root.subentry_id,
                }
            )
            if type_key == "energy" and entity["entity_id"] in (preserve_energy_sources or set()):
                data[CONF_CREATE_ENERGY_HISTORY] = True
            subentry = ConfigSubentry(
                data=MappingProxyType(data),
                subentry_type=SUBENTRY_LOGICAL_DEVICE,
                title=name,
                unique_id=None,
            )
            result[subentry.subentry_id] = subentry
        return result

    # ----- nieuw apparaat: kies automatisch of handmatig -----
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        if user_input is not None:
            if user_input.get("creation_mode") == "manual":
                return await self.async_step_manual()
            return await self.async_step_device()
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required("creation_mode", default="device"): SelectSelector(
                        SelectSelectorConfig(
                            options=[
                                SelectOptionDict(
                                    value="device",
                                    label=(
                                        "Automatic: select physical device"
                                        if self.hass.config.language.startswith("en")
                                        else "Automatisch: fysiek apparaat selecteren"
                                    ),
                                ),
                                SelectOptionDict(
                                    value="manual",
                                    label=(
                                        "Manual: add one capability"
                                        if self.hass.config.language.startswith("en")
                                        else "Handmatig: één functie toevoegen"
                                    ),
                                ),
                            ],
                            mode=SelectSelectorMode.DROPDOWN,
                        )
                    )
                }
            ),
        )

    # ----- handmatige methode blijft beschikbaar -----
    async def async_step_manual(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        if user_input is not None:
            selected_parent = user_input.get(CONF_LOGICAL_DEVICE_PARENT_ID)
            valid_parents = {option["value"] for option in self._logical_parent_options()}
            if selected_parent and selected_parent not in valid_parents:
                return self.async_abort(reason="invalid_parent")
            self._base = user_input
            return await self.async_step_sources()
        fields: dict[Any, Any] = {
            vol.Required(CONF_NAME): str,
            vol.Required(CONF_LOGICAL_TYPE, default="switch"): SelectSelector(
                SelectSelectorConfig(
                    options=[
                        SelectOptionDict(value=key, label=info["label"])
                        for key, info in LOGICAL_TYPES.items()
                    ],
                    mode=SelectSelectorMode.DROPDOWN,
                )
            ),
        }
        parent_options = self._logical_parent_options()
        if parent_options:
            fields[vol.Optional(CONF_LOGICAL_DEVICE_PARENT_ID)] = SelectSelector(
                SelectSelectorConfig(options=parent_options, mode=SelectSelectorMode.DROPDOWN)
            )
        return self.async_show_form(
            step_id="manual",
            data_schema=vol.Schema(fields),
        )

    # ----- automatisch: fysiek apparaat selecteren -----
    async def async_step_device(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        options = self._device_options()
        if not options:
            return self.async_abort(reason="no_compatible_devices")
        if user_input is not None:
            device_id = user_input.get("device_id")
            valid_ids = {option["value"] for option in options}
            if device_id not in valid_ids:
                return self.async_abort(reason="invalid_device")
            if isinstance(device_id, str) and device_id.startswith("zigbee_button:"):
                self._button_device_ieee = device_id.removeprefix("zigbee_button:")
                button = next(
                    (item for item in self._button_devices()
                     if item.get("ieee_address") == self._button_device_ieee),
                    None,
                )
                if button is None:
                    return self.async_abort(reason="device_inventory_incomplete")
                self._device_name = str(button["friendly_name"])
                return await self.async_step_device_confirm()
            snapshot = build_device_capability_snapshot_for_device(self.hass, device_id)
            if snapshot["status"] != "available" or snapshot["complete"] is not True:
                return self.async_abort(reason="device_inventory_incomplete")
            if not snapshot["entities"]:
                return self.async_abort(reason="no_supported_capabilities")
            self._device_id = device_id
            self._device_snapshot = snapshot
            device = dr.async_get(self.hass).async_get(device_id)
            self._device_name = (
                device.name_by_user or device.name or "Nieuw apparaat"
            )
            return await self.async_step_device_confirm()
        return self.async_show_form(
            step_id="device",
            data_schema=vol.Schema(
                {
                    vol.Required("device_id"): SelectSelector(
                        SelectSelectorConfig(
                            options=options,
                            mode=SelectSelectorMode.DROPDOWN,
                        )
                    )
                }
            ),
        )

    # ----- automatisch: controleer de ontdekte functies en maak ze samen aan -----
    async def async_step_device_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        if self._button_device_ieee:
            button = next(
                (item for item in self._button_devices()
                 if item.get("ieee_address") == self._button_device_ieee),
                None,
            )
            if button is None:
                return self.async_abort(reason="device_inventory_incomplete")
            entry = self._get_entry()
            for subentry in entry.subentries.values():
                if subentry.data.get(CONF_LOGICAL_TYPE) != "button":
                    continue
                signature = subentry.data.get(CONF_SOURCE_SIGNATURE) or {}
                existing_ieee = signature.get("zigbee_ieee_address")
                if existing_ieee == self._button_device_ieee or (
                    not existing_ieee
                    and subentry.data.get(CONF_SOURCE_PRIMARY) == button.get("friendly_name")
                ):
                    return self.async_abort(reason="device_sources_already_linked")
            if user_input is not None:
                name = str(user_input.get(CONF_NAME) or "").strip()
                if not name:
                    return self.async_show_form(
                        step_id="device_confirm",
                        data_schema=vol.Schema({vol.Required(CONF_NAME): str}),
                        errors={CONF_NAME: "required"},
                        description_placeholders={
                            "device_name": self._device_name,
                            "capability_list": ", ".join(button.get("actions", [])),
                        },
                    )
                data = self._with_source_signature({
                    CONF_NAME: name,
                    CONF_LOGICAL_TYPE: "button",
                    CONF_SOURCE_PRIMARY: button["friendly_name"],
                })
                data = self._with_event_types(data)
                if not data.get(CONF_EVENT_TYPES):
                    return self.async_abort(reason="no_supported_capabilities")
                self.hass.bus.async_fire("sdm_config_updated")
                return self.async_create_entry(title=name, data=data)
            return self.async_show_form(
                step_id="device_confirm",
                data_schema=vol.Schema({
                    vol.Required(CONF_NAME, default=self._device_name): str
                }),
                description_placeholders={
                    "device_name": self._device_name,
                    "capability_list": ", ".join(button.get("actions", [])),
                },
            )

        if not self._device_id or not self._device_name:
            return self.async_abort(reason="step_data_missing")

        snapshot = build_device_capability_snapshot_for_device(
            self.hass, self._device_id
        )
        if snapshot["status"] != "available" or snapshot["complete"] is not True:
            return self.async_abort(reason="device_inventory_incomplete")
        if self._device_snapshot is None or snapshot != self._device_snapshot:
            return self.async_abort(reason="device_inventory_changed")

        capabilities = [
            (entity, self._logical_type_for_entity(
                entity["domain"], entity.get("device_class")
            ))
            for entity in snapshot["entities"]
        ]
        capabilities = [
            (entity, type_key)
            for entity, type_key in capabilities
            if type_key is not None
        ]
        if not capabilities:
            return self.async_abort(reason="no_supported_capabilities")

        entry = self._get_entry()
        source_parents: dict[str, set[str]] = {}
        partial_child_by_origin: dict[str, str] = {}
        for subentry_id, subentry in entry.subentries.items():
            parent_id = (
                subentry.data.get(CONF_LOGICAL_DEVICE_PARENT_ID) or subentry_id
            )
            parent = entry.subentries.get(parent_id) or subentry
            origin_parent_id = (
                parent.data.get(CONF_LOGICAL_DEVICE_ORIGIN_ID)
                if parent.data.get(CONF_PARTIAL_MIGRATION_DEVICE) is True
                else None
            )
            lineage_parent_id = origin_parent_id or parent_id
            if origin_parent_id:
                existing_child = partial_child_by_origin.get(origin_parent_id)
                if existing_child is not None and existing_child != parent_id:
                    return self.async_abort(reason="partial_child_parent_ambiguous")
                partial_child_by_origin[origin_parent_id] = parent_id
            for source in (
                subentry.data.get(CONF_SOURCE_PRIMARY),
                subentry.data.get(CONF_SOURCE_FALLBACK),
            ):
                if source:
                    source_parents.setdefault(source, set()).add(lineage_parent_id)

        device_entity_ids = {
            entity["entity_id"] for entity in snapshot["entities"]
        }
        linked_parent_ids = {
            parent_id
            for entity_id in device_entity_ids
            for parent_id in source_parents.get(entity_id, set())
        }
        if len(linked_parent_ids) > 1:
            return self.async_abort(reason="device_split_across_groups")

        linked_parent_id = next(iter(linked_parent_ids), None)
        self._device_parent_id = (
            partial_child_by_origin.get(linked_parent_id, linked_parent_id)
            if linked_parent_id else None
        )
        parent = (
            entry.subentries.get(self._device_parent_id)
            if self._device_parent_id
            else None
        )
        if self._device_parent_id and parent is None:
            return self.async_abort(reason="invalid_parent")
        self._device_parent_name = (
            str(parent.data.get(CONF_NAME) or parent.title)
            if parent is not None
            else None
        )

        unlinked_entities = [
            entity
            for entity in snapshot["entities"]
            if entity["entity_id"] not in source_parents
        ]
        if not unlinked_entities:
            return self.async_abort(reason="device_sources_already_linked")

        stable_unique_id = f"ha_device:{self._device_id}"
        if self._device_parent_id is None and any(
            subentry.unique_id == stable_unique_id
            for subentry in entry.subentries.values()
        ):
            return self.async_abort(reason="device_already_configured")

        available_capabilities = [
            (entity, self._logical_type_for_entity(
                entity["domain"], entity.get("device_class")
            ))
            for entity in unlinked_entities
        ]
        capabilities = [
            (entity, type_key)
            for entity, type_key in available_capabilities
            if type_key is not None
        ]
        if not capabilities:
            return self.async_abort(reason="no_supported_capabilities")

        if user_input is not None:
            requested_energy_history = set(
                user_input.get(CONF_ENERGY_HISTORY_SOURCES, [])
            )
            eligible_energy_history = {
                entity["entity_id"]
                for entity in unlinked_entities
                if self._logical_type_for_entity(
                    entity["domain"], entity.get("device_class")
                ) == "energy"
                and _is_preservable_energy_source(self.hass, entity["entity_id"])
            }
            if not requested_energy_history.issubset(eligible_energy_history):
                return self.async_abort(reason="energy_history_source_changed")

            name = str(
                user_input.get(CONF_NAME)
                or self._device_parent_name
                or ""
            ).strip()
            if not name:
                return self.async_show_form(
                    step_id="device_confirm",
                    data_schema=vol.Schema({vol.Required(CONF_NAME): str}),
                    errors={CONF_NAME: "required"},
                    description_placeholders={
                        "device_name": self._device_name,
                        "capability_list": ", ".join(
                            LOGICAL_TYPES[type_key]["label"]
                            for _entity, type_key in capabilities
                        ),
                    },
                )

            creation_name = self._device_parent_name or name
            creation_snapshot = {**snapshot, "entities": unlinked_entities}
            preserve_energy_sources = requested_energy_history
            new_subentries = self._create_device_subentries(
                self._device_id, creation_name, creation_snapshot,
                preserve_energy_sources,
            )
            if not new_subentries:
                return self.async_abort(reason="no_supported_capabilities")

            if self._device_parent_id:
                # The selected physical device already belongs partly to one
                # logical SDM device. Attach only the missing capabilities to
                # that same parent; never merge independent logical parents.
                parent = entry.subentries.get(self._device_parent_id)
                is_partial_parent = (
                    parent is not None
                    and parent.data.get(CONF_PARTIAL_MIGRATION_DEVICE) is True
                )
                reparented: dict[str, ConfigSubentry] = {}
                for item in new_subentries.values():
                    data = dict(item.data)
                    data[CONF_LOGICAL_DEVICE_PARENT_ID] = self._device_parent_id
                    if is_partial_parent and parent is not None:
                        data[CONF_PARTIAL_MIGRATION_DEVICE] = True
                        origin_parent_id = parent.data.get(CONF_LOGICAL_DEVICE_ORIGIN_ID)
                        if origin_parent_id:
                            data[CONF_LOGICAL_DEVICE_ORIGIN_ID] = origin_parent_id
                    child = ConfigSubentry(
                        data=MappingProxyType(data),
                        subentry_type=item.subentry_type,
                        title=str(data.get(CONF_NAME) or item.title),
                        unique_id=None,
                    )
                    reparented[child.subentry_id] = child
                new_subentries = reparented
            # Home Assistant has no public bulk-add-subentries method. Use its
            # underlying config-entry update once so the complete group is
            # persisted and the normal SDM update listener runs only once.
            bulk_update = getattr(
                self.hass.config_entries, "_async_update_entry", None
            )
            if bulk_update is None:
                return self.async_abort(reason="device_create_failed")
            try:
                if not bulk_update(
                    entry,
                    subentries={**entry.subentries, **new_subentries},
                ):
                    return self.async_abort(reason="device_create_failed")
            except Exception:
                _LOGGER.exception(
                    "Could not persist automatically discovered SDM capabilities"
                )
                return self.async_abort(reason="device_create_failed")
            self.hass.bus.async_fire("sdm_config_updated")
            return self.async_abort(reason="device_created")

        capability_labels = [
            f"{entity.get('name') or entity['entity_id']} — {LOGICAL_TYPES[type_key]['label']}"
            for entity, type_key in capabilities
        ]
        default_name = self._device_parent_name or self._device_name
        confirm_fields: dict[Any, Any] = {
            vol.Required(CONF_NAME, default=default_name): str
        }
        energy_options = [
            SelectOptionDict(
                value=entity["entity_id"],
                label=(
                    f"{entity.get('name') or entity['entity_id']} — Energie cumulatief"
                ),
            )
            for entity in unlinked_entities
            if self._logical_type_for_entity(entity["domain"], entity.get("device_class")) == "energy"
            and _is_preservable_energy_source(self.hass, entity["entity_id"])
        ]
        if energy_options:
            confirm_fields[vol.Optional(CONF_ENERGY_HISTORY_SOURCES, default=[])] = _EnergyHistorySelectSelector(
                SelectSelectorConfig(
                    options=energy_options,
                    mode=SelectSelectorMode.DROPDOWN,
                    multiple=True,
                )
            )
        return self.async_show_form(
            step_id="device_confirm",
            data_schema=vol.Schema(confirm_fields),
            description_placeholders={
                "device_name": self._device_name,
                "capability_list": "; ".join(capability_labels),
            },
        )

    # ----- nieuw apparaat: stap 2 (bronnen) -----
    async def async_step_sources(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        if self._base is None:
            return self.async_abort(reason="step_data_missing")
        type_key = self._base[CONF_LOGICAL_TYPE]
        errors: dict[str, str] = {}
        options = self._button_options() if type_key == "button" else None
        if type_key == "button" and not options:
            return self.async_abort(reason="no_buttons")
        if user_input is not None:
            errors = self._validate(type_key, user_input)
            if (
                type_key == "energy"
                and user_input.get(CONF_CREATE_ENERGY_HISTORY)
                and not _is_preservable_energy_source(self.hass, user_input.get(CONF_SOURCE_PRIMARY))
            ):
                errors[CONF_CREATE_ENERGY_HISTORY] = "energy_history_not_supported"
            if not errors:
                data = {**self._base, **self._clean(user_input)}
                if type_key == "button":
                    data = self._with_source_signature(data)
                    data = self._with_event_types(data)
                else:
                    data = self._with_source_signature(data)
                # Other open SDM panels (for example on a PC while this flow
                # runs in Companion) must refresh their source snapshot.
                self.hass.bus.async_fire("sdm_config_updated")
                return self.async_create_entry(title=self._base[CONF_NAME], data=data)
        schema = _source_schema(type_key, include_name=False, button_options=options)
        return self.async_show_form(
            step_id="sources",
            data_schema=self.add_suggested_values_to_schema(schema, user_input),
            errors=errors,
        )

    # ----- bestaand apparaat: koppeling wijzigen (bv. sensor vervangen) -----
    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        subentry = self._get_reconfigure_subentry()
        type_key = subentry.data[CONF_LOGICAL_TYPE]
        errors: dict[str, str] = {}
        options = self._button_options() if type_key == "button" else None
        if type_key == "button" and not options:
            return self.async_abort(reason="no_buttons")
        if user_input is not None:
            existing_event_types = (
                subentry.data.get(CONF_EVENT_TYPES)
                if type_key == "button"
                and isinstance(subentry.data.get(CONF_EVENT_TYPES), list)
                else None
            )
            errors = self._validate(type_key, user_input, existing_event_types)
            if (
                type_key == "energy"
                and (
                    subentry.data.get(CONF_CREATE_ENERGY_HISTORY)
                    or user_input.get(CONF_CREATE_ENERGY_HISTORY)
                )
                and not _is_preservable_energy_source(self.hass, user_input.get(CONF_SOURCE_PRIMARY))
            ):
                errors[
                    CONF_CREATE_ENERGY_HISTORY
                    if user_input.get(CONF_CREATE_ENERGY_HISTORY)
                    else CONF_SOURCE_PRIMARY
                ] = "energy_history_not_supported"
            if not errors:
                cleaned = self._clean(user_input)
                data = {CONF_LOGICAL_TYPE: type_key, **cleaned}
                if (
                    subentry.data.get(CONF_CREATE_ENERGY_HISTORY)
                    or user_input.get(CONF_CREATE_ENERGY_HISTORY)
                ):
                    data[CONF_CREATE_ENERGY_HISTORY] = True
                parent_id = subentry.data.get(CONF_LOGICAL_DEVICE_PARENT_ID)
                if parent_id:
                    data[CONF_LOGICAL_DEVICE_PARENT_ID] = parent_id
                if type_key == "button":
                    data = self._with_source_signature(data)
                    data = self._with_event_types(data, existing_event_types)
                else:
                    data = self._with_source_signature(data)
                    data[CONF_HIDE_SOURCE_ENTITY] = subentry.data.get(
                        CONF_HIDE_SOURCE_ENTITY, False
                    )
                    sync_source_entity_visibility(
                        self.hass, dict(subentry.data), data
                    )
                # The receiving panel debounces this signal until HA has
                # committed the subentry update.
                self.hass.bus.async_fire("sdm_config_updated")
                return self.async_update_and_abort(
                    self._get_entry(),
                    subentry,
                    title=cleaned[CONF_NAME],
                    data=data,
                )
        schema = _source_schema(
            type_key,
            include_name=True,
            button_options=options,
            offer_energy_history=not bool(subentry.data.get(CONF_CREATE_ENERGY_HISTORY)),
        )
        suggested = user_input or dict(subentry.data)
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(schema, suggested),
            errors=errors,
        )

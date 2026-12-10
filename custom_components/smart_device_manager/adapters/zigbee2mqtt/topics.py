"""Validation for Zigbee2MQTT MQTT topic roots and device levels."""

from __future__ import annotations


class MQTTTopicValidationError(ValueError):
    """Validation error with a Home Assistant translation key."""

    def __init__(self, translation_key: str, message: str) -> None:
        super().__init__(message)
        self.translation_key = translation_key


def normalize_base_topic(value: str | None) -> str:
    """Return a valid MQTT topic root, rejecting subscription wildcards."""
    if not isinstance(value, str):
        raise MQTTTopicValidationError(
            "base_topic_not_text", "MQTT-basistopic moet tekst zijn"
        )

    topic = value.strip().strip("/")
    if not topic:
        raise MQTTTopicValidationError(
            "base_topic_empty", "MQTT-basistopic mag niet leeg zijn"
        )
    if any(character in topic for character in ("+", "#", "\x00")):
        raise MQTTTopicValidationError(
            "base_topic_invalid_characters",
            "MQTT-basistopic mag geen wildcards of nultekens bevatten",
        )
    try:
        encoded_length = len(topic.encode("utf-8"))
    except UnicodeEncodeError as err:
        raise MQTTTopicValidationError(
            "base_topic_invalid_unicode",
            "MQTT-basistopic bevat ongeldige Unicode-tekens",
        ) from err
    if encoded_length > 65_535:
        raise MQTTTopicValidationError(
            "base_topic_too_long", "MQTT-basistopic is langer dan de MQTT-limiet"
        )
    return topic


def build_device_topic(base_topic: str, friendly_name: str) -> str:
    """Build an exact per-device topic without allowing MQTT level injection."""
    base = normalize_base_topic(base_topic)
    if not isinstance(friendly_name, str) or not friendly_name:
        raise ValueError("Zigbee2MQTT-apparaatnaam mag niet leeg zijn")
    if any(character in friendly_name for character in ("/", "+", "#", "\x00")):
        raise ValueError(
            "Zigbee2MQTT-apparaatnaam moet één MQTT-topicniveau zijn "
            "zonder wildcards of nultekens"
        )
    try:
        topic = f"{base}/{friendly_name}"
        encoded_length = len(topic.encode("utf-8"))
    except UnicodeEncodeError as err:
        raise ValueError("Zigbee2MQTT-apparaatnaam bevat ongeldige Unicode-tekens") from err
    if encoded_length > 65_535:
        raise ValueError("MQTT-apparaatstopic is langer dan de MQTT-limiet")
    return topic

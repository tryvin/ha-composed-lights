"""Constants for the Composed Light integration."""

from __future__ import annotations

from typing import Final

from homeassistant.const import Platform

DOMAIN: Final = "composed_light"
NAME: Final = "Composed Light"

PLATFORMS: Final = [Platform.LIGHT]

CONF_POWER_ENTITY: Final = "power_entity"
CONF_CAPABILITY_ENTITY: Final = "capability_entity"
CONF_STARTUP_DELAY: Final = "startup_delay"
CONF_READY_TIMEOUT: Final = "ready_timeout"

DEFAULT_STARTUP_DELAY: Final = 2.0
DEFAULT_READY_TIMEOUT: Final = 10.0

POWER_ENTITY_DOMAINS: Final = (
    "fan",
    "input_boolean",
    "light",
    "switch",
)

CAPABILITY_ENTITY_DOMAIN: Final = "light"

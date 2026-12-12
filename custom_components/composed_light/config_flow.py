"""Config flow for Composed Light."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

import probatio
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_NAME
from homeassistant.core import callback, split_entity_id, valid_entity_id
from homeassistant.helpers.selector import (
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    TextSelector,
)

from .const import (
    CAPABILITY_ENTITY_DOMAIN,
    CONF_CAPABILITY_ENTITY,
    CONF_POWER_ENTITY,
    CONF_READY_TIMEOUT,
    CONF_STARTUP_DELAY,
    DEFAULT_READY_TIMEOUT,
    DEFAULT_STARTUP_DELAY,
    DOMAIN,
    POWER_ENTITY_DOMAINS,
)

ENTITY_CONFIG_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_NAME): TextSelector(),
        probatio.Required(CONF_POWER_ENTITY): EntitySelector(
            EntitySelectorConfig(domain=list(POWER_ENTITY_DOMAINS))
        ),
        probatio.Required(CONF_CAPABILITY_ENTITY): EntitySelector(
            EntitySelectorConfig(domain=[CAPABILITY_ENTITY_DOMAIN])
        ),
    }
)

CREATE_SCHEMA = ENTITY_CONFIG_SCHEMA.extend(
    {
        probatio.Optional(
            CONF_STARTUP_DELAY, default=DEFAULT_STARTUP_DELAY
        ): NumberSelector(
            NumberSelectorConfig(
                min=0,
                max=60,
                step=0.1,
                unit_of_measurement="s",
                mode=NumberSelectorMode.BOX,
            )
        ),
        probatio.Optional(
            CONF_READY_TIMEOUT, default=DEFAULT_READY_TIMEOUT
        ): NumberSelector(
            NumberSelectorConfig(
                min=0,
                max=120,
                step=0.1,
                unit_of_measurement="s",
                mode=NumberSelectorMode.BOX,
            )
        ),
    }
)

OPTIONS_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_STARTUP_DELAY): NumberSelector(
            NumberSelectorConfig(
                min=0,
                max=60,
                step=0.1,
                unit_of_measurement="s",
                mode=NumberSelectorMode.BOX,
            )
        ),
        probatio.Required(CONF_READY_TIMEOUT): NumberSelector(
            NumberSelectorConfig(
                min=0,
                max=120,
                step=0.1,
                unit_of_measurement="s",
                mode=NumberSelectorMode.BOX,
            )
        ),
    }
)


class ComposedLightConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Composed Light."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the options flow."""
        return ComposedLightOptionsFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Create a composed light."""
        errors: dict[str, str] = {}

        if user_input is not None:
            errors = self._validate_input(user_input)
            if not errors:
                self._async_abort_entries_match(
                    {
                        CONF_POWER_ENTITY: user_input[CONF_POWER_ENTITY],
                        CONF_CAPABILITY_ENTITY: user_input[CONF_CAPABILITY_ENTITY],
                    }
                )
                await self.async_set_unique_id(uuid4().hex)
                return self.async_create_entry(
                    title=user_input[CONF_NAME].strip(),
                    data=user_input,
                )

        return self.async_show_form(
            step_id="user",
            data_schema=CREATE_SCHEMA,
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Reconfigure an existing composed light."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}

        if user_input is not None:
            errors = self._validate_input(user_input)
            if not errors:
                self._async_abort_entries_match(
                    {
                        CONF_POWER_ENTITY: user_input[CONF_POWER_ENTITY],
                        CONF_CAPABILITY_ENTITY: user_input[CONF_CAPABILITY_ENTITY],
                    }
                )
                return self.async_update_reload_and_abort(
                    entry,
                    title=user_input[CONF_NAME].strip(),
                    data_updates=user_input,
                )

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                ENTITY_CONFIG_SCHEMA, entry.data
            ),
            errors=errors,
        )

    def _validate_input(self, user_input: dict[str, Any]) -> dict[str, str]:
        """Validate the user input."""
        errors: dict[str, str] = {}

        name = user_input[CONF_NAME].strip()
        if not name:
            errors[CONF_NAME] = "name_required"

        power_entity = user_input[CONF_POWER_ENTITY]
        capability_entity = user_input[CONF_CAPABILITY_ENTITY]

        power_domain = (
            split_entity_id(power_entity)[0] if valid_entity_id(power_entity) else None
        )
        capability_domain = (
            split_entity_id(capability_entity)[0]
            if valid_entity_id(capability_entity)
            else None
        )

        if power_domain not in POWER_ENTITY_DOMAINS:
            errors[CONF_POWER_ENTITY] = "invalid_power_domain"
        elif self.hass.states.get(power_entity) is None:
            errors[CONF_POWER_ENTITY] = "entity_not_found"

        if capability_domain != CAPABILITY_ENTITY_DOMAIN:
            errors[CONF_CAPABILITY_ENTITY] = "invalid_capability_domain"
        elif self.hass.states.get(capability_entity) is None:
            errors[CONF_CAPABILITY_ENTITY] = "entity_not_found"

        if power_entity == capability_entity:
            errors[CONF_CAPABILITY_ENTITY] = "same_entity"

        return errors


class ComposedLightOptionsFlow(OptionsFlowWithReload):
    """Handle options for Composed Light."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage Composed Light options."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)

        current = {**self.config_entry.data, **self.config_entry.options}
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(OPTIONS_SCHEMA, current),
        )

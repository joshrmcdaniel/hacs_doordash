"""Configure a native DoorDash account using Home Assistant's MQTT connection."""

import probatio as vol
from homeassistant import config_entries
from homeassistant.core import callback

from .const import DEFAULT_PREFIX, DOMAIN
from .protocol import decode, identity


class DoorDashConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        errors = {}
        if user_input is not None:
            try:
                unique_id = identity(user_input["root_prefix"], user_input["account"])
            except ValueError:
                errors["base"] = "invalid_topic"
            else:
                await self.async_set_unique_id(unique_id)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(title=user_input["name"], data=user_input)
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required("account", default="personal"): str,
                    vol.Required("root_prefix", default=DEFAULT_PREFIX): str,
                    vol.Required("name", default="DoorDash"): str,
                    vol.Optional("voice_enabled", default=False): bool,
                }
            ),
            errors=errors,
        )

    async def async_step_mqtt(self, discovery_info):
        try:
            data = decode(discovery_info.payload)
            base = identity(data["root_prefix"], data["account"])
            if discovery_info.topic != f"{base}/discovery":
                raise ValueError
            self.discovered = {
                "account": data["account"],
                "root_prefix": data["root_prefix"],
                "name": str(data.get("name", "DoorDash"))[:80],
                "voice_enabled": False,
            }
        except (ValueError, KeyError, TypeError, AttributeError):
            return self.async_abort(reason="invalid_discovery")
        await self.async_set_unique_id(base)
        self._abort_if_unique_id_configured()
        self.context["title_placeholders"] = {"name": self.discovered["name"]}
        return await self.async_step_confirm()

    async def async_step_confirm(self, user_input=None):
        if user_input is not None:
            return self.async_create_entry(
                title=self.discovered["name"],
                data={**self.discovered, **user_input},
            )
        return self.async_show_form(
            step_id="confirm",
            data_schema=vol.Schema({vol.Optional("voice_enabled", default=False): bool}),
            description_placeholders={"account": self.discovered["account"]},
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return DoorDashOptionsFlow()


class DoorDashOptionsFlow(config_entries.OptionsFlow):
    async def async_step_init(self, user_input=None):
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)
        enabled = self.config_entry.options.get(
            "voice_enabled",
            self.config_entry.data.get("voice_enabled", False),
        )
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Optional("voice_enabled", default=enabled): bool,
                }
            ),
        )

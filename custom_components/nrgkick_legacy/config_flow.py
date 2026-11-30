"""Configure the NRGkick Legacy bridge."""

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow
from homeassistant.helpers.selector import TextSelector, TextSelectorConfig, TextSelectorType

from . import DOMAIN, resolve_mqtt_options
from .bridge import Settings


class NRGkickConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        return await self._async_form("user", user_input, {})

    async def async_step_reconfigure(self, user_input=None):
        return await self._async_form("reconfigure", user_input, self._get_reconfigure_entry().data)

    async def _async_form(self, step_id, user_input, defaults):
        errors = {}
        if user_input is not None:
            try:
                settings = Settings(resolve_mqtt_options(self.hass, user_input))
            except (ValueError, KeyError):
                errors["base"] = "invalid_settings"
                defaults = user_input
            else:
                await self.async_set_unique_id(settings.mac)
                if step_id == "reconfigure":
                    self._abort_if_unique_id_mismatch()
                    return self.async_update_reload_and_abort(
                        self._get_reconfigure_entry(), data=dict(user_input)
                    )
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=f"NRGkick {settings.mac}", data=dict(user_input)
                )

        fields = {}
        for key, default, validator in (
            ("wallbox_mac", "", str),
            ("wallbox_pin", "", TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))),
            ("mqtt_host", "", str),
            ("mqtt_port", 1883, vol.All(vol.Coerce(int), vol.Range(min=1, max=65535))),
            ("mqtt_username", "", str),
            ("mqtt_password", "", TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))),
            ("topic_prefix", "nrgkick", str),
            ("poll_interval", 15, vol.All(vol.Coerce(int), vol.Range(min=5, max=300))),
        ):
            marker = vol.Optional if key in {
                "wallbox_pin", "mqtt_host", "mqtt_username", "mqtt_password"
            } else vol.Required
            fields[marker(key, default=defaults.get(key, default))] = validator

        return self.async_show_form(step_id=step_id, data_schema=vol.Schema(fields), errors=errors)

"""Native NRGkick charging buttons."""

from homeassistant.components.button import ButtonEntity

from .entity import NRGkickControl


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities((
        NRGkickButton(entry, "start", "Laden starten"),
        NRGkickButton(entry, "stop", "Laden stoppen"),
    ))


class NRGkickButton(NRGkickControl, ButtonEntity):
    async def async_press(self):
        self.send_command(self.key, "PRESS")

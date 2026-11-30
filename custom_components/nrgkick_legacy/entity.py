"""Native Home Assistant entities for the NRGkick trial."""

from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity
from homeassistant.exceptions import HomeAssistantError

from . import DOMAIN


class NRGkickEntity(Entity):
    _attr_should_poll = False
    _attr_has_entity_name = True

    def __init__(self, entry, key):
        self.runtime = entry.runtime_data
        settings = self.runtime.mqtt.settings
        self.key = key
        self._attr_translation_key = key
        self._attr_unique_id = f"{settings.device_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, settings.device_id)},
            connections={("bluetooth", settings.mac)},
            name="NRGkick Wallbox",
            manufacturer="NRGkick",
            model="NRGkick Gen. 1",
        )

    @property
    def available(self):
        return self.runtime.values.get("availability") == "online"

    @property
    def raw_value(self):
        return self.runtime.values.get(f"state/{self.key}")

    async def async_added_to_hass(self):
        self.async_on_remove(
            async_dispatcher_connect(self.hass, self.runtime.signal, self._update)
        )

    @callback
    def _update(self, key):
        if key in {"availability", f"state/{self.key}"}:
            self.async_write_ha_state()


class NRGkickControl(NRGkickEntity):
    @property
    def available(self):
        return super().available and self.runtime.values.get("control_availability") == "online"

    @callback
    def _update(self, key):
        if key == "control_availability":
            self.async_write_ha_state()
        else:
            super()._update(key)

    def send_command(self, command, value):
        bridge = self.runtime.mqtt
        if (
            not self.available
            or not bridge.connected.is_set()
            or not bridge.ble_available
            or bridge.commands.full()
        ):
            raise HomeAssistantError("Wallbox nimmt gerade keine Befehle an")
        bridge.commands.put_nowait((command, value))

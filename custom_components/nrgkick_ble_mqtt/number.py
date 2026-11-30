"""Native NRGkick charging current control."""

from homeassistant.components.number import NumberDeviceClass, NumberEntity, NumberMode
from homeassistant.const import UnitOfElectricCurrent
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError

from .entity import NRGkickControl


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities((NRGkickCurrent(entry, "current_setpoint", "Ladestrom einstellen"),))


class NRGkickCurrent(NRGkickControl, NumberEntity):
    _attr_device_class = NumberDeviceClass.CURRENT
    _attr_native_unit_of_measurement = UnitOfElectricCurrent.AMPERE
    _attr_native_min_value = 6
    _attr_native_step = 1
    _attr_mode = NumberMode.BOX

    @property
    def native_max_value(self):
        return self.runtime.mqtt.current_maximum

    @property
    def native_value(self):
        return int(self.raw_value) if self.raw_value is not None else None

    @callback
    def _update(self, key):
        if key == "state/maximum_current":
            self.async_write_ha_state()
        else:
            super()._update(key)

    async def async_set_native_value(self, value):
        if int(value) != value or not self.native_min_value <= value <= self.native_max_value:
            raise HomeAssistantError("Ungültiger Ladestrom")
        self.send_command("current", str(int(value)))

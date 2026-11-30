"""Native NRGkick charging status."""

from homeassistant.components.binary_sensor import BinarySensorEntity

from .entity import NRGkickEntity
from .protocol import sensor_definitions


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(
        NRGkickBinarySensor(entry, item)
        for item in sensor_definitions()
        if item.get("component") == "binary_sensor"
    )


class NRGkickBinarySensor(NRGkickEntity, BinarySensorEntity):
    def __init__(self, entry, definition):
        super().__init__(entry, definition["key"], definition["name"])
        self._attr_device_class = definition.get("device_class")
        self._attr_icon = definition.get("icon")

    @property
    def is_on(self):
        return self.raw_value == "1" if self.raw_value is not None else None

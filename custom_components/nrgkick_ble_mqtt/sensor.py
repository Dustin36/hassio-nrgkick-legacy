"""Native NRGkick measurement and status sensors."""

from homeassistant.components.sensor import SensorEntity
from homeassistant.helpers.entity import EntityCategory

from .entity import NRGkickEntity
from .protocol import sensor_definitions

DIAGNOSTIC_SENSORS = {
    "connection",
    "cp_signal",
    "error_code",
    "control_status",
    "temperature",
}


async def async_setup_entry(hass, entry, async_add_entities):
    definitions = [
        item for item in sensor_definitions() if item.get("component", "sensor") == "sensor"
    ]
    definitions.extend((
        {"key": "connection", "name": "Bluetooth-Verbindung"},
        {"key": "control_status", "name": "Steuerungsstatus"},
    ))
    async_add_entities(NRGkickSensor(entry, item) for item in definitions)


class NRGkickSensor(NRGkickEntity, SensorEntity):
    def __init__(self, entry, definition):
        super().__init__(entry, definition["key"], definition["name"])
        self._attr_device_class = definition.get("device_class")
        self._attr_state_class = definition.get("state_class")
        self._attr_native_unit_of_measurement = definition.get("unit_of_measurement")
        self._attr_icon = definition.get("icon")
        if self.key in DIAGNOSTIC_SENSORS:
            self._attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def native_value(self):
        value = self.raw_value
        if value is None or self.key in {"connection", "control_status"}:
            return value
        return float(value) if "." in value else int(value)

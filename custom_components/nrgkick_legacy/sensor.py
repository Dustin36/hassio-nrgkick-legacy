"""Native NRGkick measurement and status sensors."""

from datetime import datetime

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.core import callback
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
        {"key": "connection"},
        {"key": "control_status"},
    ))
    entities = [NRGkickSensor(entry, item) for item in definitions]
    entities.append(NRGkickBluetoothUptime(entry, "bluetooth_uptime"))
    async_add_entities(entities)


class NRGkickSensor(NRGkickEntity, SensorEntity):
    def __init__(self, entry, definition):
        super().__init__(entry, definition["key"])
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


class NRGkickBluetoothUptime(NRGkickEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.UPTIME
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def available(self) -> bool:
        return self.runtime.bluetooth_connected_since is not None

    @property
    def native_value(self) -> datetime | None:
        return self.runtime.bluetooth_connected_since

    @callback
    def _update(self, key: str) -> None:
        if key == "state/connection":
            self.async_write_ha_state()

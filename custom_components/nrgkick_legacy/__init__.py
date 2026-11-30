"""Connect NRGkick Gen. 1 to MQTT through Home Assistant Bluetooth."""

import asyncio
from dataclasses import dataclass
from datetime import datetime

from bleak.backends.device import BLEDevice

from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.util.dt import utcnow

from .bridge import MQTTBridge, NRGkickBridge, Settings

DOMAIN = "nrgkick_legacy"
PLATFORMS = (Platform.SENSOR, Platform.BINARY_SENSOR, Platform.BUTTON, Platform.NUMBER)


@dataclass
class Runtime:
    mqtt: MQTTBridge
    bridge: NRGkickBridge
    signal: str
    values: dict[str, str]
    bluetooth_connected_since: datetime | None = None
    task: asyncio.Task[None] | None = None


type NRGkickConfigEntry = ConfigEntry[Runtime]


def resolve_mqtt_options(hass: HomeAssistant, options: dict) -> dict:
    host = str(options.get("mqtt_host") or "").strip()
    if options.get("mqtt_username") or options.get("mqtt_password"):
        if not host:
            raise ValueError("MQTT-Zugangsdaten benötigen einen Broker-Host")
        return options

    port = int(options.get("mqtt_port", 1883))
    for entry in hass.config_entries.async_entries("mqtt", include_disabled=False):
        broker = entry.data
        if not broker.get("broker"):
            continue
        if host and (host.casefold() != broker["broker"].casefold() or port != broker["port"]):
            continue
        return {
            **options,
            "mqtt_host": broker["broker"],
            "mqtt_port": broker["port"],
            "mqtt_username": broker.get("username"),
            "mqtt_password": broker.get("password"),
        }
    if not host:
        raise ValueError("Kein MQTT-Broker in Home Assistant eingerichtet")
    return options


async def async_setup_entry(hass: HomeAssistant, entry: NRGkickConfigEntry) -> bool:
    try:
        settings = Settings(resolve_mqtt_options(hass, entry.data))
    except (ValueError, KeyError) as err:
        raise ConfigEntryNotReady(str(err)) from err

    def resolve_device() -> tuple[BLEDevice, str] | None:
        device = bluetooth.async_ble_device_from_address(hass, settings.mac, connectable=True)
        if device is None:
            return None
        for candidate in bluetooth.async_scanner_devices_by_address(
            hass, settings.mac, connectable=True
        ):
            if candidate.ble_device is device:
                return device, candidate.scanner.name
        return device, "Home Assistant Bluetooth"

    mqtt = MQTTBridge(settings, hass.loop)
    bridge = NRGkickBridge(settings, mqtt, resolve_device)
    runtime = Runtime(mqtt, bridge, f"{DOMAIN}_{entry.entry_id}", {})
    entry.runtime_data = runtime
    prefix = f"{settings.base_topic}/"

    @callback
    def update_native_state(topic: str, payload: str) -> None:
        if not topic.startswith(prefix):
            return
        key = topic.removeprefix(prefix)
        if key in {"availability", "control_availability"} or key.startswith("state/"):
            if runtime.values.get(key) != payload:
                runtime.values[key] = payload
                if key == "state/connection":
                    runtime.bluetooth_connected_since = utcnow() if payload == "Verbunden" else None
                async_dispatcher_send(hass, runtime.signal, key)

    mqtt.on_state = update_native_state
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    mqtt.start()
    runtime.task = entry.async_create_background_task(hass, bridge.run(), "NRGkick Legacy bridge")
    return True


async def async_unload_entry(hass: HomeAssistant, entry: NRGkickConfigEntry) -> bool:
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    runtime = entry.runtime_data
    runtime.mqtt.on_state = None
    if runtime.task is None:
        return True
    runtime.task.cancel()
    try:
        await runtime.task
    except asyncio.CancelledError:
        pass
    finally:
        runtime.bridge.cancel_ble_availability_task()
        await hass.async_add_executor_job(runtime.mqtt.stop)
    return True

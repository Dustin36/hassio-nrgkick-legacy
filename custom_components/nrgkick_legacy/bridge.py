import asyncio
import logging
import re
from collections.abc import Callable
from typing import Any

import paho.mqtt.client as mqtt
from bleak import BleakClient
from bleak.backends.device import BLEDevice
from bleak.exc import BleakError
from bleak_retry_connector import establish_connection

from .protocol import (
    CHARACTERISTIC_UUIDS,
    SETTINGS_UUID,
    decode_group,
    make_current_settings,
    make_pause_settings,
)

LOGGER = logging.getLogger(__name__)
BLE_AVAILABILITY_GRACE_PERIOD = 120


class Settings:
    def __init__(self, options: dict[str, Any]) -> None:
        self.mac = str(options["wallbox_mac"]).strip().upper()
        if not re.fullmatch(r"(?:[0-9A-F]{2}:){5}[0-9A-F]{2}", self.mac):
            raise ValueError("wallbox_mac muss im Format AA:BB:CC:DD:EE:FF angegeben werden")

        pin_text = str(options.get("wallbox_pin", ""))
        if pin_text and (not re.fullmatch(r"[0-9]{1,5}", pin_text) or int(pin_text) > 65535):
            raise ValueError("wallbox_pin muss aus 1 bis 5 Ziffern bestehen (maximal 65535)")
        self.pin = int(pin_text) if pin_text else None

        self.mqtt_host = str(options["mqtt_host"]).strip()
        self.mqtt_port = int(options["mqtt_port"])
        self.mqtt_username = str(options.get("mqtt_username") or "")
        self.mqtt_password = str(options.get("mqtt_password") or "")
        self.topic_prefix = str(options["topic_prefix"]).strip("/")
        self.poll_interval = int(options["poll_interval"])

        if not self.mqtt_host:
            raise ValueError("mqtt_host darf nicht leer sein")
        if not self.topic_prefix:
            raise ValueError("topic_prefix darf nicht leer sein")
        if not 1 <= self.mqtt_port <= 65535:
            raise ValueError("mqtt_port muss zwischen 1 und 65535 liegen")
        if not 5 <= self.poll_interval <= 300:
            raise ValueError("poll_interval muss zwischen 5 und 300 Sekunden liegen")

        self.device_id = f"nrgkick_{self.mac.replace(':', '').lower()}"
        self.base_topic = f"{self.topic_prefix}/{self.mac.replace(':', '')}"
        self.availability_topic = f"{self.base_topic}/availability"
        self.control_availability_topic = f"{self.base_topic}/control_availability"


class MQTTBridge:
    def __init__(self, settings: Settings, loop: asyncio.AbstractEventLoop) -> None:
        self.settings = settings
        self.loop = loop
        self.on_state: Callable[[str, str], None] | None = None
        self.connected = asyncio.Event()
        self.commands: asyncio.Queue[tuple[str, str]] = asyncio.Queue(maxsize=10)
        self.ble_available = False
        self.current_maximum = 32

        self.client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2,
            client_id=settings.device_id,
            protocol=mqtt.MQTTv311,
        )
        self.client.enable_logger(LOGGER)
        if settings.mqtt_username:
            self.client.username_pw_set(settings.mqtt_username, settings.mqtt_password or None)
        self.client.will_set(
            settings.availability_topic, payload="offline", qos=1, retain=True
        )
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = self._on_message

    def start(self) -> None:
        self.client.connect_async(
            self.settings.mqtt_host,
            self.settings.mqtt_port,
            keepalive=60,
        )
        self.client.loop_start()

    async def wait_connected(self) -> None:
        while not self.connected.is_set():
            await asyncio.sleep(0.25)

    def stop(self) -> None:
        try:
            if self.client.is_connected():
                result = self.client.publish(
                    self.settings.availability_topic, "offline", qos=1, retain=True
                )
                if result.rc == mqtt.MQTT_ERR_SUCCESS:
                    result.wait_for_publish(timeout=3)
        except (OSError, RuntimeError, ValueError) as err:
            LOGGER.debug("MQTT-Offline-Status konnte nicht bestätigt werden: %s", err)
        finally:
            try:
                self.client.disconnect()
            finally:
                self.client.loop_stop()

    def set_ble_available(self, available: bool) -> None:
        self.ble_available = available
        if self.connected.is_set():
            self.publish(
                self.settings.control_availability_topic,
                "online" if available and self.settings.pin is not None else "offline",
            )
        if not available:
            self._clear_commands()

    def _clear_commands(self) -> None:
        while True:
            try:
                self.commands.get_nowait()
            except asyncio.QueueEmpty:
                break
            else:
                self.commands.task_done()

    def _enqueue_command(self, command: str, payload: str) -> None:
        if not self.ble_available:
            LOGGER.warning("MQTT-Befehl ohne aktive Bluetooth-Verbindung verworfen: %s", command)
            return
        try:
            self.commands.put_nowait((command, payload))
        except asyncio.QueueFull:
            LOGGER.warning("MQTT-Befehlswarteschlange voll; Befehl verworfen: %s", command)

    def publish(self, topic: str, payload: str, retain: bool = True) -> None:
        if callback := self.on_state:
            self.loop.call_soon_threadsafe(callback, topic, payload)
        result = self.client.publish(topic, payload, qos=1, retain=retain)
        if result.rc == mqtt.MQTT_ERR_NO_CONN:
            LOGGER.warning("MQTT nicht verbunden; Zustand für %s nicht veröffentlicht", topic)
            return
        if result.rc != mqtt.MQTT_ERR_SUCCESS:
            raise RuntimeError(f"MQTT-Veröffentlichung fehlgeschlagen (Fehler {result.rc})")

    def update_current_maximum(self, maximum: int) -> None:
        if 6 <= maximum <= 32:
            self.current_maximum = maximum

    def _on_connect(
        self,
        client: mqtt.Client,
        userdata: Any,
        flags: Any,
        reason_code: Any,
        properties: Any,
    ) -> None:
        if reason_code.is_failure:
            LOGGER.error("MQTT-Verbindung fehlgeschlagen: %s", reason_code)
            return
        settings = self.settings
        if settings.pin is not None:
            for suffix in ("start", "stop", "current"):
                client.subscribe(f"{settings.base_topic}/set/{suffix}", qos=1)
        try:
            self.publish(settings.availability_topic, "offline")
            self.publish(settings.control_availability_topic, "offline")
        except (RuntimeError, OSError) as err:
            LOGGER.error("MQTT-Verfügbarkeit konnte nicht veröffentlicht werden: %s", err)
            return
        self.loop.call_soon_threadsafe(self.connected.set)
        LOGGER.info("💬 Mit MQTT-Broker verbunden")

    def _on_disconnect(
        self,
        client: mqtt.Client,
        userdata: Any,
        disconnect_flags: Any,
        reason_code: Any,
        properties: Any,
    ) -> None:
        self.loop.call_soon_threadsafe(self._handle_disconnect)
        if reason_code.is_failure:
            LOGGER.warning("MQTT-Verbindung getrennt: %s", reason_code)

    def _handle_disconnect(self) -> None:
        self.connected.clear()
        self.set_ble_available(False)

    def _on_message(self, client: mqtt.Client, userdata: Any, message: Any) -> None:
        if message.retain:
            LOGGER.warning("Gespeicherter MQTT-Befehl wird ignoriert: %s", message.topic)
            return
        suffix = message.topic.rsplit("/", 1)[-1]
        payload = message.payload.decode("utf-8", errors="replace").strip()
        self.loop.call_soon_threadsafe(self._enqueue_command, suffix, payload)


class NRGkickBridge:
    def __init__(
        self,
        settings: Settings,
        mqtt_bridge: MQTTBridge,
        resolve_device: Callable[[], tuple[BLEDevice, str] | None],
    ) -> None:
        self.settings = settings
        self.mqtt = mqtt_bridge
        self.resolve_device = resolve_device
        self.client: BleakClient | None = None
        self.settings_response = False
        self.control_status = "Bereit" if settings.pin is not None else "Nur Messwerte"
        self.ble_availability_task: asyncio.Task[None] | None = None

    async def run(self) -> None:
        retry_delay = 5
        while True:
            await self.mqtt.wait_connected()
            connected_at: float | None = None
            try:
                resolved = self.resolve_device()
                if resolved is None:
                    raise BleakError("Wallbox über keine passende Bluetooth-Quelle erreichbar")
                device, source_name = resolved
                client = await establish_connection(
                    BleakClient,
                    device,
                    self.settings.mac,
                    max_attempts=2,
                    timeout=20,
                    disconnected_callback=self._on_ble_disconnect,
                )
                self.client = client
                self._check_characteristics(client)
                await self._poll(client)
                connected_at = asyncio.get_running_loop().time()
                self.cancel_ble_availability_task()
                self.mqtt.set_ble_available(True)
                LOGGER.info("Bluetooth-Verbindung zur Wallbox über %s hergestellt", source_name)
                await self._connected_loop(client)
            except (BleakError, OSError, asyncio.TimeoutError, RuntimeError, ValueError) as err:
                LOGGER.warning(
                    "Bluetooth-Verbindung/Kommunikation unterbrochen; "
                    "neuer Verbindungsversuch in %s Sekunden: %s",
                    retry_delay,
                    err,
                )
            finally:
                if (
                    connected_at is not None
                    and asyncio.get_running_loop().time() - connected_at >= 300
                ):
                    retry_delay = 5
                self._mark_ble_disconnected()
                client, self.client = self.client, None
                if client is not None and client.is_connected:
                    try:
                        await client.disconnect()
                    except (BleakError, OSError, TimeoutError) as err:
                        LOGGER.debug("Bluetooth-Verbindung konnte nicht getrennt werden: %s", err)
            await asyncio.sleep(retry_delay)
            retry_delay = min(retry_delay * 2, 60)

    def _check_characteristics(self, client: BleakClient) -> None:
        for uuid in CHARACTERISTIC_UUIDS:
            if client.services.get_characteristic(uuid) is None:
                raise RuntimeError(f"BLE-Mess-Characteristic fehlt: {uuid}")
        characteristic = client.services.get_characteristic(SETTINGS_UUID)
        if characteristic is None or not (
            "write" in characteristic.properties
            or "write-without-response" in characteristic.properties
        ):
            raise RuntimeError("BLE-Steuer-Characteristic fehlt oder ist nicht schreibbar")
        self.settings_response = "write" in characteristic.properties

    async def _connected_loop(self, client: BleakClient) -> None:
        try:
            while client.is_connected and self.mqtt.connected.is_set():
                self.mqtt.publish(
                    f"{self.settings.base_topic}/state/connection", "Verbunden"
                )
                self.mqtt.publish(self.settings.availability_topic, "online")
                self.mqtt.publish(
                    f"{self.settings.base_topic}/state/control_status", self.control_status
                )
                try:
                    command, payload = await asyncio.wait_for(
                        self.mqtt.commands.get(), timeout=self.settings.poll_interval
                    )
                except asyncio.TimeoutError:
                    await self._poll(client)
                    continue
                try:
                    await self._handle_command(client, command, payload)
                finally:
                    self.mqtt.commands.task_done()
        finally:
            self.mqtt.set_ble_available(False)

    def _on_ble_disconnect(self, client: BleakClient) -> None:
        self.mqtt.loop.call_soon_threadsafe(self._handle_ble_disconnect, client)

    def _handle_ble_disconnect(self, client: BleakClient) -> None:
        if self.client is client:
            self._mark_ble_disconnected()

    def _mark_ble_disconnected(self) -> None:
        self.mqtt.set_ble_available(False)
        self.mqtt.publish(
            f"{self.settings.base_topic}/state/connection", "Getrennt"
        )
        if not self.mqtt.connected.is_set():
            return
        if self.ble_availability_task is None or self.ble_availability_task.done():
            self.ble_availability_task = asyncio.create_task(
                self._mark_ble_offline_after_grace_period()
            )

    def cancel_ble_availability_task(self) -> None:
        if self.ble_availability_task is not None:
            self.ble_availability_task.cancel()
            self.ble_availability_task = None

    async def _mark_ble_offline_after_grace_period(self) -> None:
        await asyncio.sleep(BLE_AVAILABILITY_GRACE_PERIOD)
        if not self.mqtt.ble_available and self.mqtt.connected.is_set():
            LOGGER.warning(
                "Bluetooth seit %s Sekunden getrennt; Messwerte sind jetzt nicht verfügbar",
                BLE_AVAILABILITY_GRACE_PERIOD,
            )
            self.mqtt.publish(self.settings.availability_topic, "offline")

    async def _poll(self, client: BleakClient) -> None:
        for group, uuid in enumerate(CHARACTERISTIC_UUIDS):
            raw = await self._read_gatt_char(client, uuid)
            values = decode_group(group, bytes(raw))
            if group == 3:
                self.mqtt.update_current_maximum(values["maximum_current"])
            for key, value in values.items():
                self.mqtt.publish(f"{self.settings.base_topic}/state/{key}", str(value))

    async def _read_gatt_char(self, client: BleakClient, uuid: str) -> bytearray:
        try:
            return await client.read_gatt_char(uuid)
        except BleakError as err:
            message = str(err).lower()
            proxy_error = getattr(err.__cause__, "error", None)
            transient_att_error = "0x0e" in message and "unlikely error" in message
            transient_proxy_error = getattr(proxy_error, "error", None) == 133
            if not client.is_connected or not (transient_att_error or transient_proxy_error):
                raise
            LOGGER.debug("Transient BLE read error; retrying in 1 second: %s", err)
            await asyncio.sleep(1)
            if not client.is_connected:
                raise
            return await client.read_gatt_char(uuid)

    async def _handle_command(
        self, client: BleakClient, command: str, payload: str
    ) -> None:
        try:
            if command == "current":
                value = int(payload)
                if str(value) != payload or not 6 <= value <= 32:
                    raise ValueError("Ladestrom muss eine ganze Zahl von 6 bis 32 A sein")
                await self._write_settings(client, "current", value)
            elif command == "start" and payload in ("PRESS", "START", "1"):
                await self._write_settings(client, "start", None)
            elif command == "stop" and payload in ("PRESS", "STOP", "1"):
                await self._write_settings(client, "stop", None)
            else:
                raise ValueError("Unbekannter MQTT-Steuerbefehl")
        except (ValueError, BleakError, OSError, asyncio.TimeoutError, RuntimeError) as err:
            self.control_status = f"Fehler: {err}"
            LOGGER.error("Steuerbefehl %s fehlgeschlagen: %s", command, err)
        self.mqtt.publish(
            f"{self.settings.base_topic}/state/control_status", self.control_status
        )
        await self._poll(client)

    async def _write_settings(
        self, client: BleakClient, action: str, value: int | None
    ) -> None:
        if self.settings.pin is None:
            raise RuntimeError("Wallbox-PIN fehlt")
        energy = bytes(await self._read_gatt_char(client, CHARACTERISTIC_UUIDS[0]))
        info = bytes(await self._read_gatt_char(client, CHARACTERISTIC_UUIDS[3]))
        if action == "current":
            if value is None:
                raise ValueError("Ladestrom fehlt")
            packet = make_current_settings(self.settings.pin, value, energy, info)
            target = value
            confirmation_text = f"Sollstrom bestätigt: {value} A"
        else:
            paused = action == "stop"
            packet = make_pause_settings(self.settings.pin, paused, energy, info)
            target = int(paused)
            confirmation_text = "Laden gestoppt (pausiert)" if paused else "Laden freigegeben"

        if (action == "current" and info[0] == target) or (
            action != "current" and info[8] == target
        ):
            self.control_status = "Zielzustand bereits gesetzt; PIN nicht geprüft"
            return

        await client.write_gatt_char(
            SETTINGS_UUID, packet, response=self.settings_response
        )
        self.control_status = "Gesendet; Wallbox bestätigt Änderung"
        for _ in range(3):
            await asyncio.sleep(0.7)
            verified = bytes(await self._read_gatt_char(client, CHARACTERISTIC_UUIDS[3]))
            actual = verified[0] if action == "current" else verified[8]
            if actual == target:
                self.control_status = confirmation_text
                return
        self.control_status = "Nicht übernommen: PIN oder Wallbox prüfen"
        raise RuntimeError(self.control_status)


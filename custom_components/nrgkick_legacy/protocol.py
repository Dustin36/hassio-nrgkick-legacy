"""NRGkick Gen.1 BLE measurement and control packet handling."""

from __future__ import annotations

CHARACTERISTIC_UUIDS = (
    "0379e580-ad1b-11e4-8bdd-0002a5d6b15d",
    "fd005380-b065-11e4-9ce2-0002a5d6b15d",
    "171bad00-b066-11e4-aeda-0002a5d6b15d",
    "8f75bba0-c903-11e4-9fe8-0002a5d6b15d",
)
SETTINGS_UUID = "14b3afc0-ad1b-11e4-baab-0002a5d6b15d"
MIN_LENGTHS = (19, 19, 14, 13)


def _u16(data: bytes, offset: int) -> int:
    return int.from_bytes(data[offset : offset + 2], "big")


def _u32(data: bytes, offset: int) -> int:
    return int.from_bytes(data[offset : offset + 4], "big")


def decode_group(group: int, data: bytes) -> dict[str, float | int]:
    if not 0 <= group < len(MIN_LENGTHS):
        raise ValueError(f"Ungültige BLE-Messgruppe: {group}")
    if len(data) < MIN_LENGTHS[group]:
        raise ValueError(
            f"BLE-Antwort für Gruppe {group} ist zu kurz "
            f"({len(data)} statt mindestens {MIN_LENGTHS[group]} Bytes)"
        )

    if group == 0:
        return {
            "total_energy": round(_u32(data, 0) / 1000, 2),
        }
    if group == 1:
        temperature = _u16(data, 12)
        return {
            "power": _u16(data, 0) * 10,
            "power_l1": _u16(data, 2) * 10,
            "power_l2": _u16(data, 4) * 10,
            "power_l3": _u16(data, 6) * 10,
            "frequency": _u16(data, 10) / 100,
            "temperature": temperature - 65536 if temperature >= 32768 else temperature,
            "cp_signal": data[18] - 256 if data[18] >= 128 else data[18],
        }
    if group == 2:
        voltage_l2 = _u16(data, 2) / 10
        current_l1 = _u16(data, 6)
        current_l2 = _u16(data, 8)
        current_l3 = _u16(data, 10)
        return {
            "voltage_l1": _u16(data, 0) / 10,
            "voltage_l2": voltage_l2 if voltage_l2 >= 90 else 0.0,
            "voltage_l3": _u16(data, 4) / 10,
            "current_l1": current_l1 / 100,
            "current_l2": current_l2 / 100,
            "current_l3": current_l3 / 100,
            "current_total": (current_l1 + current_l2 + current_l3) / 100,
        }
    return {
        "current_setpoint": data[0],
        "maximum_current": data[9],
        "charging_active": data[7],
        "charging_paused": data[8],
        "error_code": data[5],
    }


def make_current_settings(pin: int, current: int, energy: bytes, info: bytes) -> bytes:
    _validate_settings_inputs(pin, energy, info)
    if not 6 <= current <= 32 or current > info[9]:
        raise ValueError("Ladestrom muss zwischen 6 A und dem Wallbox-Maximum liegen")
    if info[8] > 1:
        raise ValueError("Wallbox-Pausenstatus ist ungültig")
    packet = bytearray(18)
    packet[0:2] = pin.to_bytes(2, "big")
    packet[2] = current
    packet[3:5] = energy[16:18]
    packet[5:8] = info[1:4]
    packet[10] = info[6]
    packet[11] = info[8]
    packet[12] = info[10]
    return bytes(packet)


def make_pause_settings(pin: int, paused: bool, energy: bytes, info: bytes) -> bytes:
    packet = bytearray(make_current_settings(pin, info[0], energy, info))
    packet[11] = int(paused)
    return bytes(packet)


def _validate_settings_inputs(pin: int, energy: bytes, info: bytes) -> None:
    if not 0 <= pin <= 65535:
        raise ValueError("PIN muss zwischen 0 und 65535 liegen")
    if len(energy) < 19 or len(info) < 13:
        raise ValueError("BLE-Einstellungsdaten sind unvollständig")


def sensor_definitions() -> list[dict[str, str]]:
    definitions: list[dict[str, str]] = [
        {
            "key": "total_energy",
            "name": "Energie gesamt",
            "unit_of_measurement": "kWh",
            "device_class": "energy",
            "state_class": "total_increasing",
        },
    ]
    for key, name in (
        ("power", "Leistung gesamt"),
        ("power_l1", "Leistung L1"),
        ("power_l2", "Leistung L2"),
        ("power_l3", "Leistung L3"),
    ):
        definitions.append(
            {
                "key": key,
                "name": name,
                "unit_of_measurement": "W",
                "device_class": "power",
                "state_class": "measurement",
            }
        )
    definitions.extend(
        [
            {
                "key": "frequency",
                "name": "Frequenz",
                "unit_of_measurement": "Hz",
                "device_class": "frequency",
                "state_class": "measurement",
            },
            {
                "key": "temperature",
                "name": "Temperatur",
                "unit_of_measurement": "°C",
                "device_class": "temperature",
                "state_class": "measurement",
            },
            {"key": "cp_signal", "name": "CP Signal Rohwert"},
        ]
    )
    for phase in ("l1", "l2", "l3"):
        definitions.extend(
            [
                {
                    "key": f"voltage_{phase}",
                    "name": f"Spannung {phase.upper()}",
                    "unit_of_measurement": "V",
                    "device_class": "voltage",
                    "state_class": "measurement",
                },
                {
                    "key": f"current_{phase}",
                    "name": f"Strom {phase.upper()}",
                    "unit_of_measurement": "A",
                    "device_class": "current",
                    "state_class": "measurement",
                },
            ]
        )
    definitions.extend(
        [
            {
                "key": "current_total",
                "name": "Strom gesamt",
                "unit_of_measurement": "A",
                "device_class": "current",
                "state_class": "measurement",
            },
            {
                "key": "current_setpoint",
                "name": "Ladestrom Sollwert",
                "unit_of_measurement": "A",
                "device_class": "current",
                "state_class": "measurement",
            },
            {
                "key": "maximum_current",
                "name": "Maximaler Ladestrom",
                "unit_of_measurement": "A",
                "device_class": "current",
                "state_class": "measurement",
            },
            {
                "key": "charging_active",
                "name": "Laden aktiv",
                "component": "binary_sensor",
                "device_class": "running",
                "icon": "mdi:ev-plug-type2",
            },
            {
                "key": "charging_paused",
                "name": "Laden pausiert",
                "component": "binary_sensor",
            },
            {"key": "error_code", "name": "Fehlercode"},
        ]
    )
    return definitions

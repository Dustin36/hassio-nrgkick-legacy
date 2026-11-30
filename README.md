# NRGkick Legacy

NRGkick Legacy connects a first-generation NRGkick charger to Home Assistant over Bluetooth LE. It provides native sensors for voltage, current, power, and energy, plus controls to start or stop charging and set the charging current.

## Requirements

- Home Assistant **2026.11.3** or newer
- A first-generation NRGkick charger
- A local Bluetooth adapter or a Bluetooth proxy that supports active connections
- An MQTT broker configured in Home Assistant, such as Mosquitto

## Installation

1. Open **Settings → Marketplace** in Home Assistant.
2. Open **Custom repositories** and add `https://github.com/Dustin36/hassio-nrgkick-legacy` as an **Integration**.
3. Install **NRGkick Legacy** and restart Home Assistant if prompted.
4. Go to **Settings → Devices & services → Add integration** and select **NRGkick Legacy**.
5. Enter the charger's Bluetooth MAC address. Enter the charger PIN to enable charging controls, or leave it blank for read-only monitoring.
6. Leave the **MQTT host, username, and password** blank to use the broker already configured in Home Assistant. To use a separate broker, enter its connection details.

Home Assistant automatically selects an available Bluetooth adapter or proxy. After setup, the charger and its entities appear under **Devices & services → NRGkick Legacy**.

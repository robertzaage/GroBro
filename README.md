<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/robertzaage/GroBro/main/assets/grobro-header-dark.png">
  <img alt="GroBro: Growatt devices in Home Assistant, local first" src="https://raw.githubusercontent.com/robertzaage/GroBro/main/assets/grobro-header.png">
</picture>

[![CI](https://github.com/robertzaage/GroBro/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/robertzaage/GroBro/actions/workflows/tests.yml)
[![codecov](https://codecov.io/gh/robertzaage/GroBro/branch/main/graph/badge.svg)](https://codecov.io/gh/robertzaage/GroBro)
[![Python](https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13%20%7C%203.14-blue?logo=python)](https://github.com/robertzaage/GroBro)
[![GitHub Release](https://img.shields.io/github/v/release/robertzaage/GroBro?logo=github)](https://github.com/robertzaage/GroBro/releases)
[![License](https://img.shields.io/github/license/robertzaage/GroBro)](https://github.com/robertzaage/GroBro/blob/main/LICENSE)

GroBro is a bridge service that decodes the encrypted MQTT packets of Growatt inverters, batteries and dataloggers and republishes them in a format compatible with Home Assistant.
It works local-only or alongside the Growatt Cloud.

Join us at [#grobro:matrix.org](https://matrix.to/#/#grobro:matrix.org)

---

## Supported Devices

| Device | Type | Serial prefix | Values | Controls |
|---|---|---|---|---|
| NEO (e.g. NEO 800M-X, NEO 2000) | Balcony inverter | `QMN` | ✅ | ✅ |
| NOAH 2000 | Balcony battery | `0PVP` | ✅ | ✅, smart meter readings 🧪 |
| NEXA 2000 | Balcony battery | `0HVR` | ✅ | ✅, weekdays and smart meter readings 🧪 |
| SPF (Shine WiFi-X) | Off-grid inverter | `HAQ` | ✅ | 🧪 |
| TL-XH2 | Hybrid inverter | `ZGQ` | ✅, battery values 🧪 | 🧪 |
| ShineWiFi-X (e.g. MOD series) | Datalogger, the inverter is identified by its serial | `VWQ` | 🧪 | 🧪 |
| ShineWeLink-X2 | Datalogger for LoRa inverters like the NEO 1000M-X | `RAQ` / `PTQ` | ✅ | ✅ |

✅ confirmed by users, 🧪 experimental: based on the Growatt protocol documents, not confirmed on a real device yet. If you own one of these devices, please tell us in an issue whether the values and controls work.

Devices behind other dataloggers are identified by the serial of their inverter. This experimental support covers MIN/MIC TL-X, MIN TL-XH, MOD/MID TL3-XH, MOD TL3-HU, MAX TL3, WIT and the SPH/SPA storage inverters. If your device shows wrong values, please open an issue with a [support bundle](https://github.com/robertzaage/GroBro/blob/main/HOME_ASSISTANT.md#support-bundle).

All values and controls per device are listed in the [register maps](https://robertzaage.github.io/GroBro/registers/).

## Features

**Local first**
- Works without the Growatt Cloud, optionally forwards to it so the ShinePhone app keeps working
- Runs as Home Assistant add-on or as container
- No domain or open port needed: with the IP address of your broker, a self-signed certificate is enough
- Optional built-in device broker (experimental): GroBro opens the TLS port for your devices itself, no Mosquitto or EMQX setup for them, and it accepts the dataloggers Mosquitto drops
- Optional TLS certificate verification for the MQTT connections

**Home Assistant**
- MQTT auto-discovery, sensors split into measurements, diagnostics and configuration
- Combined `Status` sensor with the derating reason, fault and warning texts, e.g. `Normal – Grid voltage high`, and a `Fault` event for automations
- Devices come back with their last values and settings right after a Home Assistant restart and become unavailable when GroBro stops
- Smart meter readings reported by NOAH and NEXA (e.g. EcoTracker, Shelly) as sensors
- Optionally keeps the last known values of disconnected batteries, also across restarts, and every stacked battery pack in its slot

**Control**
- Output power, charge and discharge limits, time slots, export limit, the inverter power switch and more. Battery controls for TL-XH, MOD, SPH and SPF are experimental
- Reads all settings periodically if you like, so controls always show the current value
- Optional automatic clock sync, so daily energy also resets without the Growatt Cloud. It can be switched per device
- Blueprints for zero export, smart meter readings and fault notifications, and dashboard examples
- Smart Mode of NOAH and NEXA with the meter you already have: straight from MQTT (e.g. Shelly, Tasmota) or from Home Assistant (experimental)

**Diagnostics**
- A GroBro device in Home Assistant shows the broker connection, the devices GroBro sees, decoding errors and the certificate of your device broker
- One click creates an anonymized support bundle with the last messages and log lines
- Debug logging can be turned on from Home Assistant, without a restart
- Container installs can get an update notification (opt-in)

---

Example of a Growatt NEO 800M-X sending its data to Home Assistant:

![HA Screenshot](https://raw.githubusercontent.com/robertzaage/GroBro/refs/heads/main/assets/ha_device_screenshot.png)

## Setup Instructions

1. Set up an MQTT broker **with TLS** for your devices (Mosquitto, or EMQX for dataloggers Mosquitto rejects). If your devices use its IP address, a self-signed certificate is enough. Or let GroBro open the port itself with the experimental [built-in device broker](https://github.com/robertzaage/GroBro/blob/main/CONFIGURATION.md#built-in-device-broker-experimental) (`DEVICE_BROKER=builtin`)
2. Configure your Growatt device to send its data to this broker
3. Run GroBro as Home Assistant add-on or container. Home Assistant itself needs its MQTT broker as usual, e.g. the Mosquitto add-on

See the [Configuration Guide](https://github.com/robertzaage/GroBro/blob/main/CONFIGURATION.md) for details and a [diagram of the whole setup](https://github.com/robertzaage/GroBro/blob/main/CONFIGURATION.md#how-it-fits-together).

### Minimal Example
Mosquitto TLS for Growatt to plain Mosquitto configured in Home Assistant

```bash
docker run --rm \
  -e SOURCE_MQTT_HOST=<source-mqtt-host> \
  -e SOURCE_MQTT_PORT=<source-mqtt-port> \
  -e SOURCE_MQTT_TLS=true \
  -e TARGET_MQTT_HOST=<target-mqtt-host> \
  -e TARGET_MQTT_PORT=<target-mqtt-port> \
  -v ./grobro-config:/config \
  ghcr.io/robertzaage/grobro:latest
```

With the built-in device broker your devices connect to GroBro on port 7006, only the broker of Home Assistant is needed:

```bash
docker run --rm \
  -e DEVICE_BROKER=builtin \
  -p 7006:7006 \
  -e TARGET_MQTT_HOST=<target-mqtt-host> \
  -e TARGET_MQTT_PORT=<target-mqtt-port> \
  -v ./grobro-config:/config \
  ghcr.io/robertzaage/grobro:latest
```

### Installation as Add-On
The add-on runs on 64-bit systems (`aarch64`, `amd64`), like Home Assistant itself.

1. Click the button below to add this repository to your Home Assistant instance

   [![Open your Home Assistant instance and show the add add-on repository dialog with a specific repository URL pre-filled.](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Frobertzaage%2FGroBro)

2. Refresh your add-ons in your `Add-On Store` and search for `GroBro`
3. Click the `Install` button to install the add-on
4. Configure the `GroBro` add-on: the broker your devices connect to (`SOURCE_*`), or `DEVICE_BROKER` set to `builtin` with a host port for `7006/tcp` in the **Network** section. Leave `TARGET_MQTT_HOST` empty to use the MQTT broker of Home Assistant
5. Start the `GroBro` add-on
6. Check the logs of the `GroBro` add-on to see it in action

## Documentation
- [Configuration](https://github.com/robertzaage/GroBro/blob/main/CONFIGURATION.md): broker, device setup and all options
- [Certificates](https://github.com/robertzaage/GroBro/blob/main/CERTIFICATES.md): any certificate when your devices use the IP address of the broker, a certificate from a public CA for a hostname
- [Using GroBro in Home Assistant](https://github.com/robertzaage/GroBro/blob/main/HOME_ASSISTANT.md): GroBro device, Energy dashboard, smart meter readings, support bundle
- [Troubleshooting](https://github.com/robertzaage/GroBro/blob/main/TROUBLESHOOTING.md): connection and TLS problems
- [Developer documentation](https://github.com/robertzaage/GroBro/blob/main/DEVELOPMENT.md): setup, architecture and tests

## Contributions
Questions are welcome in the [discussions](https://github.com/robertzaage/GroBro/discussions), bugs and device reports in the issues. PRs welcome!

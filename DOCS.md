# GroBro

GroBro brings your Growatt devices into Home Assistant, locally and without the cloud. Your devices send their data to an MQTT broker on your network, GroBro decodes it and creates the devices in Home Assistant through MQTT discovery.

## Before you start

Growatt devices only connect to a broker **with TLS**. Set to a hostname, they also need a **complete certificate chain including the root** certificate. The easiest way is the Mosquitto broker add-on with a second listener on port 7006:

1. Get a certificate for a hostname that points to your Home Assistant, e.g. with the Let's Encrypt or DuckDNS add-on. Add the root certificate to the chain as described in the [certificate guide](https://github.com/robertzaage/GroBro/blob/main/CERTIFICATES.md).
2. In the Mosquitto add-on, add one login per device: the serial number as user name and `Growatt` as password. Add a separate login for GroBro.
3. Let Mosquitto listen with TLS on port 7006, see the [example setup](https://github.com/robertzaage/GroBro/blob/main/CONFIGURATION.md#path-a-home-assistant-add-on).

It's simpler without a hostname: set your device to the IP address of your Home Assistant and it accepts any certificate, also a self-signed one, see the [certificate guide](https://github.com/robertzaage/GroBro/blob/main/CERTIFICATES.md#broker-set-as-an-ip-address).

Some dataloggers (e.g. ShineWeLink, MIN TL-XH, MOD) are dropped by Mosquitto. For them use EMQX, see [troubleshooting](https://github.com/robertzaage/GroBro/blob/main/TROUBLESHOOTING.md#device-connects-but-mosquitto-drops-it).

## Configuration

| Option | What to enter |
|---|---|
| `SOURCE_MQTT_HOST`, `SOURCE_MQTT_PORT` | The broker your devices connect to, e.g. `homeassistant.local` and `7006` |
| `SOURCE_MQTT_TLS` | On |
| `SOURCE_MQTT_USER`, `SOURCE_MQTT_PASS` | The GroBro login on that broker |
| `TARGET_MQTT_HOST`, `TARGET_MQTT_PORT` | The broker Home Assistant uses, usually `homeassistant.local` and `1883` |
| `TARGET_MQTT_USER`, `TARGET_MQTT_PASS` | A login on that broker |

All other options are optional. `READ_ALL_INTERVAL` (e.g. `60`) is worth setting, so your controls always show the current values. Every option is explained in the [configuration guide](https://github.com/robertzaage/GroBro/blob/main/CONFIGURATION.md#environment-variable-reference).

## Point your device to the broker

Set the MQTT server of your device to your hostname and port 7006 in the ShinePhone app, see [Point your device to the broker](https://github.com/robertzaage/GroBro/blob/main/CONFIGURATION.md#point-your-device-to-the-broker). With `GROWATT_CLOUD` on, the ShinePhone app keeps working.

## Check that it works

Open the **GroBro** device in Home Assistant:

- `Device Broker` is connected
- `Broker Certificate` is `ok`
- `Devices` lists your devices after their first messages

Your Growatt devices then show up as their own devices. Controls stay empty until their values were read: press `Read All Values` on the device or set `READ_ALL_INTERVAL`.

## Help

- [Using GroBro in Home Assistant](https://github.com/robertzaage/GroBro/blob/main/HOME_ASSISTANT.md): Energy dashboard, smart meter readings, support bundle
- [Troubleshooting](https://github.com/robertzaage/GroBro/blob/main/TROUBLESHOOTING.md)
- Questions: [discussions](https://github.com/robertzaage/GroBro/discussions) or [#grobro:matrix.org](https://matrix.to/#/#grobro:matrix.org)
- Something wrong with a device: open an issue with a support bundle (`Create Support Bundle` on the GroBro device)

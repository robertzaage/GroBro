# GroBro

GroBro brings your Growatt devices into Home Assistant, locally and without the cloud. Your devices send their data to an MQTT broker on your network, GroBro decodes it and creates the devices in Home Assistant through MQTT discovery.

## Before you start

Growatt devices only connect to a broker **with TLS**. Set to the IP address of your Home Assistant, they accept any certificate, also a self-signed one. The easiest way is the Mosquitto broker add-on with a second listener on port 7006:

1. Give your Home Assistant a fixed IP address and create a self-signed certificate in `/ssl`, see the [example setup](https://github.com/robertzaage/GroBro/blob/main/CONFIGURATION.md#path-a-home-assistant-add-on).
2. In the Mosquitto add-on, add one login per device: the serial number as user name and `Growatt` as password. Add a separate login for GroBro.
3. Let Mosquitto listen with TLS on port 7006 with that certificate.

Set to a hostname instead, the devices need a certificate from a public CA like Let's Encrypt, a self-signed one is rejected, see the [certificate guide](https://github.com/robertzaage/GroBro/blob/main/CERTIFICATES.md).

Some dataloggers (e.g. ShineWeLink, MIN TL-XH, MOD) are dropped by Mosquitto. For them use EMQX, see [troubleshooting](https://github.com/robertzaage/GroBro/blob/main/TROUBLESHOOTING.md#device-connects-but-mosquitto-drops-it), or the built-in device broker below.

### Built-in device broker

Instead of the TLS listener in Mosquitto, GroBro can open the port for your devices itself. It also accepts the dataloggers Mosquitto drops:

1. Set `DEVICE_BROKER` to `builtin`.
2. In the **Network** section of the add-on, set a host port for `7006/tcp`, e.g. `7006`. If Mosquitto already listens on 7006, take another port.
3. Point your devices to the IP address of your Home Assistant and that port.

No certificate, no device logins and no `SOURCE_*` options are needed: GroBro creates a self-signed certificate, which devices set to an IP address accept. The Mosquitto add-on is still needed, for Home Assistant itself.

## Configuration

| Option | What to enter |
|---|---|
| `SOURCE_MQTT_HOST`, `SOURCE_MQTT_PORT` | The broker your devices connect to, e.g. `homeassistant.local` and `7006` |
| `SOURCE_MQTT_TLS` | On |
| `SOURCE_MQTT_USER`, `SOURCE_MQTT_PASS` | The GroBro login on that broker |
| `TARGET_MQTT_HOST` | Leave empty: GroBro uses the MQTT broker of Home Assistant with a login it gets from Home Assistant. Only fill in `TARGET_*` for another broker |

All other options are optional. Every option is explained in the [configuration guide](https://github.com/robertzaage/GroBro/blob/main/CONFIGURATION.md#environment-variable-reference).

## Point your device to the broker

Set the MQTT server of your device to the IP address of your broker (or of your Home Assistant with the built-in device broker) and port 7006, in the ShinePhone app or on openapi.growatt.com, see [Point your device to the broker](https://github.com/robertzaage/GroBro/blob/main/CONFIGURATION.md#point-your-device-to-the-broker). With `GROWATT_CLOUD` on, the ShinePhone app keeps working.

## Check that it works

Open the **GroBro** device in Home Assistant:

- `Device Broker` is connected
- `Broker Certificate` is `ok`
- `Devices` lists your devices after their first messages

Your Growatt devices then show up as their own devices. Controls stay empty until their values were read: GroBro reads them about 30 seconds after a device sends its first data and then every hour (`READ_ALL_INTERVAL`), or press `Read All Values` on the device.

## Help

- [Using GroBro in Home Assistant](https://github.com/robertzaage/GroBro/blob/main/HOME_ASSISTANT.md): Energy dashboard, smart meter readings, support bundle
- [Troubleshooting](https://github.com/robertzaage/GroBro/blob/main/TROUBLESHOOTING.md)
- Questions: [discussions](https://github.com/robertzaage/GroBro/discussions) or [#grobro:matrix.org](https://matrix.to/#/#grobro:matrix.org)
- Something wrong with a device: open an issue with a support bundle (`Create Support Bundle` on the GroBro device)

# Configuration

GroBro needs three things:

1. **A broker with TLS** that your Growatt devices send their data to
2. **Your devices pointing to that broker** instead of the Growatt Cloud
3. **GroBro**, which connects that broker to the broker Home Assistant uses

Pick the path that fits your setup:

- [Path A: Home Assistant add-on](#path-a-home-assistant-add-on), with the Mosquitto broker add-on. The easiest way if you run Home Assistant OS
- [Path B: Docker Compose](#path-b-docker-compose), a dedicated broker and GroBro next to an existing Home Assistant
- [Path C: Docker by hand](#path-c-docker-by-hand), the same with plain `docker run`

Then [point your device to the broker](#point-your-device-to-the-broker). [How it fits together](#how-it-fits-together) shows the whole setup in one diagram. All options are listed in the [option reference](#environment-variable-reference).

Devices set to the IP address of your broker accept any certificate, also a self-signed one. Then you don't need a DynDNS address or an open port, see [Certificates](CERTIFICATES.md#broker-set-as-an-ip-address).

Some dataloggers (e.g. ShineWeLink, MIN TL-XH, MOD) are dropped by Mosquitto. For them use EMQX as broker, with strict mode off since EMQX 6.3, see [troubleshooting](TROUBLESHOOTING.md#device-connects-but-mosquitto-drops-it).

## How it fits together

```mermaid
flowchart LR
    device["Growatt device<br/>NEO, NOAH, NEXA, datalogger"]
    subgraph broker["MQTT broker, e.g. Mosquitto"]
        tls["Port 7006<br/>with TLS"]
        plain["Port 1883<br/>without TLS"]
    end
    grobro["GroBro<br/>decrypts and decodes"]
    ha["Home Assistant"]
    other["ioBroker, Node-RED, …"]
    cloud["Growatt Cloud"]

    device <-->|"encrypted data and commands"| tls
    plain <-->|"device data in<br/>values and controls out"| grobro
    plain <-->|"auto-discovery, values, controls"| ha
    plain -.->|"optional, JSON state topic"| other
    grobro <-.->|"optional, GROWATT_CLOUD"| cloud

    classDef tlsPath fill:#2e9e5b33,stroke:#2e9e5b,stroke-width:2px
    classDef plainPath fill:#3b7dd833,stroke:#3b7dd8,stroke-width:2px
    classDef optional stroke-dasharray:4 3
    style broker fill:#8881,stroke:#888
    class device,tls tlsPath
    class plain,grobro,ha plainPath
    class other,cloud optional
    linkStyle 0 stroke:#2e9e5b,stroke-width:2px
    linkStyle 1,2 stroke:#3b7dd8,stroke-width:2px
```

Your device sends its data to a TLS port of your broker. GroBro reads it, decodes it and publishes the values back to the broker in the format of Home Assistant MQTT discovery. Controls take the same way back to the device. Nothing needs the internet.

With the [built-in device broker](#built-in-device-broker), GroBro takes the place of port 7006: your device connects to GroBro directly, and the broker only keeps port 1883 for GroBro and Home Assistant.

What you need:

- **A broker with a TLS port** for your devices. Set to the IP address of the broker, any certificate works, also a self-signed one. Set to a hostname, the device needs a certificate from a public CA, see [Certificates](CERTIFICATES.md).
- **A login per device** on that broker: the serial as user and `Growatt` as password. GroBro uses its own login.
- **GroBro** with `SOURCE_*` set to the broker of your devices and `TARGET_*` to the broker of Home Assistant. One broker for both is fine, as above: GroBro then uses the port without TLS for both. GroBro talks MQTT 5 to the device broker. Mosquitto and EMQX support it.
- **`AUTO_TIME_SYNC=true`** if your devices have no internet. Otherwise a NEO falls back to an old time and its daily energy never resets.

Optional:

- **Without Home Assistant**: GroBro publishes all values of a device as JSON to `homeassistant/grobro/<serial>/state`. Any MQTT client can subscribe to it.
- **Growatt Cloud**: with `GROWATT_CLOUD=true` GroBro forwards the messages, so the ShinePhone app keeps working.

## Built-in device broker

With `DEVICE_BROKER=builtin` GroBro opens the TLS port for your devices itself, so you don't need Mosquitto or EMQX for them. It also accepts the dataloggers Mosquitto drops (see [troubleshooting](TROUBLESHOOTING.md#device-connects-but-mosquitto-drops-it)). GroBro still needs the broker of Home Assistant: the add-on finds it by itself while `TARGET_MQTT_HOST` is empty, the container uses `TARGET_*`.

- Point your devices to the IP address of the GroBro host, port 7006. GroBro creates a self-signed certificate in its config folder, devices set to an IP address accept it.
- Devices set to a hostname need a certificate from a public CA: set `DEVICE_BROKER_CERT` and `DEVICE_BROKER_KEY`, in the add-on e.g. `/ssl/fullchain.pem` and `/ssl/privkey.pem`.
- Add-on: set a host port for `7006/tcp` in the **Network** section. If the Mosquitto add-on already uses 7006, pick another host port and set it on your devices.
- Container: publish port 7006, e.g. `-p 7006:7006`.
- `DEVICE_BROKER_ALLOW` limits the devices that may connect, by serial. Recommended if the port is reachable from the internet.

## Path A: Home Assistant add-on

Install GroBro from this repository (see the [README](README.md#installation-as-add-on)) and set up the Mosquitto broker add-on with a TLS listener on port 7006. Your devices are set to the IP address of your Home Assistant, so a self-signed certificate is enough: no domain, no DynDNS and no open port (see [Certificates](CERTIFICATES.md#broker-set-as-an-ip-address)).

Give your Home Assistant a fixed IP address, e.g. with a DHCP reservation in your router. The devices keep the address you enter and lose the connection when it changes.

### 1. Create a certificate
In the Terminal & SSH add-on, create a self-signed certificate in `/ssl`:

```bash
openssl req -x509 -newkey rsa:2048 -nodes -days 3650 -subj "/CN=grobro" \
  -keyout /ssl/grobro-key.pem -out /ssl/grobro-cert.pem
```

It is valid for ten years.

### 2. Set up the Mosquitto add-on
You just need to create a new user.
The username must be the serial number of your inverter. (If you are unsure, enable debug logging and check the logs while reconfiguring your inverter or Noah. You should see a line like `"checking auth cache for <username>"` in the logs.)

The password is **Growatt**.

With more than one device, create one user per device, each named after its serial with the password **Growatt**. GroBro itself only needs one user (`SOURCE_MQTT_USER`), it receives the messages of all devices on the broker. If a device is still missing, check the `Devices` attributes of the GroBro device in Home Assistant: a device that isn't listed there doesn't reach the broker, so check its server settings in the ShinePhone app.

In the add-on options, set the certificate file to `grobro-cert.pem` and the private key file to `grobro-key.pem` from step 1.

Start your MQTT server on port **7006**:
![Step 2](assets/example_setup_3.png)

### 3. Check the broker
You can use MQTT Explorer (https://github.com/thomasnordquist/MQTT-Explorer) for this. Connect to the IP address of your Home Assistant on port 7006 with **Encryption** enabled and **Validate certificate** disabled, the certificate is self-signed. If you can log in, everything is working correctly!

### 4. Configure GroBro

Set `SOURCE_MQTT_HOST` and `SOURCE_MQTT_PORT` to the IP address of your Home Assistant and port 7006 with `SOURCE_MQTT_TLS` on and the GroBro login, Leave `TARGET_MQTT_HOST` empty: the add-on then uses the MQTT broker of Home Assistant with a login it gets from Home Assistant. Only set `TARGET_*` for another broker. The documentation tab of the add-on walks you through it.

Then [point your devices to the broker](#point-your-device-to-the-broker) with the IP address of your Home Assistant and port 7006.

### Alternative: a hostname with a valid certificate

If your devices should reach the broker by name, e.g. from outside your network, they verify the certificate and need one from a public CA:

1. Get a certificate for a DynDNS address, e.g. with the DuckDNS add-on. It ends up in `/ssl/fullchain.pem` and `/ssl/privkey.pem`, use these files in step 2.
2. Open port **7006** in your router and redirect it to your Home Assistant. Example on a FritzBox:
   ![Open the port](assets/example_setup_1.png)
   An open port makes your broker reachable from the internet, so only allow the logins from step 2. To stay local instead, let a DNS server (like AdGuard) rewrite your `*.duckdns.org` address to the IP of your Home Assistant, then you don't need the open port.
3. In MQTT Explorer, enable **Validate certificate**. In GroBro and on your devices, use the hostname instead of the IP address.

## Path B: Docker Compose

The [authenticated Docker Compose example](examples/authenticated-compose/README.md) runs a dedicated TLS broker with logins and GroBro next to an existing Home Assistant broker. It keeps the GroBro data in a folder and verifies the broker certificate.

## Path C: Docker by hand

### 1. Certificates

If your devices use the IP address of the broker, create a self-signed certificate (see [Certificates](CERTIFICATES.md#broker-set-as-an-ip-address)):

```bash
openssl req -x509 -newkey rsa:2048 -nodes -days 3650 -subj "/CN=grobro" \
  -keyout privkey.pem -out fullchain.pem
```

If they use a hostname, take the `fullchain.pem` and `privkey.pem` of a certificate from a public CA, e.g. from certbot in `/etc/letsencrypt/live/<your-domain>/` (see [Certificates](CERTIFICATES.md#broker-set-as-a-hostname)).

### 2. Mosquitto TLS configuration

Create a Mosquitto config file:
```
# Listener on port 7006 for TLS
listener 7006

# Path to certs and key
certfile /mosquitto/certs/fullchain.pem
keyfile /mosquitto/certs/privkey.pem

# Allow anonymous connections
allow_anonymous true
```

### 3. Run the Mosquitto TLS container

Make sure your volume mounts place the certs and config properly:
```
/mosquitto
├── config
│   └── mosquitto.conf
├── certs
│   ├── fullchain.pem
│   └── privkey.pem
```

Now run the Mosquitto container like this and check the logs for any errors:
```bash
docker run --detach \
  --name mosquitto-tls \
  --publish 7006:7006 \
  --volume ./mosquitto-tls/conf:/mosquitto/config \
  --volume ./mosquitto-tls/data:/mosquitto/data \
  --volume ./mosquitto-tls/certs:/mosquitto/certs \
  docker.io/library/eclipse-mosquitto:latest
```

### 4. Run GroBro

This example demonstrates how to run the GroBro HA bridge with a dedicated TLS-secured Mosquitto instance for the Growatt device as the source, and a separate MQTT broker for Home Assistant as the target:
```bash
docker run --detach \
  --name grobro-bridge \
  --env SOURCE_MQTT_HOST=<source-mqtt-host> \
  --env SOURCE_MQTT_PORT=<source-mqtt-port> \
  --env SOURCE_MQTT_TLS=true \
  --env TARGET_MQTT_HOST=<target-mqtt-host> \
  --env TARGET_MQTT_PORT=<target-mqtt-port> \
  --volume ./grobro-config:/config \
  ghcr.io/robertzaage/grobro:latest
```

## Point your device to the broker

Your device has to send its data to your broker instead of `mqtt.growatt.com`. You need:

- **Address:** the IP address of your broker, or of the GroBro host with the [built-in device broker](#built-in-device-broker). Set to an IP address, the device accepts any certificate. A hostname only works with a certificate from a public CA, see [Certificates](CERTIFICATES.md).
- **Port:** the TLS port of your broker, usually `7006`. If you mapped it to another port on the host, use that one.
- **Password:** `growatt` followed by today's date, e.g. `growatt20261202`.

### Option A: ShinePhone app (Bluetooth)

The app connects to the device via Bluetooth, so you need to be close to it.

**NEO and NOAH:**

1. Open your plant and tap `My device list`.
2. Tap the datalogger and choose `Configure`.
3. Leave the Wi-Fi as it is and tap `Advanced`.
4. Open `Server settings` and tap the lock button.
5. Enter the password and tap `Unlock`.
6. Enter the address and port and tap `Save`.

<table>
  <tr>
    <td><img src="assets/shinephone/shinephone-1-plant.png" width="180" alt="Step 1: My device list"></td>
    <td><img src="assets/shinephone/shinephone-2-configure.png" width="180" alt="Step 2: Configure"></td>
    <td><img src="assets/shinephone/shinephone-3-advanced.png" width="180" alt="Step 3: Advanced"></td>
  </tr>
  <tr>
    <td><img src="assets/shinephone/shinephone-4-unlock.png" width="180" alt="Step 4: lock button"></td>
    <td><img src="assets/shinephone/shinephone-5-password.png" width="180" alt="Step 5: password and Unlock"></td>
    <td><img src="assets/shinephone/shinephone-6-server.png" width="180" alt="Step 6: address, port and Save"></td>
  </tr>
</table>

**NEXA:** go to `Grohome`, tap `+` in the upper right corner, then `Add device` → `Balcony storage` → `Nexa` and select your device. Open `Advanced` and continue with steps 4 to 6.

### Option B: openapi.growatt.com

This works without being near the device, but only while it's online, so not at night.

![Step 1](assets/config_dashboard.png)

Open [openapi.growatt.com](https://openapi.growatt.com), click `All Devices` in the `My Photovoltaic Devices` section, select your device and click `Datalogger Setting`.

![Step 2](assets/config_menu.png)

Enter the password. Then select `Set IP` for an IP address or `Set Domain` for a hostname, enter the address and save, and select `Port`, enter the port and save again. Address and port have to be saved separately.

### After saving

- The device switches within a few minutes, or after a restart of the datalogger. Until then it still shows `mqtt.growatt.com`, also if the change was accepted. It may take more than one attempt.
- While the device still talks to the Growatt Cloud, the cloud can set the old server back. Block `mqtt.growatt.com` for the device (e.g. in your router or DNS filter) until it shows up in GroBro. After that, `GROWATT_CLOUD_CONFIG_FILTER` keeps the cloud from changing the settings, also with `GROWATT_CLOUD` on.
- Check the GroBro device in Home Assistant: your device is listed under `Devices` after its first messages.

## Environment Variable Reference

The container is configured via environment variables. The Home Assistant add-on exposes the most common ones in its configuration UI, options marked with ⚙️ are only available as environment variables for now.

### Brokers

| Variable | Required | Default | Description |
|---|---|---|---|
| `SOURCE_MQTT_HOST` | ✅ | `localhost` | Hostname or IP of the source MQTT broker your Growatt devices connect to |
| `SOURCE_MQTT_PORT` | ✅ | `1883` | Port of the source MQTT broker |
| `SOURCE_MQTT_TLS` | | `false` | Set to `true` to connect to the source broker via TLS |
| `SOURCE_MQTT_TLS_VERIFY` ⚙️ | | `false` | Set to `true` to verify the certificate and hostname of the source broker. Requires TLS, see [below](#optional-mqtt-tls-verification) |
| `SOURCE_MQTT_CA_FILE` ⚙️ | | | Optional PEM CA bundle inside the container. A relative path is resolved against `/config`. Requires TLS verification |
| `SOURCE_MQTT_USER` | | | Username for the source broker |
| `SOURCE_MQTT_PASS` | | | Password for the source broker |
| `TARGET_MQTT_HOST` | ✅ | source host | Hostname or IP of the target MQTT broker used by Home Assistant. In the add-on: empty (or `auto`) uses the MQTT broker of Home Assistant with its port and a login from Home Assistant |
| `TARGET_MQTT_PORT` | ✅ | source port | Port of the target MQTT broker |
| `TARGET_MQTT_TLS` | | source setting | Set to `true` to connect to the target broker via TLS |
| `TARGET_MQTT_TLS_VERIFY` ⚙️ | | `false` | Same as `SOURCE_MQTT_TLS_VERIFY` for the target broker, not inherited from the source |
| `TARGET_MQTT_CA_FILE` ⚙️ | | | Same as `SOURCE_MQTT_CA_FILE` for the target broker, not inherited from the source |
| `TARGET_MQTT_USER` | | source user | Username for the target broker |
| `TARGET_MQTT_PASS` | | source password | Password for the target broker |
| `MQTT_CLIENT_SUFFIX` ⚙️ | | | Suffix for the MQTT client IDs, allows running multiple GroBro instances against the same broker (e.g. prod and test) |

### Built-in device broker

| Variable | Required | Default | Description |
|---|---|---|---|
| `DEVICE_BROKER` | | `external` | `external`: your devices connect to Mosquitto or EMQX (`SOURCE_*`). `builtin`: GroBro opens the TLS port for your devices itself, see [above](#built-in-device-broker) |
| `DEVICE_BROKER_PORT` ⚙️ | | `7006` | Port of the built-in device broker. In the add-on it stays 7006, change the host port in the **Network** section instead |
| `DEVICE_BROKER_CERT` | | | Certificate (PEM) of the built-in device broker. Empty: a self-signed certificate in `/config/device_broker`, enough for devices set to an IP address |
| `DEVICE_BROKER_KEY` | | | Private key (PEM) for `DEVICE_BROKER_CERT` |
| `DEVICE_BROKER_ALLOW` | | | Serials allowed to connect, comma separated. Empty: every device |

### Growatt Cloud

| Variable | Required | Default | Description |
|---|---|---|---|
| `GROWATT_CLOUD` | | `false` | Set to `true` to forward messages to and from the Growatt Cloud, so the ShinePhone app keeps working. A comma-separated list of serials (e.g. `QMN000ABC1D2E3FG,0PVP0000TEST0001`) only forwards these devices |
| `GROWATT_CLOUD_CONFIG_FILTER` | | `false` | Set to `true` to stop forwarding config messages, so the Growatt Cloud can't change datalogger settings |

### Home Assistant

| Variable | Required | Default | Description |
|---|---|---|---|
| `HA_BASE_TOPIC` | | `homeassistant` | Base topic for Home Assistant auto-discovery and states |
| `DEVICE_TIMEOUT` | | `0` | Seconds without data until a device is considered offline. `0` disables availability tracking, `300` or more is recommended |
| `AVAILABILITY_SENSOR` | | `false` | Requires `DEVICE_TIMEOUT`. Set to `true` to get a dedicated `Online` sensor instead of marking all entities as unavailable |
| `PUBLISH_SENSORS_RETAINED` | | `false` | Set to `true` to publish sensor states with the MQTT retain flag, so Home Assistant gets the last state right after its own restart instead of showing "unknown" until the device sends new data. A retained message is overwritten as soon as an incomplete payload is published, so this alone does not keep values missing from a device's data, see `KEEP_LAST_VALUES` |
| `KEEP_LAST_VALUES` | | `false` | Set to `true` to keep the last known value of a sensor that is missing from a device's data (e.g. a disconnected battery) instead of showing "unknown". State-like values (SoC, battery voltages, status) are also restored after a restart. Live readings (power, current, voltage, frequency, load) drop to 0 after 3 messages without them or on `DEVICE_TIMEOUT`, and are not restored after a restart. Absent temperature sensors show "unknown". Energy counters are never affected |
| `FILTER_DATA_GLITCHES` | | `false` | Set to `true` to suppress energy counters dropping after a device reconnects |

### Devices

| Variable | Required | Default | Description |
|---|---|---|---|
| `MAX_SLOTS` | | `1` | Number of time slots shown for NOAH and NEXA (up to 9) |
| `MAX_BAT` | | `auto` | Number of battery packs shown in Home Assistant. `auto` uses the battery count reported by the device; it only ever grows and is persisted, so a disconnected battery keeps its entities (and its last known values with `KEEP_LAST_VALUES`). Set a number (e.g. `1`) to override, which also removes the entities of batteries above it |
| `KEEP_BATTERY_POSITION` | | `false` | Set to `true` to keep every NOAH or NEXA battery pack in its slot (`Battery 2`, `3`, ...) by its serial, also when the device renumbers the packs after one dropped out. A pack that is offline leaves its slot `unknown`, or with its last values with `KEEP_LAST_VALUES`. Experimental |
| `READ_ALL_INTERVAL` | | `60` | Read all settings of your devices every given number of minutes, like the `Read All Values` button, so your controls always show the current values. Each device is also read once shortly after it sends its first data. Devices that sent no data for 15 minutes, like a NEO at night, are skipped. `0` turns it off, the minimum is `5` |
| `AUTO_TIME_SYNC` | | `false` | Set to `true` to synchronize the clock of your devices when a device sends again after a pause of 15 minutes, and at 00:00 and 12:00 for devices that are awake. Without it, a NEO without cloud falls back to an old time every morning and its daily energy never resets. This is the default of every device, its `Auto Time Sync` switch overrides it |
| `TZ` | | | Time zone (e.g. `Europe/Berlin`) used by the `Sync Time` button and `AUTO_TIME_SYNC` |

### Smart meter readings (NOAH, NEXA)

| Variable | Required | Default | Description |
|---|---|---|---|
| `METER_TOPIC` | | | MQTT topic on the Home Assistant broker where your meter publishes the power at the grid connection in W (positive import). GroBro passes it to the `Smart Mode` of `METER_DEVICE`, see [Smart meter readings](HOME_ASSISTANT.md#smart-meter-readings-for-noah-and-nexa). Experimental |
| `METER_JSON_PATH` | | | Path to the power value in a JSON payload, e.g. `total_act_power` (Shelly Pro 3EM) or `ENERGY.Power` (Tasmota). Empty for a plain number |
| `METER_DEVICE` | | | Serial of the NOAH or NEXA that receives the readings |
| `METER_INVERT` | | `false` | Set to `true` if your meter reports export as positive |

### Diagnostics

| Variable | Required | Default | Description |
|---|---|---|---|
| `LOG_LEVEL` | | `ERROR` | `ERROR`, `INFO` or `DEBUG`. The `Debug Logging` switch of the GroBro device turns on `DEBUG` until you turn it off or GroBro restarts |
| `DUMP_MESSAGES` | | `false` | Set to `true` to save every received message to `/config/dump` for in-depth inspection |
| `UPDATE_CHECK` ⚙️ | | `false` | Set to `true` to show an update entity on the GroBro device when a new GroBro release is available. GroBro then asks GitHub once a day. The add-on doesn't need it, Home Assistant shows add-on updates itself |

GroBro persists the device configs, the devices it detected behind dataloggers, the battery count, the last known sensor values (with `KEEP_LAST_VALUES`), support bundles and, with `DUMP_MESSAGES`, message dumps under `/config`. The Home Assistant add-on mounts this automatically; when running the plain Docker image, mount a volume to `/config` (e.g. `--volume ./grobro-config:/config`) so this data survives a container restart.

### Running the container as another user

The container runs as root by default. To run it as another user, pass `--user 1000:1000` (or `user:` in Compose) and make sure the folder mounted at `/config` belongs to that user. Existing folders created by an earlier root container need a `chown` first.

## Optional MQTT TLS verification

GroBro connects to your brokers via TLS without verifying their certificates by default. You can enable verification independently for the source and target brokers:

```yaml
# Docker Compose environment example
environment:
  SOURCE_MQTT_HOST: mqtt.example.com
  SOURCE_MQTT_PORT: "7006"
  SOURCE_MQTT_TLS: "true"
  SOURCE_MQTT_TLS_VERIFY: "true"
```

Use a hostname matching the broker certificate. When no CA file is specified,
Python uses the container's default trusted CA store. For a private CA, put its
PEM trust bundle into the volume mounted at `/config` and set
`SOURCE_MQTT_CA_FILE` to its path relative to that folder (e.g. `ca.pem` for
`/config/ca.pem`), or mount it anywhere else read-only and use the absolute
path inside the container. The target broker has the equivalent `TARGET_`
options. Verification and CA settings are independent and are not inherited
from the source broker. A CA file replaces the default trust store for that
connection.

In the add-on, `/config` is the add-on's own config folder. You find it as
`addon_configs/<id>_grobro` via the Samba or File editor add-on. Put the CA file
there and set a relative path, e.g. `ca.pem`.

Verification is disabled by default for compatibility. When enabled, an invalid
certificate, hostname mismatch or unreadable CA file fails the connection/setup;
there is no automatic insecure fallback. Verification with TLS disabled, or a CA
file without verification, is rejected. The Growatt cloud forwarding connection
and inverter-to-broker TLS behavior are unchanged. These options are not yet
exposed through the Home Assistant add-on configuration UI.

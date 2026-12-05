# Home Assistant integration

How GroBro presents devices in Home Assistant. For setup and architecture see [DEVELOPMENT.md](../DEVELOPMENT.md).

## MQTT discovery

GroBro uses the **device-based** MQTT discovery format, where a single JSON payload
contains all sensors and controls for a device under a `cmps` key.

### Discovery topic

```
homeassistant/device/<device_id>/config
```

### Payload structure

```json
{
  "dev": {
    "identifiers": ["QMN000ABC1D2E3FG"],
    "name": "Growatt QMN000ABC1D2E3FG",
    "manufacturer": "Growatt",
    "model": "NEO-series (MIN-XH)",
    "serial_number": "QMN000ABC1D2E3FG",
    "sw_version": "1.0.0",
    "hw_version": "V1.0",
    "via_device": "grobro_bridge"
  },
  "avty": [
    { "t": "homeassistant/grobro/QMN000ABC1D2E3FG/availability" },
    { "t": "homeassistant/grobro/bridge/availability" }
  ],
  "avty_mode": "all",
  "o": { "name": "grobro", "sw": "3.1.0", "url": "https://github.com/robertzaage/GroBro" },
  "cmps": {
    "grobro_QMN000ABC1D2E3FG_Ppv": {
      "platform": "sensor",
      "name": "PV Power",
      "unique_id": "grobro_QMN000ABC1D2E3FG_Ppv",
      "state_topic": "homeassistant/grobro/QMN000ABC1D2E3FG/state",
      "value_template": "{{ value_json['Ppv'] }}",
      "device_class": "power",
      "unit_of_measurement": "W",
      "state_class": "measurement",
      "suggested_display_precision": 1
    },
    "grobro_QMN000ABC1D2E3FG_serial": {
      "platform": "sensor",
      "name": "Device SN",
      "entity_category": "diagnostic",
      "state_topic": "homeassistant/grobro/QMN000ABC1D2E3FG/serial",
      "unique_id": "grobro_QMN000ABC1D2E3FG_serial"
    },
    "grobro_QMN000ABC1D2E3FG_cmd_read_all": {
      "platform": "button",
      "name": "Read All Values",
      "unique_id": "grobro_QMN000ABC1D2E3FG_cmd_read_all",
      "command_topic": "homeassistant/button/grobro/QMN000ABC1D2E3FG/read_all/read"
    }
  }
}
```

### Built-in controls

| Component | Name | Purpose |
|-----------|------|---------|
| Button | `read_all` | Read all holding registers + config registers |
| Button | `restart_datalogger` | Restart the datalogger (register 32, value 1) |
| Button | `sync_time` | Synchronise datalogger clock (register 31) |
| Switch | `auto_time_sync` | Automatic clock sync of this device, `AUTO_TIME_SYNC` is the default, the setting is kept in `time_sync.json` (`grobro/ha/time_sync.py`) |
| Number / Text / Sensor | *config registers* | Datalogger settings (update interval, MQTT host and port, Wi-Fi signal, etc.) |
| Number / Select / Time | *holding registers* | Writable holding registers (slots, charge limits, output power, etc.) |
| Switch | *boolean registers* | On/off toggles mapped to 1/0 values |
| Sensor | `serial`, `type`, `fw_version` | Device SN, device type and combined firmware version (diagnostic) |
| Binary sensor | `online` | Only with `DEVICE_TIMEOUT > 0` and `AVAILABILITY_SENSOR=true` (diagnostic) |
| Number / Button | `meter_reading` | NOAH and NEXA only: smart meter reading from HA and withdrawing it, see 5.9 |

Sensors with a unit get `suggested_display_precision` from their scaling (`display_precision()`),
e.g. 1 for a multiplier of 0.1, so HA doesn't show floating point noise like `230.10000001`.

### Command register iteration

`iter_command_registers(known_registers)` yields a dict for every writable holding register
and config register that is published to HA. This drives the dynamic generation of
command topics in HA discovery. Each yielded entry contains `name`, `ha` (the Home Assistant
model), `topic_root`, `cmd_id`, `state_id` and `is_config`.

### Energy glitch filter state tracking

When `FILTER_DATA_GLITCHES` is enabled, `publish_input_register` stores the last published
value for every `total_increasing` sensor in `_last_energy_values[device_id, key]`. If a
new value is lower than the stored value, it's replaced with the stored value (suppressing
the glitch). The dict is in-memory only and resets on restart.

### Entity migration

The `_migrate_entity_discovery` method publishes `{"migrate_discovery": True}` for legacy
entity-based discovery topics, causing Home Assistant to delete the old entities after a
version upgrade. This is called once per device on each discovery publication.

### Availability and Home Assistant restarts

Every device has two availability topics combined with `avty_mode: all`: its own
`<base>/grobro/<device_id>/availability` (device timeout) and `<base>/grobro/bridge/availability`
for GroBro itself (`bridge_<suffix>` with `MQTT_CLIENT_SUFFIX`, so instances don't affect each
other). GroBro publishes `online` on connect, `offline` on stop and registers `offline` as MQTT
last will, so all entities become unavailable when GroBro stops or loses its connection. The
broker doesn't send the last will on a clean disconnect, that's why `stop()` publishes it itself.

GroBro subscribes to Home Assistant's birth topic `<base>/status`. On `online` it republishes the
discovery of all known devices (without clearing it) and the last state of every device, so
entities don't stay unknown until the next device message.

### Combined status sensor

Devices with `Inverter_Status` or `System_Status` and `Derating_Mode` or `Fault_code` get a
synthetic `Status_Summary` entity, e.g. `Normal – Grid voltage high` or
`Fault – PV isolation low (26)`. Fault and warning texts live in `grobro/model/growatt_codes.py`
per register map. Only add tables from official Growatt documents there: the protocol documents
(SPH/SPA, SPF) or the troubleshooting tables of the manuals (TL-X, TL-XH and MOD fault and warning
main codes 3105/3106, from the MOD TL3-XH manual). Codes without a known text are shown as
`Code <n>` or `Warning <n>`. The NEO has no table, its codes stay raw.

### Smart meter readings (NOAH, NEXA)

The `Smart Meter Reading` number writes holding registers 310-312 with one `0x10` write
(`make_meter_reading_command`), the way the Growatt Cloud does (fixture
`NoahPresetMultiple_310-312.bin`): 310 holds the magnitude of an export, 311 of an import, 312 is 1
for a valid reading. The NEXA gets 309-312 with 0 in 309, the block a datalogger writes for a
paired meter, because it dropped 310-312 (#258). All zero withdraws it (`Clear Smart Meter Reading`). The commands are handled
before the holding register lookup in `_handle_command`, they have no state topic and no read-back.
The device drops a reading after about 120 s and reports in input register 6 whether it holds one.
The `Smart Meter Reading` control never repeats a reading by itself: only the sender of the
measurement knows it is current. Both ways pass at most one reading per device every
`METER_MIN_INTERVAL` (`_write_meter_reading`), the latest wins: the NEXA confirms about one write
every 4-5 s and faster writes pile up in the datalogger (#258).

With `METER_TOPIC`, `MeterMixin` (`grobro/ha/meter.py`) subscribes to the meter topic on the Home
Assistant broker and is that sender itself. It parses a plain number or a JSON value
(`METER_JSON_PATH`, dot path with list indices), sends a new reading at most every
`METER_MIN_INTERVAL` (5 s, the latest wins), repeats it every `METER_KEEPALIVE` (30 s) and stops
repeating once the last meter message is older than `METER_MAX_AGE` (60 s). On stop it withdraws
the reading. Only one device (`METER_DEVICE`) receives the readings: two devices following the same
reading would both correct the same difference and overshoot.

### Meter wired to the inverter (ShineWiLan-X2)

The meter values of msg type 0x0120 (see protocol.md) are published on their own topic
`homeassistant/grobro/<device>/meter/state` by `publish_meter`, because they arrive in their own
message and would otherwise replace the inverter values. Most inverters have no meter, so the meter
sensors are only added to the discovery once a device sent meter values. `METER_DEVICES` keeps
these devices in `detected_devices.json`, so the discovery doesn't change after a restart. Which
sign of `meter_power` means export isn't confirmed yet.

### The GroBro device and the support bundle

`BridgeMixin` publishes the discovery of the GroBro device (`<base>/device/grobro_bridge/config`,
suffixed with `MQTT_CLIENT_SUFFIX`) on connect and after HA restarts, and its state every
60 seconds to `<base>/grobro/grobro_bridge/state` (counts) and `.../devices` (attributes per
device). The numbers come from the `BridgeStats` both clients share (wired in `ha_bridge.py`).
Every Growatt device references it as `via_device`. Its `Debug Logging` switch
(`<base>/switch/grobro/grobro_bridge/debug_logging/set`) calls `support.set_debug_logging()`,
which sets the console handler to DEBUG until it is turned off or GroBro restarts.

With `UPDATE_CHECK` (container installs, `run.sh` sets `GROBRO_ADDON` in the add-on, where it is
never active), `UpdateMixin` (`grobro/ha/update.py`) adds a notify-only `update` component to the
GroBro device. It asks the GitHub releases API 60 s after start and then once a day and publishes
`installed_version`, `latest_version`, `release_url` and the start of the release notes to
`<base>/grobro/<bridge_id>/update`. Without the option the component is published as
`{"platform": "update"}`, which removes an entity that was enabled before.

With TLS to the device broker, `CertificateMonitor` (`grobro/certcheck.py`) connects to it at start
(after 5 s, in the background) and every 12 hours without verification, reads the presented chain
(`get_unverified_chain`, Python 3.13+, older versions only see the server certificate) and parses
expiry, names and key type with a minimal DER reader, so no extra dependency is needed. The result
lands in `BridgeStats.broker_certificate` and is published with the bridge state (`certificate`,
`certificate_expires`) and as attributes on `<base>/grobro/<bridge_id>/certificate`. Growatt dataloggers
skip the verification when set to an IP address, so before publishing, `certcheck.for_devices` looks at
the broker host in the config of every device (`remote_ip`, else `remote_url`). When all known hosts
are IP addresses, the status is `ok` and `verified_by_devices` is `false`, and the monitor doesn't log
a warning. The test
certificates in `tests/data/certs` (test CA, EC server key) only exist for the tests.

The grobro client records the last 50 register frames of every device (also unknown ones) before
identifying it, and with `GROWATT_CLOUD` the last 50 Modbus frames the cloud sent to each device
(`BridgeStats.cloud_frames`, recorded in `forward.py`). The last 20 messages GroBro doesn't decode go
into `unknown_frames`, with every text run of 4 or more characters after the msg type replaced by `X`,
because they could hold Wi-Fi names or passwords. Config messages are never recorded. The `Create Support Bundle` button
(`<base>/button/grobro/grobro_bridge/support_bundle/set`) builds a JSON file in
`<CONFIG_DIR>/support` with the safe options (`SAFE_SETTINGS`), the last states, holding values and
frames per device, and the last 300 log lines from `support.LOG_RECORDER` (INFO and above; the
root logger runs at INFO at least, the console handler keeps `LOG_LEVEL`). The recorder stays at
INFO with `Debug Logging` too: debug lines contain raw frames and config values the anonymizer
can't mask, so those are only logged at DEBUG. `Anonymizer` masks device ids, inverter serials, serials in the frame headers and
string values containing digits (battery serials) with same-length values, so the frames keep
their layout, plus serial-like ASCII runs in the frames. In log lines it also replaces the
configured broker hosts, users and passwords and IPv4 addresses. When adding options or values that may contain secrets or identifiers, check they
are not part of the bundle.

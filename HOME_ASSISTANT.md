# Using GroBro in Home Assistant

GroBro creates its devices in Home Assistant through MQTT discovery, there is nothing to set up in Home Assistant besides the MQTT integration. This guide covers what you can do with them.

- [The GroBro device](#the-grobro-device)
- [Controls without a value](#controls-without-a-value)
- [Energy dashboard](#energy-dashboard)
- [Smart meter readings for NOAH and NEXA](#smart-meter-readings-for-noah-and-nexa)
- [Blueprints](#blueprints)
- [Dashboard examples](#dashboard-examples)
- [Support bundle](#support-bundle)

## The GroBro device

Besides your Growatt devices GroBro adds a device called **GroBro**. Your Growatt devices are shown as connected through it.

| Entity | Meaning |
|---|---|
| Version | The running GroBro version |
| Device Broker | Whether GroBro is connected to the broker your devices send to |
| Devices | How many devices sent data since GroBro started. Its attributes list each device with its detected type, inverter serial, last message and decoding errors |
| Messages Received | Messages received from your devices since GroBro started |
| Decode Errors | Messages GroBro could not process. If this keeps growing, please open an issue with a support bundle |
| Started | When GroBro was started |
| Broker Certificate | Only with TLS to the device broker: `ok`, `expires_soon` (less than 14 days), `expired`, `root_missing` (the broker doesn't send the root certificate, which Growatt devices need) or `unreachable`. Its attributes show the expiry, the certificate chain and the key type (RSA or ECDSA) |
| Update | Container only, with `UPDATE_CHECK=true`: shows when a new GroBro release is available, with a link to its release notes. Update the container yourself, the add-on gets its updates from Home Assistant |
| Broker Certificate Expires | When the certificate of the device broker expires, e.g. for a reminder automation |
| Create Support Bundle | Writes a support bundle, see [below](#support-bundle) |
| Last Support Bundle | File name of the last support bundle |

GroBro checks the certificate at start and every 12 hours, the same way your devices see it. A renewal that left out the root certificate shows up here before your devices disconnect.

If a device doesn't show up, check `Device Broker` and the `Devices` attributes first: when the device isn't listed there, it doesn't reach the broker and the problem is on the network or broker side (see [TROUBLESHOOTING.md](TROUBLESHOOTING.md)).

## Controls without a value

Growatt devices don't send their settings by themselves, so controls like `Slot 1 Power` or `Output Power Limit` stay empty until they are read. Press `Read All Values` on the device, or set `READ_ALL_INTERVAL` (e.g. `60`) so GroBro reads them every hour and once shortly after a device sends its first data.

## Energy dashboard

Pick these sensors in **Settings → Dashboards → Energy**. Counters that reset at midnight (`... today`) work as well, Home Assistant handles the reset.

| Device | Solar production | Grid consumption | Return to grid | Battery charge | Battery discharge |
|---|---|---|---|---|---|
| NEO | `Total generate energy` | – | – | – | – |
| NOAH | `PV energy today` | – | – | – | – |
| NEXA | `PV energy total` | – | – | `Battery charge energy today` | `Battery discharge energy today` |
| SPF | `PV1 energy total`, `PV2 energy total` | `AC charge total` (grid charging only) | `Export to grid total` | `Battery charge energy total` | `Battery discharge total` |
| TL-XH2, MIN, MOD, MID, SPH, SPA | `PV energy total` | `Lifetime grid import` | `Lifetime grid export` | `Lifetime battery charged` | `Lifetime battery discharged` |

Balcony devices (NEO, NOAH, NEXA) don't measure the grid connection. Use the sensors of your smart meter for grid consumption and return to grid.

## Smart meter readings for NOAH and NEXA

> **Experimental.** This passes readings to the device the way the Growatt Cloud and a Growatt smart meter do. It was verified on a NEXA 2000, the NOAH support is based on the writes of the Growatt Cloud.

NOAH and NEXA have a **Smart Mode** (slot mode `Smart Mode`), in which they follow the power at your grid connection by themselves. Normally that needs a Growatt smart meter. With GroBro you can pass the readings of any meter you already have in Home Assistant instead, e.g. a Shelly, a Tibber Pulse or a P1 reader.

There are two ways: GroBro reads the meter from MQTT itself, or a Home Assistant automation passes the value.

### Option A: from MQTT, without an automation

If your meter publishes to the Home Assistant broker (e.g. a Shelly with MQTT enabled, Tasmota or a P1 reader), set these options:

| Option | Example | Meaning |
|---|---|---|
| `METER_TOPIC` | `shellypro3em/status/em:0` | Topic with the power at your grid connection |
| `METER_JSON_PATH` | `total_act_power` | Path to the value in a JSON payload (Tasmota: e.g. `ENERGY.Power`), empty for a plain number |
| `METER_DEVICE` | `0HVRXXXXXXXXXXXX` | Serial of the NOAH or NEXA, only one device |
| `METER_INVERT` | `false` | `true` if your meter reports export as positive |

GroBro passes each new value (at most every 2 seconds) and repeats it every 30 seconds. When the meter stops publishing for a minute, GroBro stops repeating the last value, so the device falls back after about two minutes instead of acting on an old reading. When GroBro stops, it withdraws the reading. Don't use the automation below at the same time.

### Option B: with an automation

Import the blueprint [![Import blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Frobertzaage%2FGroBro%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fgrobro%2Fmeter_reading.yaml) or set up the automation yourself. GroBro adds two entities for this:

- `Smart Meter Reading`: the power at your grid connection in W, **positive for import, negative for export**
- `Clear Smart Meter Reading`: withdraws the reading

The device uses a reading for about two minutes. An automation has to send the current value whenever it changes and at least every 30 seconds:

```yaml
alias: Pass grid power to the NEXA
mode: single
max_exceeded: silent
triggers:
  - trigger: state
    entity_id: sensor.grid_power # your meter, positive import, negative export, in W
  - trigger: time_pattern
    seconds: "/30"
conditions:
  - condition: template
    value_template: "{{ states('sensor.grid_power') | is_number }}"
actions:
  - action: number.set_value
    target:
      entity_id: number.growatt_0hvrxxxxxxxxxxxx_smart_meter_reading
    data:
      value: "{{ states('sensor.grid_power') | float | round(0) }}"
```

Then set the mode of your slot (e.g. `Slot 1 Mode`) to `Smart Mode`. The device only accepts `Smart Mode` while it has a reading and silently keeps `Load First` otherwise, so start the automation first.

Good to know:

- **Only send what your meter measures at the grid connection.** The device corrects its output by each reading, it doesn't treat it as a target. A fixed or made up value makes it ramp its output up or down until it hits a limit, including discharging the battery for a load that isn't there.
- The device follows a new reading within a few seconds, but it may take up to three minutes after switching to `Smart Mode` before it starts. Sending the same value again only keeps the reading alive, it has no other effect.
- In `Smart Mode` the slot power is ignored.
- If the readings stop, the device keeps its output for about two minutes and then falls back to `Default Out Power`, not to zero. `Smart Meter Connected` shows whether the device currently has a reading.
- To stop, switch the slot back to `Load First` and press `Clear Smart Meter Reading`.
- If you only want to set a fixed output, use `Load First` and the slot power instead, see [Zero export](CONFIGURATION.md#2-recommended-zero-export-setup-via-home-assistant).

## Blueprints

Ready-made automations you can import with one click. Home Assistant asks for the entities when you create an automation from them.

| Blueprint | What it does | |
|---|---|---|
| Zero export (NOAH, NEXA) | Adjusts `Slot 1 Power` to the power at your grid connection, so the battery covers your consumption without exporting. Set slot 1 to `Load First`, 00:00 to 23:59 and enabled once | [![Import blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Frobertzaage%2FGroBro%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fgrobro%2Fzero_export.yaml) |
| Smart meter reading (NOAH, NEXA) | Passes your meter to the `Smart Meter Reading` control, see [above](#option-b-with-an-automation). Experimental | [![Import blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Frobertzaage%2FGroBro%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fgrobro%2Fmeter_reading.yaml) |
| Fault notification | Notifies you when a device reports a fault or a new warning and when it's cleared, based on the `Fault` event entity of the device | [![Import blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Frobertzaage%2FGroBro%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fgrobro%2Ffault_notification.yaml) |

Devices with fault codes (inverters, SPF) have a `Fault` event entity: it fires `fault` with the code and text, `warning` with new warnings and `cleared`. You can also use it as a trigger in your own automations.

## Dashboard examples

Two dashboard views to start from: [balcony battery](docs/dashboards/balcony-battery.yaml) (NOAH, NEXA) and [inverter](docs/dashboards/inverter.yaml) (TL-XH, MIN, MOD, SPH). Replace `<serial>` with the serial of your device in lower case and paste the view in a dashboard (**Edit dashboard → three dots → Raw configuration editor**, under `views:`). If you renamed entities, adjust their IDs.

## Support bundle

Press **Create Support Bundle** on the GroBro device to write a file with everything needed to analyze a problem with a device:

- the GroBro version and your options without hosts, passwords and serials
- per device: the detected type, the last decoded values and settings and the last 50 raw register messages
- the last 300 log lines (info, warnings and errors), even if the log level is `ERROR`

Serials of your devices, inverters and batteries are masked (e.g. `QMN0XXXXXXXXX1`), as well as broker hosts, user names and IP addresses in the log lines. Messages with network settings (Wi-Fi, IP addresses, broker) are not included at all. The file is written to the `support` folder of the GroBro config folder:

- Add-on: `addon_configs/<id>_grobro/support` (reachable e.g. with the Samba or File editor add-on)
- Container: `support` in the volume mounted at `/config`

Please have a look at the file before you attach it to an issue.

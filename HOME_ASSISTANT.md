# Using GroBro in Home Assistant

GroBro creates its devices in Home Assistant through MQTT discovery, there is nothing to set up in Home Assistant besides the MQTT integration. This guide covers what you can do with them.

- [The GroBro device](#the-grobro-device)
- [Controls without a value](#controls-without-a-value)
- [Energy dashboard](#energy-dashboard)
- [Smart meter readings for NOAH and NEXA](#smart-meter-readings-for-noah-and-nexa)
- [Controlling NOAH, NEXA and NEO safely](#controlling-noah-nexa-and-neo-safely)
- [Blueprints](#blueprints)
- [Dashboard examples](#dashboard-examples)
- [Support bundle](#support-bundle)

## The GroBro device

Besides your Growatt devices GroBro adds a device called **GroBro**. Your Growatt devices are shown as connected through it.

| Entity | Meaning |
|---|---|
| Version | The running GroBro version |
| Device Broker | Whether GroBro is connected to the broker your devices send to, with the built-in device broker whether it listens |
| Devices | How many devices sent data since GroBro started. Its attributes list each device with its detected type, inverter serial, last message and decoding errors. With the built-in device broker also `connected` and `connected_since`, so a device that is logged in but sends nothing shows up too |
| Messages Received | Messages received from your devices since GroBro started |
| Decode Errors | Messages GroBro could not process. If this keeps growing, please open an issue with a support bundle |
| Started | When GroBro was started |
| Broker Certificate | Only with TLS to the device broker or with the built-in device broker: `ok`, `expires_soon` (less than 14 days), `expired`, `self_signed` (devices set to a hostname reject it) or `unreachable`. When all your devices are set to an IP address, it shows `ok`, because they don't check the certificate. Its attributes show the expiry, the certificate chain, the key type (RSA or ECDSA) and `verified_by_devices` |
| Update | Container only, with `UPDATE_CHECK=true`: shows when a new GroBro release is available, with a link to its release notes. Update the container yourself, the add-on gets its updates from Home Assistant |
| Broker Certificate Expires | When the certificate of the device broker expires, e.g. for a reminder automation |
| Create Support Bundle | Writes a support bundle, see [below](#support-bundle) |
| Debug Logging | Turns on `DEBUG` in the GroBro log, without a restart. It stays on until you turn it off or GroBro restarts, then `LOG_LEVEL` applies again. The support bundle keeps collecting info lines only, debug lines contain raw messages with serials |
| Last Support Bundle | File name of the last support bundle |

GroBro checks the certificate at start and every 12 hours, the same way your devices see it. An expiring certificate shows up here before your devices disconnect.

If a device doesn't show up, check `Device Broker` and the `Devices` attributes first: when the device isn't listed there, it doesn't reach the broker and the problem is on the network or broker side (see [TROUBLESHOOTING.md](TROUBLESHOOTING.md)).

## Clock of your devices

Without the Growatt Cloud nobody sets the clock of your devices. A NEO then starts with an old time every morning and its daily energy never resets. `Sync Time` on a device sets its clock once.

`Auto Time Sync` on a device does it automatically: when the device sends again after a pause of 15 minutes, e.g. a NEO in the morning, and at 00:00 and 12:00 while the device is awake. `AUTO_TIME_SYNC` sets the default for all devices, the switch of a device overrides it and is kept across restarts.

## Controls without a value

Growatt devices don't send their settings by themselves, so controls like `Slot 1 Power` or `Output Power Limit` stay empty until they are read. GroBro reads them about 30 seconds after a device sends its first data and then every hour while it sends data (`READ_ALL_INTERVAL`), or press `Read All Values` on the device to read them right away.

The weekday switches of a NEXA time slot (`Slot 1 Monday` etc.) are all on when the slot runs every day. The NEXA treats a slot without days as a daily one, so GroBro doesn't turn off the last day. To stop a slot, turn the slot off instead.

## Energy dashboard

Pick these sensors in **Settings → Dashboards → Energy**. Counters that reset at midnight (`... today`) work as well, Home Assistant handles the reset.

| Device | Solar production | Grid consumption | Return to grid | Battery charge | Battery discharge |
|---|---|---|---|---|---|
| NEO | `Total generate energy` | – | – | – | – |
| NOAH | `PV energy today` | – | – | – | – |
| NEXA | `PV energy total` | – | – | `Battery charge energy today` | `Battery discharge energy today` |
| SPF | `PV1 energy total`, `PV2 energy total` | `AC charge total` (grid charging only) | `Export to grid total` | – (see below) | `Battery discharge total` |
| TL-XH2, MIN, MOD, MID, SPH, SPA | `PV energy total` | `Lifetime grid import` | `Lifetime grid export` | `Lifetime battery charged` | `Lifetime battery discharged` |

On the SPF, `Battery charge energy today/total` (protocol V0.26) are hidden by default: an SPF 6000 ES PLUS sends other values in these registers. The Growatt portal shows the battery charge energy as `AC charge` + `PV energy`, so the sum of both in a **Combine the state of several sensors** helper gives the same value.

Balcony devices (NEO, NOAH, NEXA) don't measure the grid connection. Use the sensors of your smart meter for grid consumption and return to grid.

NOAHs stacked under a NEXA don't report their own values, the NEXA's `PV total power` includes their PV. To see it separately, enable the hidden `Stacked NOAH PV Power` sensor of the NEXA (experimental) and turn it into energy with an **Integral** helper (Settings → Devices & services → Helpers), which you can then add as solar production.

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

GroBro passes each new value (at most every 5 seconds, the NEXA can't take more) and repeats it every 30 seconds. When the meter stops publishing for a minute, GroBro stops repeating the last value, so the device falls back after about two minutes instead of acting on an old reading. When GroBro stops, it withdraws the reading. Don't use the automation below at the same time.

### Option B: with an automation

Import the blueprint [![Import blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Frobertzaage%2FGroBro%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fgrobro%2Fmeter_reading.yaml) or set up the automation yourself. GroBro adds two entities for this:

- `Smart Meter Reading`: the power at your grid connection in W, **positive for import, negative for export**
- `Clear Smart Meter Reading`: withdraws the reading

The device uses a reading for about two minutes. An automation has to send the current value whenever it changes and at least every 30 seconds. GroBro passes at most one reading every 5 seconds, always the newest one:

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
- If you only want to set a fixed output, use `Load First` and the slot power instead, see [Zero export](#zero-export).

**Community example:** [Controlling two NEXA/NOAH stacks with Home Assistant and GroBro](https://github.com/robertzaage/GroBro/discussions/294) (German). Includes surplus charging, load balancing and automatic switching between operating modes.

## Controlling NOAH, NEXA and NEO safely

### Frequent writes are safe
A common concern for users creating dynamic "Zero Export" automations in Home Assistant is that updating power limits every few seconds might destroy the device's Flash/EEPROM memory.

According to internal Growatt R&D information, **high-frequency Modbus writes for dynamic power control are 100% hardware-safe**, provided you use the Time Slot registers.

Both the Nexa 2000 and NOAH 2000 utilize a highly optimized **"Shadow RAM / Lazy Write"** mechanism. When GroBro sends a Modbus write command to the power settings, the MCU immediately applies this value to the volatile RAM, adjusting the output instantly *without* triggering physical EEPROM erase/write cycles. The system only commits these RAM values into the non-volatile EEPROM during a graceful system shutdown. Therefore, updating parameters like `slot1_power` every 30 seconds generates literally zero wear on the flash memory over the lifetime of the device.

### Zero export
To ensure a reliable and clean local control loop without relying on cloud APIs, the following setup is highly recommended by Growatt engineers for HA users. The [zero export blueprint](#blueprints) does the dynamic part for you:

**The Fail-Safe Baseline (Do this once):**
*   Set `default_power` (Reg 322) to a conservative, fixed value (e.g., 100W or 150W).
*   *Why?* Because dynamic values are only stored in RAM, a sudden power loss will wipe them. If the device reboots and Home Assistant is offline, the inverter will safely fall back to this basic household load baseline stored in the EEPROM.

**Configure Static Slot Parameters (Do this once):**
To keep Modbus traffic clean and reduce unnecessary bus load, configure the static parameters on Slot 1 just once:
*   `slot1_start_time` (Reg 254) = 00:00
*   `slot1_end_time` (Reg 255) = 23:59
*   `slot1_mode` (Reg 256) = 0 (Load First)
*   `slot1_enabled` (Reg 258) = 1 (ON)

**The Dynamic Control (Automation Loop):**
*   Let your Home Assistant automation continuously update **only** `slot1_power` (Reg 257) based on your local smart meter readings.
*   NEXA only: Values above 800W require the `Power+` switch (Reg 325) to be enabled, otherwise the device rejects them.

**Alternative: Smart Mode with your own meter (experimental):**
Instead of calculating the output yourself, you can pass the readings of your meter to the device and let its `Smart Mode` follow your grid connection, see [Smart meter readings for NOAH and NEXA](#smart-meter-readings-for-noah-and-nexa). Setting `slot1_power` yourself is more precise, the Smart Mode is simpler to set up.

### AC charging (NEXA)
Currently, dynamic adjustment of AC charging power (up to 700W) is handled entirely internally by the MCU via a closed-loop algorithm based on grid conditions. **There is no exposed Modbus register for third-party control over the AC charging limit.**

*   Do **not** attempt to reverse-engineer or force write custom values to the charging controller limits.
*   Accidentally bypassing the native BMS and charging electronics limits can result in catastrophic hardware failure, severe thermal runaway, or an explosion/fire hazard. Let the native electronics make the final call on charging.

*(Note: The technical insights in this section were provided by a Growatt employee acting out of personal enthusiasm for the Home Assistant community. Growatt does not officially support this project at this time, and these insights do not represent official company directives).*

### NEO inverter power switch
The NEO holding-register map exposes an **Inverter Power** switch on register 0 (function `0x06` Modbus write, value `0x0000` = OFF, `0x0001` = ON). This is the same command Growatt's cloud sends when the user taps on/off in ShinePhone, and it works against the local broker without an active cloud session.

Use it when you need a true off — the existing `output_power_limit` (Reg 3) enforces a hardware floor of ~30 W at 0 %, so it can't fully stop AC output. The on/off switch can.

Caveats:
*   EEPROM-wear characteristics of register 0 are not documented. Until verified, treat it as a coarse-grained control: occasional automation triggers (e.g., negative grid pricing, export caps), not high-frequency dynamic control. Use `output_power_limit` for continuous setpoint loops.
*   After an OFF, the inverter takes several seconds to actually drop AC output (cloud-style command propagation delay). The HA-side `Inverter_Status` sensor (`StandbyStatus`/`NormalStatus`) reflects the real state.

## Blueprints

Ready-made automations you can import with one click. Home Assistant asks for the entities when you create an automation from them.

| Blueprint | What it does | |
|---|---|---|
| Zero export (NOAH, NEXA) | Adjusts `Slot 1 Power` to the power at your grid connection, so the battery covers your consumption without exporting. Set slot 1 to `Load First`, 00:00 to 23:59 and enabled once | [![Import blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Frobertzaage%2FGroBro%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fgrobro%2Fzero_export.yaml) |
| Smart meter reading (NOAH, NEXA) | Passes your meter to the `Smart Meter Reading` control, see [above](#option-b-with-an-automation). Experimental | [![Import blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Frobertzaage%2FGroBro%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fgrobro%2Fmeter_reading.yaml) |
| Fault notification | Notifies you when a device reports a fault or a new warning and when it's cleared, based on the `Fault` event entity of the device | [![Import blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Frobertzaage%2FGroBro%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fgrobro%2Ffault_notification.yaml) |

Devices with fault codes (inverters, SPF) have a `Fault` event entity: it fires `fault` with the code and text, `warning` with new warnings and `cleared`. You can also use it as a trigger in your own automations.

## Dashboard examples

Two dashboard views to start from: [balcony battery](docs/dashboards/balcony-battery.yaml) (NOAH, NEXA) and [inverter](docs/dashboards/inverter.yaml) (TL-XH, MIN, MOD, SPH). Replace `<serial>` with the serial of your device in lower case and paste the view in a dashboard (**Edit dashboard → three dots → Raw configuration editor**, under `views:`). The IDs follow the scheme of new installs, devices added by older GroBro versions may use IDs like `sensor.<serial>_ppv`, and renamed entities have their own. Adjust them where needed.

## Support bundle

Press **Create Support Bundle** on the GroBro device to write a file with everything needed to analyze a problem with a device:

- the GroBro version and your options without hosts, passwords and serials. For the built-in device broker only whether you use your own certificate and how many serials are allowed, not the path or the serials
- per device: the detected type, the last decoded values and settings and the last 50 raw register messages, the firmware and model of the datalogger, and when its settings were last read and its clock last set
- with the built-in device broker, per device: whether it is connected, since when, its MQTT protocol and the deviations from the MQTT spec it showed (e.g. junk bytes in its topic)
- whether GroBro runs as add-on or container, the Python version, the time zone and the result of the certificate check (without the names in the chain)
- with `GROWATT_CLOUD`: the last 50 reads and writes the Growatt Cloud sent to each device
- the last 300 log lines (info, warnings and errors), even if the log level is `ERROR`

Serials of your devices, inverters and batteries are masked (e.g. `QMN0XXXXXXXXX1`), as well as broker hosts, user names and IP addresses in the log lines. Messages with network settings (Wi-Fi, IP addresses, broker) are not included at all. The file is written to the `support` folder of the GroBro config folder:

- Add-on: `addon_configs/<id>_grobro/support` (reachable e.g. with the Samba or File editor add-on)
- Container: `support` in the volume mounted at `/config`

Please have a look at the file before you attach it to an issue.

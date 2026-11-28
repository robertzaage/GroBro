# GroBro — Developer Documentation

## Table of Contents

1. [Architecture Overview](#1-architecture-overview)
2. [Message Protocol](#2-message-protocol)
3. [Register System](#3-register-system)
4. [Extending GroBro](#4-extending-grobro)
5. [HA MQTT Discovery](#5-ha-mqtt-discovery)
6. [Testing](#6-testing)
7. [CI / CD and Tooling](#7-ci--cd-and-tooling)
8. [Debugging](#8-debugging)

---

## 1. Architecture Overview

GroBro is a bidirectional MQTT bridge between Growatt energy devices and Home Assistant.
It receives encrypted telemetry from inverters and batteries, descrambles and decodes the
binary protocol, then republishes structured data for Home Assistant MQTT auto-discovery.
Commands flow in the opposite direction: a user toggles a switch in HA and GroBro translates
it back into a binary MQTT packet the device understands.

```mermaid
graph TD
    subgraph "Growatt Devices"
        NEO["NEO Inverter<br/>(QMN serial)"]
        NOAH["NOAH Battery<br/>(0PVP serial)"]
        NEXA["NEXA Battery<br/>(0HVR serial)"]
        SPF["SPF Inverter<br/>(HAQ serial)"]
        XH2["TL-XH2 Inverter<br/>(ZGQ serial)"]
        MOD["MOD Inverter<br/>(VWQ serial)"]
        SWX["ShineWeLink<br/>(RAQ serial)"]
        NEO_L["NEO 1000M-X<br/>(PTQ serial, via LoRa)"]
    end

    subgraph "Source MQTT"
        SRC_BROKER["Mosquitto"]
    end

    subgraph "GroBro Bridge"
        GC["grobro.Client<br/>descramble + route"]
        HC["ha.Client<br/>discovery + state"]
    end

    subgraph "Target MQTT (port 1883)"
        TGT_BROKER["Mosquitto"]
    end

    subgraph "Home Assistant"
        HA["MQTT Auto-Discovery"]
    end

    NEO --> SRC_BROKER
    NOAH --> SRC_BROKER
    NEXA --> SRC_BROKER
    SPF --> SRC_BROKER
    XH2 --> SRC_BROKER
    MOD --> SRC_BROKER
    SWX --> NEO_L --> SRC_BROKER
    SRC_BROKER --> GC
    GC --> HC
    HC --> TGT_BROKER
    TGT_BROKER --> HA
    HA -.->|commands| HC -.->|forward| GC -.-> SRC_BROKER
```

### ShineWeLink / LoRa bridge topology

When a ShineWeLink data logger (RAQ serial) is present, it bridges a NEO 1000M-X inverter
(PTQ serial) over LoRa radio. The data logger has its own wifi connection to the source MQTT
broker, and the inverter communicates with the logger wirelessly. This means:

- The MQTT topic contains the data logger serial (`c/33/RAQ0E8H042`).
- The FE19 config TLV contains the data logger's own serial — not the inverter's.
- NEO input/holding register data is wrapped in NOAH `0x0103` frames within the data logger's messages.
- The RAQ prefix routes through NEO register files via `get_known_registers()`. The PTQ prefix (NEO 1000M-X) is only handled in `grobro/client.py` config message processing, not in the register routing.

### Component responsibilities

| Layer | Module | Role |
|-------|--------|------|
| Bridge wiring | `grobro/ha_bridge.py` | Instantiates both clients, wires callbacks, runs the event loop |
| Options | `grobro/settings.py` | All options, read once from the environment. Modules use `settings.<NAME>`, tests patch `grobro.settings.<NAME>` |
| Device comms | `grobro/grobro/client.py` | Subscribes to `c/#`, descrambles, dispatches by message type to one `_handle_*` method each, sends commands on `s/33/` |
| Cloud forwarding | `grobro/grobro/forward.py` | Optional forwarding to and from the Growatt Cloud (`GROWATT_CLOUD`) |
| Parsing | `grobro/grobro/parser.py` | Config TLV parser, NOAH sub-parsers, unscramble |
| Packet building | `grobro/grobro/builder.py` | Scramble, CRC-16 append, hexdump |
| HA connection | `grobro/ha/client.py` | MQTT connection, availability, device configs. Combines the mixins below |
| HA discovery | `grobro/ha/discovery.py` | Discovery payload: controls, sensors, device info, entity migration |
| HA states | `grobro/ha/state.py` | Input and holding register values as states: enums, battery count, status sensor, glitch filter |
| Value cache | `grobro/ha/value_cache.py` | `KEEP_LAST_VALUES` and the persisted battery count |
| HA commands | `grobro/ha/commands.py` | Commands from HA, packed registers, config read sequencing, time sync |
| Firmware | `grobro/ha/firmware.py` | NOAH/NEXA firmware version composed like the ShinePhone app shows it |
| GroBro device | `grobro/ha/bridge.py` | The GroBro device in HA: version, broker connection, seen devices, support bundle button |
| Statistics | `grobro/stats.py` | `BridgeStats`, shared by both clients: messages, decoding errors, last seen, recorded frames |
| Support bundle | `grobro/support.py` | Frame recorder, anonymizer and the support bundle file |
| Version | `grobro/version.py` | GroBro version read from `config.yaml` |
| Registers | `grobro/model/*.json` + `growatt_registers.py` | Device register maps loaded from JSON at import time |
| Codes | `grobro/model/growatt_codes.py` | Fault and warning texts for the status sensor |
| Models | `grobro/model/*.py` | Pydantic models for device config, modbus messages, MQTT config |

### Data flow (read path)

```
Device → Source MQTT → grobro.Client._on_message
                         ├─ unscramble(msg.payload)
                         ├─ detect message type from header, call its _handle_* method
                         ├─ parser.parse_*(unscrambled)
                         └─ call ha.Client callback
                               ├─ publish_input_register(state)
                               ├─ publish_holding_register_input(state)
                               └─ set_config(device_id, config)
                                      └─ _publish_device_discovery(device_id)
                                            └─ Target MQTT → HA
```

### Data flow (write / command path)

```
HA → Target MQTT → ha.Client._on_message → _handle_command
                      ├─ identify device + register from topic
                      ├─ build modbus / config command
                      └─ call grobro.Client callback
                            ├─ send_command(msg)
                            ├─ send_config_read_message(device, reg)
                            └─ send_config_message(device, reg, value)
                                  └─ Source MQTT → Device
```

### Config read sequencing

Config registers are read sequentially, not in parallel, because the datalogger can only
handle one outstanding config read at a time:

1. `read_all` button handler enqueues all config register numbers (3-second delay before
   starting to let modbus reads complete).
2. `_kickoff_next_config_read` pops the next register, sends the read command, and adds
   an inflight entry to `_config_read_inflight` with a 60-second timer.
3. When the response arrives (`parse_config_message` → `on_config_read_response` →
   `ha.Client.handle_config_read_response`), the inflight entry is cleared and the queue advances.
4. If the timer expires (`_config_read_timeout`), the entry is removed, an error is logged,
   and the queue advances to the next register.

### Forwarded-message loop prevention

GroBro uses MQTT user properties to tag forwarded messages and prevent infinite loops:

```python
MQTT_PROP_FORWARD_GROWATT  # UserProperty: ("forwarded-for", "growatt")
MQTT_PROP_FORWARD_HA       # UserProperty: ("forwarded-for", "ha")
MQTT_PROP_DRY_RUN          # UserProperty: ("dry-run", "true")  — defined but unused
```

When `_on_message` receives a packet, `get_property(msg, "forwarded-for")` checks for
these tags. Messages tagged `"ha"` or `"growatt"` are skipped to avoid echo loops.

### Config persistence

Device configs are cached in memory (`_config_cache` dict) and also persisted to disk as
`config_{device_id}.json` files under `/config`. On startup, if a device's config
is not in the cache, `__device_info_from_config` falls back to loading from file, then to
creating a minimal config with just the serial number. Config files are written via
`DeviceConfig.to_file()` and read via `DeviceConfig.from_file()`.

The same `/config` directory also holds `state_cache_{device_id}.json` files with the
persisted battery count (`max_bat`, see [3.4](#34-_get_bat_number-and-max_bat)) and, with
`KEEP_LAST_VALUES` enabled, the value to publish per input register while it is missing from
a payload (absent or `None`, e.g. a disconnected battery no longer reporting `bat*`
registers), so Home Assistant entities don't drop to "unknown". Without the option, payloads
are published as received:

- A missing value keeps its last known reading for brief gaps.
- After `OFFLINE_MISS_THRESHOLD` (3) consecutive payloads without it, or when the device hits
  `DEVICE_TIMEOUT`, live readings (`device_class` power/apparent_power/reactive_power/current/
  voltage/frequency, or unit W/kW/VA/var/A/mA/V/Hz) drop to `0`. State-like values (SoC,
  temperature, status, serials) keep their last known value.
- `total_increasing`/`total` energy counters are not cached; HA handles gaps in those itself.
- A register can override the derived behavior with `"offline": "zero"` or `"hold"` in its
  `homeassistant` block. Battery and cell voltages (and the BMS CV setpoint) use `"hold"`,
  since a battery keeps its voltage like its SoC when the device stops reporting (e.g. at
  the discharge limit); load/output percentages and fan speeds use `"zero"`.
- Absent temperature sensors (raw 0 K, decoded as -273.1 °C) and the temperatures of
  batteries beyond the reported `bat_cnt` are published as `None` and removed from the cache,
  so they never show an old value.
- The file is written at most every `VALUE_CACHE_SAVE_INTERVAL` (300 s) per device and on
  shutdown, atomically via a `.tmp` file. On startup and in the republish on MQTT (re)connect,
  only `"hold"` values are restored; live readings stay unknown until the device reports
  again, so the history shows a gap instead of a dip to `0`.

### Three-broker topology

- **Source broker** — where Growatt devices publish. Credentials defined via `SOURCE_*` env vars (default: `localhost:1883`, no TLS).
- **Target broker** (port 1883) — where Home Assistant listens. Credentials via `TARGET_*` env vars.
- **Forward broker** (optional, `mqtt.growatt.com:7006`) — forwards messages to Growatt Cloud so the ShinePhone app remains functional. Credentials via `FORWARD_*` env vars. Forwarding is conditional: `GROWATT_CLOUD=true` forwards all devices; a comma-separated serial list forwards only matching devices. When `GROWATT_CLOUD_CONFIG_FILTER=true`, config write messages are blocked from forwarding.

---

## 2. Message Protocol

### 2.1 Scramble / Unscramble

Growatt devices XOR the payload with a static 7-byte key `"Growatt"`. The first 8 bytes of every
packet are a plain-text header and are **not** scrambled. The rest is XOR'd bytewise.

```
Bytes [0:8]   — header, preserved as-is
Bytes [8:]    — XOR'd with repeating key "Growatt" = [0x47, 0x72, 0x6F, 0x77, 0x61, 0x74, 0x74]
```

`scramble()` and `unscramble()` are the same function — XOR is its own inverse.

```python
def unscramble(data: bytes) -> bytes:
    mask = b"Growatt"
    out = bytearray(data[:8])
    out += bytes(b ^ mask[i % len(mask)] for i, b in enumerate(data[8:]))
    return bytes(out)
```

### 2.2 Common message header

Nearly all GroBro messages share a 38-byte header defined by `HEADER_STRUCT = ">HHHBB30s"`:

| Offset | Size | Field | Notes |
|--------|------|-------|-------|
| 0 | 2 | `unknown` | Usually `0x006A` for NEO, `0x0000` for some NOAH/SPF messages |
| 2 | 2 | `constant_7` | Always `0x0007` |
| 4 | 2 | `msg_len` | Length of payload **after** byte 8 (`len(buffer[8:])`) |
| 6 | 1 | `constant_1` | Always `0x01` |
| 7 | 1 | `function` | Modbus function code (3, 4, 5, 6, 16, 100) |
| 8 | 30 | `device_id` | Zero-padded ASCII serial number |

For NEO / NEXA / SPF devices the full header is always present. NOAH and ShineWeLink devices
use a different framing (see [§2.7](#27-noah-message-envelope)).

### 2.3 Message type catalog

Dispatch priority in `_on_message`:

| Priority | Type | Value | Devices | Handler |
|----------|------|-------|---------|---------|
| 1 | Config TLV | 340, 341, 387 | NEO, NOAH | `parser.parse_config_type` → `on_config(device_id, config)` |
| 2 | Config read response | 281 | All | `parser.parse_config_message` → `on_config_read_response` |
| 3 | Config write ack | 280 | All | Logged, no callback |
| 4 | NOAH FE19 config | 0xFE19 | NOAH, NEXA | `parser.parse_noah_fe19` → `on_config(device_id, config)` |
| 5 | ShineWeLink config | 0x0129 (297) | ShineWeLink | `parser.parse_config_type` → `on_config(device_id, config)` |
| 6 | Other NOAH subtypes | 0x0103–0xFE25 | NOAH / ShineWeLink | Dispatched to NOAH sub-parsers (see §2.7.2) |
| 7 | Smart Meter JSON | 0x6F64 | NOAH, NEXA | Published to raw MQTT topic |
| 8 | Generic modbus | 3, 4, 5, 6, 16, 100 | All | `GrowattModbusMessage.parse_grobro` → routed by function code |

The `function` field at byte 7 determines the modbus function:
- **3** — Read Holding Registers (config/settings, read-write)
- **4** — Read Input Registers (telemetry, read-only)
- **5** — Write Single Coil (on/off control)
- **6** — Write Single Register
- **16** — Write Multiple Registers
- **100** — Config write (vendor-specific function)

### 2.4 Config TLV format

Config messages (types 340, 341, 387) and NOAH FE19 config use a Type-Length-Value encoding:

```
Offset  Size  Field
0       2     Key ID (big-endian)
2       2     Value length (big-endian)
4       N     Value (ASCII or raw bytes)
```

Key ID map (maintained in `parse_config_type`):

| Key | Field | Type | Example |
|-----|-------|------|---------|
| 4 | `data_interval` | INT string | `"1280"` (seconds between reports) |
| 8 | `serial_number` | ASCII | `"QMN000ABC1D2E3FG"` |
| 9 | `protocol_version` | ASCII | `"2.0"` |
| 13 | `device_type` | INT string | `"44"` (ShineWeLink), `"61"` (NOAH battery) |
| 16 | `mac_address` | ASCII | `"84:f7:03:3a:3a:xx"` |
| 20 | `model_id` | ASCII | `"GTSW0000"` (ShineWeLink), `"MIN-XH"` (NEO) |
| 21 | `sw_version` | ASCII | `"7.7.1.0"` |
| 22 | `hw_version` | ASCII | `"V1.0"` |
| 76 | `wifi_signal` | INT string | `"-67"` (dBm) |
| 131 | `data_end_hour` | INT string | `"23"` (data collection window end) |

Values that cannot be decoded as clean ASCII are stored as raw hex strings.

MAC addresses with masked octets (`XX`) are rejected — all NOAH devices report the
same non-unique masked MAC, which would cause HA to merge them into one device.

### 2.5 Config read response (type 281)

Parsed with `config_read_struct = Struct(">4sHH16s14sH1xH2x")` (45 bytes):

```
Offset  Size  Field
0       4     Header        (4s)
4       2     Message length (H)
6       2     Message type  (H = 281)
8       16    Device ID     (16s, zero-padded ASCII)
24      14    Config type   (14s, zero-padded ASCII, e.g. "GROWATT_PARAM_1")
38      2     Unknown       (H, parsed but unused)
40      1     Padding       (1x)
41      2     Register no.  (H)
43      2     CRC / padding (2x, discarded)
45      N     Value         (ASCII, trailing 2 CRC bytes stripped: `data[45:-2]`)
```

### 2.6 Modbus register blocks

After the 38-byte header, modbus messages contain one or more register blocks:

```
Offset  Size  Field
0       2     Start register number (H)
2       2     End register number   (H)
4       M×2   Register values       (M = end − start + 1, each value is 2 bytes big-endian)
```

Input register messages (function 4) also include a 37-byte `GrowattMetadata` block between
the header and the first register block:

```
Offset  Size  Field
0       30    Device serial (zero-padded ASCII)
30      7     Timestamp: year-2000, month, day, hour, minute, second, millis (each 1 byte)
```

### 2.7 NOAH message envelope

NOAH batteries (0PVP) use a different framing on top of the standard 8-byte header.
The payload always begins with 14 zero bytes.

```
[0:8]    — standard header (msg_type at offset 4, NOAH-specific value)
[8:24]   — device serial (16B, zero-padded ASCII)
[24:38]  — 14 zero bytes (NOAH marker)
[38:40]  — NOAH subtype / message type (big-endian)
[40:]    — type-specific payload
```

#### 2.7.1 NOAH subtype catalog

| Subtype | Parser | Description |
|---------|--------|-------------|
| `0x0103` | `parse_noah_0103` | Encapsulated NEO holding registers (ShineWeLink LoRa bridge) |
| `0x0110` | `parse_noah_0110` | Preset-multiple register response |
| `0x0125` | `parse_noah_0125` | Serial number query response |
| `0xFE18` | `parse_noah_fe18` | Datetime set command / response |
| `0xFE19` | `parse_noah_fe19` | Device config (subtype `0x0020`) or status (subtype `0x0001`) |
| `0xFE25` | `parse_noah_fe25` | Heartbeat / keepalive (all zeros) |
| `0x6F64` | `parse_noah_6f64` | Smart Meter (EcoTracker, Shelly etc.) JSON data |

#### 2.7.2 FE19 config / status

FE19 is the most complex NOAH message type. The payload after the NOAH marker is:

```
[0:2]    — subtype: 0x0020 = full config, 0x0001 = dev status
[2:4]    — padding (usually 0x0000)
[4:]     — TLV entries (see §2.4)
```

- **Full config** (subtype `0x0020`): Contains serial_number, device_type, model_id,
  sw_version, hw_version, mac_address, and other TLV keys. Triggers `on_config(device_id, config)`.
- **Dev status** (subtype `0x0001`): A shorter TLV without the serial_number key. The
  `if config and config.serial_number` guard prevents `on_config` from being called.

Only NOAH (serial prefix `0PVP`) and NEXA devices (serial prefix `0HVR`) reach this handler — RAQ FE19 messages
fall through to the modbus handler instead.

**TLV offset heuristic** (`find_config_offset`): Scans the payload starting at byte `0x1C`
for a valid key (1–999) followed by a valid length (1–255).

#### 2.7.3 `0x0103` holding register encapsulation

When a ShineWeLink bridges a NEO 1000M-X inverter over LoRa, NEO function-3 (holding
register) responses are wrapped in a NOAH `0x0103` frame:

```
[24:38]  — 14 zero bytes
[38:40]  — 0x0103
[40:54]  — 14 zero bytes  (NOAH sub-payload header)
[54:70]  — NEO device serial (16B zero-padded)
[70:]    — raw register values (2B each, big-endian)
```

The `parse_noah_0103` parser extracts the inner serial and register values into a dict,
but the parsed values are not published to HA — the dict is returned but discarded in
`_on_message` (NOAH dispatch falls through, then `parse_grobro` returns `None` on the
NOAH-wrapped data). This is a known area for future improvement.

### 2.8 ShineWeLink config message (type 0x0129)

The ShineWeLink data logger (RAQ) publishes its full device configuration as
message type `0x0129` (297) at header offset 6, with function byte `0x29` (41)
at offset 7. This is the only RAQ config path — the NOAH FE19 handler rejects
RAQ-sourced messages via the `0PVP` prefix guard:

```
Offset  Size  Field
0       8     Standard header (msg_type=0x0129 at offset 6, function=0x29 at offset 7)
8       30    Data logger serial (RAQ, zero-padded ASCII)
38      30    Inverter serial (PTQ, zero-padded ASCII)
68      30    Inverter serial repeated
98+     N     TLV config entries (see §2.4) — parsed via `find_config_offset` + `parse_config_type`
```

**Device identity**: GroBro uses the MQTT topic serial (`c/33/<serial>`) as the HA device
identifier, not the serial inside the config TLV payload. For ShineWeLink, the topic contains
the data logger serial (RAQ prefix). The 0x0129 config also extracts the PTQ inverter serial
and registers it as a separate NEO device in HA with modbus data routed to it.

### 2.9 NEO protocol notes

NEO inverters (QMN prefix) are the most common device type. They use the standard 38-byte
header with no additional framing:

- **Config messages** (types 340/341/387) arrive on separate MQTT messages from register data.
  These are TLV-encoded and trigger `on_config()` for HA discovery.
- **Holding register writes** use modbus function 6 (single) or 16 (multiple). GroBro
  builds the command via `make_modbus_command()` in `ha/commands.py` or directly via
  `Client.send_command()` / `Client.send_config_message()` in `grobro/client.py`.
- **CRC**: NEO messages include a 2-byte CRC-16 (Modbus variant) at the end of every payload.
  `parse_grobro` validates this before parsing registers.

- **PV input count**: NEO inverters come in 2-input (NEO 800/1000M-X) and 4-input (NEO 2000)
  variants. GroBro detects the hardware variant at runtime by comparing total PV power against
  the sum of individual MPPT powers:

  ```python
  # In ha/state.py _detect_neo_pv_count():
  if abs(Ppv - (Ppv1+Ppv2+Ppv3+Ppv4)) < 10 and (Ppv3 > 0 or Ppv4 > 0):
      count = 4  # NEO 2000
  elif abs(Ppv - (Ppv1+Ppv2)) < 10:
      count = 2  # NEO 800 / 1000M-X
  ```

  Detection runs once per device on the first payload with `Ppv > 0` (i.e. daylight hours).
  The result is cached in `Client._neo_pv_count` and persists for the lifetime of the process.
  Until detection fires, PV3/PV4 sensors remain hidden. Once detected as a 4-input inverter,
  the discovery payload is re-published with the extra sensors enabled.

  PV3/PV4 voltage, current, and power registers already exist in `growatt_neo_registers.json`
  with `publish: false`. The NEO 2000 stores 32-bit power values across two adjacent registers
  (e.g. Ppv3 at 3013||3014 with `size: 4`). The even register carries `0`, the odd register
  carries the real scaled power — the 32-bit read correctly distills the true value.

### 2.10 NEXA / SPF notes

NEXA batteries (0HVR) and SPF inverters (HAQ) share the same protocol framing as NEO. Their
register maps are maintained in their own JSON files. The only known difference is:

- NEXA battery naming conventions use `bat_` and `battery` prefixes, parsed by
  `_get_bat_number()` which checks `battery` before `bat_` to avoid false matches on
  `batteryCycles` and `batteryPackageQuantity` (common NEXA registers).
- SPF register maps are relatively small and focus on AC-side metering (grid power, load
  power, battery charge/discharge).
- SPF holding registers include configurable output power limits and grid-tie settings.

---

## 3. Register System

Every Growatt device family has a JSON register file in `grobro/model/`. These are loaded at
import time into `GroBroRegisters` Pydantic models.

### 3.1 JSON schema

```json
{
  "input_registers": {
    "Ppv": {
      "growatt": {
        "position": { "register_no": 3001, "offset": 0, "size": 4 },
        "data": {
          "data_type": "FLOAT",
          "float_options": { "multiplier": 0.1, "delta": 0.0 }
        }
      },
      "homeassistant": {
        "name": "PV total power",
        "publish": true,
        "state_class": "measurement",
        "device_class": "power",
        "unit_of_measurement": "W",
        "icon": "mdi:flash",
        "offline": "zero"
      }
    }
  },
  "holding_registers": {
    "slot1_power": {
      "growatt": { "position": { "register_no": 257, "offset": 0, "size": 2 }, "data": { "data_type": "INT" } },
      "homeassistant": { "name": "Slot 1 Power", "publish": true, "type": "number", "min": 0, "max": 800, "step": 1 }
    }
  },
  "config_registers": {
    "data_interval": {
      "growatt": { "register_no": 4, "data": { "data_type": "INT" } },
      "homeassistant": { "name": "Update Interval", "publish": true, "type": "number", "entity_category": "config" }
    }
  }
}
```

The value is calculated as `raw × multiplier + delta`. `size` is in bytes, so a 32 bit value spanning two registers uses `"size": 4`. `entity_category` is optional: use `diagnostic` for read-only information like serials or firmware and `config` for writable settings, measurements and controls leave it out. Holding and config registers need a `type` (`number`, `switch`, `select`, `time`, `text`, `sensor`).

`offline` is optional (`"zero"` or `"hold"`) and controls the value published while the
register is missing from a payload; see [Config persistence](#config-persistence).

Three sections mirror the three modbus register spaces:

| Section | Modbus function | Purpose |
|---------|----------------|---------|
| `input_registers` | Read Input Registers (4) | Sensor data (read-only, e.g. power, voltage, energy) |
| `holding_registers` | Read Holding Registers (3) | Config / status (read-write, e.g. slots, limits) |
| `config_registers` | Config read 281 | Datalogger parameters (data interval, MQTT host, etc.) |

### 3.2 Data types

| `data_type` | Parser | `mult` / `float_options` | Example |
|-------------|--------|--------------------------|---------|
| `FLOAT` | `unsigned short × mult` | `"mult": 0.1` | raw 55 → 5.5 V |
| `SIGNED_FLOAT` | `signed short × mult` | `"mult": 0.01` | raw -150 → -1.5 A |
| `INT` | `unsigned short` | — | raw 1280 → 1280 W |
| `SIGNED_INT` | `signed short` | — | raw -67 → -67 dBm |
| `STRING` | ASCII, `size` bytes, trailing `\0` stripped | — | raw `0x4E 0x41` → `"NA"` |
| `TIME_HHMM` | hi byte = hours, lo byte = minutes | — | raw `0x17 0x2D` → `"23:45"` |
| `ENUM` | mapped via `INT_MAP` or `BITFIELD` | — | `{ "0": "Normal", "1": "Fault" }` |

**Packed registers**: some registers hold several fields, e.g. the TL-XH/MOD time slots
(bit 15 enabled, bits 13-14 mode, bits 0-12 start time). Each field is its own entry with
`"bit_shift"` and `"bit_width"` in its `data` block. When one field is written, the HA client
combines it with the last published values of the other fields of the same register
(`_holding_values`). If one of them is unknown, it reads the register first and skips the write.

**Scaled holding registers**: `FLOAT` / `SIGNED_FLOAT` holding registers with `float_options`
are written as `(value - delta) / multiplier`, negative values as two's complement. This allows
e.g. an export limit in 0.1 % steps (`"step": 0.1`).

**Temperature with delta correction** (used by NOAH battery temperature sensors):

```json
{
  "data_type": "FLOAT",
  "float_options": { "multiplier": 0.1, "delta": -273.1 }
}
```

`result = raw × 0.1 − 273.1` → raw `2971` → `24.0` °C.

A raw value of `0` produces `-273.1` which is treated as "sensor offline" and replaced
with `null` before publishing to HA. This guard applies to every register with `device_class: temperature`.

**Energy accumulator registers** (NEO `eTotal`, `eToday`, etc.) use `FLOAT` with `mult: 0.1`
to report in kWh. The inverter resets daily counters at midnight.

### 3.3 Device prefix routing

The serial number prefix in the MQTT topic determines which register set to use:

| Prefix | Device family | Register file |
|--------|---------------|---------------|
| `QMN` | NEO series | `growatt_neo_registers.json` |
| `0PVP` | NOAH series | `growatt_noah_registers.json` |
| `0HVR` | NEXA series | `growatt_nexa_registers.json` |
| `HAQ` | SPF series | `growatt_spf_registers.json` |
| `ZGQ` | TL-XH2 series | `growatt_xh2_registers.json` |
| `VWQ` | MOD series | `growatt_mod_registers.json` |
| `RAQ` | ShineWeLink | `growatt_neo_registers.json` (passthrough for LoRa NEO) |
| `PTQ` | NEO 1000M-X (LoRa) | `growatt_neo_registers.json` — extracted from ShineWeLink 0x0129 config as a separate HA device |

`get_device_type_name('RAQ')` returns `"ShineWeLink"`. The `PTQ` prefix is also recognized by the register routing — `get_known_registers()` returns `KNOWN_NEO_REGISTERS` and `get_device_type_name()` returns `"NEO"`. PTQ serials are automatically extracted from ShineWeLink (RAQ) 0x0129 config messages and registered as separate inverter devices with modbus data routed to them.

The routing lives in one place, `DEVICE_PREFIXES` in `grobro/model/growatt_registers.py`,
used through `get_known_registers()` and `get_device_type_name()` by both clients.

**Detection by inverter serial**: every input register message carries the serial of the
inverter in its metadata. If the topic prefix is unknown (e.g. a datalogger GroBro doesn't
know yet), `detect_device_by_inverter_serial()` matches the first three characters of the
inverter serial against `INVERTER_PREFIXES` and remembers the result in `DETECTED_DEVICES`.
This covers MIN/MIC TL-X and MIN TL-XH (XH2 map) as well as MOD/MID TL3-XH, MOD TL3-HU,
MAX TL3 and WIT (MOD map) as well as SPH/SPA storage inverters (`growatt_sph_registers.json`,
input registers 0-124 and 1000-1124). A known topic prefix always takes precedence, except for generic dataloggers in
`GENERIC_DATALOGGER_PREFIXES` (ShineWiFi-X, `VWQ`), which are used with different inverter
families: their map in `DEVICE_PREFIXES` is only the fallback.

**Detection by device type code**: as second signal, GroBro reads the device type code from
holding register 43 (30000 on firmware with the VPP protocol) whenever a holding response
contains it, and maps it with `DEVICE_TYPE_CODES` (e.g. 5100 MIN TL-XH, 5400 MOD TL3-XH,
3501-3504 SPH). If a device stays unknown after its first input register message, GroBro
requests register 43 once. Detection happens
on the first input register message, so holding and config messages of such a device are
only routed after that.

**Inverter serial**: the inverter serial from the metadata of every Modbus message is stored in
`INVERTER_SERIALS`. Devices behind a datalogger (detected or generic) show it as serial number in
their Home Assistant device info, and detected devices show their exact family (e.g. `MOD TL3-XH`)
as model.

### 3.4 `_get_bat_number` and `MAX_BAT`

Battery registers use a naming convention that the system parses to determine the battery index:

| Name pattern | Parsed as | Rule |
|-------------|-----------|------|
| `battery1Soc` | battery 1 | `startswith("battery")` followed by digits |
| `batteryPackageQuantity` | _none_ | No digit after `battery` prefix |
| `batteryCycles` | _none_ | No digit after `battery` prefix |
| `bat1_temp` | battery 1 | `startswith("bat")` followed by digits |
| `bat_2_ser_part_1` | battery 2 | `startswith("bat")`, then `_` then digits |

The check order is: `battery` prefix first, then `bat` prefix. The `battery`-first order
avoids false matches on `batteryCycles` and `batteryPackageQuantity` (common in NEXA
register files). Both `bat1_temp` and `bat_2_ser_part_1` fall into the same `elif
name.startswith("bat"):` branch — the code does not distinguish them at the prefix level.

`MAX_BAT` controls how many battery packs appear in HA. Default `"auto"` calls
`_detect_bat_count(payload)`, which uses the device's `bat_cnt` register. Without it,
the `bat{2,3,4}_ser_part_1` values are checked, and when no serial parts have data
(e.g. sanitized test data), it falls back to `4`. Set to an
integer to override (e.g. `MAX_BAT=1`). Filtering uses `bat_number > resolved_max_bat`
in both `publish_input_register` and `__publish_device_discovery`.

In `"auto"` mode, `_resolve_max_bat()` keeps the highest count seen per device in
`_MAX_BAT_CACHE`, persisted as `max_bat` in `state_cache_{device_id}.json`. The count
only ever grows: a disconnected battery keeps its entities. With `KEEP_LAST_VALUES`, its
values (which the NOAH still reports as `0` / empty registers beyond `bat_cnt`) are treated
as missing, so SoC and serial keep their last known value, while its temperatures become
unknown. Payloads without battery info (no `bat_cnt`, no serial
parts) don't change the count. Before the first payload, a device whose count can be
detected (NOAH) without a persisted count assumes a single battery; other devices
(e.g. NEXA) fall back to `4`.

Once the count is known (detected/persisted or `MAX_BAT`), discovery sends entities of
batteries above it as `{"platform": "sensor"}`, which makes HA remove them. While the
count is only a guess, they are left out instead.

After filtering, the four `bat{N}_ser_part_{1-4}` values are concatenated into a
single `bat{N}_serial` key in the state payload, and the individual part keys are
removed. Discovery skips `_ser_part_` entities and instead publishes a single
`Bat{N} Serial` sensor per battery.

---

## 4. Extending GroBro

### 4.1 Add a new register

1. **Identify** the register number, offset, size, and data type from a real device log
   (`LOG_LEVEL=DEBUG` shows unscrambled hex).
2. **Edit** the appropriate `growatt_*_registers.json` file, adding an entry under
   `input_registers`, `holding_registers`, or `config_registers`.
3. **Decide the data type**: `FLOAT` with `mult` for scaled values, `ENUM` with `INT_MAP`
   for discrete states, etc. When in doubt, use `INT` and let users report the real meaning.
4. **Run tests**: `pytest` — no test changes needed if the new register is not tested
   directly. For coverage, add a fixture with the new register and a parsing assertion.
5. **Commit**.

### 4.2 Add a new device family

1. **Create** `grobro/model/growatt_<name>_registers.json` with the full register map.
2. **Register** the JSON file in `grobro/model/growatt_registers.py`:
   - `import` the JSON
   - Add `KNOWN_<NAME>_REGISTERS = GroBroRegisters.model_validate(json.load(f))`
3. **Add prefix routing**: add an entry to `DEVICE_PREFIXES` in `grobro/model/growatt_registers.py`.
   If the family is identified by its inverter serial instead, add its prefixes to `INVERTER_PREFIXES`.
4. **Check special cases** in `grobro/grobro/client.py` and `grobro/ha/` that match on a
   prefix directly (e.g. NEO PV count detection, NOAH/NEXA message types).
5. **Create test fixtures** from real device logs (see [§6 Testing](#6-testing)).
6. **Add fixture-driven tests** in the appropriate test file.
7. **Run full test suite** and verify coverage.

### 4.3 Add a new NOAH message type

1. **Write the parser** in `grobro/grobro/parser.py`. Signature: `def parse_noah_*(data: bytes) -> dict`.
2. **Register** in the `NOAH_DECODERS` dict:
   ```python
   0xABCD: parse_noah_abcd,
   ```
3. **Wire the result** in `grobro/grobro/client.py`: add a `_handle_*` method and call it from
   `_on_message`. Currently only `message_type == 0xFE19` is handled for HA discovery
   (`_handle_noah_config`).
4. **If HA integration is needed**, add handling in the matching module in `grobro/ha/`.
5. **Add a test fixture** and a parser test.

### 4.4 Add a new HA platform type (e.g. `select`, `climate`)

Home Assistant MQTT discovery natively supports many platform types. To add one:

1. **Add a register entry** with `"homeassistant": { "type": "select", … }`.
2. `_command_components` in `ha/discovery.py` auto-generates the `cmps` entry from the
   Pydantic model — no code change is usually needed.
3. **Add command handling** in `ha/commands.py`: add the platform to `COMMAND_PLATFORMS`
   and handle its `set` action in `_handle_command`.
4. **Test** with a command-trigger test.

---

## 5. HA MQTT Discovery

GroBro uses the **device-based** MQTT discovery format, where a single JSON payload
contains all sensors and controls for a device under a `cmps` key.

### 5.1 Discovery topic

```
homeassistant/device/<device_id>/config
```

### 5.2 Payload structure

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

### 5.3 Built-in controls

| Component | Name | Purpose |
|-----------|------|---------|
| Button | `read_all` | Read all holding registers + config registers |
| Button | `restart_datalogger` | Restart the datalogger (register 32, value 1) |
| Button | `sync_time` | Synchronise datalogger clock (register 31) |
| Number / Text / Sensor | *config registers* | Datalogger settings (update interval, MQTT host and port, Wi-Fi signal, etc.) |
| Number / Select / Time | *holding registers* | Writable holding registers (slots, charge limits, output power, etc.) |
| Switch | *boolean registers* | On/off toggles mapped to 1/0 values |
| Sensor | `serial`, `type`, `fw_version` | Device SN, device type and combined firmware version (diagnostic) |
| Binary sensor | `online` | Only with `DEVICE_TIMEOUT > 0` and `AVAILABILITY_SENSOR=true` (diagnostic) |
| Number / Button | `meter_reading` | NOAH and NEXA only: smart meter reading from HA and withdrawing it, see 5.9 |

Sensors with a unit get `suggested_display_precision` from their scaling (`display_precision()`),
e.g. 1 for a multiplier of 0.1, so HA doesn't show floating point noise like `230.10000001`.

### 5.4 Command register iteration

`iter_command_registers(known_registers)` yields a dict for every writable holding register
and config register that is published to HA. This drives the dynamic generation of
command topics in HA discovery. Each yielded entry contains `name`, `ha` (the Home Assistant
model), `topic_root`, `cmd_id`, `state_id` and `is_config`.

### 5.5 Energy glitch filter state tracking

When `FILTER_DATA_GLITCHES` is enabled, `publish_input_register` stores the last published
value for every `total_increasing` sensor in `_last_energy_values[device_id, key]`. If a
new value is lower than the stored value, it's replaced with the stored value (suppressing
the glitch). The dict is in-memory only and resets on restart.

### 5.6 Entity migration

The `_migrate_entity_discovery` method publishes `{"migrate_discovery": True}` for legacy
entity-based discovery topics, causing Home Assistant to delete the old entities after a
version upgrade. This is called once per device on each discovery publication.

### 5.7 Availability and Home Assistant restarts

Every device has two availability topics combined with `avty_mode: all`: its own
`<base>/grobro/<device_id>/availability` (device timeout) and `<base>/grobro/bridge/availability`
for GroBro itself (`bridge_<suffix>` with `MQTT_CLIENT_SUFFIX`, so instances don't affect each
other). GroBro publishes `online` on connect, `offline` on stop and registers `offline` as MQTT
last will, so all entities become unavailable when GroBro stops or loses its connection. The
broker doesn't send the last will on a clean disconnect, that's why `stop()` publishes it itself.

GroBro subscribes to Home Assistant's birth topic `<base>/status`. On `online` it republishes the
discovery of all known devices (without clearing it) and the last state of every device, so
entities don't stay unknown until the next device message.

### 5.8 Combined status sensor

Devices with `Inverter_Status` or `System_Status` and `Derating_Mode` or `Fault_code` get a
synthetic `Status_Summary` entity, e.g. `Normal – Grid voltage high` or
`Fault – PV isolation low (26)`. Fault and warning texts live in `grobro/model/growatt_codes.py`
per register map. Only add tables from the official Growatt protocol documents there; codes
without a known text are shown as `Code <n>`. NEO, TL-XH and MOD fault main codes (3105) have no
documented table yet.

### 5.9 Smart meter readings (NOAH, NEXA)

The `Smart Meter Reading` number writes holding registers 310-312 with one `0x10` write
(`make_meter_reading_command`), the way the Growatt Cloud does (fixture
`NoahPresetMultiple_310-312.bin`): 310 holds the magnitude of an export, 311 of an import, 312 is 1
for a valid reading. All zero withdraws it (`Clear Smart Meter Reading`). The commands are handled
before the holding register lookup in `_handle_command`, they have no state topic and no read-back.
The device drops a reading after about 120 s and reports in input register 6 whether it holds one.
GroBro never repeats a reading by itself: only the sender of the measurement knows it is current.

### 5.10 The GroBro device and the support bundle

`BridgeMixin` publishes the discovery of the GroBro device (`<base>/device/grobro_bridge/config`,
suffixed with `MQTT_CLIENT_SUFFIX`) on connect and after HA restarts, and its state every
60 seconds to `<base>/grobro/grobro_bridge/state` (counts) and `.../devices` (attributes per
device). The numbers come from the `BridgeStats` both clients share (wired in `ha_bridge.py`).
Every Growatt device references it as `via_device`.

The grobro client records the last 12 register frames of every device (also unknown ones) before
identifying it. Config messages are never recorded. The `Create Support Bundle` button
(`<base>/button/grobro/grobro_bridge/support_bundle/set`) builds a JSON file in
`<CONFIG_DIR>/support` with the safe options (`SAFE_SETTINGS`), the last states, holding values and
frames per device. `Anonymizer` masks device ids, inverter serials, serials in the frame headers and
string values containing digits (battery serials) with same-length values, so the frames keep
their layout. When adding options or values that may contain secrets or identifiers, check they
are not part of the bundle.

---

## 6. Testing

### 6.1 Test structure

```
tests/
├── test_grobro_client.py           # Client unit tests
├── test_ha_client.py               # HA client unit tests (publishing, discovery, commands)
├── test_ha_bridge.py               # Bridge wiring tests
├── test_integration.py             # End-to-end tests from binary fixture to HA payload
├── test_parser.py                  # Parser unit tests (NOAH, config TLV)
├── test_builder.py                 # Scramble/CRC roundtrip
├── test_mqtt_tls_verification.py   # Optional TLS verification
├── test_noah_firmware_version.py   # Combined NOAH/NEXA firmware version
├── test_nexa_registers.py          # NEXA register definitions and scaling
├── test_spf_registers.py           # SPF register definitions
├── test_settings.py                # Option parsing
├── test_bridge.py                  # GroBro device, statistics, discovery polish
├── test_meter_reading.py           # Smart meter readings for NOAH and NEXA
├── test_support.py                 # Support bundle and anonymization
├── test_snapshots.py               # Snapshots of all MQTT output per device family
├── snapshots/                      # The recorded snapshots
└── model/
    ├── test_commands.py            # Binary fixture roundtrip + parsing
    └── test_models.py              # Pydantic model tests
```

### 6.2 Binary fixtures

Raw scrambled packets are stored in `tests/model/data/*.bin`. Every `.bin` file must have
a corresponding test. The `test_all_binary_files_exist` fixture enforces this.

**Fixture creation workflow**:

1. **Capture** a real packet: set `LOG_LEVEL=DEBUG` or copy a line from the log:
   ```
   Received: c/33/RAQ0E8H042 00 00 00 07 02 41 01 04 …
   ```
2. **Extract the unscrambled hex** (everything after the topic).
3. **Scramble** it: `scramble(bytes.fromhex("<hex>"))`.
4. **Anonymize serials**: replace real serials with same-length test serials
   (`RAQ0E8H042` → `RAQ0TEST01`, `PTQ0N6Q0E3` → `PTQ0TEST01`, etc.).
5. **Save** the scrambled anonymized bytes as `tests/model/data/<DeviceType><Description>.bin`.

An existing file can be used as a reference for the correct format. The test
`test_no_original_serial` verifies that no real serials leaked into the repository.

**Important**: The `LOG.debug("Received: …")` output in `grobro/grobro/client.py` is **already
unscrambled**. Do not call `unscramble()` again on hex copied from the log. The `.bin`
files store the scrambled payload as it arrives from MQTT.

### 6.3 Test patterns

**Pattern A — callback assertion**:

```python
def test_my_message(self, client):
    data = (Path(DATA_DIR) / "MyFixture.bin").read_bytes()
    msg = _msg("c/33/RAQ0TEST01", data)
    client._client.on_message(None, None, msg)
    client.on_input_register.assert_called_once()
```

**Pattern B — parsed value verification**:

```python
def test_my_parsed_value(self, client):
    data = (Path(DATA_DIR) / "MyFixture.bin").read_bytes()
    payload = _load_payload("MyFixture.bin")
    assert payload["Ppv"] == 85.9
```

**Pattern C — scrambled roundtrip**:

```python
def test_unscramble(self, name):
    raw = (Path(DATA_DIR) / name).read_bytes()
    u = unscramble(raw)
    assert len(u) > 0
```

### 6.4 Coverage requirements

- Project threshold: **85 %** (`fail_under = 85` in `pyproject.toml`)
- Patch threshold: **80 %**
- Run: `pytest --cov=grobro --cov-report=xml`
- Lint: `ruff check grobro/ tests/` (F rule set)

### 6.5 Test markers

`pyproject.toml` defines two pytest markers:

| Marker | Purpose |
|--------|---------|
| `slow` | Marks slow tests (`-m "not slow"` to skip) |
| `integration` | Marks tests requiring external resources |

Neither marker is currently applied to any test — all tests are fast and self-contained.

### 6.6 Snapshot tests

`tests/test_snapshots.py` records everything GroBro publishes to Home Assistant and sends to
devices (topics, payloads, retain flags and order) for every device family, from sample
payloads and from the binary fixtures. A refactoring must not change them. After an intended
change of the output, update them and review the diff:

```bash
GROBRO_UPDATE_SNAPSHOTS=1 pytest tests/test_snapshots.py
git diff tests/snapshots
```

### 6.7 Test isolation notes

All client state lives on the instance, so every test gets a clean client. Module-level state
that tests have to reset: `_MAX_BAT_CACHE` (done by `conftest.py`), `DETECTED_DEVICES` and
`INVERTER_SERIALS` in `growatt_registers.py`. `conftest.py` also points `settings.CONFIG_DIR`
to a temporary directory per test.

---

## 7. CI / CD and Tooling

### 7.1 GitHub Actions

| Workflow | File | Trigger | Action |
|----------|------|---------|--------|
| Tests | `tests.yml` | Push/PR to `main` and `release/**` | Matrix across Python 3.11–3.13, ruff lint, pytest with coverage, upload to Codecov |
| Docker build | `docker-build.yml` | CI pass on `main` + release publish | Multi-arch build (`linux/amd64`, `linux/arm64`, `linux/arm/v7`), push to GHCR |
| GHCR cleanup | `ghcr-cleanup.yml` | Daily at 20:40 UTC | Remove old untagged images |

Docker tags:
- `:dev` — latest `main` branch build
- `:latest` — latest tagged release
- `:<version>` — specific version tag

### 7.2 CLI tools

| Tool | Path | Purpose |
|------|------|---------|
| `grocli` | `grobro/tools/grocli.py` | Send commands (charge limit, output limit, slots, power set) to devices via MQTT |
| `reg_msg_decoder` | `grobro/tools/reg_msg_decoder.py` | Decode captured binary dumps — descrambles, identifies message type, parses payload |

### 7.3 Versioning and releases

GroBro follows **semantic versioning** (`MAJOR.MINOR.PATCH`). The version lives in
`config.yaml` (`version:`), which Home Assistant uses to offer add-on updates.

A release consists of:

1. Bump `version:` in `config.yaml`
2. Add a `## vX.Y.Z` section to `CHANGELOG.md` (`### Breaking Changes`, `### New Features`, `### Bug Fixes`)
3. Publish a GitHub release tagged `vX.Y.Z` with the changelog section as release notes, which builds and pushes the `:latest` and `:<version>` images

---

## 8. Debugging

### 8.1 Environment variables

#### MQTT broker connection

All variables use the `MQTTConfig.from_env()` mechanism. `SOURCE_*` is the broker where
Growatt devices publish. `TARGET_*` is the broker Home Assistant listens on. `FORWARD_*`
is the Growatt Cloud relay broker.

| Variable | Default | Effect |
|----------|---------|--------|
| `SOURCE_MQTT_HOST` | `"localhost"` | Source (Growatt device) MQTT broker hostname |
| `SOURCE_MQTT_PORT` | `1883` | Source MQTT broker port |
| `SOURCE_MQTT_TLS` | `False` | Enable TLS for source broker |
| `SOURCE_MQTT_USER` | `None` | Username for source broker |
| `SOURCE_MQTT_PASS` | `None` | Password for source broker |
| `SOURCE_MQTT_TLS_VERIFY` | `False` | Verify certificate and hostname of the source broker (requires TLS) |
| `SOURCE_MQTT_CA_FILE` | `None` | PEM CA bundle for source verification |
| `TARGET_MQTT_HOST` | = `SOURCE_MQTT_HOST` | Target (Home Assistant) MQTT broker hostname |
| `TARGET_MQTT_PORT` | = `SOURCE_MQTT_PORT` | Target MQTT broker port |
| `TARGET_MQTT_TLS` | = `SOURCE_MQTT_TLS` | Enable TLS for target broker |
| `TARGET_MQTT_USER` | = `SOURCE_MQTT_USER` | Username for target broker |
| `TARGET_MQTT_PASS` | = `SOURCE_MQTT_PASS` | Password for target broker |
| `TARGET_MQTT_TLS_VERIFY` | `False` | Verify certificate and hostname of the target broker (not inherited) |
| `TARGET_MQTT_CA_FILE` | `None` | PEM CA bundle for target verification (not inherited) |
| `FORWARD_MQTT_HOST` | `"mqtt.growatt.com"` | Forward (Growatt Cloud) broker hostname |
| `FORWARD_MQTT_PORT` | `7006` | Forward broker port |
| `FORWARD_MQTT_TLS` | `False` | Enable TLS for forward broker |
| `FORWARD_MQTT_USER` | `None` | Username for forward broker |
| `FORWARD_MQTT_PASS` | `None` | Password for forward broker |

Note: TARGET defaults chain to SOURCE values (not hardcoded). If you set `SOURCE_MQTT_HOST`
but not `TARGET_MQTT_HOST`, TARGET inherits from SOURCE.

#### General / operational

| Variable | Default | Effect |
|----------|---------|--------|
| `LOG_LEVEL` | `"ERROR"` | Logging level (`DEBUG`, `INFO`, `WARNING`, `ERROR`). `DEBUG` shows full packet hex. |
| `HA_BASE_TOPIC` | `"homeassistant"` | Base MQTT topic for HA auto-discovery and state |
| `MQTT_CLIENT_SUFFIX` | `""` (empty) | Optional suffix for MQTT client IDs (allows running parallel instances) |
| `DEVICE_TIMEOUT` | `0` | Seconds after which a device is considered offline (`0` = disabled) |
| `AVAILABILITY_SENSOR` | `False` | When `True`, exposes a dedicated online binary sensor; when `False`, marks all entities unavailable |
| `PUBLISH_SENSORS_RETAINED` | `False` | Publish sensor states with MQTT retain flag |
| `KEEP_LAST_VALUES` | `False` | Fill in values missing from a payload from the value cache and restore state-like values after a restart, see [Config persistence](#config-persistence) |
| `MAX_SLOTS` | `1` | Maximum number of battery time slots for scheduling |
| `MAX_BAT` | `"auto"` | Battery pack count in HA. `"auto"` detects from `bat_cnt` / `bat{N}_ser_part_1` and only ever grows; set to a number to override (removes entities of batteries above it). |
| `KEEP_BATTERY_POSITION` | `False` | Log a warning when a NOAH battery moves to a different stack position |
| `AUTO_TIME_SYNC` | `False` | Write the current time (config register 31) to all known devices at 00:00 and 12:00 |
| `READ_ALL_INTERVAL` | `0` | Minutes between two `Read All Values` of every known device (`0` = off, minimum 5). Each device is also read once 30 s after its first input registers. Config reads aren't queued again while the reads of an earlier request are still running |
| `TZ` | (system) | Time zone used by the `Sync Time` button and `AUTO_TIME_SYNC` |
| `FILTER_DATA_GLITCHES` | `False` | When `True`, prevents decreases on `total_increasing` sensors (energy counters) after device reconnect |
| `GROWATT_CLOUD` | `"false"` | Forward messages to Growatt Cloud. `"true"` forwards all; comma-separated serial list forwards only matching devices |
| `GROWATT_CLOUD_CONFIG_FILTER` | `"false"` | When `True`, blocks config messages from being forwarded to the cloud |
| `DUMP_MESSAGES` | `False` | Save every raw MQTT payload as `/config/dump/<topic_path>/<timestamp_ms>.bin` |
| `CONFIG_DIR` | `"/config"` | Directory for persisted device configs, sensor value cache and message dumps (created if missing). Relative `SOURCE_MQTT_CA_FILE` / `TARGET_MQTT_CA_FILE` paths are resolved against it |

### 8.2 Message dump file naming

`DUMP_MESSAGES` saves raw (still-scrambled) MQTT payloads to topic-based subdirectories
with millisecond-precision timestamps:

```
/config/dump/<topic_parts>/<epoch_millis>.bin
```

For example, a message on topic `c/33/QMN000ABC1D2E3FG` is saved as:
```
/config/dump/c/33/QMN000ABC1D2E3FG/1700123456789.bin
```

Because the payload is saved before unscrambling, you must call `unscramble()` on the
file contents before parsing. The `reg_msg_decoder` tool handles this automatically.

### 8.3 Testing with a second broker

The `SOURCE` and `TARGET` env vars can point to entirely separate MQTT brokers. For
development, running a local Mosquitto as `TARGET` and using a remote TLS broker as
`SOURCE` is a common setup:

```bash
SOURCE_MQTT_HOST=my-growatt-broker.example.com \
SOURCE_MQTT_PORT=7006 \
SOURCE_MQTT_TLS=true \
TARGET_MQTT_HOST=localhost \
TARGET_MQTT_PORT=1883 \
python -m grobro.ha_bridge
```

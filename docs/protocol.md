# Message protocol and register system

Reference for the device side. For setup and architecture see [DEVELOPMENT.md](../DEVELOPMENT.md).

- [Message protocol](#message-protocol)
- [Register system](#register-system)

## Message Protocol

### Scramble / Unscramble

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

### Common message header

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
use a different framing (see [NOAH message envelope](#noah-message-envelope)).

### Message type catalog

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
| 7a | Inverter meter | 0x0120 | ShineWiLan-X2 | `parser.parse_meter` → `on_meter(device_id, values)` |
| 8 | Generic modbus | 3, 4, 5, 6, 16, 100 | All | `GrowattModbusMessage.parse_grobro` → routed by function code |

The `function` field at byte 7 determines the modbus function:
- **3** — Read Holding Registers (config/settings, read-write)
- **4** — Read Input Registers (telemetry, read-only)
- **5** — Write Single Coil (on/off control)
- **6** — Write Single Register
- **16** — Write Multiple Registers
- **100** — Config write (vendor-specific function)

### Config TLV format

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

### Config read response (type 281)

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

### Modbus register blocks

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

### NOAH message envelope

NOAH batteries (0PVP) use a different framing on top of the standard 8-byte header.
The payload always begins with 14 zero bytes.

```
[0:8]    — standard header (msg_type at offset 4, NOAH-specific value)
[8:24]   — device serial (16B, zero-padded ASCII)
[24:38]  — 14 zero bytes (NOAH marker)
[38:40]  — NOAH subtype / message type (big-endian)
[40:]    — type-specific payload
```

#### Inverter meter (0x0120)

A ShineWiLan-X2 sends the values of the meter wired to the inverter every 5 minutes (#281): the
datalogger and inverter serials (30 bytes each), a 6 byte timestamp, the length of the values
(2 bytes) and the values as 32-bit words. `growatt_meter_registers.json` maps them, its register
numbers are positions in the values (word `n` is register `2n`). Checked against an SDM630 on a
MID 15KTL3-XH: voltages, currents and phase powers in words 1-9, total power in 19, frequency in
23, import and export energy in 27 and 28. Words 10-18 and 20-22 look like apparent and reactive
power and power factors, 24-26 the line voltages, 29-33 more energy counters. These aren't
published.

#### NOAH subtype catalog

| Subtype | Parser | Description |
|---------|--------|-------------|
| `0x0103` | `parse_noah_0103` | Encapsulated NEO holding registers (ShineWeLink LoRa bridge) |
| `0x0110` | `parse_noah_0110` | Preset-multiple register response |
| `0x0125` | `parse_noah_0125` | Serial number query response |
| `0xFE18` | `parse_noah_fe18` | Datetime set command / response |
| `0xFE19` | `parse_noah_fe19` | Device config (subtype `0x0020`) or status (subtype `0x0001`) |
| `0xFE25` | `parse_noah_fe25` | Heartbeat / keepalive (all zeros) |
| `0x6F64` | `parse_noah_6f64` | Smart Meter (EcoTracker, Shelly etc.) JSON data |

#### FE19 config / status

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

#### `0x0103` holding register encapsulation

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

### ShineWeLink config message (type 0x0129)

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

### NEO protocol notes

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

### NEXA / SPF notes

NEXA batteries (0HVR) and SPF inverters (HAQ) share the same protocol framing as NEO. Their
register maps are maintained in their own JSON files. The only known difference is:

- NEXA battery naming conventions use `bat_` and `battery` prefixes, parsed by
  `_get_bat_number()` which checks `battery` before `bat_` to avoid false matches on
  `batteryCycles` and `batteryPackageQuantity` (common NEXA registers).
- The NEXA pushes input registers 0-124 and 250-499 on its own and answers holding register
  reads (function 5) up to 374. It doesn't answer input register reads (function 4) at all,
  not even for known ranges, and nothing above holding 374 (#243).
- NOAHs stacked under a NEXA don't report their own values. The NEXA's `ppv` (register 7)
  includes their PV, GroBro derives their share as `Stacked_PV_Power` (`ppv` minus PV1-PV4).
- SPF register maps are relatively small and focus on AC-side metering (grid power, load
  power, battery charge/discharge).
- SPF holding registers include configurable output power limits and grid-tie settings.

## Register System

Every Growatt device family has a JSON register file in `grobro/model/`. These are loaded at
import time into `GroBroRegisters` Pydantic models.

### JSON schema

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
register is missing from a payload; see [Config persistence](../DEVELOPMENT.md#config-persistence).

`available_if` is optional for holding registers: `{"key": "battery_type", "values": ["Lithium"]}` makes the
control unavailable in Home Assistant unless the holding register `battery_type` of the same map has one of
these values, and GroBro refuses writes until it does. The SPF uses it for registers that hold a SoC with
lithium batteries and a voltage with all others. A holding register with `"type": "sensor"` is read-only.

`experimental` and `note` are optional and only used by the [register docs](https://robertzaage.github.io/GroBro/registers/).
Set `"experimental": true` on a register that isn't confirmed on a real device while the rest of its family is,
and `"note"` for a short hint like a firmware requirement.

Three sections mirror the three modbus register spaces:

| Section | Modbus function | Purpose |
|---------|----------------|---------|
| `input_registers` | Read Input Registers (4) | Sensor data (read-only, e.g. power, voltage, energy) |
| `holding_registers` | Read Holding Registers (3) | Config / status (read-write, e.g. slots, limits) |
| `config_registers` | Config read 281 | Datalogger parameters (data interval, MQTT host, etc.) |

### Data types

| `data_type` | Parser | `mult` / `float_options` | Example |
|-------------|--------|--------------------------|---------|
| `FLOAT` | `unsigned short × mult` | `"mult": 0.1` | raw 55 → 5.5 V |
| `SIGNED_FLOAT` | `signed short × mult` | `"mult": 0.01` | raw -150 → -1.5 A |
| `INT` | `unsigned short` | — | raw 1280 → 1280 W |
| `SIGNED_INT` | `signed short` | — | raw -67 → -67 dBm |
| `STRING` | ASCII, `size` bytes, trailing `\0` stripped | — | raw `0x4E 0x41` → `"NA"` |
| `TIME_HHMM` | hi byte = hours, lo byte = minutes | — | raw `0x17 0x2D` → `"23:45"` |
| `POWER_FACTOR` | power factor × 10000, 0-10000 underexcited, 10000-20000 overexcited | — | raw 19967 → 0.9967 |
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

### Device prefix routing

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

### `_get_bat_number` and `MAX_BAT`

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

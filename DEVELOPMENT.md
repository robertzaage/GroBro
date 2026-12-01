# GroBro — Developer Documentation

- [Getting started](#getting-started)
- [Architecture overview](#architecture-overview)
- [Extending GroBro](#extending-grobro)
- [Testing](#testing)
- [CI, tooling and releases](#ci-tooling-and-releases)
- [Debugging](#debugging)

Reference:
- [Message protocol and register system](docs/protocol.md): message framing, message types, config TLVs, Modbus blocks, register JSON schema and data types
- [Register maps](https://robertzaage.github.io/GroBro/registers/): every value and control per device family, generated from the JSON maps. Preview with `pip install -r requirements-docs.txt`, `python -m grobro.tools.register_docs website/registers` and `zensical serve`
- [Home Assistant integration](docs/home-assistant-integration.md): discovery payloads, built-in controls, availability, status sensor, meter readings, the GroBro device and the support bundle

## Getting started

Python 3.11 or newer.

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
pre-commit install          # ruff and basic checks before each commit
pytest                      # all tests
ruff check grobro tests     # lint
mypy                        # type check (settings in pyproject.toml)
GROBRO_UPDATE_SNAPSHOTS=1 pytest tests/test_snapshots.py   # after intended MQTT output changes
```

Run GroBro against a broker:

```bash
SOURCE_MQTT_HOST=localhost SOURCE_MQTT_PORT=1883 CONFIG_DIR=./config python -m grobro.ha_bridge
```

`requirements.txt` holds only what the image needs, test and lint tools are in `requirements-dev.txt`.

## Architecture overview

GroBro is a bidirectional MQTT bridge between Growatt energy devices and Home Assistant.
It receives encrypted telemetry from inverters and batteries, descrambles and decodes the
binary protocol, then republishes structured data for Home Assistant MQTT auto-discovery.
Commands flow in the opposite direction: a user toggles a switch in HA and GroBro translates
it back into a binary MQTT packet the device understands.

```mermaid
graph TD
    subgraph devices ["Growatt Devices"]
        NEO["NEO Inverter<br/>(QMN serial)"]
        NOAH["NOAH Battery<br/>(0PVP serial)"]
        NEXA["NEXA Battery<br/>(0HVR serial)"]
        SPF["SPF Inverter<br/>(HAQ serial)"]
        XH2["TL-XH2 Inverter<br/>(ZGQ serial)"]
        MOD["MOD Inverter<br/>(VWQ serial)"]
        SWX["ShineWeLink<br/>(RAQ serial)"]
        NEO_L["NEO 1000M-X<br/>(PTQ serial, via LoRa)"]
    end

    subgraph source ["Source MQTT"]
        SRC_BROKER["Mosquitto"]
    end

    subgraph bridge ["GroBro Bridge"]
        GC["grobro.Client<br/>descramble + route"]
        HC["ha.Client<br/>discovery + state"]
    end

    subgraph target ["Target MQTT (port 1883)"]
        TGT_BROKER["Mosquitto"]
    end

    subgraph homeassistant ["Home Assistant"]
        HA["MQTT Auto-Discovery"]
    end

    CLOUD["Growatt Cloud<br/>(optional)"]

    NEO --> SRC_BROKER
    NOAH --> SRC_BROKER
    NEXA --> SRC_BROKER
    SPF --> SRC_BROKER
    XH2 --> SRC_BROKER
    MOD --> SRC_BROKER
    NEO_L -->|LoRa| SWX --> SRC_BROKER
    SRC_BROKER --> GC
    GC --> HC
    HC --> TGT_BROKER
    TGT_BROKER --> HA
    HA -.->|commands| HC -.->|forward| GC -.-> SRC_BROKER
    GC <-.->|GROWATT_CLOUD| CLOUD

    classDef device fill:#2e9e5b33,stroke:#2e9e5b,stroke-width:2px
    classDef target fill:#3b7dd833,stroke:#3b7dd8,stroke-width:2px
    classDef optional stroke-dasharray:4 3
    class NEO,NOAH,NEXA,SPF,XH2,MOD,SWX,NEO_L,SRC_BROKER device
    class TGT_BROKER,HA target
    class CLOUD optional
    classDef group fill:#8881,stroke:#888
    class devices,source,bridge,target,homeassistant group
    linkStyle 0,1,2,3,4,5,6,7,8 stroke:#2e9e5b,stroke-width:2px
    linkStyle 10,11 stroke:#3b7dd8,stroke-width:2px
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
| Device comms | `grobro/grobro/client.py` | Subscribes to `c/#`, descrambles, dispatches by message type, sends commands on `s/33/`. Combines the mixins below |
| Device config | `grobro/grobro/config.py` | Config reads and writes, config TLVs, NOAH/NEXA config, smart meter messages |
| Register messages | `grobro/grobro/modbus.py` | Modbus register messages, device detection, values passed to Home Assistant |
| Cloud forwarding | `grobro/grobro/forward.py` | Optional forwarding to and from the Growatt Cloud (`GROWATT_CLOUD`) |
| Parsing | `grobro/grobro/parser.py` | Config TLV parser, NOAH sub-parsers, unscramble |
| Packet building | `grobro/grobro/builder.py` | Scramble, CRC-16 append, hexdump |
| HA connection | `grobro/ha/client.py` | MQTT connection, availability, device configs. Combines the mixins below, whose shared state is declared in `grobro/ha/base.py` |
| HA discovery | `grobro/ha/discovery.py` | Discovery payload: controls, sensors, device info, entity migration |
| HA states | `grobro/ha/state.py` | Input and holding register values as states: enums, battery count, status sensor, glitch filter |
| Value cache | `grobro/ha/value_cache.py` | `KEEP_LAST_VALUES` and the persisted battery count |
| HA commands | `grobro/ha/commands.py` | Commands from HA, packed registers, config read sequencing |
| Time sync | `grobro/ha/time_sync.py` | `AUTO_TIME_SYNC`, the `Auto Time Sync` switch per device (`time_sync.json`), wake-up and 00:00/12:00 sync |
| Firmware | `grobro/ha/firmware.py` | NOAH/NEXA firmware version composed like the ShinePhone app shows it |
| Meter readings | `grobro/ha/meter.py` | `METER_TOPIC`: passes meter readings from MQTT to a NOAH or NEXA |
| Update entity | `grobro/ha/update.py` | `UPDATE_CHECK`: notify-only update entity for container installs |
| Health check | `grobro/health.py` | Health file written by the bridge loop, read by the Docker `HEALTHCHECK` |
| GroBro device | `grobro/ha/bridge.py` | The GroBro device in HA: version, broker connection, seen devices, broker certificate, support bundle button, debug logging switch |
| Detected devices | `grobro/detection.py` | Persists the devices identified behind unknown or generic dataloggers (`detected_devices.json`), loaded before the value cache |
| Certificate check | `grobro/certcheck.py` | Expiry, chain and key type of the device broker certificate |
| Statistics | `grobro/stats.py` | `BridgeStats`, shared by both clients: messages, decoding errors, last seen, recorded frames |
| Support bundle | `grobro/support.py` | Frame and log recorder, anonymizer and the support bundle file |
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

Devices identified behind unknown or generic dataloggers (by inverter serial or device type
code) and their inverter serials are stored in `detected_devices.json`. The HA client loads it
before anything else, so the first discovery after a restart already uses the detected
register map and doesn't have to be cleared later (which would make Home Assistant delete
and recreate the device).

Device configs are cached in memory (`_config_cache` dict) and also persisted to disk as
`config_{device_id}.json` files under `/config`. On startup, if a device's config
is not in the cache, `__device_info_from_config` falls back to loading from file, then to
creating a minimal config with just the serial number. Config files are written via
`DeviceConfig.to_file()` and read via `DeviceConfig.from_file()`.

The same `/config` directory also holds `state_cache_{device_id}.json` files with the
persisted battery count (`max_bat`, see [MAX_BAT](docs/protocol.md#_get_bat_number-and-max_bat)), with
`KEEP_BATTERY_POSITION` the slot of every battery pack by its serial (`bat_slots`, see
`_keep_battery_positions` in `grobro/ha/state.py`) and, with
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

- **Source broker** — where Growatt devices publish. Credentials defined via `SOURCE_*` env vars (default: `localhost:1883`, no TLS). With `DEVICE_BROKER=builtin` there is no source broker: `grobro/broker` opens the TLS port for the devices itself (see below).
- **Target broker** (port 1883) — where Home Assistant listens. Credentials via `TARGET_*` env vars.
- **Forward broker** (optional, `mqtt.growatt.com:7006`) — forwards messages to Growatt Cloud so the ShinePhone app remains functional. Credentials via `FORWARD_*` env vars. Forwarding is conditional: `GROWATT_CLOUD=true` forwards all devices; a comma-separated serial list forwards only matching devices. When `GROWATT_CLOUD_CONFIG_FILTER=true`, config write messages are blocked from forwarding.

### Built-in device broker

`grobro/broker` is a minimal MQTT 3.1.1 server for the dataloggers (`DEVICE_BROKER=builtin`), not a general broker:

- `packets.py`: codec for CONNECT, PUBLISH (QoS 0-2), SUBSCRIBE, UNSUBSCRIBE, PING and DISCONNECT. Strings stay bytes. It accepts what dataloggers get wrong: any protocol name, reserved flag bits, junk bytes after the serial in topics.
- `server.py`: asyncio listener in a daemon thread. A device is known by its serial (client ID, else user name) and may only publish to topics of its own serial. A second CONNECT on the same connection logs in again, a new connection with the same serial replaces the old one. Commands go out on the topic exactly as the device subscribed to it. Limits: TLS 1.2+, 128 KB per packet, 64 connections, 10 s for the TLS handshake and CONNECT, keepalive × 1.5.
- `transport.py`: `BuiltinTransport` gives the device client the paho interface it uses (`publish`, `loop_start`, `on_message`), so the rest of GroBro is unchanged. Messages that aren't for a device (NOAH/NEXA smart meter readings) go to the Home Assistant broker.
- `device_info()` keeps per serial: connected, since when, logins, protocol and the quirks it showed (`protocol_name`, `no_client_id`, `junk_in_client_id`, `junk_in_topic`, `second_connect`, `other_serial`, `packet_type_N`). The support bundle shows it as `device_broker` per device.
- `certs.py`: `DEVICE_BROKER_CERT`/`KEY`, else a self-signed RSA certificate in `/config/device_broker`, created with `openssl`.

Tests in `tests/test_broker.py` run real TLS connections against it: paho as a datalogger, raw packets for the quirks, a fuzz test of the parsers and an end-to-end run with a NEO frame.

## Extending GroBro

### Add a new register

1. **Identify** the register number, offset, size, and data type from a real device log
   (`LOG_LEVEL=DEBUG` or the `Debug Logging` switch of the GroBro device shows unscrambled hex).
2. **Edit** the appropriate `growatt_*_registers.json` file, adding an entry under
   `input_registers`, `holding_registers`, or `config_registers`.
3. **Decide the data type**: `FLOAT` with `mult` for scaled values, `ENUM` with `INT_MAP`
   for discrete states, etc. When in doubt, use `INT` and let users report the real meaning.
   Mark a register that nobody confirmed yet with `"experimental": true`, it shows in the register docs.
4. **Run tests**: `pytest` — no test changes needed if the new register is not tested
   directly. For coverage, add a fixture with the new register and a parsing assertion.
5. **Commit**.

### Add a new device family

1. **Create** `grobro/model/growatt_<name>_registers.json` with the full register map.
2. **Register** the JSON file in `grobro/model/growatt_registers.py`:
   - `import` the JSON
   - Add `KNOWN_<NAME>_REGISTERS = GroBroRegisters.model_validate(json.load(f))`
3. **Add prefix routing**: add an entry to `DEVICE_PREFIXES` in `grobro/model/growatt_registers.py`.
   If the family is identified by its inverter serial instead, add its prefixes to `INVERTER_PREFIXES`.
4. **Check special cases** in `grobro/grobro/client.py` and `grobro/ha/` that match on a
   prefix directly (e.g. NEO PV count detection, NOAH/NEXA message types).
5. **Create test fixtures** from real device logs (see [Testing](#testing)).
6. **Add fixture-driven tests** in the appropriate test file.
7. **Run full test suite** and verify coverage.

### Add a new NOAH message type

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

### Add a new HA platform type (e.g. `select`, `climate`)

Home Assistant MQTT discovery natively supports many platform types. To add one:

1. **Add a register entry** with `"homeassistant": { "type": "select", … }`.
2. `_command_components` in `ha/discovery.py` auto-generates the `cmps` entry from the
   Pydantic model — no code change is usually needed.
3. **Add command handling** in `ha/commands.py`: add the platform to `COMMAND_PLATFORMS`
   and handle its `set` action in `_handle_command`.
4. **Test** with a command-trigger test.

## Testing

### Test structure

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
├── test_detection.py               # Detected devices across restarts
├── test_device_detection.py        # Detection by inverter serial and device type code
├── test_mod_registers.py           # MOD register map
├── test_packed_and_scaled_controls.py  # Packed (bit field) and scaled holding registers
├── test_sph_and_controls.py        # SPH/SPA decoding and SPF/SPH controls
├── test_read_all_interval.py       # READ_ALL_INTERVAL
├── test_meter_topic.py             # METER_TOPIC
├── test_certcheck.py               # Broker certificate check
├── test_update_check.py            # UPDATE_CHECK
├── test_release_version.py         # Version bump of the release workflow
├── test_health.py                  # Container health check
├── test_entity_hygiene.py          # Entity names and entities hidden by default
├── test_blueprints.py              # Blueprints and dashboard examples
├── test_translations.py            # Add-on option translations are complete
├── test_time_sync.py               # Auto Time Sync switch and the scheduled sync
├── test_xh2_registers.py           # TL-XH battery block against a real capture
├── test_serials.py                 # Serials cleaned of stray bytes
├── test_register_docs.py           # Generated register pages
├── test_broker.py                  # Built-in device broker over real TLS connections
├── test_addon.py                   # MQTT broker of Home Assistant from the Supervisor
├── snapshots/                      # The recorded snapshots
└── model/
    ├── test_commands.py            # Binary fixture roundtrip + parsing
    └── test_models.py              # Pydantic model tests
```

### Binary fixtures

Raw scrambled packets are stored in `tests/model/data/*.bin`. Every `.bin` file must have
a corresponding test. The `test_all_binary_files_exist` fixture enforces this.

**Fixture creation workflow**:

1. **Capture** a real packet: set `LOG_LEVEL=DEBUG` or turn on `Debug Logging` on the GroBro
   device, then copy a line from the log:
   ```
   Unscrambled c/33/RAQ0E8H042: 00 00 00 07 02 41 01 04 …
   ```
2. **Extract the unscrambled hex** (everything after the topic).
3. **Scramble** it: `scramble(bytes.fromhex("<hex>"))`.
4. **Anonymize serials**: replace real serials with same-length test serials
   (`RAQ0E8H042` → `RAQ0TEST01`, `PTQ0N6Q0E3` → `PTQ0TEST01`, etc.).
5. **Save** the scrambled anonymized bytes as `tests/model/data/<DeviceType><Description>.bin`.

An existing file can be used as a reference for the correct format. The test
`test_no_original_serial` verifies that no real serials leaked into the repository.

**Important**: The `LOG.debug("Unscrambled …")` output in `grobro/grobro/client.py` is **already
unscrambled**. Do not call `unscramble()` again on hex copied from the log. The `.bin`
files store the scrambled payload as it arrives from MQTT.

### Test patterns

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

### Coverage requirements

- Project threshold: **85 %** (`fail_under = 85` in `pyproject.toml`)
- Patch threshold: **80 %**
- Run: `pytest --cov=grobro --cov-report=xml`
- Lint: `ruff check grobro/ tests/` (F rule set)

### Test markers

`pyproject.toml` defines two pytest markers:

| Marker | Purpose |
|--------|---------|
| `slow` | Marks slow tests (`-m "not slow"` to skip) |
| `integration` | Marks tests requiring external resources |

Neither marker is currently applied to any test — all tests are fast and self-contained.

### Snapshot tests

`tests/test_snapshots.py` records everything GroBro publishes to Home Assistant and sends to
devices (topics, payloads, retain flags and order) for every device family, from sample
payloads and from the binary fixtures. A refactoring must not change them. After an intended
change of the output, update them and review the diff:

```bash
GROBRO_UPDATE_SNAPSHOTS=1 pytest tests/test_snapshots.py
git diff tests/snapshots
```

### Test isolation notes

All client state lives on the instance, so every test gets a clean client. Module-level state
that tests have to reset: `_MAX_BAT_CACHE` (done by `conftest.py`), `DETECTED_DEVICES` and
`INVERTER_SERIALS` in `growatt_registers.py`. `conftest.py` also points `settings.CONFIG_DIR`
to a temporary directory per test.

## CI, tooling and releases

### GitHub Actions

| Workflow | File | Trigger | Action |
|----------|------|---------|--------|
| Tests | `tests.yml` | Push/PR to `main` and `release/**` | Matrix across Python 3.11–3.14, ruff lint, pytest with coverage, upload to Codecov |
| Docker build | `docker-build.yml` | CI pass on `main` | Multi-arch build (`linux/amd64`, `linux/arm64`, `linux/arm/v7`), push `:dev` to GHCR |
| Release | `release.yml` | Release published | Builds and pushes `:<version>`, `:v<version>` and `:latest`, then sets the version in `config.yaml` on `main` |
| GHCR cleanup | `ghcr-cleanup.yml` | Daily at 20:40 UTC | Remove old untagged images |

Dependabot (`.github/dependabot.yml`) proposes monthly updates for the actions, Python packages
and the base image. `.pre-commit-config.yaml` runs ruff and basic file checks before each commit.

Docker tags:
- `:dev` — latest `main` branch build
- `:latest` — latest release
- `:<version>` (e.g. `3.1.0`) — the tag the add-on pulls (`image:` in `config.yaml`)
- `:v<version>` — the same image with the release tag name

### CLI tools

| Tool | Path | Purpose |
|------|------|---------|
| `release_version` | `grobro/tools/release_version.py` | Sets the version in `config.yaml`, used by `release.yml` |
| `register_docs` | `grobro/tools/register_docs.py` | Generates the register pages of the docs site from the JSON maps |

### Versioning and releases

GroBro follows **semantic versioning** (`MAJOR.MINOR.PATCH`). The version lives in
`config.yaml` (`version:`). Home Assistant offers the add-on update as soon as it changes and pulls
`image:` with that version, so the image has to exist first. A release therefore works like this:

1. Add a `## vX.Y.Z` section to `CHANGELOG.md` (`### Breaking Changes`, `### New Features`,
   `### Bug Fixes`) and commit it to `main`. Don't change `version:`.
2. Publish a GitHub release tagged `vX.Y.Z` with that section as release notes.
3. `release.yml` builds and pushes the images (the image already reports the new version) and then
   commits `Bump to vX.Y.Z` to `main` with `python -m grobro.tools.release_version`, as the release
   author. On the first release it also enables `image:`, until then Home Assistant builds the
   add-on from the Dockerfile.

Release images from 3.2.0 on are signed keyless with cosign. To verify one:

```bash
cosign verify ghcr.io/robertzaage/grobro:<version> \
  --certificate-identity-regexp 'https://github.com/robertzaage/GroBro/.github/workflows/release.yml@.*' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

Add a version to `breaking_versions` in `config.yaml` when it needs manual steps, Home Assistant
then doesn't update across it automatically.

## Debugging

### Options

All options are environment variables, read once in `grobro/settings.py`. User-facing options
are documented in [CONFIGURATION.md](CONFIGURATION.md#environment-variable-reference). Options
only relevant for development and special setups:

| Variable | Default | Effect |
|----------|---------|--------|
| `CONFIG_DIR` | `/config` | Persisted device configs, detected devices, value cache, dumps and support bundles |
| `MQTT_CLIENT_SUFFIX` | (empty) | Suffix for the MQTT client IDs, the GroBro device and its availability topic, for parallel instances |
| `FORWARD_MQTT_HOST` / `_PORT` / `_TLS` / `_USER` / `_PASS` | `mqtt.growatt.com` / `7006` | Growatt Cloud broker used by `GROWATT_CLOUD` |
| `TARGET_*` | = `SOURCE_*` | Host, port, TLS, user and password of the Home Assistant broker default to the source broker. `*_TLS_VERIFY` and `*_CA_FILE` are not inherited |

### Message dump file naming

`DUMP_MESSAGES` saves raw (still-scrambled) MQTT payloads to topic-based subdirectories
with millisecond-precision timestamps:

```
/config/dump/<topic_parts>/<epoch_millis>.bin
```

For example, a message on topic `c/33/QMN000ABC1D2E3FG` is saved as:
```
/config/dump/c/33/QMN000ABC1D2E3FG/1700123456789.bin
```

Because the payload is saved before unscrambling, call `grobro.grobro.parser.unscramble()` on the
file contents before parsing.

### Testing with a second broker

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

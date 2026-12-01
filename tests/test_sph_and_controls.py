import struct
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from paho.mqtt.client import MQTTMessage

from grobro.grobro.builder import scramble
from grobro.grobro.client import Client
from grobro.grobro.parser import unscramble
from grobro.ha.client import Client as HaClient
from grobro.model import growatt_registers as regs
from grobro.model.modbus_message import GrowattModbusFunction
from grobro.model.mqtt_config import MQTTConfig

DATA_DIR = Path(__file__).parent / "model" / "data"
SPH_ID = "XYZ0000TEST0001"


@pytest.fixture(autouse=True)
def clear_detected_devices():
    regs.DETECTED_DEVICES.clear()
    yield
    regs.DETECTED_DEVICES.clear()


def _msg(topic, payload=b""):
    msg = MagicMock(spec=MQTTMessage)
    msg.topic = topic
    msg.payload = payload
    msg.qos = 0
    msg.retain = False
    msg.properties.json.return_value = {"UserProperty": []}
    return msg


@pytest.fixture
def sph_payload():
    # Reuse a real input register frame and turn its two blocks into the SPH ranges
    frame = bytearray(unscramble((DATA_DIR / "NeoReadInputRegisters.bin").read_bytes()))
    frame[38:68] = b"YRP0TEST01".ljust(30, b"\x00")
    first, second = 75, 75 + 4 + 125 * 2
    frame[first : first + 4] = struct.pack(">HH", 0, 124)
    frame[second : second + 4] = struct.pack(">HH", 1000, 1124)

    def put(register_no, raw):
        offset = (first + 4 + register_no * 2) if register_no < 1000 else (second + 4 + (register_no - 1000) * 2)
        frame[offset : offset + len(raw)] = raw

    put(1, struct.pack(">I", 50000))  # Ppv 5000.0 W
    put(35, struct.pack(">i", -12000))  # Pac -1200.0 W
    put(118, struct.pack(">H", 1))  # Priority Battery First
    put(1000, struct.pack(">H", 5))  # PV Bat Online
    put(1014, struct.pack(">H", 76))  # SOC 76 %
    put(1029, struct.pack(">i", 3000))  # Grid export 300.0 W
    put(1044, struct.pack(">I", 55))  # Grid import today 5.5 kWh

    with patch("grobro.grobro.client.mqtt.Client"):
        client = Client(MQTTConfig(host="localhost", port=1883), MQTTConfig(host="localhost", port=1883))
    client.on_input_register = MagicMock()
    client._client.on_message(None, None, _msg(f"c/33/{SPH_ID}", scramble(bytes(frame))))
    return client.on_input_register.call_args.args[0].payload


@pytest.mark.parametrize(
    "key, expected",
    [
        ("Ppv", 5000.0),
        ("Pac", -1200.0),
        ("Priority", "Battery First"),
        ("Inverter_Status", "PV On-Grid"),
        ("SOC", 76),
        ("Ptogrid_total", 300.0),
        ("Etouser_today", 5.5),
    ],
)
def test_sph_is_detected_and_decoded(sph_payload, key, expected):
    assert regs.get_device_type_name(SPH_ID) == "SPH"
    assert sph_payload[key] == pytest.approx(expected) if isinstance(expected, float) else sph_payload[key] == expected


@pytest.fixture
def ha_client():
    with patch("grobro.ha.client.mqtt.Client"), patch("grobro.ha.client.os.listdir", return_value=[]):
        client = HaClient(MQTTConfig(host="localhost", port=1883))
    client.on_command = MagicMock()
    return client


@pytest.mark.parametrize(
    "device_id, platform, name, payload, register_no, value",
    [
        ("ZGQ0000TEST0001", "number", "charge_stop_soc", b"90", 3048, 90),
        ("ZGQ0000TEST0001", "number", "discharge_stop_soc", b"20", 3037, 20),
        ("ZGQ0000TEST0001", "switch", "ac_charge", b"ON", 3049, 1),
        ("VWQ0000TEST0001", "number", "charge_rate", b"50", 3047, 50),
        ("VWQ0000TEST0001", "number", "on_grid_discharge_stop_soc", b"15", 3067, 15),
        ("ZGQ0000TEST0001", "switch", "inverter_power", b"OFF", 0, 0),
    ],
)
def test_xh2_and_mod_battery_controls(ha_client, device_id, platform, name, payload, register_no, value):
    ha_client._client.on_message(None, None, _msg(f"homeassistant/{platform}/grobro/{device_id}/{name}/set", payload))
    command = ha_client.on_command.call_args_list[0].args[0]
    assert command.register_no == register_no
    assert command.value == value


@pytest.mark.parametrize(
    "platform, name, payload, register_no, value",
    [
        ("time", "grid_first_1_start_time", b"05:30", 1080, 5 * 256 + 30),
        ("switch", "battery_first_2_enabled", b"ON", 1105, 1),
        ("number", "battery_first_stop_soc", b"95", 1091, 95),
        ("select", "priority", b"Battery First", 1044, 1),
    ],
)
def test_sph_controls(ha_client, platform, name, payload, register_no, value):
    regs.detect_device_by_inverter_serial(SPH_ID, "YRP0TEST01")
    ha_client._client.on_message(None, None, _msg(f"homeassistant/{platform}/grobro/{SPH_ID}/{name}/set", payload))
    command = ha_client.on_command.call_args_list[0].args[0]
    assert command.register_no == register_no
    assert command.value == value


@pytest.mark.parametrize(
    "key, register_no, raw, expected",
    [
        ("Vbat", 1013, struct.pack(">H", 542), 54.2),
        ("Ibat", 1088, struct.pack(">h", -1640), -16.4),
        ("BMS_Full_Capacity", 1092, struct.pack(">H", 3000), 300.0),
        ("BMS_Max_Cell_Voltage", 1108, struct.pack(">H", 3307), 3.307),
        ("Derating_Mode", 104, struct.pack(">H", 0), "No derating"),
        ("Temp1", 93, struct.pack(">h", -52), -5.2),
    ],
)
def test_sph_battery_and_diagnostic_registers(key, register_no, raw, expected):
    reg = regs.KNOWN_SPH_REGISTERS.input_registers[key]
    assert reg.growatt.position.register_no == register_no
    value = reg.growatt.data.parse(raw)
    assert value == expected if isinstance(expected, str) else value == pytest.approx(expected)


@pytest.mark.parametrize(
    "key, register_no, raw, expected",
    [
        ("EPS_Fac", 1067, struct.pack(">H", 5001), 50.01),
        ("EPS_Vac1", 1068, struct.pack(">H", 2304), 230.4),
        ("EPS_Iac1", 1069, struct.pack(">H", 52), 5.2),
        ("EPS_Pac1", 1070, struct.pack(">I", 12345), 1234.5),
        ("EPS_Load_Percent", 1080, struct.pack(">H", 37), 37),
    ],
)
def test_sph_eps_registers(key, register_no, raw, expected):
    reg = regs.KNOWN_SPH_REGISTERS.input_registers[key]
    assert reg.growatt.position.register_no == register_no
    assert reg.growatt.data.parse(raw) == pytest.approx(expected)


@pytest.mark.parametrize(
    "platform, name, payload, register_no, value",
    [
        ("select", "output_priority", b"Battery First", 1, 0),
        ("select", "output_priority", b"PV & Grid First", 1, 3),
        ("select", "charge_priority", b"PV Only", 2, 2),
        ("number", "max_charge_current", b"60", 34, 60),
        ("number", "ac_charge_current", b"30", 38, 30),
        ("switch", "buzzer", b"OFF", 22, 0),
        ("number", "generator_charge_current", b"40", 83, 40),
    ],
)
def test_spf_controls(ha_client, platform, name, payload, register_no, value):
    ha_client._client.on_message(None, None, _msg(f"homeassistant/{platform}/grobro/HAQ0000TEST0001/{name}/set", payload))
    command = ha_client.on_command.call_args_list[0].args[0]
    assert command.register_no == register_no
    assert command.value == value


@pytest.mark.parametrize(
    "battery_type, name, payload, register_no, value",
    [
        # Lithium: 0.1 %, an SPF 5000 ES reads 350 for 35 %
        ("Lithium", "battery_to_grid_soc", b"35", 37, 350),
        ("Lithium", "grid_to_battery_soc", b"95", 95, 950),
        ("Lithium", "battery_cutoff_soc", b"20", 82, 200),
        # Other battery types: 0.1 V, an SPF 6000 ES PLUS reads 460 for 46.0 V
        ("AGM", "battery_to_grid_voltage", b"46.0", 37, 460),
        ("Flooded", "grid_to_battery_voltage", b"54", 95, 540),
        ("User 2", "battery_cutoff_voltage", b"44.5", 82, 445),
        ("User", "bulk_charge_voltage", b"56.4", 35, 564),
        ("User", "float_charge_voltage", b"54", 36, 540),
    ],
)
def test_spf_battery_limits(ha_client, battery_type, name, payload, register_no, value):
    ha_client._holding_values[("HAQ0000TEST0001", "battery_type")] = battery_type
    ha_client._client.on_message(None, None, _msg(f"homeassistant/number/grobro/HAQ0000TEST0001/{name}/set", payload))
    command = ha_client.on_command.call_args_list[0].args[0]
    assert (command.register_no, command.value) == (register_no, value)


@pytest.mark.parametrize(
    "battery_type, name",
    [
        (None, "battery_cutoff_soc"),
        ("AGM", "battery_cutoff_soc"),
        ("Lithium", "battery_cutoff_voltage"),
        ("AGM", "bulk_charge_voltage"),
    ],
)
def test_spf_battery_limit_of_another_battery_type_is_not_written(ha_client, caplog, battery_type, name):
    if battery_type:
        ha_client._holding_values[("HAQ0000TEST0001", "battery_type")] = battery_type
    ha_client._client.on_message(None, None, _msg(f"homeassistant/number/grobro/HAQ0000TEST0001/{name}/set", b"46"))
    commands = [c.args[0] for c in ha_client.on_command.call_args_list]
    # only the battery type is read, so a retry works
    assert [(c.function, c.register_no) for c in commands] == [(GrowattModbusFunction.READ_SINGLE_REGISTER, 39)]
    assert "Not writing" in caplog.text


def test_spf_battery_limits_follow_the_battery_type_in_discovery(ha_client):
    cmps = ha_client._command_components("HAQ0000TEST0001", regs.KNOWN_SPF_REGISTERS)
    soc = cmps["grobro_HAQ0000TEST0001_cmd_battery_cutoff_soc"]
    voltage = cmps["grobro_HAQ0000TEST0001_cmd_battery_cutoff_voltage"]
    battery_type = cmps["grobro_HAQ0000TEST0001_cmd_battery_type"]
    assert soc["avty_mode"] == voltage["avty_mode"] == "all"
    # the device and bridge availability stay part of it
    assert [a["t"] for a in soc["avty"]][:2] == [
        "homeassistant/grobro/HAQ0000TEST0001/availability",
        "homeassistant/grobro/bridge/availability",
    ]
    condition = soc["avty"][2]
    assert condition["t"] == battery_type["state_topic"] == "homeassistant/sensor/grobro/HAQ0000TEST0001/battery_type/get"
    assert "available_if" not in soc
    assert "command_topic" not in battery_type

    assert condition["val_tpl"] == """{{ 'online' if value in ["Lithium"] else 'offline' }}"""
    assert voltage["avty"][2]["val_tpl"] == """{{ 'online' if value in ["AGM", "Flooded", "User", "User 2"] else 'offline' }}"""


def test_spf_battery_limit_conditions_name_an_existing_setting():
    for name, reg in regs.KNOWN_SPF_REGISTERS.holding_registers.items():
        condition = reg.homeassistant.available_if
        if condition:
            options = regs.KNOWN_SPF_REGISTERS.holding_registers[condition.key].growatt.data.enum_options
            assert set(condition.values) <= set(options.values.values()), name


@pytest.mark.parametrize(
    "name, minimum, maximum",
    [
        # SPF 6000 ES PLUS manual: P02 10-100 A, P11 0-80 A, Lithium P12 6-95 %, P13 10-100 %, P21 5-50 %
        ("max_charge_current", 10, 100),
        ("ac_charge_current", 0, 80),
        ("generator_charge_current", 0, 80),
        ("battery_to_grid_soc", 6, 95),
        ("grid_to_battery_soc", 10, 100),
        ("battery_cutoff_soc", 5, 50),
    ],
)
def test_spf_control_ranges(name, minimum, maximum):
    ha = regs.KNOWN_SPF_REGISTERS.holding_registers[name].homeassistant
    assert (ha.min, ha.max) == (minimum, maximum)


def test_unsupported_holding_register_is_not_published():
    """Models without a register answer 0xFFFF, which isn't a value."""
    from unittest.mock import MagicMock

    from grobro import grobro
    from grobro.model.mqtt_config import MQTTConfig
    with patch("paho.mqtt.client.Client", return_value=MagicMock()):
        gc = grobro.Client(MQTTConfig(host="localhost", port=1883), MQTTConfig(host="forward", port=7006))
    gc.on_holding_register_input = MagicMock()
    message = MagicMock()
    unsupported = (83, 37, 94)
    message.get_data.side_effect = lambda pos: b"\xff\xff" if pos.register_no in unsupported else (b"\x00\x1e" if pos.register_no == 38 else None)
    gc._publish_holding_registers("HAQ0000TEST0001", regs.KNOWN_SPF_REGISTERS, message)
    names = {value.name: value.value for value in gc.on_holding_register_input.call_args.args[0].payload}
    assert names == {"ac_charge_current": 30}


def test_spf_battery_settings_are_published_in_their_unit():
    from grobro import grobro
    with patch("paho.mqtt.client.Client", return_value=MagicMock()):
        gc = grobro.Client(MQTTConfig(host="localhost", port=1883), MQTTConfig(host="forward", port=7006))
    gc.on_holding_register_input = MagicMock()
    raw = {39: 3, 37: 350, 82: 460, 94: 420}
    message = MagicMock()
    message.get_data.side_effect = lambda pos: struct.pack(">H", raw[pos.register_no]) if pos.register_no in raw else None
    gc._publish_holding_registers("HAQ0000TEST0001", regs.KNOWN_SPF_REGISTERS, message)
    values = {value.name: value.value for value in gc.on_holding_register_input.call_args.args[0].payload}
    assert values["battery_type"] == "Lithium"
    assert values["battery_to_grid_soc"] == pytest.approx(35.0)
    # The same register as a voltage, Home Assistant shows only the entity matching the battery type
    assert values["battery_cutoff_voltage"] == pytest.approx(46.0)
    assert values["low_dc_cutoff_voltage"] == pytest.approx(42.0)


@pytest.mark.parametrize("family", ["XH2", "MOD"])
def test_inverter_fault_and_warning_texts(family):
    from grobro.ha.state import _status_summary
    from grobro.model.growatt_codes import fault_text, warning_texts

    known = getattr(regs, f"KNOWN_{family}_REGISTERS")
    assert fault_text(known, 203) == "PV isolation low (203)"
    assert fault_text(known, 999) == "Code 999"
    assert warning_texts(known, {"Warning_code": 401}) == ["Meter abnormal (401)"]
    assert warning_texts(known, {"Warning_code": 999}) == ["Warning 999"]
    assert warning_texts(known, {"Warning_code": 0}) == []
    summary = _status_summary({"Inverter_Status": "Fault", "Fault_code": 302, "Warning_code": 300}, known)
    assert summary == "Fault – No AC connection (302) – No grid (300)"


def test_neo_fault_codes_stay_raw():
    from grobro.model.growatt_codes import fault_text, warning_keys

    assert fault_text(regs.KNOWN_NEO_REGISTERS, 203) == "Code 203"
    assert warning_keys(regs.KNOWN_NEO_REGISTERS) == []


def test_spf_charge_voltages_take_the_range_of_the_manual():
    """An SPF 6000 ES PLUS runs at 56.5 V float, above the 56.0 V of the protocol (#241)."""
    holding = regs.KNOWN_SPF_REGISTERS.holding_registers
    for name in ("bulk_charge_voltage", "float_charge_voltage"):
        assert (holding[name].homeassistant.min, holding[name].homeassistant.max) == (48.0, 58.4)


def test_spf_has_no_registers_its_datalogger_leaves_empty():
    """121-124 and 148 are only in protocol V0.26, an SPF 6000 ES PLUS sends 0 or nonsense there (#241)."""
    used = {reg.growatt.position.register_no for reg in regs.KNOWN_SPF_REGISTERS.holding_registers.values()}
    assert not used & {121, 122, 123, 124, 148}

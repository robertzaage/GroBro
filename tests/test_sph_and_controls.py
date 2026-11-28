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
        ("number", "battery_to_grid_soc", b"30", 37, 30),
        ("number", "grid_to_battery_soc", b"95", 95, 95),
        ("number", "battery_cutoff_soc", b"20", 82, 20),
    ],
)
def test_spf_controls(ha_client, platform, name, payload, register_no, value):
    ha_client._client.on_message(None, None, _msg(f"homeassistant/{platform}/grobro/HAQ0000TEST0001/{name}/set", payload))
    command = ha_client.on_command.call_args_list[0].args[0]
    assert command.register_no == register_no
    assert command.value == value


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
    message.get_data.side_effect = lambda pos: b"\xff\xff" if pos.register_no == 83 else (b"\x00\x1e" if pos.register_no == 38 else None)
    gc._publish_holding_registers("HAQ0000TEST0001", regs.KNOWN_SPF_REGISTERS, message)
    names = {value.name: value.value for value in gc.on_holding_register_input.call_args.args[0].payload}
    assert names == {"ac_charge_current": 30}

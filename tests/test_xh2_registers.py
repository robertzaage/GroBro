import struct
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from paho.mqtt.client import MQTTMessage

from grobro.grobro.builder import scramble
from grobro.grobro.client import Client
from grobro.grobro.parser import unscramble
from grobro.model.growatt_registers import KNOWN_NEO_REGISTERS, KNOWN_XH2_REGISTERS
from grobro.model.mqtt_config import MQTTConfig

DATA_DIR = Path(__file__).parent / "model" / "data"

# NeoReadInputRegisters.bin carries the 3000-3124 and 3125-3249 blocks, see test_mod_registers.py
BLOCK_3000 = 79
BLOCK_3125 = BLOCK_3000 + 125 * 2 + 4

# Total work time and start delay of a MID 15KTL3-XH (#281), registers 3047-3048 and 3115
CAPTURE_3000 = {3047: [0x0567, 0x92E0], 3115: [30]}

# Battery block of a MIN 6000TL-XH, read from a real device (registers 3164-3181 and 3189-3231)
CAPTURE = {
    3164: [0, 6, 513, 0, 0, 21294, 22, 93, 3928, 2007, 10, 10, 264, 0, 0, 4950, 0, 0],
    3189: [59, 9, 0, 251, 236, 2, 14, 0, 0, 1, 0, 44, 44, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 2, 0, 0, 93, 21300, 65306,
           384, 200, 2500, 0, 100, 22720, 18880, 0, 0, 10398, 0, 0, 3314, 3311],
}


@pytest.fixture
def xh2_payload():
    frame = bytearray(unscramble((DATA_DIR / "NeoReadInputRegisters.bin").read_bytes()))
    for start, words in CAPTURE_3000.items():
        offset = BLOCK_3000 + (start - 3000) * 2
        raw = struct.pack(f">{len(words)}H", *words)
        frame[offset : offset + len(raw)] = raw
    for start, words in CAPTURE.items():
        offset = BLOCK_3125 + (start - 3125) * 2
        raw = struct.pack(f">{len(words)}H", *words)
        frame[offset : offset + len(raw)] = raw

    with patch("grobro.grobro.client.mqtt.Client"):
        client = Client(MQTTConfig(host="localhost", port=1883), MQTTConfig(host="localhost", port=1883))
    client.on_input_register = MagicMock()
    msg = MagicMock(spec=MQTTMessage)
    msg.topic = "c/33/ZGQ0000TEST0001"
    msg.payload = scramble(bytes(frame))
    msg.qos = 0
    msg.retain = False
    msg.properties.json.return_value = {"UserProperty": []}
    client._client.on_message(None, None, msg)
    return client.on_input_register.call_args.args[0].payload


@pytest.mark.parametrize(
    "key, expected",
    [
        ("Time_total", 12593.6),  # hours, from 0.5 s steps
        ("inv_start_delay_time", 30),
        ("SysState_Mode", "Discharging"),
        ("SysState_State", "Normal"),
        ("FaultCode", 0),
        ("Vbat", 212.94),
        ("SOC", 93),
        ("Vbus1", 392.8),
        ("TempA", 26.4),
        ("Pdischr", 495.0),
        ("BMS_MaxVoltCellNo", 59),
        ("BMS_MinVoltCellNo", 9),
        ("BMS_MaxCellTemp", 25.1),
        ("BMS_AvgTemp", 23.6),
        ("BMS_PackCount", 1),
        ("BMS_Status", "Discharging"),
        ("BMS_SOC", 93),
        ("BMS_BatteryVolt", 213.0),
        ("BMS_BatteryCurr", -2.3),
        ("BMS_MaxDischrCurr", 25.0),
        ("BMS_SOH", 100),
        ("BMS_ChargeVoltLimit", 227.2),
        ("BMS_DischrVoltLimit", 188.8),
        ("BMS_CellVoltMax", 3.314),
        ("BMS_CellVoltMin", 3.311),
    ],
)
def test_xh2_battery_block_matches_a_real_min_tl_xh(xh2_payload, key, expected):
    assert xh2_payload[key] == pytest.approx(expected)


def test_xh2_battery_block_has_no_reserved_registers():
    used = {reg.growatt.position.register_no for reg in KNOWN_XH2_REGISTERS.input_registers.values()}
    assert not used & {3186, 3206, 3207, 3208, 3209, 3227, 3228, 3229}


def test_neo_has_no_battery_values():
    # A NEO has no battery, the storage registers of the 3000 layout stay empty
    used = {reg.growatt.position.register_no for reg in KNOWN_NEO_REGISTERS.input_registers.values()}
    assert not used & (set(range(3125, 3137)) | set(range(3164, 3233)))

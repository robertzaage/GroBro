import json
import struct

from grobro.grobro import parser


def test_parse_noah_6f64():
    device_id = "0PVPTEST123456789"
    eco_sn = "b827eb999999"
    json_data = json.dumps({"manu": "everhome", "model": "EcoTracker", "sn": eco_sn, "t_act": 150})
    json_bytes = json_data.encode("ascii")
    json_len = len(json_bytes)
    total_len = 79 + json_len + 2
    data = bytearray(total_len)
    data[0:2] = b"\x00\x01"
    data[2:4] = b"\x00\x07"
    data[4:6] = total_len.to_bytes(2, "big")
    data[6:8] = b"\x6f\x64"
    data[8:8 + 30] = device_id.encode("ascii").ljust(30, b"\x00")
    data[38:38 + 30] = eco_sn.encode("ascii").ljust(30, b"\x00")
    data[68:75] = bytes([26, 5, 15, 17, 12, 9, 1])  # 2026-05-15 17:12:09.001
    data[75:79] = json_len.to_bytes(4, "big")
    data[79:79 + json_len] = json_bytes

    result = parser.parse_noah_6f64(bytes(data))
    assert result["message_type"] == 0x6F64
    assert result["device_id"] == device_id
    assert result["smart_meter_sn"] == eco_sn
    assert "2026-05-15T17:12:09.001" in result["timestamp"]
    assert json.loads(result["data"])["t_act"] == 150

    dispatched = parser.parse_noah_message(bytes(data))
    assert dispatched is not None
    assert dispatched["message_type"] == 0x6F64


def test_parse_noah_message_too_short():
    assert parser.parse_noah_message(b"") is None
    assert parser.parse_noah_message(b"\x00\x01") is None


def test_parse_noah_message_unknown_type():
    data = b"\x00\x01\x00\x07\x00\x10\xff\xff" + b"\x00" * 16
    result = parser.parse_noah_message(data)
    assert result is None


def test_parse_short_fe18_281():
    """A ShineWiLan-X2 sends a 41 byte 0xFE18 every 5 minutes."""
    data = b"\x00\x01\x00\x07\x00\x21\xfe\x18" + b"\x00" * 16 + b"\x00" * 17
    result = parser.parse_noah_message(data)
    assert result["message_type"] == 0xFE18
    assert result["tlv_length"] == 0 and result["datetime"] == ""


def test_parse_noah_fe19_payload_too_short():
    data = b"\x00\x01\x00\x07\x00\x10\xfe\x19" + b"\x00" * 16 + b"\x00" * 17
    result = parser.parse_noah_fe19(data)
    assert result["message_type"] == 0xFE19
    assert "error" in result


def test_parse_config_type_non_ascii_value():
    data = b"\x00\x04\x00\x02\x00\x01"
    config = parser.parse_config_type(data, 0)
    d = config.model_dump()
    assert d.get("data_interval") == "0001"


def test_parse_config_type_no_params():
    data = b"\xff\xff\x00\x00\x00\xff"
    config = parser.parse_config_type(data, 0)
    assert config.model_dump().get("raw") is not None


def test_parse_neo_config_read_uses_declared_value_length():
    # Real NEO response shape observed for register 76. The Wi-Fi RSSI value is
    # '-055' and additional bytes follow before the CRC; they must not be
    # included in the decoded value.
    data = bytes.fromhex(
        "00 01 00 07 00 30 01 19 "
        "51 4d 4e 30 30 30 41 42 43 31 44 32 45 33 46 47 "
        "00 00 00 00 00 00 00 00 00 00 00 00 00 00 "
        "00 02 00 00 4c 00 04 2d 30 35 35 00 05 00 01 31 ca f3"
    )

    result = parser.parse_config_message(data)

    assert result["message_type"] == 0x0119
    assert result["device_id"] == "QMN000ABC1D2E3FG"
    assert result["register_no"] == 76
    assert result["value"] == "-055"


def test_parse_gtsw_config_announcement_only_returns_first_value():
    # NEO datalogger GTSW0000 announces its config as a chain of TLVs. Only the
    # value of the first register may end up in its state topic (#219).
    tlvs = b"".join(
        struct.pack(">HH", reg, len(val)) + val
        for reg, val in [(5, b"1"), (6, b"32"), (8, b"QMN000ABC1D2E3FG"), (20, b"GTSW0000"), (21, b"3.8.2.8")]
    )
    body = b"QMN000ABC1D2E3FG" + bytes(14) + struct.pack(">HxHH", 2, 4, 1) + b"1" + tlvs
    data = struct.pack(">HHHH", 1, 7, len(body) + 4, 0x0119) + body + b"\x00\x00"

    result = parser.parse_config_message(data)

    assert result["register_no"] == 4
    assert result["value"] == "1"

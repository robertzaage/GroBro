import pytest

from grobro.grobro.client import _extract_device_id
from grobro.grobro.parser import parse_noah_0110
from grobro.serials import clean_serial


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("ZGQ0F5601J?\x18", "ZGQ0F5601J"),
        (b"RAQ0E8H042\xfe\xff\x00\x00", "RAQ0E8H042"),
        (b"QMN000ABC1D2E3FG\x00\x00", "QMN000ABC1D2E3FG"),
        ("0PVP0000TEST0001", "0PVP0000TEST0001"),
    ],
)
def test_clean_serial(raw, expected):
    assert clean_serial(raw) == expected


def test_topic_serial():
    assert _extract_device_id("s/33/RFM0EXE0TH\x00") == "RFM0EXE0TH"


def test_serial_inside_a_frame_is_cleaned():
    # NOAH 0x0110 carries the device serial at bytes 8-24, a datalogger may pad it with junk
    frame = bytearray(40)
    frame[8:24] = b"0PVP0000TEST\xfe\xff\x00\x00"
    assert parse_noah_0110(bytes(frame))["device_id"] == "0PVP0000TEST"

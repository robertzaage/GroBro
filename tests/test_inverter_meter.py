"""Values of the meter wired to an inverter behind a ShineWiLan-X2 (#281)."""

import json
from unittest.mock import MagicMock, patch

import pytest
from paho.mqtt.client import MQTTMessage

from grobro import detection, ha, support
from grobro.grobro.builder import scramble
from grobro.grobro.client import Client
from grobro.grobro.parser import parse_meter
from grobro.model import growatt_registers as regs
from grobro.model.mqtt_config import MQTTConfig
from grobro.stats import BridgeStats

DEVICE_ID = "ZGQ0000TEST0001"
# A MID 15KTL3-XH with an SDM630, serials masked. ShinePhone showed 8622.3 kWh import and 19185.0 kWh export
FRAME = bytes.fromhex(
    "00000007010e01205858585858585858585800000000000000000000000000000000000000005858585858585858585800000000000000000000000000000000000000001a0c040e2f3300c8000000860000093d0000093b000009450000000a000000120000000d0000000000000099fffffeb9000009680000116100000c76fffff699ffffeea3fffff39bffffffdf00000026ffffff99ffffff52000022e5ffffd8f6ffffffe9000001f300000fff0000100500001007000150cf0002ed6a000002300001a17400048c7700043e390001a3a4000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000004327"
)


def _frame(device_id=DEVICE_ID) -> bytes:
    frame = bytearray(FRAME)
    frame[8:38] = device_id.encode().ljust(30, b"\0")
    return bytes(frame)


@pytest.fixture(autouse=True)
def _clean_state(monkeypatch):
    regs.METER_DEVICES.clear()
    monkeypatch.setattr(detection, "_saved", {})
    yield
    regs.METER_DEVICES.clear()


def _device_client():
    with patch("grobro.grobro.client.mqtt.Client"):
        client = Client(MQTTConfig(host="localhost", port=1883), MQTTConfig(host="localhost", port=1883))
    client.on_meter = MagicMock()
    client.on_input_register = MagicMock()
    return client


def _ha_client():
    with patch("paho.mqtt.client.Client", return_value=MagicMock()):
        return ha.Client(MQTTConfig(host="localhost", port=1883))


def _msg(topic, payload):
    msg = MagicMock(spec=MQTTMessage)
    msg.topic = topic
    msg.payload = payload
    msg.qos = 0
    msg.retain = False
    msg.properties.json.return_value = {"UserProperty": []}
    return msg


def test_parse_meter():
    meter = parse_meter(_frame())
    assert meter["device_id"] == DEVICE_ID
    assert len(meter["values"]) == 200
    assert parse_meter(_frame()[:100]) is None


def test_meter_values():
    client = _device_client()
    client._client.on_message(None, None, _msg(f"c/33/{DEVICE_ID}", scramble(_frame())))

    device_id, values = client.on_meter.call_args.args
    assert device_id == DEVICE_ID
    assert values == pytest.approx(
        {
            "meter_voltage_l1": 236.5,
            "meter_voltage_l2": 236.3,
            "meter_voltage_l3": 237.3,
            "meter_current_l1": 1.0,
            "meter_current_l2": 1.8,
            "meter_current_l3": 1.3,
            "meter_power_l1": 0.0,
            "meter_power_l2": 15.3,
            "meter_power_l3": -32.7,
            "meter_power": -17.4,
            "meter_frequency": 49.9,
            "meter_import_total": 8622.3,
            "meter_export_total": 19185.0,
        }
    )
    client.on_input_register.assert_not_called()
    assert DEVICE_ID not in client._stats.unknown_frames.frames()


def test_meter_sensors_appear_with_the_first_values(_tmp_config_dir):
    client = _ha_client()
    discovery_topic = f"homeassistant/device/{DEVICE_ID}/config"
    client._publish_device_discovery(DEVICE_ID)
    first = json.loads(client._discovery_payload_cache[DEVICE_ID])
    assert f"grobro_{DEVICE_ID}_meter_power" not in first["cmps"]

    client.publish_meter(DEVICE_ID, {"meter_power": -17.4, "meter_import_total": 8622.3})

    cmps = json.loads(client._discovery_payload_cache[DEVICE_ID])["cmps"]
    power = cmps[f"grobro_{DEVICE_ID}_meter_power"]
    assert power["state_topic"] == f"homeassistant/grobro/{DEVICE_ID}/meter/state"
    assert power["unit_of_measurement"] == "W"
    assert cmps[f"grobro_{DEVICE_ID}_meter_import_total"]["state_class"] == "total_increasing"
    # The inverter values keep their own topic
    assert cmps[f"grobro_{DEVICE_ID}_Vac1"]["state_topic"] == f"homeassistant/grobro/{DEVICE_ID}/state"
    published = {c.args[0]: c.args[1] for c in client._client.publish.call_args_list}
    assert json.loads(published[f"homeassistant/grobro/{DEVICE_ID}/meter/state"])["meter_power"] == -17.4
    assert published[discovery_topic]


def test_meter_survives_a_restart(_tmp_config_dir):
    _ha_client().publish_meter(DEVICE_ID, {"meter_power": 1.0})
    assert json.loads((_tmp_config_dir / detection.FILE_NAME).read_text())[DEVICE_ID]["meter"] is True

    regs.METER_DEVICES.clear()
    client = _ha_client()
    client._publish_device_discovery(DEVICE_ID)
    assert f"grobro_{DEVICE_ID}_meter_power" in json.loads(client._discovery_payload_cache[DEVICE_ID])["cmps"]


def test_unknown_device_is_ignored():
    client = _ha_client()
    client.publish_meter("XYZ0000TEST0001", {"meter_power": 1.0})
    assert "XYZ0000TEST0001" not in regs.METER_DEVICES
    client._client.publish.assert_not_called()


def test_meter_frames_in_the_bundle_have_no_serials():
    with patch("grobro.grobro.client.mqtt.Client"):
        client = Client(MQTTConfig(host="localhost", port=1883), MQTTConfig(host="localhost", port=1883), BridgeStats())
    client.on_meter = MagicMock()
    frame = bytearray(_frame())
    frame[38:68] = b"KLN0TEST01".ljust(30, b"\0")
    client._client.on_message(None, None, _msg(f"c/33/{DEVICE_ID}", scramble(bytes(frame))))

    bundle = support.build_bundle(client._stats, {}, {})
    (device,) = bundle["devices"].values()
    assert len(bytes.fromhex(device["frames"][0]["hex"])) == len(frame)
    text = json.dumps(bundle)
    for serial in (DEVICE_ID, "KLN0TEST01"):
        assert serial not in text and serial.encode().hex() not in text

"""METER_TOPIC: meter readings from MQTT without an automation."""

import struct
from unittest.mock import MagicMock, patch

import pytest

from grobro import ha, settings
from grobro.ha import meter
from grobro.ha.meter import parse_meter_payload
from grobro.model.modbus_message import GrowattModbusFunction
from grobro.model.mqtt_config import MQTTConfig

NEXA_ID = "0HVR0000TEST0001"
TOPIC = "shellies/em/status"


@pytest.mark.parametrize(
    "payload, path, expected",
    [
        (b"350", "", 350.0),
        (b"-120.6", "", -120.6),
        (b'{"total_act_power": 812.5}', "total_act_power", 812.5),
        (b'{"ENERGY": {"Power": "42"}}', "ENERGY.Power", 42.0),
        (b'{"em": [{"power": 1}, {"power": 2}]}', "em.1.power", 2.0),
        (b'{"em": [{"power": 1}]}', "em.5.power", None),
        (b'{"a": 1}', "b", None),
        (b"on", "", None),
        (b"true", "", None),
        (b"NaN", "", None),
        (b"\xff", "", None),
        (b'{"a": {"b": 1}}', "a", None),
    ],
)
def test_parse_meter_payload(payload, path, expected):
    assert parse_meter_payload(payload, path) == expected


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(settings, "METER_TOPIC", TOPIC)
    monkeypatch.setattr(settings, "METER_DEVICE", NEXA_ID)
    with patch("paho.mqtt.client.Client", return_value=MagicMock()):
        c = ha.Client(MQTTConfig(host="localhost", port=1883))
    c.on_command = MagicMock()
    return c


@pytest.fixture
def clock(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(meter.time, "monotonic", lambda: now[0])
    return now


def _msg(topic, payload):
    msg = MagicMock()
    msg.topic = topic
    msg.payload = payload
    return msg


def _readings(client):
    values = []
    for call in client.on_command.call_args_list:
        command = call.args[0]
        assert command.function == GrowattModbusFunction.PRESET_MULTIPLE_REGISTER
        export, imp, valid = struct.unpack(">3H", command.values[-6:])
        values.append(None if not valid else (imp if imp else -export))
    return values


def test_subscribes_on_connect(client):
    client._on_connect(None, None, None, 0, None)
    client._client.subscribe.assert_any_call(TOPIC)


def test_reading_is_passed_to_the_device(client, clock):
    client._on_message(None, None, _msg(TOPIC, b"250"))
    assert _readings(client) == [250]


def test_readings_are_rate_limited_and_the_latest_wins(client, clock):
    client._on_message(None, None, _msg(TOPIC, b"100"))
    clock[0] += 0.5
    client._on_message(None, None, _msg(TOPIC, b"-80"))
    client._on_message(None, None, _msg(TOPIC, b"-90"))
    assert _readings(client) == [100]
    clock[0] += meter.METER_MIN_INTERVAL
    client._send_meter_reading(keepalive=True)
    assert _readings(client) == [100, -90]


def test_reading_is_repeated_while_the_meter_publishes(client, clock):
    client._on_message(None, None, _msg(TOPIC, b"100"))
    clock[0] += meter.METER_KEEPALIVE
    client._send_meter_reading(keepalive=True)
    assert _readings(client) == [100, 100]


def test_old_reading_is_not_repeated(client, clock):
    """When the meter stops publishing, the device must not keep acting on the last reading."""
    client._on_message(None, None, _msg(TOPIC, b"100"))
    clock[0] += meter.METER_MAX_AGE + 1
    client._send_meter_reading(keepalive=True)
    assert _readings(client) == [100]


def test_invert(client, clock, monkeypatch):
    monkeypatch.setattr(settings, "METER_INVERT", True)
    client._on_message(None, None, _msg(TOPIC, b"300"))
    assert _readings(client) == [-300]


def test_json_path(client, clock, monkeypatch):
    monkeypatch.setattr(settings, "METER_JSON_PATH", "total_act_power")
    client._on_message(None, None, _msg(TOPIC, b'{"total_act_power": -55.4, "id": 0}'))
    assert _readings(client) == [-55]


@pytest.mark.parametrize("payload", [b"garbage", b"70000", b'{"x": 1}'])
def test_invalid_payloads_are_ignored(client, clock, payload):
    client._on_message(None, None, _msg(TOPIC, payload))
    client.on_command.assert_not_called()


def test_only_noah_and_nexa(client, clock, monkeypatch):
    monkeypatch.setattr(settings, "METER_DEVICE", "QMN0000TEST0001")
    client._on_message(None, None, _msg(TOPIC, b"100"))
    client.on_command.assert_not_called()


def test_stop_withdraws_the_reading(client, clock):
    client._on_message(None, None, _msg(TOPIC, b"100"))
    client.stop()
    assert _readings(client) == [100, None]


def test_stop_without_readings_sends_nothing(client):
    client.stop()
    client.on_command.assert_not_called()


def test_disabled_without_device(monkeypatch):
    monkeypatch.setattr(settings, "METER_TOPIC", TOPIC)
    monkeypatch.setattr(settings, "METER_DEVICE", "")
    with patch("paho.mqtt.client.Client", return_value=MagicMock()):
        c = ha.Client(MQTTConfig(host="localhost", port=1883))
    c._on_connect(None, None, None, 0, None)
    assert all(call.args[0] != TOPIC for call in c._client.subscribe.call_args_list)
    assert not c._is_meter_topic(TOPIC)


def test_tick_keeps_running(client, monkeypatch):
    created = []

    def make(interval, function):
        timer = MagicMock(interval=interval, function=function)
        created.append(timer)
        return timer

    monkeypatch.setattr(meter, "Timer", make)
    client._schedule_meter_tick()
    client._send_meter_reading = MagicMock(side_effect=RuntimeError("boom"))
    created[0].function()
    assert len(created) == 2

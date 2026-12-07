"""READ_ALL_INTERVAL: reading all values periodically."""

import importlib
import time
from unittest.mock import MagicMock, patch

import pytest

from grobro import ha, settings
from grobro.model.growatt_registers import HomeAssistantInputRegister
from grobro.model.modbus_message import GrowattModbusFunction
from grobro.model.mqtt_config import MQTTConfig

NEO_ID = "QMN0000TEST0001"


@pytest.fixture
def client():
    with patch("paho.mqtt.client.Client", return_value=MagicMock()):
        c = ha.Client(MQTTConfig(host="localhost", port=1883))
    c.on_command = MagicMock()
    c.on_config_read = MagicMock()
    return c


@pytest.fixture
def timers():
    """Timers are created but never started, the tests run their functions themselves."""
    created = []

    def make(interval, function, args=None, kwargs=None):
        timer = MagicMock(interval=interval, function=function, args=args or [])
        created.append(timer)
        return timer

    with patch("grobro.ha.commands.Timer", side_effect=make), patch("grobro.ha.client.Timer", side_effect=make):
        yield created


def test_off_with_zero(client, timers):
    assert settings.READ_ALL_INTERVAL == 0
    client._schedule_read_all()
    client._read_all_once_seen(NEO_ID)
    assert timers == []


def test_reads_all_devices_periodically(client, timers, monkeypatch):
    monkeypatch.setattr(settings, "READ_ALL_INTERVAL", 10)
    client._discovery_cache.append(NEO_ID)
    client._last_values_at[NEO_ID] = time.time()
    client._schedule_read_all()
    (timer,) = timers
    assert timer.interval == 600
    timer.start.assert_called_once()

    timer.function(*timer.args)
    reads = [c.args[0] for c in client.on_command.call_args_list]
    assert reads and all(r.function == GrowattModbusFunction.READ_SINGLE_REGISTER for r in reads)
    # Config reads are queued and the timer is scheduled again
    assert client._config_read_queues[NEO_ID]
    assert len([t for t in timers if t.interval == 600]) == 2


@pytest.mark.parametrize("age", [None, 20 * 60, 2 * 3600])
def test_devices_without_values_arent_read(client, timers, monkeypatch, age):
    # A NEO is off at night, reading it only gave six timeouts every hour. 20 minutes: after sunset
    monkeypatch.setattr(settings, "READ_ALL_INTERVAL", 60)
    client._discovery_cache.append(NEO_ID)
    if age:
        client._last_values_at[NEO_ID] = time.time() - age
    client.read_all_devices()
    client.on_command.assert_not_called()
    assert not client._config_read_queues.get(NEO_ID)


def test_devices_sending_values_are_read(client, timers, monkeypatch):
    monkeypatch.setattr(settings, "READ_ALL_INTERVAL", 60)
    client._discovery_cache.append(NEO_ID)
    client._last_values_at[NEO_ID] = time.time() - 5 * 60
    client.read_all_devices()
    client.on_command.assert_called()


def test_running_config_reads_arent_queued_twice(client, timers):
    from grobro.model.growatt_registers import get_known_registers
    registers = get_known_registers(NEO_ID)
    client._read_all(NEO_ID, registers)
    queued = len(client._config_read_queues[NEO_ID])
    client._read_all(NEO_ID, registers)
    assert len(client._config_read_queues[NEO_ID]) == queued


def test_errors_dont_stop_the_timer(client, timers, monkeypatch):
    monkeypatch.setattr(settings, "READ_ALL_INTERVAL", 10)
    client._discovery_cache.append(NEO_ID)
    client._last_values_at[NEO_ID] = time.time()
    client.on_command.side_effect = RuntimeError("boom")
    client.read_all_devices(reschedule=True)
    assert [t.interval for t in timers] == [600]


def test_new_device_is_read_soon(client, timers, monkeypatch):
    monkeypatch.setattr(settings, "READ_ALL_INTERVAL", 10)
    for _ in range(2):
        client.publish_input_register(HomeAssistantInputRegister(device_id=NEO_ID, payload={"Ppv": 1}))
    first_reads = [t for t in timers if t.interval == settings.READ_ALL_FIRST_DELAY]
    assert len(first_reads) == 1
    first_reads[0].function(*first_reads[0].args)
    assert client.on_command.called


def test_stop_cancels_the_timer(client, timers, monkeypatch):
    monkeypatch.setattr(settings, "READ_ALL_INTERVAL", 10)
    client._schedule_read_all()
    client.stop()
    timers[0].cancel.assert_called_once()
    client._schedule_read_all()
    assert len(timers) == 1


@pytest.mark.parametrize("raw, expected", [("", 60), ("0", 0), ("2", 5), ("15", 15), ("abc", 60)])
def test_interval_option(monkeypatch, raw, expected):
    monkeypatch.setenv("READ_ALL_INTERVAL", raw)
    try:
        assert importlib.reload(settings).READ_ALL_INTERVAL == expected
    finally:
        monkeypatch.delenv("READ_ALL_INTERVAL")
        importlib.reload(settings)

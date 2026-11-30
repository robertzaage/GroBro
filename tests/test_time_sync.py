import json
from unittest.mock import MagicMock, patch

import pytest
from paho.mqtt.client import MQTTMessage

from grobro import settings
from grobro.ha.client import Client
from grobro.model.growatt_registers import HomeAssistantInputRegister
from grobro.model.mqtt_config import MQTTConfig

DEVICE = "QMN000ABC1D2E3FG"
SWITCH_TOPIC = f"homeassistant/switch/grobro/{DEVICE}/auto_time_sync"


@pytest.fixture(autouse=True)
def timer(monkeypatch):
    """No real timer threads, the scheduled sync is called directly."""
    mock = MagicMock()
    monkeypatch.setattr("grobro.ha.time_sync.Timer", mock)
    return mock


def _client():
    with patch("grobro.ha.client.mqtt.Client"):
        client = Client(MQTTConfig(host="localhost", port=1883))
    client.on_config_command = MagicMock()
    return client


@pytest.fixture
def clock(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr("grobro.ha.time_sync.time.monotonic", lambda: now[0])
    return now


def _publish(client):
    client.publish_input_register(HomeAssistantInputRegister(device_id=DEVICE, payload={"Ppv": 10}))


def _syncs(client):
    return [c for c in client.on_config_command.call_args_list if c.args[:2] == (DEVICE, 31)]


def _switch(client, payload: bytes):
    msg = MagicMock(spec=MQTTMessage)
    msg.topic = f"{SWITCH_TOPIC}/set"
    msg.payload = payload
    client._on_message(None, None, msg)


def _published(client, topic):
    return [c.args[1] for c in client._client.publish.call_args_list if c.args[0] == topic]


def test_timer_runs_also_without_auto_time_sync(monkeypatch, timer):
    monkeypatch.setattr("grobro.settings.AUTO_TIME_SYNC", False)
    _client()
    delay = timer.call_args.args[0]
    assert 0 < delay <= 12 * 3600
    timer.return_value.start.assert_called_once()


def test_wake_sync_follows_the_option(monkeypatch, clock):
    monkeypatch.setattr("grobro.settings.AUTO_TIME_SYNC", True)
    client = _client()
    _publish(client)
    assert len(_syncs(client)) == 1
    clock[0] += 300
    _publish(client)
    assert len(_syncs(client)) == 1
    clock[0] += settings.TIME_SYNC_WAKE_GAP
    _publish(client)
    assert len(_syncs(client)) == 2


def test_no_sync_without_auto_time_sync(monkeypatch, clock):
    monkeypatch.setattr("grobro.settings.AUTO_TIME_SYNC", False)
    client = _client()
    _publish(client)
    assert _syncs(client) == []


def test_scheduled_sync_skips_sleeping_devices(monkeypatch, clock, timer):
    monkeypatch.setattr("grobro.settings.AUTO_TIME_SYNC", True)
    client = _client()
    _publish(client)
    client.on_config_command.reset_mock()

    client._scheduled_time_sync()
    assert len(_syncs(client)) == 1

    # A NEO at midnight: silent since sunset
    clock[0] += settings.TIME_SYNC_WAKE_GAP
    client.on_config_command.reset_mock()
    client._scheduled_time_sync()
    assert _syncs(client) == []
    # rescheduled both times
    assert timer.return_value.start.call_count == 3


def test_scheduled_sync_survives_errors(monkeypatch, clock, timer):
    monkeypatch.setattr("grobro.settings.AUTO_TIME_SYNC", True)
    client = _client()
    _publish(client)
    client.on_config_command.side_effect = RuntimeError("broken")
    client._scheduled_time_sync()
    assert timer.return_value.start.call_count == 2


def test_switch_overrides_the_option_and_is_persisted(monkeypatch, clock):
    monkeypatch.setattr("grobro.settings.AUTO_TIME_SYNC", True)
    client = _client()
    _switch(client, b"OFF")
    assert _published(client, f"{SWITCH_TOPIC}/get") == ["OFF"]
    _publish(client)
    assert _syncs(client) == []

    with open(f"{settings.CONFIG_DIR}/time_sync.json") as f:
        assert json.load(f) == {DEVICE: False}
    restarted = _client()
    assert not restarted.auto_time_sync_enabled(DEVICE)


def test_switch_on_without_the_option(monkeypatch, clock):
    monkeypatch.setattr("grobro.settings.AUTO_TIME_SYNC", False)
    client = _client()
    _publish(client)
    assert _syncs(client) == []
    # an awake device gets the time right away
    _switch(client, b"ON")
    assert len(_syncs(client)) == 1
    clock[0] += settings.TIME_SYNC_WAKE_GAP
    _publish(client)
    assert len(_syncs(client)) == 2


def test_switch_ignores_other_payloads_and_unknown_devices():
    client = _client()
    _switch(client, b"maybe")
    msg = MagicMock(spec=MQTTMessage)
    msg.topic = "homeassistant/switch/grobro/UNKNOWN0001/auto_time_sync/set"
    msg.payload = b"ON"
    client._on_message(None, None, msg)
    assert client._time_sync_overrides == {}


def test_unreadable_file_falls_back_to_the_option(monkeypatch):
    with open(f"{settings.CONFIG_DIR}/time_sync.json", "w") as f:
        f.write("{broken")
    monkeypatch.setattr("grobro.settings.AUTO_TIME_SYNC", True)
    assert _client().auto_time_sync_enabled(DEVICE)


def test_switch_in_discovery_and_its_state_published_once(monkeypatch):
    monkeypatch.setattr("grobro.settings.AUTO_TIME_SYNC", True)
    client = _client()
    _publish(client)
    _publish(client)
    discovery = json.loads(_published(client, f"homeassistant/device/{DEVICE}/config")[-1])
    switch = discovery["cmps"][f"grobro_{DEVICE}_auto_time_sync"]
    assert switch["platform"] == "switch"
    assert switch["command_topic"] == f"{SWITCH_TOPIC}/set"
    assert switch["state_topic"] == f"{SWITCH_TOPIC}/get"
    assert _published(client, f"{SWITCH_TOPIC}/get") == ["ON"]



def test_unknown_device_gets_no_sync(monkeypatch, clock):
    monkeypatch.setattr("grobro.settings.AUTO_TIME_SYNC", True)
    client = _client()
    client._last_message_at["UNKNOWN0001"] = clock[0]
    client._discovery_cache.extend([DEVICE, "UNKNOWN0001"])
    client._scheduled_time_sync()
    client.on_config_command.assert_not_called()


def test_switch_works_when_saving_fails(monkeypatch, tmp_path, caplog):
    blocker = tmp_path / "file"
    blocker.write_text("")
    caplog.set_level("WARNING")
    client = _client()
    # CONFIG_DIR is a file, so time_sync.json can't be written
    monkeypatch.setattr("grobro.settings.CONFIG_DIR", str(blocker))
    _switch(client, b"OFF")
    assert not client.auto_time_sync_enabled(DEVICE)
    assert _published(client, f"{SWITCH_TOPIC}/get") == ["OFF"]
    assert "Saving" in caplog.text

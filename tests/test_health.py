"""Container health check."""

import os

from grobro import health


def test_healthy_when_home_assistant_is_connected(tmp_path):
    path = str(tmp_path / "health")
    health.write_status(True, path)
    assert health.check(path) == (True, "ok")


def test_unhealthy_without_home_assistant(tmp_path):
    path = str(tmp_path / "health")
    health.write_status(False, path)
    assert health.check(path)[0] is False


def test_unhealthy_when_the_loop_stalls(tmp_path):
    path = str(tmp_path / "health")
    health.write_status(True, path)
    old = os.path.getmtime(path) - health.MAX_AGE - 1
    os.utime(path, (old, old))
    healthy, message = health.check(path)
    assert not healthy and "stalled" in message


def test_unhealthy_before_the_first_write(tmp_path):
    assert health.check(str(tmp_path / "missing"))[0] is False


def test_main_exit_code(tmp_path, monkeypatch, capsys):
    path = str(tmp_path / "health")
    monkeypatch.setattr(health, "HEALTH_FILE", path)
    health.write_status(True, path)
    assert health.main() == 0
    health.write_status(False, path)
    assert health.main() == 1


def test_write_failure_is_ignored(tmp_path):
    health.write_status(True, str(tmp_path / "missing-dir" / "health"))


def test_ha_client_tracks_its_connection():
    from unittest.mock import MagicMock, patch

    from grobro import ha
    from grobro.model.mqtt_config import MQTTConfig
    with patch("paho.mqtt.client.Client", return_value=MagicMock()):
        client = ha.Client(MQTTConfig(host="localhost", port=1883))
    assert client.connected is False
    client._on_connect(None, None, None, MagicMock(is_failure=False), None)
    assert client.connected is True
    client._on_disconnect(None, None, None, MagicMock(), None)
    assert client.connected is False

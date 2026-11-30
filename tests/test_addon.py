import io
import json

from grobro import addon


class _Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_broker_of_home_assistant(monkeypatch):
    monkeypatch.setenv("SUPERVISOR_TOKEN", "token")
    seen = {}

    def urlopen(request, timeout):
        seen["auth"] = request.headers["Authorization"]
        seen["url"] = request.full_url
        body = {"result": "ok", "data": {"addon": "core_mosquitto", "host": "core-mosquitto", "port": 1883,
                                          "ssl": False, "username": "addons", "password": "secret"}}
        return _Response(json.dumps(body).encode())

    monkeypatch.setattr(addon.urllib.request, "urlopen", urlopen)
    config = addon.mqtt_service()
    assert seen == {"auth": "Bearer token", "url": "http://supervisor/services/mqtt"}
    assert (config.host, config.port, config.use_tls, config.username, config.password) == (
        "core-mosquitto", 1883, False, "addons", "secret",
    )


def test_no_broker_outside_the_addon(monkeypatch):
    monkeypatch.delenv("SUPERVISOR_TOKEN", raising=False)
    assert addon.mqtt_service() is None


def test_no_broker_installed(monkeypatch, caplog):
    monkeypatch.setenv("SUPERVISOR_TOKEN", "token")

    def urlopen(request, timeout):
        raise OSError("HTTP Error 400: Bad Request")

    monkeypatch.setattr(addon.urllib.request, "urlopen", urlopen)
    assert addon.mqtt_service() is None
    assert "Reading the MQTT broker of Home Assistant failed" in caplog.text
    assert "token" not in caplog.text

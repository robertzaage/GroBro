"""UPDATE_CHECK: the update entity of the GroBro device."""

import json
from unittest.mock import MagicMock, patch

import pytest

from grobro import ha, settings
from grobro.ha import update
from grobro.model.mqtt_config import MQTTConfig

RELEASE = {"tag_name": "v9.0.0", "html_url": "https://github.com/robertzaage/GroBro/releases/tag/v9.0.0", "body": "x" * 400}


@pytest.fixture
def client():
    with patch("paho.mqtt.client.Client", return_value=MagicMock()):
        return ha.Client(MQTTConfig(host="localhost", port=1883))


@pytest.fixture
def timers(monkeypatch):
    created = []

    def make(interval, function):
        timer = MagicMock(interval=interval, function=function)
        created.append(timer)
        return timer

    monkeypatch.setattr(update, "Timer", make)
    return created


def _published(client, topic):
    return [c.args[1] for c in client._client.publish.call_args_list if c.args[0] == topic]


def _discovery(client):
    client._publish_bridge_discovery()
    return json.loads(_published(client, "homeassistant/device/grobro_bridge/config")[-1])["cmps"]["grobro_bridge_update"]


def test_off_by_default(client, timers):
    assert not update.update_check_enabled()
    client._schedule_update_check()
    assert timers == []
    assert _discovery(client) == {"platform": "update"}


def test_never_in_the_add_on(client, timers, monkeypatch):
    monkeypatch.setattr(settings, "UPDATE_CHECK", True)
    monkeypatch.setattr(settings, "RUNNING_AS_ADDON", True)
    client._schedule_update_check()
    assert timers == []
    assert _discovery(client) == {"platform": "update"}


def test_entity_and_state(client, timers, monkeypatch):
    monkeypatch.setattr(settings, "UPDATE_CHECK", True)
    monkeypatch.setattr(settings, "RUNNING_AS_ADDON", False)
    component = _discovery(client)
    assert component["platform"] == "update"
    assert component["state_topic"] == "homeassistant/grobro/grobro_bridge/update"
    assert "command_topic" not in component

    client._schedule_update_check()
    assert timers[0].interval == update.UPDATE_CHECK_FIRST_DELAY
    with patch.object(update, "fetch_latest_release", return_value=RELEASE):
        timers[0].function()
    state = json.loads(_published(client, "homeassistant/grobro/grobro_bridge/update")[-1])
    assert state["installed_version"]
    assert state["latest_version"] == "9.0.0"
    assert state["release_url"] == RELEASE["html_url"]
    assert len(state["release_summary"]) == update.SUMMARY_LENGTH
    assert timers[-1].interval == update.UPDATE_CHECK_INTERVAL


def test_failed_check_keeps_the_timer(client, timers, monkeypatch):
    monkeypatch.setattr(settings, "UPDATE_CHECK", True)
    monkeypatch.setattr(settings, "RUNNING_AS_ADDON", False)
    with patch.object(update, "fetch_latest_release", side_effect=OSError("offline")):
        client._check_for_update()
        client._check_for_update()
    states = _published(client, "homeassistant/grobro/grobro_bridge/update")
    # Only the installed version, published once, a later failure doesn't overwrite a known release
    assert len(states) == 1 and "latest_version" not in json.loads(states[0])
    assert [t.interval for t in timers] == [update.UPDATE_CHECK_INTERVAL] * 2


def test_stop_cancels_the_check(client, timers, monkeypatch):
    monkeypatch.setattr(settings, "UPDATE_CHECK", True)
    monkeypatch.setattr(settings, "RUNNING_AS_ADDON", False)
    client._schedule_update_check()
    client.stop()
    timers[0].cancel.assert_called_once()


def test_request_identifies_only_grobro():
    response = MagicMock()
    response.__enter__.return_value = response
    with patch("urllib.request.urlopen", return_value=response) as urlopen, patch("json.load", return_value=RELEASE):
        assert update.fetch_latest_release() == RELEASE
    request = urlopen.call_args.args[0]
    assert request.full_url == update.RELEASES_URL
    assert request.get_header("User-agent").startswith("GroBro/")


def test_run_script_marks_the_add_on():
    script = open("run.sh").read()
    assert "export GROBRO_ADDON=true" in script

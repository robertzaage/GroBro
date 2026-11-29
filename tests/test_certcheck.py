"""The broker certificate check on the GroBro device."""

import json
import socket
import ssl
import sys
import threading
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from grobro import certcheck
from grobro.stats import BridgeStats

CERTS = Path(__file__).parent / "data" / "certs"


def _der(name):
    return ssl.PEM_cert_to_DER_cert((CERTS / name).read_text())


def test_parse_leaf():
    info = certcheck.parse_certificate(_der("leaf.pem"))
    assert info.subject == "localhost"
    assert info.issuer == "GroBro Test Root"
    assert info.key_type == "ECDSA"
    assert not info.self_signed
    assert info.not_after.year >= 2045


def test_parse_root():
    info = certcheck.parse_certificate(_der("root.pem"))
    assert info.self_signed and info.key_type == "RSA" and info.subject == "GroBro Test Root"


@pytest.mark.parametrize("data", [b"", b"\x30\x05\x01", b"\x30\x03\x02\x01\x00"])
def test_garbage_is_rejected(data):
    with pytest.raises((ValueError, IndexError)):
        certcheck.parse_certificate(data)


def _chain(*names):
    return [certcheck.parse_certificate(_der(n)) for n in names]


def test_complete_chain_is_ok():
    result = certcheck.evaluate(_chain("leaf.pem", "root.pem"), complete=True)
    assert result["status"] == "ok"
    assert result["root_included"] is True
    assert result["chain"] == ["localhost", "GroBro Test Root"]
    assert result["key_type"] == "ECDSA"


def test_missing_root_is_fine():
    # Devices have the root built in, the broker doesn't need to send it
    result = certcheck.evaluate(_chain("leaf.pem"), complete=True)
    assert result["status"] == "ok"
    assert result["root_included"] is False


def test_self_signed():
    assert certcheck.evaluate(_chain("root.pem"), complete=True)["status"] == "self_signed"


def test_expiry():
    from datetime import timedelta
    chain = _chain("leaf.pem", "root.pem")
    expires = chain[0].not_after
    assert certcheck.evaluate(chain, True, now=expires - timedelta(days=3))["status"] == "expires_soon"
    assert certcheck.evaluate(chain, True, now=expires + timedelta(days=1))["status"] == "expired"


def test_unknown_chain_on_older_python():
    result = certcheck.evaluate(_chain("leaf.pem"), complete=False)
    assert result["status"] == "ok" and result["root_included"] is None and result["chain"] is None


@pytest.fixture
def tls_server():
    """A TLS server on localhost that sends leaf and root, like a correctly set up broker."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(CERTS / "chain-full.pem", CERTS / "leaf.key")
    listener = socket.create_server(("127.0.0.1", 0))
    port = listener.getsockname()[1]

    def serve():
        try:
            conn, _ = listener.accept()
            with context.wrap_socket(conn, server_side=True) as tls:
                tls.recv(1)
        except (OSError, ssl.SSLError):
            pass

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    yield port
    listener.close()


def test_check_a_real_server(tls_server):
    result = certcheck.check("127.0.0.1", tls_server)
    assert result["subject"] == "localhost"
    assert result["key_type"] == "ECDSA"
    if sys.version_info >= (3, 13):
        assert result["status"] == "ok" and result["root_included"] is True
    else:
        assert result["root_included"] is None


def test_unreachable_broker():
    listener = socket.create_server(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    listener.close()
    result = certcheck.check("127.0.0.1", port)
    assert result["status"] == "unreachable"


def test_monitor_stores_the_result_and_reschedules():
    stats = BridgeStats()
    timers = []

    def make(interval, function):
        timer = MagicMock(interval=interval, function=function)
        timers.append(timer)
        return timer

    with patch.object(certcheck, "Timer", make), patch.object(certcheck, "check", return_value={"status": "ok"}):
        monitor = certcheck.CertificateMonitor("broker", 7006, stats)
        monitor.start()
        timers[0].function()
        assert stats.broker_certificate == {"status": "ok"}
        assert timers[-1].interval == certcheck.CHECK_INTERVAL
        monitor.stop()
        timers[-1].cancel.assert_called_once()
        timers[-1].function()
        assert len(timers) == 2


def test_grobro_device_shows_the_certificate():
    from grobro import ha
    from grobro.model.mqtt_config import MQTTConfig
    stats = BridgeStats()
    stats.certificate_check = True
    stats.broker_certificate = {"status": "self_signed", "expires": "2030-01-01T00:00:00+00:00"}
    with patch("paho.mqtt.client.Client", return_value=MagicMock()):
        client = ha.Client(MQTTConfig(host="localhost", port=1883), stats=stats)
    client._publish_bridge_discovery()
    client._publish_bridge_state()
    published = {c.args[0]: c.args[1] for c in client._client.publish.call_args_list}
    discovery = json.loads(published["homeassistant/device/grobro_bridge/config"])
    assert {"grobro_bridge_certificate", "grobro_bridge_certificate_expires"} <= set(discovery["cmps"])
    state = json.loads(published["homeassistant/grobro/grobro_bridge/state"])
    assert state["certificate"] == "self_signed"
    assert state["certificate_expires"] == "2030-01-01T00:00:00+00:00"
    assert json.loads(published["homeassistant/grobro/grobro_bridge/certificate"])["status"] == "self_signed"


def test_no_certificate_entities_without_tls():
    from grobro import ha
    from grobro.model.mqtt_config import MQTTConfig
    with patch("paho.mqtt.client.Client", return_value=MagicMock()):
        client = ha.Client(MQTTConfig(host="localhost", port=1883), stats=BridgeStats())
    client._publish_bridge_discovery()
    discovery = json.loads(next(c.args[1] for c in client._client.publish.call_args_list if c.args[0].endswith("/config")))
    assert "grobro_bridge_certificate" not in discovery["cmps"]


def test_now_is_timezone_aware():
    assert certcheck.evaluate(_chain("leaf.pem", "root.pem"), True)["days_left"] > 0
    assert datetime.now(UTC).tzinfo


@pytest.mark.parametrize(
    ("hosts", "expected"),
    [
        (["192.168.1.10"], False),
        (["192.168.1.10", "fd00::10"], False),
        (["192.168.1.10", "mqtt.example.com"], True),
        (["homeassistant.local"], True),
        ([None, "192.168.1.10"], False),
        ([None, ""], None),
        ([], None),
    ],
)
def test_devices_verify_unless_all_use_an_ip(hosts, expected):
    assert certcheck.devices_verify(hosts) is expected


def test_no_warning_when_the_devices_dont_verify():
    result = {"status": "self_signed", "expires": "2030-01-01T00:00:00+00:00"}
    assert certcheck.for_devices(result, False) == {**result, "status": "ok", "verified_by_devices": False}
    assert certcheck.for_devices(result, True) == {**result, "verified_by_devices": True}
    assert certcheck.for_devices(result, None) is result
    unreachable = {"status": "unreachable", "error": "timeout"}
    assert certcheck.for_devices(unreachable, False) is unreachable


def test_monitor_doesnt_warn_when_the_devices_dont_verify():
    timers = []

    def make(interval, function):
        timer = MagicMock(interval=interval, function=function)
        timers.append(timer)
        return timer

    with patch.object(certcheck, "Timer", make), patch.object(certcheck, "check", return_value={"status": "ok"}) as check:
        monitor = certcheck.CertificateMonitor("broker", 7006, BridgeStats(), lambda: False)
        monitor.start()
        timers[0].function()
        check.assert_called_once_with("broker", 7006, warn=False)
        monitor.stop()


def test_grobro_device_shows_ok_when_all_devices_use_an_ip():
    from grobro import ha, model
    from grobro.model.mqtt_config import MQTTConfig
    stats = BridgeStats()
    stats.certificate_check = True
    stats.broker_certificate = {"status": "self_signed", "expires": "2030-01-01T00:00:00+00:00"}
    with patch("paho.mqtt.client.Client", return_value=MagicMock()):
        client = ha.Client(MQTTConfig(host="localhost", port=1883), stats=stats)
    client._config_cache["QMN000TEST"] = model.DeviceConfig(serial_number="QMN000TEST", remote_ip="192.168.1.10")
    client._publish_bridge_state()
    published = {c.args[0]: c.args[1] for c in client._client.publish.call_args_list}
    assert json.loads(published["homeassistant/grobro/grobro_bridge/state"])["certificate"] == "ok"
    attributes = json.loads(published["homeassistant/grobro/grobro_bridge/certificate"])
    assert attributes["verified_by_devices"] is False
    # The stored result stays untouched, a device set to a hostname brings the warning back
    client._config_cache["0PVPTEST"] = model.DeviceConfig(serial_number="0PVPTEST", remote_ip="mqtt.example.com")
    client._publish_bridge_state()
    published = {c.args[0]: c.args[1] for c in client._client.publish.call_args_list}
    assert json.loads(published["homeassistant/grobro/grobro_bridge/state"])["certificate"] == "self_signed"

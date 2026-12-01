import json
import socket
import ssl
import struct
import time
from pathlib import Path

import paho.mqtt.client as mqtt
import pytest

from grobro.broker import packets
from grobro.broker.server import DeviceBroker, Limits, server_context

CERTS = Path(__file__).parent / "data" / "certs"
SERIAL = "QMN000ABC1D2E3FG"


def wait_for(predicate, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()


@pytest.fixture
def broker():
    received, states = [], []
    b = DeviceBroker(
        0,
        server_context(str(CERTS / "leaf.pem"), str(CERTS / "leaf.key")),
        on_message=lambda serial, topic, payload: received.append((serial, topic, payload)),
        on_device=lambda serial, connected: states.append((serial, connected)),
        host="127.0.0.1",
        limits=Limits(login_timeout=1.0),
    )
    b.start()
    b.received, b.states = received, states
    yield b
    b.stop()


def _client_context():
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    return context


def _paho(broker, client_id=SERIAL):
    client = mqtt.Client(
        client_id=client_id, callback_api_version=mqtt.CallbackAPIVersion.VERSION2, protocol=mqtt.MQTTv311
    )
    client.username_pw_set(client_id, "Growatt")
    client.tls_set_context(_client_context())
    client.messages = []
    client.on_message = lambda c, u, msg: client.messages.append((msg.topic, msg.payload))
    client.connect("127.0.0.1", broker.port, 60)
    client.loop_start()
    return client


class Raw:
    """A datalogger that sends exactly the bytes a test gives it."""

    def __init__(self, broker):
        sock = socket.create_connection(("127.0.0.1", broker.port), timeout=3)
        self.sock = _client_context().wrap_socket(sock)
        self.buffer = b""

    def send(self, data: bytes):
        self.sock.sendall(data)

    def read_packet(self):
        while True:
            if len(self.buffer) >= 2:
                decoded = packets.decode_remaining_length(self.buffer[1:])
                if decoded and len(self.buffer) >= 1 + decoded[1] + decoded[0]:
                    end = 1 + decoded[1] + decoded[0]
                    packet, self.buffer = self.buffer[:end], self.buffer[end:]
                    return packet[0] >> 4, packet[1 + decoded[1] :]
            chunk = self.sock.recv(4096)
            if not chunk:
                return None
            self.buffer += chunk

    def close(self):
        self.sock.close()


def _string(value: bytes) -> bytes:
    return struct.pack(">H", len(value)) + value


def _connect(client_id: bytes, name: bytes = b"MQTT", level: int = 4, keepalive: int = 420) -> bytes:
    body = _string(name) + bytes([level, 0xC2]) + struct.pack(">H", keepalive)
    body += _string(client_id) + _string(client_id) + _string(b"Growatt")
    return bytes([0x10]) + packets.encode_remaining_length(len(body)) + body


def _subscribe(topic: bytes, packet_id: int = 1) -> bytes:
    body = struct.pack(">H", packet_id) + _string(topic) + bytes([1])
    return bytes([0x82]) + packets.encode_remaining_length(len(body)) + body


def _publish(topic: bytes, payload: bytes, flags: int = 0) -> bytes:
    body = _string(topic) + payload
    return bytes([0x30 | flags]) + packets.encode_remaining_length(len(body)) + body


def test_remaining_length_round_trip():
    for length in (0, 127, 128, 16383, 16384, 2097151, 268435455):
        encoded = packets.encode_remaining_length(length)
        assert packets.decode_remaining_length(encoded) == (length, len(encoded))
    assert packets.decode_remaining_length(b"\x80") is None
    with pytest.raises(packets.MalformedPacket):
        packets.decode_remaining_length(b"\xff\xff\xff\xff\x01")


def test_truncated_packets_are_malformed():
    with pytest.raises(packets.MalformedPacket):
        packets.parse_connect(b"\x00\x04MQ")
    with pytest.raises(packets.MalformedPacket):
        packets.parse_publish(0x02, b"\x00\x05c/33")


def test_datalogger_publishes_and_receives_commands(broker):
    client = _paho(broker)
    client.subscribe(f"s/33/{SERIAL}")
    assert wait_for(lambda: broker.connected_devices() == [SERIAL])
    # The state is reported right after the session is registered
    assert wait_for(lambda: broker.states == [(SERIAL, True)])

    client.publish(f"c/33/{SERIAL}", b"\x00\x01data", qos=1)
    assert wait_for(lambda: broker.received == [(SERIAL, f"c/33/{SERIAL}", b"\x00\x01data")])

    time.sleep(0.1)  # SUBSCRIBE handled
    assert broker.publish(f"s/33/{SERIAL}", b"command")
    assert wait_for(lambda: client.messages == [(f"s/33/{SERIAL}", b"command")])

    client.disconnect()
    client.loop_stop()
    assert wait_for(lambda: broker.states[-1] == (SERIAL, False))
    assert not broker.publish(f"s/33/{SERIAL}", b"command")


def test_device_only_publishes_for_its_own_serial(broker):
    client = _paho(broker)
    assert wait_for(lambda: broker.connected_devices() == [SERIAL])
    client.publish("c/33/QMN000OTHER00001", b"spoofed")
    client.publish(f"c/33/{SERIAL}", b"own")
    assert wait_for(lambda: len(broker.received) == 1)
    assert broker.received[0][2] == b"own"
    client.disconnect()
    client.loop_stop()


def test_junk_after_the_serial_and_odd_protocol_name(broker):
    """What Mosquitto and strict EMQX reject: protocol name, junk bytes in the topics (#95, #189)."""
    raw = Raw(broker)
    raw.send(_connect(b"RFM0EXE0TH\x00", name=b"MQTT\x18"))
    assert raw.read_packet() == (packets.CONNACK, b"\x00\x00")
    raw.send(_subscribe(b"s/33/RFM0EXE0TH?\x18"))
    assert raw.read_packet() == (packets.SUBACK, b"\x00\x01\x01")
    raw.send(_publish(b"c/33/RFM0EXE0TH\xfe", b"data", flags=0x01))  # retain flag, ignored
    assert wait_for(lambda: broker.received == [("RFM0EXE0TH", "c/33/RFM0EXE0TH�", b"data")])
    # The command goes out on the topic exactly as the datalogger subscribed to it
    assert broker.publish("s/33/RFM0EXE0TH", b"command")
    assert raw.read_packet() == (packets.PUBLISH, _string(b"s/33/RFM0EXE0TH?\x18") + b"command")
    info = broker.device_info()["RFM0EXE0TH"]
    assert info["connected"] and info["logins"] == 1
    assert info["protocol"] == "MQTT\\x18 4"
    assert info["quirks"] == ["junk_in_client_id", "junk_in_topic", "protocol_name"]
    raw.close()
    assert wait_for(lambda: not broker.device_info()["RFM0EXE0TH"]["connected"])
    assert broker.device_info()["RFM0EXE0TH"]["last_disconnect"]


def test_second_connect_on_the_same_connection(broker):
    raw = Raw(broker)
    raw.send(_connect(SERIAL.encode()))
    assert raw.read_packet()[0] == packets.CONNACK
    raw.send(_connect(SERIAL.encode()))
    assert raw.read_packet()[0] == packets.CONNACK
    raw.send(bytes([0xC0, 0]))  # PINGREQ
    assert raw.read_packet() == (packets.PINGRESP, b"")
    assert broker.states == [(SERIAL, True)]
    info = broker.device_info()[SERIAL]
    assert info["logins"] == 2 and info["quirks"] == ["second_connect"]
    raw.close()


def test_reconnect_takes_over_the_old_connection(broker):
    first = Raw(broker)
    first.send(_connect(SERIAL.encode()))
    first.read_packet()
    second = Raw(broker)
    second.send(_connect(SERIAL.encode()))
    second.read_packet()
    assert first.read_packet() is None  # closed by the broker
    assert broker.connected_devices() == [SERIAL]
    assert broker.states == [(SERIAL, True)]
    second.close()


def test_qos1_publish_is_acknowledged(broker):
    raw = Raw(broker)
    raw.send(_connect(SERIAL.encode()))
    raw.read_packet()
    body = _string(f"c/33/{SERIAL}".encode()) + struct.pack(">H", 7) + b"data"
    raw.send(bytes([0x32]) + packets.encode_remaining_length(len(body)) + body)
    assert raw.read_packet() == (packets.PUBACK, b"\x00\x07")
    raw.close()


@pytest.mark.parametrize(
    "first",
    [
        _subscribe(b"s/33/X"),  # not CONNECT
        bytes([0x10, 0xFF, 0xFF, 0xFF, 0x7F]),  # 256 MB announced
        _connect(SERIAL.encode(), level=5),  # MQTT 5
    ],
)
def test_bad_logins_are_closed(broker, first):
    raw = Raw(broker)
    raw.send(first)
    packet = raw.read_packet()
    assert packet is None or packet == (packets.CONNACK, b"\x00\x01")
    assert raw.read_packet() is None
    assert broker.connected_devices() == []


def test_silent_connection_is_closed(broker):
    raw = Raw(broker)
    start = time.monotonic()
    assert raw.read_packet() is None  # login timeout of 1 s
    assert time.monotonic() - start < 3


def test_allow_list():
    b = DeviceBroker(
        0,
        server_context(str(CERTS / "leaf.pem"), str(CERTS / "leaf.key")),
        on_message=lambda *a: None,
        allowed={"QMN000ALLOWED0001"},
        host="127.0.0.1",
    )
    b.start()
    try:
        raw = Raw(b)
        raw.send(_connect(SERIAL.encode()))
        assert raw.read_packet() == (packets.CONNACK, b"\x00\x05")
        assert b.connected_devices() == []
    finally:
        b.stop()


def test_plain_tcp_is_refused(broker):
    sock = socket.create_connection(("127.0.0.1", broker.port), timeout=3)
    sock.sendall(_connect(SERIAL.encode()))
    sock.settimeout(3)
    try:
        assert sock.recv(10) == b""
    except (ConnectionResetError, TimeoutError):
        pass
    sock.close()
    assert broker.connected_devices() == []


def test_parsers_only_raise_malformed_packet():
    import random

    rng = random.Random(194)
    for _ in range(20000):
        data = bytes(rng.getrandbits(8) for _ in range(rng.randint(0, 40)))
        for parse in (packets.parse_connect, packets.parse_subscribe, packets.parse_packet_id,
                      lambda d: packets.parse_publish(rng.randint(0, 15), d)):
            try:
                parse(data)
            except packets.MalformedPacket:
                pass


def test_garbage_doesnt_stop_the_broker(broker):
    import random

    rng = random.Random(95)
    for _ in range(20):
        raw = Raw(broker)
        try:
            raw.send(bytes(rng.getrandbits(8) for _ in range(rng.randint(1, 200))))
        except OSError:
            pass
        raw.close()
    client = _paho(broker)
    assert wait_for(lambda: broker.connected_devices() == [SERIAL])
    client.disconnect()
    client.loop_stop()


def test_grobro_with_the_builtin_broker(monkeypatch, tmp_path):
    """End to end: self-signed certificate, a real NEO frame in, a command out."""
    from unittest.mock import MagicMock

    from grobro import grobro
    from grobro.model.modbus_function import GrowattModbusFunctionSingle
    from grobro.model.modbus_message import GrowattModbusFunction
    from grobro.model.mqtt_config import MQTTConfig
    from grobro.stats import BridgeStats

    monkeypatch.setattr("grobro.settings.DEVICE_BROKER", "builtin")
    monkeypatch.setattr("grobro.settings.DEVICE_BROKER_PORT", 0)
    stats = BridgeStats()
    gc = grobro.Client(MQTTConfig(host="unused", port=1), MQTTConfig(host="forward", port=7006), stats=stats)
    gc.on_input_register = MagicMock()
    external = MagicMock()
    gc.set_external_publish(external)
    gc.start()
    try:
        assert stats.source_connected
        assert (tmp_path / "config" / "device_broker" / "key.pem").exists()
        broker = gc._client.broker
        device = _paho(broker)
        device.subscribe(f"s/33/{SERIAL}")
        assert wait_for(lambda: broker.connected_devices() == [SERIAL])

        frame = (Path(__file__).parent / "model" / "data" / "NeoInputRegister.bin").read_bytes()
        device.publish(f"c/33/{SERIAL}", frame)
        assert wait_for(lambda: gc.on_input_register.called)
        assert stats.devices()[SERIAL]["messages"] == 1

        time.sleep(0.1)
        gc.send_command(GrowattModbusFunctionSingle(
            device_id=SERIAL, function=GrowattModbusFunction.READ_SINGLE_REGISTER, register_no=3, value=3,
        ))
        assert wait_for(lambda: len(device.messages) == 1)
        assert device.messages[0][0] == f"s/33/{SERIAL}"

        # The support bundle tells what the built-in broker saw, with the serial masked
        from grobro import support

        bundle = support.build_bundle(stats, {}, {})
        (alias, entry), = bundle["devices"].items()
        assert alias != SERIAL and SERIAL not in json.dumps(bundle["devices"])
        assert entry["device_broker"]["connected"] is True
        assert entry["device_broker"]["protocol"] == "MQTT 4"
        assert entry["device_broker"]["quirks"] == []

        # Not for a device: goes to the Home Assistant broker
        gc._client.publish("homeassistant/sensor/grobro/X/smart_meter/state", "{}", retain=False)
        external.assert_called_once_with("homeassistant/sensor/grobro/X/smart_meter/state", "{}", retain=False)
        device.disconnect()
        device.loop_stop()
    finally:
        gc.stop()
    assert not stats.source_connected


def test_cloud_forwarding_with_the_builtin_broker(monkeypatch):
    """Device messages go to the Growatt Cloud, its answers back to the device."""
    from unittest.mock import MagicMock

    from grobro import grobro
    from grobro.model.mqtt_config import MQTTConfig

    monkeypatch.setattr("grobro.settings.DEVICE_BROKER", "builtin")
    monkeypatch.setattr("grobro.settings.DEVICE_BROKER_PORT", 0)
    monkeypatch.setattr("grobro.settings.GROWATT_CLOUD", "true")
    monkeypatch.setattr("grobro.settings.GROWATT_CLOUD_ENABLED", True)
    gc = grobro.Client(MQTTConfig(host="unused", port=1), MQTTConfig(host="forward", port=7006))
    cloud = MagicMock()
    gc._connect_to_growatt_server = MagicMock(return_value=cloud)
    gc.start()
    try:
        broker = gc._client.broker
        device = _paho(broker)
        device.subscribe(f"s/33/{SERIAL}")
        assert wait_for(lambda: broker.connected_devices() == [SERIAL])

        frame = (Path(__file__).parent / "model" / "data" / "NeoInputRegister.bin").read_bytes()
        device.publish(f"c/33/{SERIAL}", frame)
        assert wait_for(lambda: cloud.publish.called)
        assert cloud.publish.call_args.args[0] == f"c/33/{SERIAL}"

        time.sleep(0.1)
        answer = MagicMock(topic=f"s/{SERIAL}", payload=frame, qos=0, retain=False)
        gc._on_message_forward_client(None, None, answer)
        assert wait_for(lambda: device.messages == [(f"s/33/{SERIAL}", frame)])
        device.disconnect()
        device.loop_stop()
    finally:
        gc.stop()


def test_certificate_settings(monkeypatch, tmp_path):
    from grobro.broker import certs

    monkeypatch.setattr("grobro.settings.DEVICE_BROKER_CERT", "/ssl/fullchain.pem")
    monkeypatch.setattr("grobro.settings.DEVICE_BROKER_KEY", "")
    with pytest.raises(ValueError):
        certs.certificate_files()
    monkeypatch.setattr("grobro.settings.DEVICE_BROKER_KEY", "/ssl/privkey.pem")
    assert certs.certificate_files() == ("/ssl/fullchain.pem", "/ssl/privkey.pem")

    monkeypatch.setattr("grobro.settings.DEVICE_BROKER_CERT", "")
    monkeypatch.setattr("grobro.settings.DEVICE_BROKER_KEY", "")
    monkeypatch.setattr(certs.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError("openssl")))
    with pytest.raises(RuntimeError, match="DEVICE_BROKER_CERT"):
        certs.certificate_files()

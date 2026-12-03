"""The anonymized support bundle."""

import json
import logging
import os
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from paho.mqtt.client import MQTTMessage

from grobro import grobro, ha, support
from grobro.grobro import parser
from grobro.model import growatt_registers as regs
from grobro.model.mqtt_config import MQTTConfig
from grobro.stats import BridgeStats

DATA_DIR = Path(__file__).parent / "model" / "data"


def _msg(topic, payload=b""):
    msg = MagicMock(spec=MQTTMessage)
    msg.topic = topic
    msg.payload = payload
    msg.qos = 0
    msg.retain = False
    msg.properties.json.return_value = {"UserProperty": []}
    return msg


@pytest.fixture(autouse=True)
def _clean_state():
    regs.DETECTED_DEVICES.clear()
    regs.INVERTER_SERIALS.clear()
    yield
    regs.DETECTED_DEVICES.clear()
    regs.INVERTER_SERIALS.clear()


class TestAnonymizer:
    def test_masks_keep_prefix_and_length(self):
        anon = support.Anonymizer()
        anon.add("QMN0000000000A")
        masked = anon.text("device QMN0000000000A")
        assert masked == "device QMN0XXXXXXXXX1"
        assert len(masked) == len("device QMN0000000000A")

    def test_distinct_serials_get_distinct_masks(self):
        anon = support.Anonymizer()
        anon.add("QMN0000000000A")
        anon.add("QMN0000000000B")
        assert anon.text("QMN0000000000A") != anon.text("QMN0000000000B")

    def test_frames_keep_their_layout(self):
        anon = support.Anonymizer()
        anon.add("QMN0000000000A")
        frame = b"\x00\x01QMN0000000000A\x00\x00"
        assert anon.frame(frame) == b"\x00\x01QMN0XXXXXXXXX1\x00\x00"

    @pytest.mark.parametrize("value", [None, 5, "abc", "has space", ""])
    def test_ignores_non_serials(self, value):
        anon = support.Anonymizer()
        anon.add(value)
        assert anon.text("abc has space") == "abc has space"

    def test_log_masks_ips_but_keeps_versions(self):
        anon = support.Anonymizer()
        line = anon.log_line("Received config for QMN0XXXXXXXXXXX1 (sw_version=4.0.2.6) from 192.168.1.20")
        assert "sw_version=4.0.2.6" in line
        assert "192.168.1.20" not in line and "<ip>" in line


class TestFrameRecorder:
    def test_keeps_last_frames(self):
        recorder = support.FrameRecorder(maxlen=2)
        for i in range(3):
            recorder.record("A", bytes([i]))
        assert [frame for _, frame in recorder.frames()["A"]] == [b"\x01", b"\x02"]


def _clients(stats):
    with patch("paho.mqtt.client.Client") as mqtt_cls:
        mqtt_cls.side_effect = [MagicMock(), MagicMock()]
        hc = ha.Client(MQTTConfig(host="localhost", port=1883), stats=stats)
        gc = grobro.Client(MQTTConfig(host="localhost", port=1883), MQTTConfig(host="forward", port=7006), stats=stats)
    gc.on_config = hc.set_config
    gc.on_input_register = hc.publish_input_register
    gc.on_holding_register_input = hc.publish_holding_register_input
    return hc, gc


def test_bundle_of_a_real_device_contains_no_serials(tmp_path):
    stats = BridgeStats()
    hc, gc = _clients(stats)
    payload = (DATA_DIR / "NeoInputRegister.bin").read_bytes()
    device_id = "QMN000000000000"
    gc._client.on_message(None, None, _msg(f"c/33/{device_id}", payload))
    hc._holding_values[(device_id, "output_power_limit")] = 80

    hc._client.on_message(None, None, _msg("homeassistant/button/grobro/grobro_bridge/support_bundle/set", b"PRESS"))

    files = os.listdir(tmp_path / "config" / "support")
    assert len(files) == 1 and files[0].startswith("grobro-support-")
    text = (tmp_path / "config" / "support" / files[0]).read_text()
    bundle = json.loads(text)
    assert device_id not in text
    # The serials inside the frame are masked too
    frame = parser.unscramble(payload)
    for serial in (frame[8:38], frame[38:68]):
        serial = serial.rstrip(b"\x00").decode()
        assert len(serial) > support.KEEP_PREFIX
        assert serial not in text
        assert serial.encode().hex() not in text

    (alias, device), = bundle["devices"].items()
    assert alias.startswith("QMN0") and len(alias) == len(device_id)
    assert device["type"] == "NEO"
    assert device["messages"] == 1
    assert device["frames"] and len(bytes.fromhex(device["frames"][0]["hex"])) == len(parser.unscramble(payload))
    assert device["state"]
    assert device["holding_registers"] == {"output_power_limit": 80}
    assert "GROWATT_CLOUD" not in bundle["settings"]
    assert stats.last_support_bundle.endswith(files[0])
    # The GroBro device shows the file name
    state = [c for c in hc._client.publish.call_args_list if c.args[0] == "homeassistant/grobro/grobro_bridge/state"]
    assert json.loads(state[-1].args[1])["last_support_bundle"] == files[0]


def test_battery_serials_are_masked():
    stats = BridgeStats()
    stats.message_received("0PVP0000TEST0001")
    states = {"homeassistant/grobro/0PVP0000TEST0001/state": json.dumps({"bat1_serial": "0PVP0000BAT00001", "mode": "Load First"})}
    bundle = support.build_bundle(stats, states, {})
    text = json.dumps(bundle)
    assert "0PVP0000BAT00001" not in text
    assert "Load First" in text


def test_config_frames_are_not_recorded():
    stats = BridgeStats()
    _, gc = _clients(stats)
    gc.on_config = MagicMock()
    payload = (DATA_DIR / "NeoConfigTLV_340.bin").read_bytes()
    gc._client.on_message(None, None, _msg("c/33/QMN000000000000", payload))
    assert stats.frames.frames() == {}


def test_unknown_devices_are_recorded():
    """The frames of devices GroBro doesn't know yet are what a new device support needs."""
    stats = BridgeStats()
    _, gc = _clients(stats)
    gc._request_device_type_code = MagicMock()
    frame = bytearray(parser.unscramble((DATA_DIR / "NeoInputRegister.bin").read_bytes()))
    frame[38:68] = b"ZZZ0000000".ljust(30, b"\x00")
    from grobro.grobro.builder import scramble
    gc._client.on_message(None, None, _msg("c/33/ZZZ0000000000", scramble(bytes(frame))))
    assert "ZZZ0000000000" in stats.frames.frames()


def test_unknown_messages_are_in_the_bundle_without_text_281():
    """Messages GroBro doesn't decode, e.g. to find meter values, with every text masked."""
    stats = BridgeStats()
    _, gc = _clients(stats)
    from grobro.grobro.builder import scramble
    device_id = "ZGQ0000TEST0001"
    body = device_id.encode().ljust(30, b"\x00") + b"MyWifi\x00secret123\x00" + bytes([0x00, 0x7B, 0x01, 0x02, 0x41, 0x42])
    frame = b"\x00\x01\x00\x07" + len(body).to_bytes(2, "big") + b"\x01\x77" + body
    gc._client.on_message(None, None, _msg(f"c/33/{device_id}", scramble(frame)))

    bundle = support.build_bundle(stats, {}, {})
    text = json.dumps(bundle)
    (_, device), = bundle["devices"].items()
    sent = bytes.fromhex(device["unknown_frames"][0]["hex"])
    assert sent[:8] == frame[:8] and len(sent) == len(frame)
    for secret in (device_id, "MyWifi", "secret123"):
        assert secret.encode() not in sent and secret not in text and secret.encode().hex() not in text
    # Short runs and numbers stay
    assert sent.endswith(bytes([0x00, 0x7B, 0x01, 0x02, 0x41, 0x42]))


def test_write_failure_is_reported(monkeypatch, tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("")
    monkeypatch.setattr("grobro.settings.CONFIG_DIR", str(blocker))
    assert support.write_bundle({}) is None


def test_failed_write_keeps_state(monkeypatch):
    stats = BridgeStats()
    hc, _ = _clients(stats)
    monkeypatch.setattr("grobro.support.write_bundle", lambda bundle: None)
    hc._handle_bridge_command("button", "support_bundle")
    assert stats.last_support_bundle is None


def test_unknown_bridge_command_is_ignored():
    stats = BridgeStats()
    hc, _ = _clients(stats)
    hc._handle_bridge_command("button", "other")
    assert stats.last_support_bundle is None


def test_noah_bundle_contains_no_serials(tmp_path):
    stats = BridgeStats()
    hc, gc = _clients(stats)
    payload = (DATA_DIR / "NoahReadInputRegisters_0-124.bin").read_bytes()
    frame = parser.unscramble(payload)
    device_id = frame[8:38].rstrip(b"\x00").decode()
    gc._client.on_message(None, None, _msg(f"c/33/{device_id}", payload))
    state = json.loads(hc._last_states[f"homeassistant/grobro/{device_id}/state"])
    serials = [device_id] + [v for k, v in state.items() if k.endswith("_serial") and isinstance(v, str) and len(v) > 4]

    bundle = support.build_bundle(stats, dict(hc._last_states), {})
    text = json.dumps(bundle)
    for serial in serials:
        assert serial not in text
        assert serial.encode().hex() not in text
    assert not any("ser_part" in key for device in bundle["devices"].values() for key in device["state"])


def test_bridge_ignores_other_platforms():
    stats = BridgeStats()
    hc, _ = _clients(stats)
    with patch("grobro.support.build_bundle") as build:
        hc._client.on_message(None, None, _msg("homeassistant/number/grobro/grobro_bridge/support_bundle/set", b"1"))
        hc._client.on_message(None, None, _msg("homeassistant/button/grobro/grobro_bridge/support_bundle/read", b"1"))
    build.assert_not_called()


@pytest.fixture
def console_handler():
    """A console handler at ERROR like LOG_LEVEL=ERROR sets up, root and handlers restored afterwards."""
    root = logging.getLogger()
    saved = (root.level, root.handlers[:], support._console_level)
    handler = logging.StreamHandler()
    handler.setLevel(logging.ERROR)
    root.handlers = [handler, support.LOG_RECORDER]
    root.setLevel(logging.INFO)
    support.init_console_level(logging.ERROR)
    yield handler
    root.setLevel(saved[0])
    root.handlers = saved[1]
    support.init_console_level(saved[2])


def test_debug_logging_switch(console_handler):
    stats = BridgeStats()
    hc, _ = _clients(stats)
    topic = "homeassistant/switch/grobro/grobro_bridge/debug_logging/set"

    hc._client.on_message(None, None, _msg(topic, b"ON"))
    assert console_handler.level == logging.DEBUG
    assert support.debug_logging()
    # Debug lines contain raw frames, the support bundle keeps INFO lines
    assert support.LOG_RECORDER.level == logging.INFO
    state = [c for c in hc._client.publish.call_args_list if c.args[0].endswith("grobro_bridge/state")][-1]
    assert json.loads(state.args[1])["debug_logging"] == "ON"

    hc._client.on_message(None, None, _msg(topic, b"OFF"))
    assert console_handler.level == logging.ERROR
    assert not support.debug_logging()


def test_debug_logging_off_with_log_level_debug_falls_back_to_error(console_handler):
    support.init_console_level(logging.DEBUG)
    support.set_debug_logging(False)
    assert console_handler.level == logging.ERROR


def test_debug_logging_ignores_other_payloads(console_handler):
    hc, _ = _clients(BridgeStats())
    hc._client.on_message(None, None, _msg("homeassistant/switch/grobro/grobro_bridge/debug_logging/set", b"maybe"))
    assert console_handler.level == logging.ERROR


def test_serials_missing_from_the_state_are_masked_in_frames():
    """Battery packs above MAX_BAT and serial parts aren't in the published state, but in the frames."""
    from grobro.grobro.builder import scramble
    stats = BridgeStats()
    _, gc = _clients(stats)
    frame = bytearray(parser.unscramble((DATA_DIR / "NoahReadInputRegisters_0-124.bin").read_bytes()))
    device_id = frame[8:38].rstrip(b"\x00").decode()
    battery = b"0PVPBATTERY00042"
    offset = frame.index(b"0PVP0000TEST0001", 68)
    frame[offset:offset + len(battery)] = battery
    gc._client.on_message(None, None, _msg(f"c/33/{device_id}", scramble(bytes(frame))))

    # Without any published state, as if the battery was dropped by MAX_BAT
    text = json.dumps(support.build_bundle(stats, {}, {}))
    assert battery.hex() not in text
    assert battery.decode() not in text


def test_masking_keeps_numbers():
    anon = support.Anonymizer()
    anon.add("12345678")
    assert support._mask({"a": 12345678, "b": "12345678", "c": [1, "x"]}, anon) == {"a": 12345678, "b": "1234XXX1", "c": [1, "x"]}


class TestLogLines:
    def test_recorder_keeps_info_and_above(self):
        import logging
        recorder = support.LogRecorder(maxlen=2)
        logger = logging.getLogger("grobro.test.recorder")
        logger.setLevel(logging.DEBUG)
        logger.addHandler(recorder)
        try:
            logger.debug("hidden")
            for i in range(3):
                logger.info("line %s", i)
        finally:
            logger.removeHandler(recorder)
        lines = recorder.lines()
        assert len(lines) == 2 and lines[-1].endswith("[INFO] line 2")
        assert not any("hidden" in line for line in lines)

    def test_log_lines_are_masked(self, monkeypatch):
        monkeypatch.setenv("SOURCE_MQTT_HOST", "mqtt.example.org")
        monkeypatch.setenv("SOURCE_MQTT_USER", "grobro-user")
        monkeypatch.setenv("SOURCE_MQTT_PASS", "s3cret-pass")
        recorder = support.LogRecorder()
        monkeypatch.setattr(support, "LOG_RECORDER", recorder)
        import logging
        record = logging.LogRecord(
            "x", logging.WARNING, __file__, 1,
            "Device QMN0000000000A at 192.168.1.20 via mqtt.example.org as grobro-user/s3cret-pass", None, None,
        )
        recorder.emit(record)
        stats = BridgeStats()
        stats.message_received("QMN0000000000A")
        (line,) = support.build_bundle(stats, {}, {})["log"]
        assert "QMN0000000000A" not in line and "QMN0" in line
        for secret in ("192.168.1.20", "mqtt.example.org", "grobro-user", "s3cret-pass"):
            assert secret not in line
        assert "<ip>" in line and "<source-host>" in line


def test_frame_history_is_larger():
    assert support.FRAMES_PER_DEVICE >= 50


def test_modbus_frames_from_the_cloud_are_in_the_bundle(monkeypatch):
    """What the Growatt Cloud writes to a device, e.g. what keeps NEXA batteries balanced (#194)."""
    from grobro.grobro.builder import append_crc, scramble
    from grobro.model.modbus_function import GrowattModbusFunctionSingle
    from grobro.model.modbus_message import GrowattModbusFunction

    monkeypatch.setattr("grobro.settings.GROWATT_CLOUD_ENABLED", True)
    monkeypatch.setattr("grobro.settings.GROWATT_CLOUD", "true")
    stats = BridgeStats()
    _, gc = _clients(stats)
    device_id = "0HVR0000TEST0001"
    write = GrowattModbusFunctionSingle(
        device_id=device_id, function=GrowattModbusFunction.PRESET_SINGLE_REGISTER, register_no=310, value=100
    ).build_grobro()
    config = parser.unscramble((DATA_DIR / "NeoConfigTLV_340.bin").read_bytes())
    for frame in (write, config):
        gc._on_message_forward_client(None, None, _msg(f"s/{device_id}", append_crc(scramble(frame))))

    bundle = support.build_bundle(stats, {}, {})
    text = json.dumps(bundle)
    (alias, device), = bundle["devices"].items()
    # only the Modbus write, never the config of the datalogger
    assert len(device["cloud_frames"]) == 1
    sent = bytes.fromhex(device["cloud_frames"][0]["hex"])
    assert sent[7] == GrowattModbusFunction.PRESET_SINGLE_REGISTER
    assert device_id not in text and device_id.encode().hex() not in text
    assert alias.startswith("0HVR")


def test_device_broker_settings_without_paths_or_serials(monkeypatch):
    monkeypatch.setattr("grobro.settings.DEVICE_BROKER", "builtin")
    monkeypatch.setattr("grobro.settings.DEVICE_BROKER_CERT", "/etc/letsencrypt/live/mqtt.example.com/fullchain.pem")
    monkeypatch.setattr("grobro.settings.DEVICE_BROKER_ALLOW", {"QMN000ABC1D2E3FG", "0HVR0000TEST0001"})
    monkeypatch.setattr("grobro.addon.using_service", True)
    bundle = support.build_bundle(BridgeStats(), {}, {})
    text = json.dumps(bundle["settings"])
    assert bundle["settings"]["DEVICE_BROKER"] == "builtin"
    assert bundle["settings"]["DEVICE_BROKER_PORT"] == 7006
    assert bundle["settings"]["DEVICE_BROKER_OWN_CERT"] is True
    assert bundle["settings"]["DEVICE_BROKER_ALLOW_COUNT"] == 2
    assert bundle["settings"]["TARGET_FROM_HOME_ASSISTANT"] is True
    assert "example.com" not in text and "QMN000ABC1D2E3FG" not in text


def test_bundle_details_without_network_settings(monkeypatch):
    from grobro.model.device_config import DeviceConfig
    from grobro.model.growatt_registers import get_known_registers

    stats = BridgeStats()
    hc, _ = _clients(stats)
    device_id = "QMN000ABC1D2E3FG"
    hc._config_cache[device_id] = DeviceConfig(
        serial_number=device_id, sw_version="3.1.0.9", model_id="NEO800MX", device_type="55", data_interval="1",
        remote_ip="192.168.178.40", local_ip="192.168.178.55", mac_address="AA:BB:CC:DD:EE:FF",
        remote_url="mqtt.example.com", wifi_signal="-064",
    )
    hc.on_command = MagicMock()
    hc._read_all(device_id, get_known_registers(device_id))
    hc.on_config_command = MagicMock()
    hc._sync_time(device_id)
    stats.broker_certificate = {
        "status": "ok", "days_left": 44, "expires": "2027-01-13T00:00:00+00:00", "key_type": "ECDSA",
        "subject": "mqtt.example.com", "chain": ["mqtt.example.com", "YE2", "Root YE"], "root_included": False,
        "verified_by_devices": True,
    }

    bundle = support.build_bundle(stats, {}, {}, hc._bundle_device_details())
    text = json.dumps({k: v for k, v in bundle.items() if k != "log"})
    (device,) = bundle["devices"].values()
    assert device["datalogger"] == {
        "sw_version": "3.1.0.9", "model_id": "NEO800MX", "device_type": "55", "data_interval": "1",
        "broker_set_as": "ip",
    }
    assert device["last_read_all"] and device["last_time_sync"]
    assert device["auto_time_sync"] is False
    assert bundle["broker_certificate"] == {
        "status": "ok", "days_left": 44, "expires": "2027-01-13T00:00:00+00:00", "key_type": "ECDSA",
        "root_included": False, "verified_by_devices": True, "chain_length": 3,
    }
    assert set(bundle["environment"]) == {
        "addon", "python", "machine", "time_zone", "local_time", "started", "device_broker_connected",
    }
    for private in ("192.168.178", "AA:BB:CC", "example.com", "-064", device_id):
        assert private not in text

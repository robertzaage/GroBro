"""Detected devices survive a restart."""

import json
from unittest.mock import MagicMock, patch

import pytest

from grobro import detection, ha
from grobro.model import growatt_registers as regs
from grobro.model.mqtt_config import MQTTConfig


@pytest.fixture(autouse=True)
def _clean_state(monkeypatch):
    regs.DETECTED_DEVICES.clear()
    regs.INVERTER_SERIALS.clear()
    monkeypatch.setattr(detection, "_saved", {})
    yield
    regs.DETECTED_DEVICES.clear()
    regs.INVERTER_SERIALS.clear()


def _restart():
    regs.DETECTED_DEVICES.clear()
    regs.INVERTER_SERIALS.clear()
    with patch("paho.mqtt.client.Client", return_value=MagicMock()):
        return ha.Client(MQTTConfig(host="localhost", port=1883))


def test_detected_device_is_restored(_tmp_config_dir):
    regs.DETECTED_DEVICES["VWQ0000TEST0001"] = ("MIN TL-XH", regs.KNOWN_XH2_REGISTERS)
    regs.INVERTER_SERIALS["VWQ0000TEST0001"] = "ABJ0000TEST0001"
    detection.save_if_changed()
    assert json.loads((_tmp_config_dir / detection.FILE_NAME).read_text()) == {
        "VWQ0000TEST0001": {"type": "MIN TL-XH", "map": "xh2", "inverter_serial": "ABJ0000TEST0001"},
    }

    _restart()
    assert regs.get_device_type_name("VWQ0000TEST0001") == "MIN TL-XH"
    assert regs.get_known_registers("VWQ0000TEST0001") is regs.KNOWN_XH2_REGISTERS
    assert regs.INVERTER_SERIALS["VWQ0000TEST0001"] == "ABJ0000TEST0001"


def test_restart_keeps_the_discovery(_tmp_config_dir):
    """The discovery after a restart already uses the detected map, so it isn't cleared later."""
    device_id = "VWQ0000TEST0001"
    regs.DETECTED_DEVICES[device_id] = ("SPH", regs.KNOWN_SPH_REGISTERS)
    regs.INVERTER_SERIALS[device_id] = "YRP0000TEST0001"
    detection.save_if_changed()

    client = _restart()
    client._publish_device_discovery(device_id)
    # Detection runs again with the first frame and finds the same device
    regs.detect_device_by_inverter_serial(device_id, "YRP0000TEST0001")
    regs.remember_inverter_serial(device_id, "YRP0000TEST0001")
    client._publish_device_discovery(device_id)

    topic = f"homeassistant/device/{device_id}/config"
    payloads = [c.args[1] for c in client._client.publish.call_args_list if c.args[0] == topic]
    assert payloads and "" not in payloads


def test_unchanged_detection_isnt_written_again(_tmp_config_dir):
    regs.DETECTED_DEVICES["VWQ0000TEST0001"] = ("MOD TL3-XH", regs.KNOWN_MOD_REGISTERS)
    detection.save_if_changed()
    path = _tmp_config_dir / detection.FILE_NAME
    path.write_text("{}")
    detection.save_if_changed()
    assert path.read_text() == "{}"


@pytest.mark.parametrize("content", ["not json", "[]", '{"A": 1, "B": {"map": "unknown", "type": "X"}}'])
def test_broken_file_is_ignored(_tmp_config_dir, content):
    (_tmp_config_dir / detection.FILE_NAME).write_text(content)
    _restart()
    assert regs.DETECTED_DEVICES == {}


def test_nothing_detected_writes_no_file(_tmp_config_dir):
    detection.save_if_changed()
    assert not (_tmp_config_dir / detection.FILE_NAME).exists()


def test_write_failure_is_logged(monkeypatch, tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("")
    monkeypatch.setattr("grobro.settings.CONFIG_DIR", str(blocker))
    regs.INVERTER_SERIALS["VWQ0000TEST0001"] = "ABJ0000TEST0001"
    detection.save_if_changed()
    assert detection._saved == {}


def test_detection_is_restored_before_the_value_cache(_tmp_config_dir):
    """KEEP_LAST_VALUES decides by the register map which values to keep after a restart."""
    regs.DETECTED_DEVICES["VWQ0000TEST0001"] = ("SPH", regs.KNOWN_SPH_REGISTERS)
    detection.save_if_changed()
    seen = []
    with patch.object(ha.Client, "_load_value_cache", lambda self, files: seen.append(regs.get_device_type_name("VWQ0000TEST0001"))):
        _restart()
    assert seen == ["SPH"]

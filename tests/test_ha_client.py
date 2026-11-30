import json
import os
from unittest.mock import MagicMock, patch

import pytest
from paho.mqtt.client import MQTTMessage

from grobro.grobro.parser import unscramble
from grobro.ha.client import Client
from grobro.ha.commands import make_modbus_command
from grobro.ha.discovery import iter_command_registers
from grobro.ha.state import (
    _BAT_SLOTS,
    _LAST_BAT_LAYOUT,
    _LAST_BAT_MOVES,
    _MAX_BAT_CACHE,
    _detect_bat_count,
    _get_bat_number,
    _resolve_max_bat,
    map_enum_value,
)
from grobro.ha.value_cache import OFFLINE_MISS_THRESHOLD, _offline_behavior
from grobro.model.device_config import DeviceConfig
from grobro.model.growatt_registers import HomeAssistantInputRegister, get_device_type_name, get_known_registers
from grobro.model.modbus_function import GrowattModbusFunctionSingle
from grobro.model.modbus_message import GrowattModbusFunction, GrowattModbusMessage
from grobro.model.mqtt_config import MQTTConfig

DATA_DIR = __file__[: __file__.rfind("/")] + "/model/data"


def _msg(topic: str, payload: bytes = b""):
    m = MagicMock(spec=MQTTMessage)
    m.topic = topic
    m.payload = payload
    m.qos = 0
    m.retain = False
    m.properties = MagicMock()
    return m


def _load_payload(file_name: str) -> dict:
    with open(os.path.join(DATA_DIR, file_name), "rb") as f:
        data = f.read()
    unscrambled = unscramble(data)
    msg = GrowattModbusMessage.parse_grobro(unscrambled)
    known = get_known_registers(msg.device_id)
    payload = {}
    for name, reg in known.input_registers.items():
        data_raw = msg.get_data(reg.growatt.position)
        value = reg.growatt.data.parse(data_raw)
        if value is not None:
            payload[name] = value
    return payload


class TestHelpers:
    def test_get_known_registers_neo(self):
        r = get_known_registers("QMN000ABC1D2E3FG")
        assert r is not None
        assert hasattr(r, "input_registers")

    def test_get_known_registers_noah(self):
        r = get_known_registers("0PVP0000TEST0001")
        assert r is not None

    def test_get_known_registers_nexa(self):
        r = get_known_registers("0HVR1234567890")
        assert r is not None

    def test_get_known_registers_spf(self):
        r = get_known_registers("HAQ1234567890")
        assert r is not None

    def test_get_known_registers_unknown(self):
        assert get_known_registers("UNKNOWN") is None

    def test_get_device_type_name_neo(self):
        assert get_device_type_name("QMN000ABC1D2E3FG") == "NEO"

    def test_get_device_type_name_noah(self):
        assert get_device_type_name("0PVP0000TEST0001") == "NOAH"

    def test_get_device_type_name_nexa(self):
        assert get_device_type_name("0HVR1234567890") == "NEXA"

    def test_get_device_type_name_spf(self):
        assert get_device_type_name("HAQ1234567890") == "SPF"

    def test_get_known_registers_raq(self):
        r = get_known_registers("RAQ0E8H042")
        assert r is not None

    def test_get_device_type_name_raq(self):
        assert get_device_type_name("RAQ0E8H042") == "ShineWeLink"

    def test_get_device_type_name_unknown(self):
        assert get_device_type_name("UNKNOWN") == "UNKNOWN"

    def test_make_modbus_command_read(self):
        cmd = make_modbus_command(
            "QMN000ABC1D2E3FG",
            GrowattModbusFunction.READ_SINGLE_REGISTER,
            100,
        )
        assert isinstance(cmd, GrowattModbusFunctionSingle)
        assert cmd.device_id == "QMN000ABC1D2E3FG"
        assert cmd.register_no == 100
        assert cmd.value == 100

    def test_make_modbus_command_write(self):
        cmd = make_modbus_command(
            "QMN000ABC1D2E3FG",
            GrowattModbusFunction.PRESET_SINGLE_REGISTER,
            100,
            value=42,
        )
        assert cmd.value == 42

    def test_iter_command_registers(self):
        from grobro.model.growatt_registers import KNOWN_NEO_REGISTERS
        entries = list(iter_command_registers(KNOWN_NEO_REGISTERS))
        assert len(entries) > 0
        for e in entries:
            assert "name" in e
            assert "topic_root" in e
            assert "is_config" in e

    def test_map_enum_value_non_enum(self):
        reg = MagicMock()
        reg.growatt.data.data_type = "INT"
        result = map_enum_value(reg, 42)
        assert result == 42

    def test_map_enum_value_int_map(self):
        reg = MagicMock()
        reg.growatt.data.data_type = "ENUM"
        reg.growatt.data.enum_options.enum_type = "INT_MAP"
        reg.growatt.data.enum_options.values.get = MagicMock(return_value="mapped_5")
        result = map_enum_value(reg, 5)
        assert result == "mapped_5"

    def test_map_enum_value_exception(self):
        reg = MagicMock()
        reg.growatt.data.data_type = "ENUM"
        reg.growatt.data.enum_options.enum_type = "INT_MAP"
        reg.growatt.data.enum_options.values.get.side_effect = Exception("fail")
        result = map_enum_value(reg, 5)
        assert result == 5


class TestBatNumber:
    def test_bat1_temp(self):
        assert _get_bat_number("bat1_temp") == 1

    def test_bat4_temp(self):
        assert _get_bat_number("bat4_temp") == 4

    def test_bat_2_ser_part_1(self):
        assert _get_bat_number("bat2_ser_part_1") == 2

    def test_bat_1_soc_pct(self):
        assert _get_bat_number("bat_1_soc_pct") == 1

    def test_bat_sysstate(self):
        assert _get_bat_number("bat_sysstate") is None

    def test_bat_cnt(self):
        assert _get_bat_number("bat_cnt") is None

    def test_battery1Soc(self):
        assert _get_bat_number("battery1Soc") == 1

    def test_battery4Soc(self):
        assert _get_bat_number("battery4Soc") == 4

    def test_batteryPackageQuantity(self):
        assert _get_bat_number("batteryPackageQuantity") is None

    def test_batteryCycles(self):
        assert _get_bat_number("batteryCycles") is None

    def test_non_bat_name(self):
        assert _get_bat_number("Ppv") is None


@pytest.fixture
def mock_mqtt():
    with patch("grobro.ha.client.mqtt.Client") as mock_cls:
        instance = MagicMock()
        mock_cls.return_value = instance
        yield instance


@pytest.fixture
def ha_client(mock_mqtt):
    with patch("grobro.ha.client.os.listdir", return_value=[]):
        cfg = MQTTConfig(host="localhost", port=1883)
        c = Client(cfg)
        c.on_command = MagicMock()
        c.on_config_command = MagicMock()
        c.on_config_read = MagicMock()
        c.on_config_read_response = MagicMock()
        return c


class TestClientLifecycle:
    def test_init(self, ha_client):
        assert ha_client._client is not None
        ha_client._client.connect.assert_called_once_with("localhost", 1883, 60)

    def test_init_with_auth_tls(self):
        with patch("grobro.ha.client.mqtt.Client") as mc:
            instance = MagicMock()
            mc.return_value = instance
            with patch("grobro.ha.client.os.listdir", return_value=[]):
                cfg = MQTTConfig(host="h", port=8883, username="u", password="p", use_tls=True)
                Client(cfg)
                instance.username_pw_set.assert_called_once_with("u", "p")
                instance.tls_set.assert_called_once()

    def test_init_loads_config_files(self):
        with patch("grobro.ha.client.mqtt.Client") as mc:
            instance = MagicMock()
            mc.return_value = instance
            with patch("grobro.ha.client.os.listdir", return_value=["config_QMN000ABC1D2E3FG.json"]):
                with patch("grobro.model.device_config.DeviceConfig.from_file") as from_file:
                    from_file.return_value = DeviceConfig(serial_number="QMN000ABC1D2E3FG")
                    cfg = MQTTConfig(host="localhost", port=1883)
                    c = Client(cfg)
                    assert "QMN000ABC1D2E3FG" in c._config_cache

    def test_start_stop(self, ha_client):
        ha_client.start()
        ha_client._client.loop_start.assert_called_once()
        ha_client.stop()
        ha_client._client.loop_stop.assert_called_once()
        ha_client._client.disconnect.assert_called_once()


class TestClientConfig:
    def test_set_config_new(self, ha_client):
        cfg = DeviceConfig(serial_number="QMN000ABC1D2E3FG")
        ha_client.set_config("QMN000ABC1D2E3FG", cfg)
        assert ha_client._config_cache["QMN000ABC1D2E3FG"] == cfg
        # discovery should attempt publish
        assert ha_client._client.publish.called

    def test_set_config_unchanged(self, ha_client):
        cfg = DeviceConfig(serial_number="QMN000ABC1D2E3FG")
        ha_client._config_cache["QMN000ABC1D2E3FG"] = cfg
        ha_client._discovery_cache.append("QMN000ABC1D2E3FG")
        with patch("grobro.ha.client.model.DeviceConfig.from_file") as from_file:
            from_file.return_value = cfg
            ha_client.set_config("QMN000ABC1D2E3FG", cfg)

    def test_set_config_topic_serial_trumps_config_serial(self, ha_client):
        """set_config must use the MQTT topic serial (device_id), not config.serial_number,
        to avoid merging multiple devices behind a shared data logger (#178)."""
        topic_serial = "RAQ0TEST01"
        fe19_serial = "PTQ0TEST01"
        cfg = DeviceConfig(serial_number=fe19_serial)
        ha_client.set_config(topic_serial, cfg)
        assert ha_client._config_cache[topic_serial] == cfg
        assert fe19_serial not in ha_client._config_cache
        discovery_topic_called = any(
            f"/device/{topic_serial}/config" in c[0][0]
            for c in ha_client._client.publish.call_args_list
        )
        assert discovery_topic_called, f"Discovery should use topic serial '{topic_serial}'"


class TestClientPublishInput:
    def test_publish_input_register(self, ha_client):
        from grobro.model.growatt_registers import HomeAssistantInputRegister
        payload = _load_payload("NeoReadInputRegisters.bin")
        state = HomeAssistantInputRegister(
            device_id="QMN000ABC1D2E3FG",
            payload=payload,
        )
        ha_client.publish_input_register(state)
        ha_client._client.publish.assert_called()
        expected_topic = "homeassistant/grobro/QMN000ABC1D2E3FG/state"
        published = None
        for call_args in ha_client._client.publish.call_args_list:
            if call_args[0][0] == expected_topic:
                published = json.loads(call_args[0][1])
                break
        assert published is not None
        assert published.get("Ppv") == 525.1
        assert published.get("Inverter_Status") == "NormalStatus"

    @pytest.mark.parametrize(
        "device_id, absent_key, present_key",
        [
            ("0PVP0000TEST0001", "bat2_temp", "bat1_temp"),
            ("0PVP0000TEST0001", "pv2_temp", "pv1_temp"),
            ("0HVR1234567890", "battery1Temp", "pv1Temp"),
        ],
    )
    def test_publish_input_register_absent_temp_filter(self, ha_client, device_id, absent_key, present_key):
        from grobro.model.growatt_registers import HomeAssistantInputRegister
        state = HomeAssistantInputRegister(
            device_id=device_id,
            payload={absent_key: -273.1, present_key: 21.5},
        )
        ha_client.publish_input_register(state)
        published = None
        for call_args in ha_client._client.publish.call_args_list:
            if call_args[0][0] == f"homeassistant/grobro/{device_id}/state":
                published = json.loads(call_args[0][1])
                break
        assert published is not None
        assert published[absent_key] is None
        assert published[present_key] == 21.5


class TestClientHoldingInput:
    def test_publish_holding_register_input(self, ha_client):
        from grobro.model.growatt_registers import (
            HomeAssistantHoldingRegister,
            HomeAssistantHoldingRegisterInput,
            HomeAssistantHoldingRegisterValue,
        )
        state = HomeAssistantHoldingRegisterInput(
            device_id="QMN000ABC1D2E3FG",
            payload=[
                HomeAssistantHoldingRegisterValue(
                    name="output_power_limit",
                    value=80,
                    register=HomeAssistantHoldingRegister(name="Output Power Limit", publish=True, type="number"),
                ),
            ],
        )
        ha_client.publish_holding_register_input(state)
        ha_client._client.publish.assert_called_once()
        topic = ha_client._client.publish.call_args[0][0]
        assert "output_power_limit" in topic
        assert "get" in topic
        assert ha_client._client.publish.call_args.kwargs["retain"] is True

    def test_publish_holding_register_error(self, caplog, ha_client):
        ha_client._client.publish.side_effect = Exception("publish error")
        from grobro.model.growatt_registers import (
            HomeAssistantHoldingRegister,
            HomeAssistantHoldingRegisterInput,
            HomeAssistantHoldingRegisterValue,
        )
        state = HomeAssistantHoldingRegisterInput(
            device_id="QMN000ABC1D2E3FG",
            payload=[
                HomeAssistantHoldingRegisterValue(
                    name="test_reg",
                    value=42,
                    register=HomeAssistantHoldingRegister(name="Test", publish=True, type="number"),
                ),
            ],
        )
        ha_client.publish_holding_register_input(state)
        assert "publish error" in caplog.text


class TestClientOnMessage:
    def test_unknown_device_type(self, ha_client):
        msg = _msg("homeassistant/number/grobro/UNKNOWN/output_power_limit/set", b"100")
        ha_client._client.on_message(None, None, msg)
        ha_client.on_command.assert_not_called()

    def test_invalid_topic_format(self, ha_client):
        msg = _msg("homeassistant/too/few/parts")
        ha_client._client.on_message(None, None, msg)
        ha_client.on_command.assert_not_called()

    def test_button_read_all(self, ha_client):
        msg = _msg("homeassistant/button/grobro/QMN000ABC1D2E3FG/read_all/read")
        with patch("grobro.ha.commands.Timer") as mock_timer:
            timer_instance = MagicMock()
            mock_timer.return_value = timer_instance
            ha_client._client.on_message(None, None, msg)
        ha_client.on_command.assert_called()
        assert mock_timer.called

    def test_button_read_single(self, ha_client):
        msg = _msg("homeassistant/button/grobro/QMN000ABC1D2E3FG/output_power_limit/read")
        ha_client._client.on_message(None, None, msg)
        ha_client.on_command.assert_called_once()

    def test_number_set(self, ha_client):
        msg = _msg("homeassistant/number/grobro/QMN000ABC1D2E3FG/output_power_limit/set", b"75")
        ha_client._client.on_message(None, None, msg)
        assert ha_client.on_command.call_count == 2

    def test_switch_set_on(self, ha_client):
        msg = _msg("homeassistant/switch/grobro/QMN000ABC1D2E3FG/output_power_limit/set", b"ON")
        ha_client._client.on_message(None, None, msg)
        write_call = ha_client.on_command.call_args_list[0][0][0]
        assert write_call.value == 1

    def test_switch_set_off(self, ha_client):
        msg = _msg("homeassistant/switch/grobro/QMN000ABC1D2E3FG/output_power_limit/set", b"OFF")
        ha_client._client.on_message(None, None, msg)
        write_call = ha_client.on_command.call_args_list[0][0][0]
        assert write_call.value == 0

    def test_switch_set_power_plus_nexa(self, ha_client):
        msg = _msg("homeassistant/switch/grobro/0HVR1234567890/power_plus/set", b"ON")
        ha_client._client.on_message(None, None, msg)
        write_call = ha_client.on_command.call_args_list[0][0][0]
        assert write_call.register_no == 325
        assert write_call.value == 1

    def test_config_set_sync_time(self, ha_client):
        msg = _msg("homeassistant/config/grobro/QMN000ABC1D2E3FG/31/set", b"")
        ha_client._client.on_message(None, None, msg)
        ha_client.on_config_command.assert_called_once()
        dev, reg, val = ha_client.on_config_command.call_args[0]
        assert reg == 31
        assert "20" in val

    def test_config_set_normal(self, ha_client):
        msg = _msg("homeassistant/config/grobro/QMN000ABC1D2E3FG/1280/set", b"60")
        ha_client._client.on_message(None, None, msg)
        ha_client.on_config_command.assert_called_once_with(
            "QMN000ABC1D2E3FG", 1280, "60"
        )


class TestClientDeviceInfo:
    def test_device_info_from_cache(self, ha_client):
        cfg = DeviceConfig(serial_number="QMN000ABC1D2E3FG", device_type="55", sw_version="v1.0")
        ha_client._config_cache["QMN000ABC1D2E3FG"] = cfg
        info = ha_client._device_info_from_config("QMN000ABC1D2E3FG")
        assert info["identifiers"] == ["QMN000ABC1D2E3FG"]
        assert info["model"] == "NEO-series"
        assert info["sw_version"] == "v1.0"

    def test_device_info_fallback_file(self, ha_client):
        with patch("grobro.model.device_config.DeviceConfig.from_file") as from_file:
            from_file.return_value = DeviceConfig(serial_number="QMN000ABC1D2E3FG", device_type="55")
            info = ha_client._device_info_from_config("QMN000ABC1D2E3FG")
            assert info["model"] == "NEO-series"

    def test_device_info_fallback_minimal(self, ha_client):
        with patch("grobro.model.device_config.DeviceConfig.from_file", return_value=None):
            info = ha_client._device_info_from_config("QMN000ABC1D2E3FG")
            assert info["model"] == "NEO-series"

    def test_device_info_with_mac(self, ha_client):
        cfg = DeviceConfig(serial_number="QMN000ABC1D2E3FG", mac_address="aa:bb:cc:dd:ee:ff")
        ha_client._config_cache["QMN000ABC1D2E3FG"] = cfg
        info = ha_client._device_info_from_config("QMN000ABC1D2E3FG")
        assert info["connections"] == [["mac", "aa:bb:cc:dd:ee:ff"]]

    def test_device_info_with_masked_mac(self, ha_client):
        cfg = DeviceConfig(serial_number="0PVP0000TEST0001", mac_address="aa:bb:cc:dd:ee:xx")
        ha_client._config_cache["0PVP0000TEST0001"] = cfg
        info = ha_client._device_info_from_config("0PVP0000TEST0001")
        assert "connections" not in info

    def test_device_info_with_hw_version(self, ha_client):
        cfg = DeviceConfig(serial_number="0PVP0000TEST0001", hw_version="2.0")
        ha_client._config_cache["0PVP0000TEST0001"] = cfg
        info = ha_client._device_info_from_config("0PVP0000TEST0001")
        assert info["hw_version"] == "2.0"

    def test_device_info_with_model_id(self, ha_client):
        cfg = DeviceConfig(serial_number="QMN000ABC1D2E3FG", model_id="MIN-XH")
        ha_client._config_cache["QMN000ABC1D2E3FG"] = cfg
        info = ha_client._device_info_from_config("QMN000ABC1D2E3FG")
        assert "MIN-XH" in info["model"]


class TestClientDiscovery:
    def test_discovery_publishes(self, ha_client):
        ha_client._discovery_cache.append("QMN000ABC1D2E3FG")
        ha_client._publish_device_discovery("QMN000ABC1D2E3FG")
        assert ha_client._client.publish.called

    def test_neo_wifi_signal_discovery_has_numeric_metadata(self, ha_client):
        device_id = "QMN000ABC1D2E3FG"
        ha_client._publish_device_discovery(device_id)

        payload = next(
            json.loads(call.args[1])
            for call in ha_client._client.publish.call_args_list
            if call.args[0] == f"homeassistant/device/{device_id}/config" and call.args[1]
        )

        component = payload["cmps"][f"grobro_{device_id}_cmd_wifi_signal_strength"]
        assert component["device_class"] == "signal_strength"
        assert component["state_class"] == "measurement"

    @pytest.mark.parametrize("device_id", ["QMN000ABC1D2E3FG", "0PVP0000TEST0001", "0HVR1234567890"])
    def test_discovery_splits_diagnostic_and_config_entities(self, ha_client, device_id):
        ha_client._publish_device_discovery(device_id)

        payload = next(
            json.loads(call.args[1])
            for call in ha_client._client.publish.call_args_list
            if call.args[0] == f"homeassistant/device/{device_id}/config" and call.args[1]
        )
        cmps = payload["cmps"]

        assert cmps[f"grobro_{device_id}_serial"]["entity_category"] == "diagnostic"
        assert cmps[f"grobro_{device_id}_type"]["entity_category"] == "diagnostic"
        assert cmps[f"grobro_{device_id}_cmd_data_interval"]["entity_category"] == "config"
        assert cmps[f"grobro_{device_id}_cmd_mqtt_port"]["entity_category"] == "config"
        assert cmps[f"grobro_{device_id}_cmd_wifi_signal_strength"]["entity_category"] == "diagnostic"
        # Measurements and controls stay in their regular sections
        for uid, cmp in cmps.items():
            if cmp.get("device_class") in ("power", "energy") or "_cmd_slot" in uid:
                assert "entity_category" not in cmp, uid

    def test_discovery_after_restart_is_not_cleared(self, ha_client):
        device_id = "QMN000ABC1D2E3FG"
        topic = f"homeassistant/device/{device_id}/config"
        ha_client._publish_device_discovery(device_id)
        payloads = [call.args[1] for call in ha_client._client.publish.call_args_list if call.args[0] == topic]
        assert "" not in payloads
        assert len(payloads) == 1

    def test_changed_discovery_is_cleared_first(self, ha_client):
        device_id = "QMN000ABC1D2E3FG"
        topic = f"homeassistant/device/{device_id}/config"
        ha_client._discovery_payload_cache[device_id] = "{}"
        ha_client._publish_device_discovery(device_id)
        payloads = [call.args[1] for call in ha_client._client.publish.call_args_list if call.args[0] == topic]
        assert payloads[0] == ""
        assert payloads[1] != ""

    def test_discovery_uses_bridge_availability(self, ha_client):
        device_id = "QMN000ABC1D2E3FG"
        ha_client._publish_device_discovery(device_id)
        payload = next(
            json.loads(call.args[1])
            for call in ha_client._client.publish.call_args_list
            if call.args[0] == f"homeassistant/device/{device_id}/config" and call.args[1]
        )
        topics = [entry["t"] for entry in payload["avty"]]
        assert topics == [f"homeassistant/grobro/{device_id}/availability", "homeassistant/grobro/bridge/availability"]
        assert payload["avty_mode"] == "all"

    def test_last_will_and_online_message(self, ha_client):
        ha_client._client.will_set.assert_called_once_with("homeassistant/grobro/bridge/availability", "offline", retain=True)
        ha_client._client.publish.reset_mock()
        ha_client._on_connect(None, None, None, 0, None)
        ha_client._client.publish.assert_any_call("homeassistant/grobro/bridge/availability", "online", retain=True)

    def test_stop_publishes_offline(self, ha_client):
        """A clean disconnect doesn't trigger the last will, so stop() sends offline itself."""
        ha_client._client.publish.reset_mock()
        ha_client.stop()
        ha_client._client.publish.assert_any_call("homeassistant/grobro/bridge/availability", "offline", retain=True)
        calls = [c[0] for c in ha_client._client.method_calls]
        assert calls.index("publish") < calls.index("disconnect")
        # The bridge state timer doesn't start again
        ha_client._schedule_bridge_state()
        assert ha_client._bridge_timer is None

    def test_availability_topic_per_instance(self, monkeypatch):
        import importlib

        from grobro import settings
        monkeypatch.setenv("MQTT_CLIENT_SUFFIX", "test")
        try:
            assert importlib.reload(settings).BRIDGE_AVAILABILITY_TOPIC == "homeassistant/grobro/bridge_test/availability"
        finally:
            monkeypatch.delenv("MQTT_CLIENT_SUFFIX")
            importlib.reload(settings)
        assert settings.BRIDGE_AVAILABILITY_TOPIC == "homeassistant/grobro/bridge/availability"

    def test_ha_restart_republishes_discovery_and_states(self, ha_client):
        from grobro.model.growatt_registers import HomeAssistantInputRegister
        device_id = "QMN000ABC1D2E3FG"
        ha_client.publish_input_register(HomeAssistantInputRegister(device_id=device_id, payload={"Ppv": 100}))
        ha_client._client.publish.reset_mock()

        ha_client._client.on_message(None, None, _msg("homeassistant/status", b"online"))

        topics = [call.args[0] for call in ha_client._client.publish.call_args_list]
        payloads = [call.args[1] for call in ha_client._client.publish.call_args_list if call.args[0] == f"homeassistant/device/{device_id}/config"]
        assert f"homeassistant/grobro/{device_id}/state" in topics
        assert payloads and "" not in payloads

    def test_ha_offline_status_is_ignored(self, ha_client):
        ha_client._client.publish.reset_mock()
        ha_client._client.on_message(None, None, _msg("homeassistant/status", b"offline"))
        ha_client._client.publish.assert_not_called()

    def test_discovery_skip_unchanged_payload(self, ha_client):
        ha_client._publish_device_discovery("QMN000ABC1D2E3FG")
        first_calls = len(ha_client._client.publish.call_args_list)
        ha_client._publish_device_discovery("QMN000ABC1D2E3FG")
        assert len(ha_client._client.publish.call_args_list) > first_calls

    def test_discovery_unknown_device(self, ha_client):
        ha_client._publish_device_discovery("UNKNOWN")
        # logs info, returns early

    def test_migrate_entity_discovery(self, ha_client):
        known = get_known_registers("QMN000ABC1D2E3FG")
        ha_client._migrate_entity_discovery("QMN000ABC1D2E3FG", known)
        topics = [c[0][0] for c in ha_client._client.publish.call_args_list]
        assert any("Ppv/config" in t for t in topics)
        assert any("Fac/config" in t for t in topics)
        assert any("Inverter_Status/config" in t for t in topics)

    @staticmethod
    def _migration_stubs(ha_client):
        return [
            c for c in ha_client._client.publish.call_args_list
            if c.args[1] == json.dumps({"migrate_discovery": True})
        ]

    def test_migration_stubs_sent_once_per_device(self, ha_client):
        ha_client._client.publish.reset_mock()
        ha_client._publish_device_discovery("QMN000ABC1D2E3FG")
        first = len(self._migration_stubs(ha_client))
        assert first > 0
        ha_client._publish_device_discovery("QMN000ABC1D2E3FG")
        ha_client._republish_after_ha_restart()
        assert len(self._migration_stubs(ha_client)) == first

    def test_migration_stubs_sent_again_after_reconnect(self, ha_client):
        ha_client._client.publish.reset_mock()
        ha_client._publish_device_discovery("QMN000ABC1D2E3FG")
        first = len(self._migration_stubs(ha_client))
        ha_client._on_connect(None, None, None, MagicMock(is_failure=False), None)
        ha_client._publish_device_discovery("QMN000ABC1D2E3FG")
        assert len(self._migration_stubs(ha_client)) == 2 * first


class TestNeoPvCountDetection:
    def test_neo2000_detects_4_inputs_from_fixture(self, ha_client):
        payload = _load_payload("NeoInputRegister_NEO2000.bin")
        device_id = "QMN0ANONYMIZED01"
        ha_client._detect_neo_pv_count(device_id, payload)
        assert ha_client._neo_pv_count.get(device_id) == 4

    def test_non_neo_not_detected(self, ha_client):
        ha_client._detect_neo_pv_count(
            "0PVP0000TEST0001", {"Ppv": 500, "Ppv1": 250, "Ppv2": 250}
        )
        assert "0PVP0000TEST0001" not in ha_client._neo_pv_count

    def test_ptq_detected(self, ha_client):
        ha_client._detect_neo_pv_count(
            "PTQ0TEST1234567", {"Ppv": 600, "Ppv1": 150, "Ppv2": 150, "Ppv3": 150, "Ppv4": 150}
        )
        assert ha_client._neo_pv_count.get("PTQ0TEST1234567") == 4

    def test_zero_power_no_detection(self, ha_client):
        ha_client._detect_neo_pv_count(
            "QMN000TESTDEVICE1", {"Ppv": 0, "Ppv1": 0, "Ppv2": 0, "Ppv3": 0, "Ppv4": 0}
        )
        assert "QMN000TESTDEVICE1" not in ha_client._neo_pv_count

    def test_already_cached_returns_early(self, ha_client):
        ha_client._neo_pv_count["QMN000CACHED1"] = 2
        ha_client._detect_neo_pv_count(
            "QMN000CACHED1", {"Ppv": 999, "Ppv1": 100, "Ppv2": 100, "Ppv3": 400, "Ppv4": 400}
        )
        assert ha_client._neo_pv_count["QMN000CACHED1"] == 2

    def test_2_input_neo_detected(self, ha_client):
        ha_client._detect_neo_pv_count(
            "QMN000TEST2IN", {"Ppv": 500.0, "Ppv1": 250.0, "Ppv2": 250.0, "Ppv3": 0, "Ppv4": 0}
        )
        assert ha_client._neo_pv_count.get("QMN000TEST2IN") == 2

    def test_sum4_mismatch_no_detection(self, ha_client):
        ha_client._detect_neo_pv_count(
            "QMN000MISMATCH", {"Ppv": 500.0, "Ppv1": 100.0, "Ppv2": 100.0, "Ppv3": 100.0, "Ppv4": 100.0}
        )
        assert "QMN000MISMATCH" not in ha_client._neo_pv_count


class TestNeoPvCountDiscovery:
    def _get_discovery_payload(self, ha_client, device_id):
        for call_args in ha_client._client.publish.call_args_list:
            if call_args.args[0] == f"homeassistant/device/{device_id}/config" and call_args.args[1]:
                return json.loads(call_args.args[1])
        return None

    def test_pv3_pv4_included_when_count_4(self, ha_client):
        ha_client._neo_pv_count["QMN000TESTDISC1"] = 4
        ha_client._publish_device_discovery("QMN000TESTDISC1")
        payload = self._get_discovery_payload(ha_client, "QMN000TESTDISC1")
        assert payload is not None
        cmps = payload["cmps"]
        assert "grobro_QMN000TESTDISC1_Vpv3" in cmps
        assert "grobro_QMN000TESTDISC1_Ipv3" in cmps
        assert "grobro_QMN000TESTDISC1_Ppv3" in cmps
        assert "grobro_QMN000TESTDISC1_Vpv4" in cmps
        assert "grobro_QMN000TESTDISC1_Ipv4" in cmps
        assert "grobro_QMN000TESTDISC1_Ppv4" in cmps

    def test_pv3_pv4_excluded_when_no_count(self, ha_client):
        ha_client._publish_device_discovery("QMN000TESTDISC2")
        payload = self._get_discovery_payload(ha_client, "QMN000TESTDISC2")
        assert payload is not None
        cmps = payload["cmps"]
        assert "grobro_QMN000TESTDISC2_Vpv3" not in cmps
        assert "grobro_QMN000TESTDISC2_Ppv3" not in cmps
        assert "grobro_QMN000TESTDISC2_Vpv4" not in cmps
        assert "grobro_QMN000TESTDISC2_Ppv4" not in cmps

    def test_pv3_pv4_excluded_when_count_2(self, ha_client):
        ha_client._neo_pv_count["QMN000TESTDISC3"] = 2
        ha_client._publish_device_discovery("QMN000TESTDISC3")
        payload = self._get_discovery_payload(ha_client, "QMN000TESTDISC3")
        assert payload is not None
        cmps = payload["cmps"]
        assert "grobro_QMN000TESTDISC3_Vpv3" not in cmps
        assert "grobro_QMN000TESTDISC3_Ppv3" not in cmps
        assert "grobro_QMN000TESTDISC3_Vpv4" not in cmps
        assert "grobro_QMN000TESTDISC3_Ppv4" not in cmps

    def test_discovery_runs_after_detection(self, ha_client):
        payload = _load_payload("NeoInputRegister_NEO2000.bin")
        device_id = "QMN0ANONYMIZED01"
        state = HomeAssistantInputRegister(device_id=device_id, payload=payload)
        ha_client.publish_input_register(state)
        disc = self._get_discovery_payload(ha_client, device_id)
        assert disc is not None
        cmps = disc["cmps"]
        assert "grobro_QMN0ANONYMIZED01_Vpv3" in cmps
        assert "grobro_QMN0ANONYMIZED01_Ppv3" in cmps


class TestClientAvailability:
    def test_publish_availability_online(self, ha_client):
        ha_client._publish_availability("QMN000ABC1D2E3FG", True)
        topics = [c[0][0] for c in ha_client._client.publish.call_args_list]
        assert any("availability" in t for t in topics)

    def test_publish_availability_offline_no_sensor(self, ha_client):
        ha_client._publish_availability("QMN000ABC1D2E3FG", False)
        topics = [c[0][0] for c in ha_client._client.publish.call_args_list]
        assert all("online" not in t for t in topics)

    @patch("grobro.settings.AVAILABILITY_SENSOR", True)
    def test_publish_availability_offline_with_sensor(self, ha_client):
        ha_client._publish_availability("QMN000ABC1D2E3FG", False)
        topics = [c[0][0] for c in ha_client._client.publish.call_args_list]
        assert any("online" in t for t in topics)

    @patch("grobro.settings.AVAILABILITY_SENSOR", True)
    def test_publish_availability_online_with_sensor(self, ha_client):
        ha_client._publish_availability("QMN000ABC1D2E3FG", True)
        topics = [c[0][0] for c in ha_client._client.publish.call_args_list]
        assert any("availability" in t for t in topics)
        assert any("online" in t for t in topics)


class TestClientDeviceTimer:
    @patch("grobro.settings.DEVICE_TIMEOUT", 10)
    def test_device_timer(self, ha_client):
        ha_client._reset_device_timer("QMN000ABC1D2E3FG")
        assert "QMN000ABC1D2E3FG" in ha_client._device_timers
        ha_client._reset_device_timer("QMN000ABC1D2E3FG")
        assert "QMN000ABC1D2E3FG" in ha_client._device_timers

    def test_set_device_offline(self, ha_client):
        ha_client._publish_availability = MagicMock()
        with patch("grobro.settings.DEVICE_TIMEOUT", 10):
            ha_client._reset_device_timer("QMN000ABC1D2E3FG")
            timer = ha_client._device_timers["QMN000ABC1D2E3FG"]
            timer.function(timer.args[0])
            ha_client._publish_availability.assert_called_once_with(
                "QMN000ABC1D2E3FG", False
            )


class TestClientConfigReadSequencing:
    def test_kickoff_inflight(self):
        with patch("grobro.ha.client.mqtt.Client"):
            with patch("grobro.ha.client.os.listdir", return_value=[]):
                c = Client(MQTTConfig(host="localhost", port=1883))
                c.on_config_read = MagicMock()
                c._kickoff_next_config_read("QMN000ABC1D2E3FG")
                c.on_config_read.assert_not_called()

    def test_kickoff_with_queue(self):
        from collections import deque
        with patch("grobro.ha.client.mqtt.Client"):
            with patch("grobro.ha.client.os.listdir", return_value=[]):
                c = Client(MQTTConfig(host="localhost", port=1883))
                c.on_config_read = MagicMock()
                c._config_read_queues["QMN000ABC1D2E3FG"] = deque([1280, 2048])
                with patch("grobro.ha.commands.Timer"):
                    c._kickoff_next_config_read("QMN000ABC1D2E3FG")
                c.on_config_read.assert_called_once_with("QMN000ABC1D2E3FG", 1280)

    def test_kickoff_skips_if_inflight(self):
        from collections import deque
        with patch("grobro.ha.client.mqtt.Client"):
            with patch("grobro.ha.client.os.listdir", return_value=[]):
                c = Client(MQTTConfig(host="localhost", port=1883))
                c.on_config_read = MagicMock()
                c._config_read_inflight["QMN000ABC1D2E3FG"] = 999
                c._config_read_queues["QMN000ABC1D2E3FG"] = deque([1280])
                c._kickoff_next_config_read("QMN000ABC1D2E3FG")
                c.on_config_read.assert_not_called()

    def test_handle_config_read_response_publishes_to_target_broker(self):
        with patch("grobro.ha.client.mqtt.Client"):
            with patch("grobro.ha.client.os.listdir", return_value=[]):
                c = Client(MQTTConfig(host="localhost", port=1883))
                c._config_read_inflight["QMN000ABC1D2E3FG"] = 1280
                with patch("grobro.ha.commands.Timer"):
                    c.handle_config_read_response("QMN000ABC1D2E3FG", 1280, -55)
                c._client.publish.assert_called_once_with(
                    "homeassistant/config/grobro/QMN000ABC1D2E3FG/1280/get",
                    -55,
                    retain=True,
                )
                assert "QMN000ABC1D2E3FG" not in c._config_read_inflight

    def test_handle_config_read_response_wrong_register(self):
        with patch("grobro.ha.client.mqtt.Client"):
            with patch("grobro.ha.client.os.listdir", return_value=[]):
                c = Client(MQTTConfig(host="localhost", port=1883))
                c._config_read_inflight["QMN000ABC1D2E3FG"] = 1280
                with patch("grobro.ha.commands.Timer"):
                    c.handle_config_read_response("QMN000ABC1D2E3FG", 999, -55)
                assert c._config_read_inflight["QMN000ABC1D2E3FG"] == 1280

    def test_config_read_timeout(self):
        with patch("grobro.ha.client.mqtt.Client"):
            with patch("grobro.ha.client.os.listdir", return_value=[]):
                c = Client(MQTTConfig(host="localhost", port=1883))
                c._config_read_inflight["QMN000ABC1D2E3FG"] = 1280
                c._config_read_timeout("QMN000ABC1D2E3FG", 1280)
                assert "QMN000ABC1D2E3FG" not in c._config_read_inflight

    def test_config_read_timeout_wrong_register(self):
        with patch("grobro.ha.client.mqtt.Client"):
            with patch("grobro.ha.client.os.listdir", return_value=[]):
                c = Client(MQTTConfig(host="localhost", port=1883))
                c._config_read_inflight["QMN000ABC1D2E3FG"] = 1280
                c._config_read_timeout("QMN000ABC1D2E3FG", 999)
                assert c._config_read_inflight["QMN000ABC1D2E3FG"] == 1280


class TestClientNoahOnMessage:
    def test_button_read_all_noah(self, ha_client):
        msg = _msg("homeassistant/button/grobro/0PVP0000TEST0001/read_all/read")
        with patch("grobro.ha.commands.Timer") as mock_timer:
            timer_instance = MagicMock()
            mock_timer.return_value = timer_instance
            ha_client._client.on_message(None, None, msg)
        ha_client.on_command.assert_called()


    def test_publish_input_register_noah(self, ha_client):
        from grobro.model.growatt_registers import HomeAssistantInputRegister
        payload = _load_payload("NoahReadInputRegisters_0-124.bin")
        state = HomeAssistantInputRegister(
            device_id="0PVP0000TEST0001",
            payload=payload,
        )
        ha_client.publish_input_register(state)
        expected_topic = "homeassistant/grobro/0PVP0000TEST0001/state"
        published = None
        for call_args in ha_client._client.publish.call_args_list:
            if call_args[0][0] == expected_topic:
                published = json.loads(call_args[0][1])
                break
        assert published is not None
        assert published.get("out_power") == 356.0
        assert published.get("bat1_temp") == 24.0
        assert published.get("bat_1_soc_pct") == 100
        assert "bat2_temp" not in published
        assert published.get("tot_bat_soc_pct") == 100
        assert published.get("bat_cnt") == 1
        assert published.get("bat_cyclecnt") == 14
        assert published.get("bat_sysstate") == "Idle"


class TestMaxBat:
    def test_publish_input_register_filters_bat_above_max(self, ha_client):
        from grobro.model.growatt_registers import HomeAssistantInputRegister
        real_payload = _load_payload("NoahReadInputRegisters_0-124.bin")
        with patch("grobro.settings.MAX_BAT", 1):
            state = HomeAssistantInputRegister(
                device_id="0PVP0000TEST0001",
                payload=real_payload,
            )
            ha_client.publish_input_register(state)
        published = None
        expected_topic = "homeassistant/grobro/0PVP0000TEST0001/state"
        for entry in ha_client._client.publish.call_args_list:
            if entry.args[0] == expected_topic:
                published = json.loads(entry.args[1])
                break
        assert published is not None
        assert published.get("out_power") is not None
        assert published.get("bat1_temp") == 24.0
        assert published.get("bat_1_soc_pct") == 100
        assert "bat2_temp" not in published
        assert "bat_2_soc_pct" not in published

    def test_discovery_filters_bat_above_max(self):
        with patch("grobro.ha.client.mqtt.Client") as mc:
            with patch("grobro.ha.client.os.listdir", return_value=[]):
                with patch("grobro.settings.MAX_BAT", 1):
                    c = Client(MQTTConfig(host="localhost", port=1883))
                    c._publish_device_discovery("0PVP0000TEST0001")
        discovery_calls = [c for c in mc.return_value.publish.call_args_list
                           if "device" in c[0][0] and "config" in c[0][0] and c[0][1]]
        assert discovery_calls, "No discovery calls found"
        payload = json.loads(discovery_calls[-1][0][1])
        cmps = payload.get("cmps", {})
        cmp_names = [v["name"] for v in cmps.values() if "name" in v]
        assert cmps["grobro_0PVP0000TEST0001_bat2_temp"] == {"platform": "sensor"}
        assert cmps["grobro_0PVP0000TEST0001_bat4_serial"] == {"platform": "sensor"}
        assert any("Bat1" in n for n in cmp_names)
        assert any("Battery 1" in n for n in cmp_names)
        assert not any("Bat2" in n for n in cmp_names)
        assert not any("Bat3" in n for n in cmp_names)
        assert not any("Bat4" in n for n in cmp_names)
        assert not any("Battery 2" in n for n in cmp_names)
        assert any("Battery Count" in n for n in cmp_names)

    def _discovery_cmps(self, client, device_id):
        calls = [c for c in client._client.publish.call_args_list
                 if c.args[0] == f"homeassistant/device/{device_id}/config" and c.args[1]]
        return json.loads(calls[-1].args[1])["cmps"]

    def _publish_noah(self, client, **overrides):
        state = HomeAssistantInputRegister(device_id="0PVP0000TEST0001")
        state.payload.update(_load_payload("NoahReadInputRegisters_0-124.bin"))
        state.payload.update(overrides)
        client.publish_input_register(state)

    def test_unknown_count_assumes_single_battery_without_removal(self, ha_client):
        ha_client.set_config("0PVP0000TEST0001", DeviceConfig(serial_number="0PVP0000TEST0001"))
        cmps = self._discovery_cmps(ha_client, "0PVP0000TEST0001")
        assert "grobro_0PVP0000TEST0001_bat1_temp" in cmps
        assert not any("bat2" in uid or "bat_2" in uid for uid in cmps)

    def test_persisted_max_bat_used_after_restart(self, ha_client, mock_mqtt):
        self._publish_noah(ha_client, bat_cnt=2)
        ha_client.stop()
        _MAX_BAT_CACHE.clear()
        restarted = Client(MQTTConfig(host="localhost", port=1883))
        restarted.set_config("0PVP0000TEST0001", DeviceConfig(serial_number="0PVP0000TEST0001"))
        cmps = self._discovery_cmps(restarted, "0PVP0000TEST0001")
        assert cmps["grobro_0PVP0000TEST0001_bat2_temp"]["name"]
        assert cmps["grobro_0PVP0000TEST0001_bat3_temp"] == {"platform": "sensor"}

    def _last_noah_state(self, client):
        for entry in reversed(client._client.publish.call_args_list):
            if entry.args[0] == "homeassistant/grobro/0PVP0000TEST0001/state":
                return json.loads(entry.args[1])
        return None

    def test_disconnected_battery_keeps_entities_and_values(self, ha_client, monkeypatch):
        monkeypatch.setattr("grobro.settings.KEEP_LAST_VALUES", True)
        self._publish_noah(ha_client, bat_cnt=2, bat_2_soc_pct=55, bat2_temp=21.0)
        self._publish_noah(ha_client, bat_cnt=1)  # bat_2_soc_pct=0, bat2_temp=-273.1
        state = self._last_noah_state(ha_client)
        assert state["bat_2_soc_pct"] == 55
        # Its temperature sensor is absent now and must not show an old value
        assert state["bat2_temp"] is None
        assert _MAX_BAT_CACHE["0PVP0000TEST0001"] == 2
        cmps = self._discovery_cmps(ha_client, "0PVP0000TEST0001")
        assert cmps["grobro_0PVP0000TEST0001_bat2_temp"]["name"]

    def test_disconnected_battery_without_keep_last_values(self, ha_client):
        self._publish_noah(ha_client, bat_cnt=2, bat_2_soc_pct=55, bat2_temp=21.0)
        self._publish_noah(ha_client, bat_cnt=1, bat_2_soc_pct=0)
        state = self._last_noah_state(ha_client)
        # Published as reported by the device, entities are kept
        assert state["bat_2_soc_pct"] == 0
        assert state["bat2_temp"] is None
        assert _MAX_BAT_CACHE["0PVP0000TEST0001"] == 2

    def test_detected_count_removes_extra_battery_entities(self, ha_client):
        self._publish_noah(ha_client)
        cmps = self._discovery_cmps(ha_client, "0PVP0000TEST0001")
        for uid in ("bat2_temp", "bat_3_soc_pct", "bat4_serial"):
            assert cmps[f"grobro_0PVP0000TEST0001_{uid}"] == {"platform": "sensor"}
        assert "grobro_0PVP0000TEST0001_bat2_ser_part_1" not in cmps

    def test_disconnected_battery_keeps_entities(self, ha_client):
        self._publish_noah(ha_client, bat_cnt=2)
        self._publish_noah(ha_client, bat_cnt=1)
        assert _MAX_BAT_CACHE["0PVP0000TEST0001"] == 2
        cmps = self._discovery_cmps(ha_client, "0PVP0000TEST0001")
        assert cmps["grobro_0PVP0000TEST0001_bat2_temp"]["name"]
        assert cmps["grobro_0PVP0000TEST0001_bat3_temp"] == {"platform": "sensor"}

    def test_payload_without_bat_info_keeps_known_count(self, ha_client):
        self._publish_noah(ha_client, bat_cnt=1)
        ha_client.publish_input_register(
            HomeAssistantInputRegister(device_id="0PVP0000TEST0001", payload={"out_power": 5})
        )
        assert _MAX_BAT_CACHE["0PVP0000TEST0001"] == 1

    def test_undetectable_count_keeps_default_4(self, ha_client):
        ha_client.set_config("0HVR0000TEST0001", DeviceConfig(serial_number="0HVR0000TEST0001"))
        cmps = self._discovery_cmps(ha_client, "0HVR0000TEST0001")
        assert cmps["grobro_0HVR0000TEST0001_battery4Soc"]["name"]

    def test_max_bat_default(self):
        from grobro.settings import MAX_BAT
        assert MAX_BAT == "auto"

    def test_detect_bat_count_all_empty(self):
        payload = {"bat1_temp": 24.0}
        assert _detect_bat_count(payload) == 4

    def test_detect_bat_count_bat_cnt_1_empty_serials(self):
        """Tower 2: 1 battery, serial parts empty → bat_cnt wins (was returning 4)."""
        payload = {"bat_cnt": 1, "bat2_ser_part_1": "", "bat3_ser_part_1": "", "bat4_ser_part_1": ""}
        assert _detect_bat_count(payload) == 1

    def test_detect_bat_count_bat_cnt_overrides_serials(self):
        """bat_cnt takes priority even when serial parts have values."""
        payload = {"bat_cnt": 1, "bat2_ser_part_1": "SN002"}
        assert _detect_bat_count(payload) == 1

    def test_detect_bat_count_bat_cnt_2(self):
        """Tower 1: 2 batteries."""
        payload = {"bat_cnt": 2, "bat2_ser_part_1": "SN002"}
        assert _detect_bat_count(payload) == 2

    def test_detect_bat_count_serial_fallback(self):
        """No bat_cnt in payload → detect from serial parts."""
        payload = {"bat2_ser_part_1": "SN002"}
        assert _detect_bat_count(payload) == 2

    def test_detect_bat_count_serial_multi(self):
        payload = {"bat2_ser_part_1": "A", "bat3_ser_part_1": "B"}
        assert _detect_bat_count(payload) == 3

    def test_detect_bat_count_serial_all_four(self):
        payload = {"bat2_ser_part_1": "A", "bat3_ser_part_1": "B", "bat4_ser_part_1": "C"}
        assert _detect_bat_count(payload) == 4

    def test_resolve_max_bat_int(self):
        with patch("grobro.settings.MAX_BAT", 2):
            assert _resolve_max_bat("device1") == 2
            assert _resolve_max_bat("device1", {"bat2_ser_part_1": "X"}) == 2

    def test_resolve_max_bat_auto_caches(self):
        _MAX_BAT_CACHE.clear()
        with patch("grobro.settings.MAX_BAT", "auto"):
            payload = {"bat2_ser_part_1": "X", "bat3_ser_part_1": "Y"}
            assert _resolve_max_bat("device1", payload) == 3
            assert _MAX_BAT_CACHE.get("device1") == 3

    def test_resolve_max_bat_auto_fallback_no_payload(self):
        _MAX_BAT_CACHE.clear()
        with patch("grobro.settings.MAX_BAT", "auto"):
            assert _resolve_max_bat("unknown") == 4

    def test_battery_count_stays_the_same_without_payload(self):
        """A discovery without payload uses the count of the last payload, so the device isn't recreated."""
        with patch("grobro.settings.MAX_BAT", "auto"):
            assert _resolve_max_bat("0PVP0000TEST0003") == 1
            assert _resolve_max_bat("0PVP0000TEST0003", {"bat_cnt": 0}) == 4
            assert _resolve_max_bat("0PVP0000TEST0003") == 4
            assert _resolve_max_bat("0PVP0000TEST0003", {"bat_cnt": 2}) == 2
            assert _resolve_max_bat("0PVP0000TEST0003") == 2

    def test_auto_mode_keeps_all_when_serials_empty(self, ha_client):
        from grobro.model.growatt_registers import HomeAssistantInputRegister
        payload = {"bat1_temp": 24, "bat2_temp": 25, "bat3_temp": 26, "bat4_temp": 27}
        with patch("grobro.settings.MAX_BAT", "auto"):
            state = HomeAssistantInputRegister(device_id="0PVP0000TEST0001", payload=dict(payload))
            ha_client.publish_input_register(state)
        published = None
        for entry in ha_client._client.publish.call_args_list:
            if entry.args[0] == "homeassistant/grobro/0PVP0000TEST0001/state":
                published = json.loads(entry.args[1])
                break
        assert published is not None
        assert published.get("bat1_temp") == 24
        assert published.get("bat2_temp") == 25
        assert published.get("bat3_temp") == 26
        assert published.get("bat4_temp") == 27

    def test_auto_mode_with_bat2_serial_shows_correct_batteries(self, ha_client):
        from grobro.model.growatt_registers import HomeAssistantInputRegister
        payload = {
            "bat1_temp": 24, "bat2_temp": 25, "bat3_temp": 26,
            "bat2_ser_part_1": "SN002",
        }
        with patch("grobro.settings.MAX_BAT", "auto"):
            state = HomeAssistantInputRegister(device_id="0PVP0000TEST0002", payload=dict(payload))
            ha_client.publish_input_register(state)
        published = None
        for entry in ha_client._client.publish.call_args_list:
            if entry.args[0] == "homeassistant/grobro/0PVP0000TEST0002/state":
                published = json.loads(entry.args[1])
                break
        assert published is not None
        assert published.get("bat1_temp") == 24
        assert published.get("bat2_temp") == 25
        assert "bat3_temp" not in published


class TestEdgeCases:
    def test_map_enum_bitfield(self):
        from grobro.ha.state import map_enum_value
        reg = MagicMock()
        reg.growatt.data.data_type = "ENUM"
        reg.growatt.data.enum_options.enum_type = "BITFIELD"
        result = map_enum_value(reg, 5)
        assert result == 5

    def test_publish_unknown_payload_key(self, ha_client):
        from grobro.model.growatt_registers import HomeAssistantInputRegister
        state = HomeAssistantInputRegister(
            device_id="QMN000ABC1D2E3FG",
            payload={"nonexistent_key": 42},
        )
        ha_client.publish_input_register(state)
        ha_client._client.publish.assert_called()

    def test_device_timer_enabled(self):
        with patch("grobro.ha.client.mqtt.Client"):
            with patch("grobro.ha.client.os.listdir", return_value=[]):
                with patch("grobro.settings.DEVICE_TIMEOUT", 5):
                    c = Client(MQTTConfig(host="localhost", port=1883))
                    c._publish_device_discovery = MagicMock()
                    c._publish_availability = MagicMock()
                    from grobro.model.growatt_registers import HomeAssistantInputRegister
                    state = HomeAssistantInputRegister(
                        device_id="QMN000ABC1D2E3FG",
                        payload={"Ppv": 100},
                    )
                    c.publish_input_register(state)
                    assert "QMN000ABC1D2E3FG" in c._device_timers

    def test_on_connect_logs(self, caplog):
        with patch("grobro.ha.client.mqtt.Client"):
            with patch("grobro.ha.client.os.listdir", return_value=[]):
                c = Client(MQTTConfig(host="localhost", port=1883))
                caplog.set_level("DEBUG")
                c._on_connect(None, None, None, 0, None)
                assert "Connected to the Home Assistant broker" in caplog.text

    def test_on_connect_logs_a_refused_login_as_warning(self, caplog):
        with patch("grobro.ha.client.mqtt.Client"):
            with patch("grobro.ha.client.os.listdir", return_value=[]):
                c = Client(MQTTConfig(host="localhost", port=1883))
                caplog.set_level("INFO")
                refused = MagicMock(is_failure=True, __str__=lambda self: "Not authorized")
                c._on_connect(None, None, None, refused, None)
                warning = [r for r in caplog.records if r.levelname == "WARNING"]
                assert [r.getMessage() for r in warning] == ["Connecting to the Home Assistant broker failed: Not authorized"]
                assert "Connected to the" not in caplog.text

    def test_on_connect_subscribes_command_topics(self):
        with patch("grobro.ha.client.mqtt.Client") as mqtt_client:
            with patch("grobro.ha.client.os.listdir", return_value=[]):
                c = Client(MQTTConfig(host="localhost", port=1883))
                mock = mqtt_client.return_value
                mock.subscribe.reset_mock()
                c._on_connect(mock, None, None, 0, None)
                topics = {call.args[0] for call in mock.subscribe.call_args_list}
                assert "homeassistant/number/grobro/+/+/set" in topics
                assert "homeassistant/button/grobro/+/+/read" in topics
                assert "homeassistant/status" in topics
                assert len(topics) == 13

    def test_on_reconnect_resubscribes_command_topics(self):
        # A broker restart drops subscriptions (clean session); they must be
        # restored on every (re)connect, otherwise HA controls stop working.
        with patch("grobro.ha.client.mqtt.Client") as mqtt_client:
            with patch("grobro.ha.client.os.listdir", return_value=[]):
                c = Client(MQTTConfig(host="localhost", port=1883))
                mock = mqtt_client.return_value
                mock.subscribe.reset_mock()
                c._on_connect(mock, None, None, 0, None)
                c._on_connect(mock, None, None, 0, None)
                assert mock.subscribe.call_count == 26

    def test_slot_name_parse_error(self, ha_client):
        msg = _msg("homeassistant/button/grobro/QMN000ABC1D2E3FG/read_all/read")
        with patch("grobro.settings.MAX_SLOTS", 1):
            ha_client._client.on_message(None, None, msg)
        ha_client.on_command.assert_called()

    def test_device_info_fallback_new_device(self):
        with patch("grobro.ha.client.mqtt.Client"):
            with patch("grobro.ha.client.os.listdir", return_value=[]):
                with patch("grobro.model.device_config.DeviceConfig.from_file", return_value=None):
                    c = Client(MQTTConfig(host="localhost", port=1883))
                    info = c._device_info_from_config("NEW_DEVICE_ID")
                    assert info["identifiers"] == ["NEW_DEVICE_ID"]
                    assert info["model"] == "UNKNOWN-series"

    def test_config_read_timeout_clears_state(self, ha_client):
        ha_client._config_read_queues.clear()
        ha_client._config_read_inflight.clear()
        ha_client._config_read_inflight["QMN000ABC1D2E3FG"] = 999
        ha_client._config_read_timeout("QMN000ABC1D2E3FG", 999)
        assert "QMN000ABC1D2E3FG" not in ha_client._config_read_inflight

    def test_discovery_online_entity_with_device_timeout(self):
        with patch("grobro.ha.client.mqtt.Client") as mc:
            with patch("grobro.ha.client.os.listdir", return_value=[]):
                with patch("grobro.settings.DEVICE_TIMEOUT", 10):
                    with patch("grobro.settings.AVAILABILITY_SENSOR", True):
                        c = Client(MQTTConfig(host="localhost", port=1883))
                        c._publish_device_discovery("QMN000ABC1D2E3FG")
        discovery_calls = [c for c in mc.return_value.publish.call_args_list
                           if "device" in c[0][0] and "config" in c[0][0] and c[0][1]]
        assert discovery_calls
        payload = json.loads(discovery_calls[-1][0][1])
        cmps = payload.get("cmps", {})
        cmp_names = [v["name"] for v in cmps.values()]
        assert any("Online" in n for n in cmp_names)


class TestCombinedSerial:
    def test_combined_serial_in_state_payload(self, ha_client):
        from grobro.model.growatt_registers import HomeAssistantInputRegister
        payload = {
            "bat1_temp": 24,
            "bat2_ser_part_1": "SN02",
            "bat2_ser_part_2": "ABCD",
            "bat2_ser_part_3": "EFGH",
            "bat2_ser_part_4": "IJKL",
            "bat3_ser_part_1": "SN03",
            "bat4_ser_part_1": "SN04",
            "bat4_ser_part_2": "BAT4",
        }
        state = HomeAssistantInputRegister(device_id="0PVP0000TEST0001", payload=dict(payload))
        ha_client.publish_input_register(state)
        published = None
        for entry in ha_client._client.publish.call_args_list:
            if entry.args[0] == "homeassistant/grobro/0PVP0000TEST0001/state":
                published = json.loads(entry.args[1])
                break
        assert published is not None
        assert published.get("bat1_temp") == 24
        assert published.get("bat2_serial") == "SN02ABCDEFGHIJKL"
        assert published.get("bat3_serial") == "SN03"
        assert published.get("bat4_serial") == "SN04BAT4"
        assert "bat2_ser_part_1" not in published
        assert "bat2_ser_part_2" not in published
        assert "bat2_ser_part_3" not in published
        assert "bat2_ser_part_4" not in published

    def test_combined_serial_respects_max_bat(self, ha_client):
        from grobro.model.growatt_registers import HomeAssistantInputRegister
        payload = {
            "bat1_temp": 24,
            "bat2_ser_part_1": "SN002",
            "bat2_ser_part_2": "ABCD",
            "bat3_ser_part_1": "SN003",
        }
        with patch("grobro.settings.MAX_BAT", 1):
            state = HomeAssistantInputRegister(device_id="0PVP0000TEST0001", payload=dict(payload))
            ha_client.publish_input_register(state)
        published = None
        for entry in ha_client._client.publish.call_args_list:
            if entry.args[0] == "homeassistant/grobro/0PVP0000TEST0001/state":
                published = json.loads(entry.args[1])
                break
        assert published is not None
        assert "bat2_serial" not in published
        assert "bat3_serial" not in published

    def test_discovery_excludes_ser_part_includes_combined(self):
        with patch("grobro.ha.client.mqtt.Client") as mc:
            with patch("grobro.ha.client.os.listdir", return_value=[]):
                with patch("grobro.settings.MAX_BAT", 4):
                    c = Client(MQTTConfig(host="localhost", port=1883))
                    c._publish_device_discovery("0PVP0000TEST0001")
        discovery_calls = [c for c in mc.return_value.publish.call_args_list
                           if "device" in c[0][0] and "config" in c[0][0] and c[1]]
        assert discovery_calls
        payload = json.loads(discovery_calls[-1][0][1])
        cmps = payload.get("cmps", {})
        cmp_names = [v["name"] for v in cmps.values()]
        # No ser_part entities
        assert not any("Ser Part" in n for n in cmp_names)
        assert not any("ser_part" in n for n in cmp_names)
        # Combined serial entities present
        assert any("Bat2 Serial" in n for n in cmp_names)
        assert any("Bat3 Serial" in n for n in cmp_names)
        assert any("Bat4 Serial" in n for n in cmp_names)


class TestKeepBatteryPosition:
    DEVICE = "0PVP0000TEST0001"
    TOPIC = f"homeassistant/grobro/{DEVICE}/state"

    def setup_method(self):
        _BAT_SLOTS.clear()
        _LAST_BAT_MOVES.clear()
        _LAST_BAT_LAYOUT.clear()

    def _publish(self, client, payload):
        client.publish_input_register(HomeAssistantInputRegister(device_id=self.DEVICE, payload=payload))
        return json.loads(next(c.args[1] for c in reversed(client._client.publish.call_args_list) if c.args[0] == self.TOPIC))

    def test_noah_pack_keeps_its_slot(self, ha_client):
        with patch("grobro.settings.KEEP_BATTERY_POSITION", True):
            state = self._publish(ha_client, {"bat2_ser_part_1": "SN002", "bat_2_soc_pct": 10, "bat3_ser_part_1": "SN003", "bat_3_soc_pct": 20})
            assert (state["bat2_serial"], state["bat_2_soc_pct"], state["bat_3_soc_pct"]) == ("SN002", 10, 20)
            # SN002 dropped out, the NOAH reports SN003 as battery 2. The first frame after a change is held back.
            moved = {"bat2_ser_part_1": "SN003", "bat_2_soc_pct": 20, "bat3_ser_part_1": "", "bat_3_soc_pct": 0}
            state = self._publish(ha_client, moved)
            assert (state["bat2_serial"], state["bat_2_soc_pct"], state["bat_3_soc_pct"]) == ("SN002", 10, 20)
            state = self._publish(ha_client, moved)
            assert state["bat3_serial"] == "SN003"
            assert state["bat_3_soc_pct"] == 20
            # The empty slot becomes unknown instead of keeping its last value
            assert state["bat_2_soc_pct"] is None
            assert state["bat2_serial"] is None

    def test_positions_stay_as_reported_without_the_option(self, ha_client):
        state = self._publish(ha_client, {"bat2_ser_part_1": "SN003", "bat_2_soc_pct": 20})
        assert state["bat_2_soc_pct"] == 20
        assert not _BAT_SLOTS


def test_nexa_packs_keep_their_slots_257(ha_client):
    """The swap from #257 (serials anonymized): pack B drops out and comes back before pack A."""
    device = "0HVR000TEST0257"
    topic = f"homeassistant/grobro/{device}/state"
    _BAT_SLOTS.clear()
    _LAST_BAT_MOVES.clear()
    _LAST_BAT_LAYOUT.clear()

    def publish(packs, count=None):
        payload = {"batteryPackageQuantity": len([p for p in packs if p[0]]) if count is None else count}
        for n, (serial, soc) in enumerate(packs, start=1):
            payload[f"battery{n}Serial"] = serial
            payload[f"battery{n}Soc"] = soc
        ha_client.publish_input_register(HomeAssistantInputRegister(device_id=device, payload=payload))
        state = json.loads(next(c.args[1] for c in reversed(ha_client._client.publish.call_args_list) if c.args[0] == topic))
        return {n: (state.get(f"battery{n}Serial"), state.get(f"battery{n}Soc")) for n in range(1, 4)}

    with patch("grobro.settings.KEEP_BATTERY_POSITION", True):
        nexa, a, b = ("0HVR000TEST0257", 42), ("0PVP000PACKA001", 17), ("0PVP000PACKB002", 48)
        assert publish([nexa, a, b]) == {1: nexa, 2: a, 3: b}
        # Pack A switched off: the NEXA moves B up and leaves block 3 empty. It moves the data one
        # frame before the serial, these frames keep the last values.
        assert publish([nexa, (a[0], b[1]), ("", 0)], count=2) == {1: nexa, 2: a, 3: b}
        assert publish([nexa, b, ("", 0)]) == {1: nexa, 2: a, 3: b}
        assert publish([nexa, b, ("", 0)]) == {1: nexa, 2: (None, None), 3: b}
        # Pack A back, now registered after B
        assert publish([nexa, b, a]) == {1: nexa, 2: (None, None), 3: b}
        assert publish([nexa, b, a]) == {1: nexa, 2: a, 3: b}

class TestStatusSummary:
    @pytest.mark.parametrize(
        "payload, expected",
        [
            ({"Inverter_Status": "NormalStatus", "Derating_Mode": "No derating", "Fault_code": 0}, "Normal"),
            ({"Inverter_Status": "NormalStatus", "Derating_Mode": "Over-frequency"}, "Normal – Over-frequency"),
            ({"Inverter_Status": "Fault", "Fault_code": 117}, "Fault – Code 117"),
            ({"Inverter_Status": "unknown"}, None),
            ({"Ppv": 100}, None),
        ],
    )
    def test_status_summary(self, payload, expected):
        from grobro.ha.state import _status_summary
        assert _status_summary(payload) == expected

    def test_status_summary_is_published_and_discovered(self, ha_client):
        from grobro.model.growatt_registers import HomeAssistantInputRegister
        device_id = "ZGQ0000TEST0001"
        ha_client.publish_input_register(HomeAssistantInputRegister(
            device_id=device_id, payload={"Inverter_Status": "NormalStatus", "Derating_Mode": "Grid voltage high"},
        ))
        published = {call.args[0]: call.args[1] for call in ha_client._client.publish.call_args_list}
        state = json.loads(published[f"homeassistant/grobro/{device_id}/state"])
        discovery = json.loads(published[f"homeassistant/device/{device_id}/config"])
        assert state["Status_Summary"] == "Normal – Grid voltage high"
        assert f"grobro_{device_id}_Status_Summary" in discovery["cmps"]


class TestFaultAndWarningTexts:
    def test_sph_fault_text(self):
        from grobro.ha.state import _status_summary
        from grobro.model.growatt_registers import KNOWN_SPH_REGISTERS
        payload = {"Inverter_Status": "Fault", "Fault_code": 26}
        assert _status_summary(payload, KNOWN_SPH_REGISTERS) == "Fault – PV isolation low (26)"
        payload = {"Inverter_Status": "Fault", "Fault_code": 5}
        assert _status_summary(payload, KNOWN_SPH_REGISTERS) == "Fault – Error 104 (5)"

    def test_sph_status_combines_frames(self, ha_client, monkeypatch):
        """SPH sends the status (1000-1124) and the fault code (0-124) in different frames."""
        from grobro.model import growatt_registers as regs
        from grobro.model.growatt_registers import HomeAssistantInputRegister
        device_id = "XYZ0000TEST0002"
        monkeypatch.setitem(regs.DETECTED_DEVICES, device_id, ("SPH", regs.KNOWN_SPH_REGISTERS))

        def summary(payload):
            ha_client.publish_input_register(HomeAssistantInputRegister(device_id=device_id, payload=payload))
            published = {c.args[0]: c.args[1] for c in ha_client._client.publish.call_args_list}
            return json.loads(published[f"homeassistant/grobro/{device_id}/state"]).get("Status_Summary")

        assert summary({"Fault_code": 26, "Derating_Mode": 0}) is None
        assert summary({"Inverter_Status": 3}) == "Fault – PV isolation low (26)"
        assert summary({"Fault_code": 0, "Derating_Mode": 0}) == "Fault"

    def test_spf_fault_and_warning_texts(self):
        from grobro.ha.state import _status_summary
        from grobro.model.growatt_registers import KNOWN_SPF_REGISTERS
        payload = {"System_Status": "Fault", "Fault_code": 7}
        assert _status_summary(payload, KNOWN_SPF_REGISTERS) == "Fault – Overload (7)"
        # Warning bits 41 (bit 0, bit 13) and 42 (bit 4)
        payload = {"System_Status": "Standby", "Fault_code": 0, "Warning_code": 0x2001, "Fault_value": 0x0010}
        assert _status_summary(payload, KNOWN_SPF_REGISTERS) == "Standby – Fan lock, Battery disconnected, Host lost"

    def test_unknown_codes_and_families_show_the_raw_code(self):
        from grobro.ha.state import _status_summary
        from grobro.model.growatt_registers import KNOWN_SPF_REGISTERS, KNOWN_XH2_REGISTERS
        assert _status_summary({"System_Status": "Fault", "Fault_code": 99}, KNOWN_SPF_REGISTERS) == "Fault – Code 99"
        assert _status_summary({"Inverter_Status": "Fault", "Fault_code": 26}, KNOWN_XH2_REGISTERS) == "Fault – Code 26"

    def test_spf_gets_a_status_sensor(self, ha_client):
        from grobro.model.growatt_registers import HomeAssistantInputRegister
        device_id = "HAQ0000TEST0001"
        ha_client.publish_input_register(HomeAssistantInputRegister(
            device_id=device_id, payload={"System_Status": 3, "Fault_code": 4},
        ))
        published = {call.args[0]: call.args[1] for call in ha_client._client.publish.call_args_list}
        state = json.loads(published[f"homeassistant/grobro/{device_id}/state"])
        discovery = json.loads(published[f"homeassistant/device/{device_id}/config"])
        assert state["Status_Summary"] == "Fault – Battery voltage low (4)"
        assert f"grobro_{device_id}_Status_Summary" in discovery["cmps"]


class TestDeviceModelAndInverterSerial:
    def _device(self, ha_client, device_id):
        from grobro.model.growatt_registers import HomeAssistantInputRegister
        ha_client.publish_input_register(HomeAssistantInputRegister(device_id=device_id, payload={"Ppv": 100}))
        published = {call.args[0]: call.args[1] for call in ha_client._client.publish.call_args_list}
        return json.loads(published[f"homeassistant/device/{device_id}/config"])["dev"]

    def test_detected_inverter_shows_exact_family_and_inverter_serial(self, ha_client):
        from grobro.model.growatt_registers import (
            DETECTED_DEVICES,
            INVERTER_SERIALS,
            detect_device_by_inverter_serial,
            remember_inverter_serial,
        )
        device_id = "VWQ0000TEST0001"
        try:
            detect_device_by_inverter_serial(device_id, "XHL1234567")
            remember_inverter_serial(device_id, "XHL1234567\x00\x00")
            dev = self._device(ha_client, device_id)
            assert dev["model"] == "MOD TL3-XH"
            assert dev["serial_number"] == "XHL1234567"
        finally:
            DETECTED_DEVICES.pop(device_id, None)
            INVERTER_SERIALS.pop(device_id, None)

    def test_own_devices_keep_their_serial(self, ha_client):
        from grobro.model.growatt_registers import INVERTER_SERIALS, remember_inverter_serial
        device_id = "QMN000ABC1D2E3FG"
        try:
            remember_inverter_serial(device_id, "OTHER12345")
            dev = self._device(ha_client, device_id)
            assert dev["serial_number"] == device_id
            assert dev["model"].startswith("NEO-series")
        finally:
            INVERTER_SERIALS.pop(device_id, None)

    def test_remember_inverter_serial_ignores_garbage(self):
        from grobro.model.growatt_registers import INVERTER_SERIALS, remember_inverter_serial
        remember_inverter_serial("VWQ0000TEST0002", "")
        remember_inverter_serial("VWQ0000TEST0002", "VWQ0000TEST0002")
        remember_inverter_serial("VWQ0000TEST0002", "\x01\x02junk")
        assert "VWQ0000TEST0002" not in INVERTER_SERIALS


class TestAutoTimeSync:
    def test_sync_time_of_all_devices(self, ha_client):
        ha_client._discovery_cache.clear()
        ha_client._discovery_cache.extend(["QMN000ABC1D2E3FG", "UNKNOWN0001"])
        ha_client.sync_time_of_all_devices()
        ha_client.on_config_command.assert_called_once()
        device_id, register_no, value = ha_client.on_config_command.call_args.args
        assert (device_id, register_no) == ("QMN000ABC1D2E3FG", 31)
        assert len(value) == 19
        ha_client._discovery_cache.clear()

    def test_time_sync_is_scheduled_only_when_enabled(self, mock_mqtt):
        with patch("grobro.ha.client.os.listdir", return_value=[]), patch("grobro.ha.commands.Timer") as timer:
            with patch("grobro.settings.AUTO_TIME_SYNC", False):
                Client(MQTTConfig(host="localhost", port=1883))
            timer.assert_not_called()
            with patch("grobro.settings.AUTO_TIME_SYNC", True):
                Client(MQTTConfig(host="localhost", port=1883))
            delay = timer.call_args.args[0]
            assert 0 < delay <= 12 * 3600
            timer.return_value.start.assert_called_once()
class TestValueCache:
    DEVICE = "0PVP0000TEST0001"
    TOPIC = f"homeassistant/grobro/{DEVICE}/state"

    @pytest.fixture(autouse=True)
    def _keep_last_values(self, monkeypatch):
        monkeypatch.setattr("grobro.settings.KEEP_LAST_VALUES", True)

    def _last_state(self, client):
        for entry in reversed(client._client.publish.call_args_list):
            if entry.args[0] == self.TOPIC:
                return json.loads(entry.args[1]), entry.kwargs.get("retain")
        return None, None

    def _publish(self, client, payload):
        # Filled after construction like grobro.Client does, which lets None
        # values (registers outside the received blocks) through.
        state = HomeAssistantInputRegister(device_id=self.DEVICE)
        state.payload.update(payload)
        client.publish_input_register(state)

    def test_missing_key_backfilled_from_cache(self, ha_client):
        self._publish(ha_client, {"out_power": 120, "tot_bat_soc_pct": 80})
        self._publish(ha_client, {"out_power": 130})
        state, _ = self._last_state(ha_client)
        assert state["out_power"] == 130
        assert state["tot_bat_soc_pct"] == 80

    def test_energy_counters_not_backfilled(self, ha_client):
        self._publish(ha_client, {"out_power": 120, "pv_eng_today": 5.5})
        self._publish(ha_client, {"out_power": 130})
        state, _ = self._last_state(ha_client)
        assert "pv_eng_today" not in state

    def test_cache_persisted_and_reloaded(self, ha_client, mock_mqtt, _tmp_config_dir):
        self._publish(ha_client, {"tot_bat_soc_pct": 80})
        cache_file = _tmp_config_dir / f"state_cache_{self.DEVICE}.json"
        assert json.loads(cache_file.read_text())["values"]["tot_bat_soc_pct"] == 80

        restarted = Client(MQTTConfig(host="localhost", port=1883))
        assert restarted._value_cache[self.DEVICE]["tot_bat_soc_pct"] == 80

    def test_on_connect_republishes_cache_honoring_retain_flag(self, ha_client):
        self._publish(ha_client, {"out_power": 120, "tot_bat_soc_pct": 80})
        ha_client._client.publish.reset_mock()
        for retained in (False, True):
            with patch("grobro.settings.PUBLISH_SENSORS_RETAINED", retained):
                ha_client._on_connect(None, None, None, 0, None)
            state, retain = self._last_state(ha_client)
            # Live readings are outdated after a reconnect and left out
            assert state == {"tot_bat_soc_pct": 80}
            assert retain is retained

    def test_live_value_held_briefly_then_zeroed(self, ha_client):
        self._publish(ha_client, {"out_power": 120, "tot_bat_soc_pct": 80})
        for _ in range(OFFLINE_MISS_THRESHOLD - 1):
            self._publish(ha_client, {})
            state, _ = self._last_state(ha_client)
            assert state["out_power"] == 120
        for _ in range(3):
            self._publish(ha_client, {})
            state, _ = self._last_state(ha_client)
            assert state["out_power"] == 0
            assert state["tot_bat_soc_pct"] == 80

    def test_none_value_treated_as_missing(self, ha_client):
        self._publish(ha_client, {"out_power": 120, "tot_bat_soc_pct": 80})
        for _ in range(OFFLINE_MISS_THRESHOLD):
            self._publish(ha_client, {"out_power": None, "tot_bat_soc_pct": None})
        state, _ = self._last_state(ha_client)
        assert state["out_power"] == 0
        assert state["tot_bat_soc_pct"] == 80

    def test_value_recovers_after_offline(self, ha_client):
        self._publish(ha_client, {"out_power": 120})
        for _ in range(OFFLINE_MISS_THRESHOLD):
            self._publish(ha_client, {})
        self._publish(ha_client, {"out_power": 90})
        state, _ = self._last_state(ha_client)
        assert state["out_power"] == 90

    def test_reload_drops_live_values(self, ha_client, mock_mqtt):
        """Restoring live readings (even as 0) would create dips in the history."""
        self._publish(ha_client, {"out_power": 120, "tot_bat_soc_pct": 80})
        ha_client.stop()
        restarted = Client(MQTTConfig(host="localhost", port=1883))
        assert restarted._value_cache[self.DEVICE] == {"tot_bat_soc_pct": 80}
        restarted._client.publish.reset_mock()
        restarted._on_connect(None, None, None, 0, None)
        state, _ = self._last_state(restarted)
        assert state == {"tot_bat_soc_pct": 80}

    def test_absent_temperature_not_filled_in(self, ha_client):
        self._publish(ha_client, {"bat1_temp": 21.0, "tot_bat_soc_pct": 80})
        self._publish(ha_client, {"bat1_temp": -273.1})
        state, _ = self._last_state(ha_client)
        assert state["bat1_temp"] is None
        assert state["tot_bat_soc_pct"] == 80
        assert "bat1_temp" not in ha_client._value_cache[self.DEVICE]
        # Brief gaps of a present sensor are still filled in
        self._publish(ha_client, {"bat1_temp": 22.0})
        self._publish(ha_client, {})
        state, _ = self._last_state(ha_client)
        assert state["bat1_temp"] == 22.0

    def test_device_timeout_publishes_zeroed_live_values(self, ha_client):
        self._publish(ha_client, {"out_power": 120, "tot_bat_soc_pct": 80})
        ha_client._publish_offline_values(self.DEVICE)
        state, _ = self._last_state(ha_client)
        assert state == {"out_power": 0, "tot_bat_soc_pct": 80}
        # A later Home Assistant restart must not bring back the live values
        assert json.loads(ha_client._last_states[self.TOPIC]) == {"out_power": 0, "tot_bat_soc_pct": 80}

    def test_cache_writes_throttled_and_flushed_on_stop(self, ha_client, _tmp_config_dir):
        cache_file = _tmp_config_dir / f"state_cache_{self.DEVICE}.json"
        self._publish(ha_client, {"tot_bat_soc_pct": 80})
        self._publish(ha_client, {"tot_bat_soc_pct": 81})
        assert json.loads(cache_file.read_text())["values"]["tot_bat_soc_pct"] == 80
        ha_client.stop()
        assert json.loads(cache_file.read_text())["values"]["tot_bat_soc_pct"] == 81
        assert not list(_tmp_config_dir.glob("*.tmp"))

    def test_offline_behavior_classification(self):
        known = get_known_registers(self.DEVICE)
        assert _offline_behavior(known, "out_power") == "zero"
        assert _offline_behavior(known, "tot_bat_soc_pct") == "hold"
        assert _offline_behavior(known, "pv_eng_today") is None
        assert _offline_behavior(known, "bat2_serial") == "hold"
        assert _offline_behavior(None, "out_power") == "hold"

    @pytest.mark.parametrize("family", ["NOAH", "NEXA", "NEO", "SPF", "XH2", "MOD", "SPH"])
    def test_battery_state_held_and_live_percentages_zeroed(self, family):
        """SoC and battery/cell voltages are battery state and must not drop to 0
        while the device is silent (e.g. after stopping at the discharge limit);
        load/output percentages and fan speeds are live readings."""
        from grobro.model import growatt_registers
        known = getattr(growatt_registers, f"KNOWN_{family}_REGISTERS")
        for name, reg in known.input_registers.items():
            ha = reg.homeassistant
            label = f"{name} {ha.name}".lower()
            behavior = _offline_behavior(known, name)
            if ha.device_class == "battery" or (ha.device_class == "voltage" and any(w in label for w in ("bat", "bms", "cell"))):
                assert behavior == "hold", name
            if any(w in label for w in ("load", "fan speed", "output power")) and ha.unit_of_measurement == "%":
                assert behavior == "zero", name

    def test_offline_behavior_register_override(self):
        known = get_known_registers(self.DEVICE)
        reg = known.input_registers["out_power"]
        with patch.object(reg.homeassistant, "offline", "hold"):
            assert _offline_behavior(known, "out_power") == "hold"

    def test_missing_config_dir_does_not_crash(self, mock_mqtt, monkeypatch, tmp_path):
        blocker = tmp_path / "not_a_dir"
        blocker.write_text("")
        monkeypatch.setattr("grobro.settings.CONFIG_DIR", str(blocker / "config"))
        c = Client(MQTTConfig(host="localhost", port=1883))
        c.set_config(self.DEVICE, DeviceConfig(serial_number=self.DEVICE))
        c.publish_input_register(HomeAssistantInputRegister(device_id=self.DEVICE, payload={"out_power": 1}))
        assert self.DEVICE in c._config_cache


class TestKeepLastValuesDisabled:
    DEVICE = "0PVP0000TEST0001"
    TOPIC = f"homeassistant/grobro/{DEVICE}/state"

    def _publish(self, client, payload):
        state = HomeAssistantInputRegister(device_id=self.DEVICE)
        state.payload.update(payload)
        client.publish_input_register(state)

    def _last_state(self, client):
        for entry in reversed(client._client.publish.call_args_list):
            if entry.args[0] == self.TOPIC:
                return json.loads(entry.args[1])
        return None

    def test_default_is_disabled(self):
        from grobro.settings import KEEP_LAST_VALUES
        assert KEEP_LAST_VALUES is False

    def test_missing_values_not_filled_in(self, ha_client):
        self._publish(ha_client, {"out_power": 120, "tot_bat_soc_pct": 80})
        self._publish(ha_client, {"out_power": 130})
        assert self._last_state(ha_client) == {"out_power": 130}
        assert not ha_client._value_cache.get(self.DEVICE)

    def test_nothing_restored_or_republished(self, ha_client, mock_mqtt, _tmp_config_dir):
        self._publish(ha_client, {"bat_cnt": 2, "tot_bat_soc_pct": 80})
        ha_client.stop()
        data = json.loads((_tmp_config_dir / f"state_cache_{self.DEVICE}.json").read_text())
        assert data == {"values": {}, "max_bat": 2}
        _MAX_BAT_CACHE.clear()
        restarted = Client(MQTTConfig(host="localhost", port=1883))
        # The battery count is still restored, values are not
        assert _MAX_BAT_CACHE[self.DEVICE] == 2
        assert not restarted._value_cache
        restarted._client.publish.reset_mock()
        restarted._on_connect(None, None, None, 0, None)
        assert self._last_state(restarted) is None

    def test_device_timeout_publishes_nothing(self, ha_client):
        self._publish(ha_client, {"out_power": 120})
        ha_client._client.publish.reset_mock()
        ha_client._publish_offline_values(self.DEVICE)
        assert self._last_state(ha_client) is None


class TestFaultEvents:
    def _events(self, ha_client, device_id, payloads, monkeypatch, family=None):
        from grobro.model import growatt_registers as regs
        from grobro.model.growatt_registers import HomeAssistantInputRegister
        if family:
            monkeypatch.setitem(regs.DETECTED_DEVICES, device_id, family)
        events = []
        for payload in payloads:
            ha_client._client.publish.reset_mock()
            ha_client.publish_input_register(HomeAssistantInputRegister(device_id=device_id, payload=payload))
            events += [json.loads(c.args[1]) for c in ha_client._client.publish.call_args_list if c.args[0] == f"homeassistant/grobro/{device_id}/event"]
        return events

    def test_fault_warning_and_cleared(self, ha_client, monkeypatch):
        from grobro.model import growatt_registers as regs
        events = self._events(ha_client, "HAQ0000TEST0009", [
            {"System_Status": 0, "Fault_code": 0},
            {"Fault_code": 7},
            {"Fault_code": 7},
            {"Fault_code": 0, "Warning_code": 1},
            {"Fault_code": 0, "Warning_code": 0, "Fault_value": 0},
        ], monkeypatch, ("SPF", regs.KNOWN_SPF_REGISTERS))
        assert [e["event_type"] for e in events] == ["fault", "warning", "cleared"]
        assert events[0] == {"event_type": "fault", "code": 7, "text": "Overload (7)"}

    def test_event_entity_is_discovered(self, ha_client):
        device_id = "HAQ0000TEST0010"
        ha_client._publish_device_discovery(device_id)
        payload = next(json.loads(c.args[1]) for c in ha_client._client.publish.call_args_list if c.args[0] == f"homeassistant/device/{device_id}/config")
        event = payload["cmps"][f"grobro_{device_id}_fault_event"]
        assert event["platform"] == "event"
        assert event["event_types"] == ["fault", "warning", "cleared"]

    def test_devices_without_fault_codes_get_no_events(self, ha_client, monkeypatch):
        assert self._events(ha_client, "0PVP0000TEST0011", [{"tot_bat_soc_pct": 50}], monkeypatch) == []


def test_stacked_noah_pv_power():
    """NEXA register 7 includes stacked NOAHs, values from the test in #243."""
    from grobro.ha.state import stacked_pv_power
    payload = {"ppv": 248, "batteryPackageQuantity": 3, "pv4Voltage": 38.17, "pv4Current": 0.77}
    payload.update({f"pv{n}{q}": 0 for n in range(1, 4) for q in ("Voltage", "Current")})
    assert stacked_pv_power(payload) == 218.6
    assert stacked_pv_power({**payload, "batteryPackageQuantity": 1}) == 0.0
    assert stacked_pv_power({**payload, "ppv": 20}) == 0.0
    assert stacked_pv_power({"batteryPackageQuantity": 3}) is None
    assert stacked_pv_power({k: v for k, v in payload.items() if k != "pv2Current"}) is None


def test_nexa_pack_serial_registers():
    from grobro.model.growatt_registers import KNOWN_NEXA_REGISTERS
    regs = KNOWN_NEXA_REGISTERS.input_registers
    assert [regs[f"battery{n}Serial"].growatt.position.register_no for n in range(1, 5)] == [21, 33, 45, 57]
    raw = b"0PVP000PACKA001\x00"
    assert regs["battery2Serial"].growatt.data.parse(raw) == "0PVP000PACKA001"

class TestTimeSyncOnWake:
    DEVICE = "QMN000ABC1D2E3FG"

    def _publish(self, client):
        client.publish_input_register(HomeAssistantInputRegister(device_id=self.DEVICE, payload={"Ppv": 10}))

    def _syncs(self, client):
        return [c for c in client.on_config_command.call_args_list if c.args[:2] == (self.DEVICE, 31)]

    def test_syncs_on_first_message_and_after_a_pause(self, ha_client, monkeypatch):
        monkeypatch.setattr("grobro.settings.AUTO_TIME_SYNC", True)
        clock = [1000.0]
        monkeypatch.setattr("grobro.ha.commands.time.monotonic", lambda: clock[0])
        ha_client._last_message_at.clear()
        ha_client.on_config_command.reset_mock()
        self._publish(ha_client)
        assert len(self._syncs(ha_client)) == 1
        clock[0] += 300
        self._publish(ha_client)
        assert len(self._syncs(ha_client)) == 1
        clock[0] += 15 * 60
        self._publish(ha_client)
        assert len(self._syncs(ha_client)) == 2

    def test_off_without_auto_time_sync(self, ha_client, monkeypatch):
        monkeypatch.setattr("grobro.settings.AUTO_TIME_SYNC", False)
        ha_client._last_message_at.clear()
        ha_client.on_config_command.reset_mock()
        self._publish(ha_client)
        assert self._syncs(ha_client) == []


def test_config_message_fills_datalogger_settings(ha_client):
    from grobro.model.device_config import DeviceConfig
    ha_client._client.publish.reset_mock()
    config = DeviceConfig(serial_number="QMN000ABC1D2E3FG", data_interval="5", remote_url="mqtt.example.com", password="secret")
    ha_client.set_config("QMN000ABC1D2E3FG", config)
    published = {c.args[0]: c.args[1] for c in ha_client._client.publish.call_args_list}
    assert published["homeassistant/config/grobro/QMN000ABC1D2E3FG/4/get"] == "5"
    assert published["homeassistant/config/grobro/QMN000ABC1D2E3FG/19/get"] == "mqtt.example.com"
    assert "secret" not in published.values()


def test_battery_slots_survive_a_restart(mock_mqtt, _tmp_config_dir):
    from grobro.ha.state import _BAT_SLOTS
    _BAT_SLOTS.clear()
    _BAT_SLOTS["0HVR000TEST0257"] = {"0PVP000PACKA001": 2, "0PVP000PACKB002": 3}
    with patch("grobro.ha.client.os.listdir", return_value=[]):
        client = Client(MQTTConfig(host="localhost", port=1883))
    client._save_value_cache("0HVR000TEST0257")
    _BAT_SLOTS.clear()
    client._load_value_cache(["state_cache_0HVR000TEST0257.json"])
    assert _BAT_SLOTS["0HVR000TEST0257"] == {"0PVP000PACKA001": 2, "0PVP000PACKB002": 3}
    _BAT_SLOTS.clear()

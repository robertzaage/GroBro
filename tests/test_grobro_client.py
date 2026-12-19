import os
import struct
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from paho.mqtt.client import MQTTMessage

import grobro.grobro.client as grobro_client
from grobro.grobro.builder import scramble
from grobro.grobro.client import Client, dump_message_binary, get_property
from grobro.model.modbus_message import GrowattModbusMessage
from grobro.model.mqtt_config import MQTTConfig

DATA_DIR = __file__[: __file__.rfind("/")] + "/model/data"


@pytest.fixture
def mock_mqtt():
    with patch("grobro.grobro.client.mqtt.Client") as mock_cls:
        instance = MagicMock()
        instance.publish.return_value = (0, MagicMock())
        mock_cls.return_value = instance
        yield instance


@pytest.fixture
def client(mock_mqtt):
    cfg = MQTTConfig(host="localhost", port=1883)
    forward = MQTTConfig(host="forward.com", port=7006)
    c = Client(cfg, forward)
    c.on_config = MagicMock()
    c.on_input_register = MagicMock()
    c.on_holding_register_input = MagicMock()
    c.on_config_read_response = MagicMock()
    return c


def _msg(topic: str, payload: bytes, properties=None):
    m = MagicMock(spec=MQTTMessage)
    m.topic = topic
    m.payload = payload
    m.qos = 0
    m.retain = False
    m.properties.json.return_value = {"UserProperty": properties or []}
    return m


class TestModule:
    def test_get_property_found(self):
        msg = _msg("c/foo", b"")
        result = get_property(msg, "forwarded-for")
        assert result is None  # no UserProperty

    def test_get_property_missing(self):
        msg = _msg("c/foo", b"", [("other", "val")])
        result = get_property(msg, "forwarded-for")
        assert result is None

    def test_dump_message_binary(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch("grobro.settings.DUMP_DIR", tmp):
                dump_message_binary("s/33/test", b"hello")
                files = os.listdir(tmp + "/s/33/test")
                assert len(files) == 1
                assert (Path(tmp) / "s/33/test" / files[0]).read_bytes() == b"hello"

    def test_dump_message_binary_error(self):
        with patch("grobro.grobro.client.os.makedirs", side_effect=OSError("denied")):
            dump_message_binary("s/33/test", b"data")
            # should not raise

    def test_dump_message_binary_write_error(self):
        with patch("builtins.open", side_effect=OSError("denied")):
            dump_message_binary("s/33/test", b"data")
            # should not raise

    def test_growatt_cloud_disabled_by_default(self):
        from grobro import settings
        assert settings.GROWATT_CLOUD_ENABLED is False


class TestClientLifecycle:
    def test_init_plain(self):
        cfg = MQTTConfig(host="h", port=1883)
        with patch("grobro.grobro.client.mqtt.Client") as mc:
            instance = MagicMock()
            mc.return_value = instance
            c = Client(cfg, cfg)
            assert c._client is instance
            instance.connect.assert_called_once_with("h", 1883, 60)

    def test_init_with_auth_tls(self):
        cfg = MQTTConfig(host="h", port=8883, username="u", password="p", use_tls=True)
        with patch("grobro.grobro.client.mqtt.Client") as mc:
            instance = MagicMock()
            mc.return_value = instance
            Client(cfg, cfg)
            instance.username_pw_set.assert_called_once_with("u", "p")
            instance.tls_set.assert_called_once()
            instance.tls_insecure_set.assert_called_once_with(True)

    def test_start_stop(self, client):
        client.start()
        client._client.loop_start.assert_called_once()
        client.stop()
        client._client.loop_stop.assert_called_once()
        client._client.disconnect.assert_called_once()

    def test_stop_with_forward_clients(self, client):
        fc = MagicMock()
        client._forward_clients["fw1"] = fc
        client.stop()
        fc.loop_stop.assert_called_once()
        fc.disconnect.assert_called_once()

    def test_on_connect(self, client):
        client._client.on_connect(None, None, None, 0, None)
        client._client.subscribe.assert_called_once_with("c/#")

    def test_on_connect_logs_a_refused_login_as_warning(self, client, caplog):
        caplog.set_level("INFO")
        refused = MagicMock(is_failure=True, __str__=lambda self: "Not authorized")
        client._client.on_connect(None, None, None, refused, None)
        assert [r.getMessage() for r in caplog.records if r.levelname == "WARNING"] == [
            "Connecting to the device broker failed: Not authorized"
        ]
        assert "Connected to the" not in caplog.text


class TestClientSend:
    def test_send_command(self, client):
        from grobro.model.modbus_function import GrowattModbusFunctionSingle
        cmd = GrowattModbusFunctionSingle(
            device_id="QMN000ABC1D2E3FG",
            function=3,
            register=100,
            value=100,
        )
        client.send_command(cmd)
        client._client.publish.assert_called_once()
        args = client._client.publish.call_args
        assert args[0][0] == "s/33/QMN000ABC1D2E3FG"
        assert len(args[0][1]) > 0

    def test_send_config_read_message(self, client):
        client.send_config_read_message("QMN000ABC1D2E3FG", 1280)
        client._client.publish.assert_called_once()
        topic = client._client.publish.call_args[0][0]
        assert topic == "s/33/QMN000ABC1D2E3FG"

    def test_send_config_message(self, client):
        client.send_config_message("QMN000ABC1D2E3FG", 1280, "60")
        client._client.publish.assert_called_once()
        topic = client._client.publish.call_args[0][0]
        assert topic == "s/33/QMN000ABC1D2E3FG"

    def test_send_command_failure(self, client):
        client._client.publish.return_value = (1, None)
        from grobro.model.modbus_function import GrowattModbusFunctionSingle
        cmd = GrowattModbusFunctionSingle(
            device_id="QMN000ABC1D2E3FG", function=3, register=100, value=100
        )
        client.send_command(cmd)


class TestClientOnMessage:
    def test_forwarded_message_skipped(self, client):
        msg = _msg("c/test", b"data", [("forwarded-for", "ha")])
        client._client.on_message(None, None, msg)
        assert not client._client.publish.called

    def test_config_message_neo_340(self, client):
        data = (Path(DATA_DIR) / "NeoConfigTLV_340.bin").read_bytes()
        msg = _msg("c/33/QMN000ABC1D2E3FG", data)
        client._client.on_message(None, None, msg)
        client.on_config.assert_called_once()

    def test_config_message_neo_341(self, client):
        data = (Path(DATA_DIR) / "NeoConfigTLV_341.bin").read_bytes()
        msg = _msg("c/33/QMN000ABC1D2E3FG", data)
        client._client.on_message(None, None, msg)
        client.on_config.assert_called_once()

    def test_config_read_response_281_routes_value_to_ha_client(self, client):
        data = (Path(DATA_DIR) / "NeoConfigReadResponse_337.bin").read_bytes()
        msg = _msg("c/33/QMN000ABC1D2E3FG", data)
        client._client.on_message(None, None, msg)

        client._client.publish.assert_not_called()
        client.on_config_read_response.assert_called_once_with(
            "QMN000ABC1D2E3FG", 4, 5
        )

    def test_config_values_stay_out_of_info_lines(self, client, caplog):
        """INFO lines go into the support bundle, a broker hostname set on the device must not."""
        caplog.set_level("INFO")
        client.send_config_message("QMN000ABC1D2E3FG", 19, "home.dyndns.example")
        data = (Path(DATA_DIR) / "NeoConfigReadResponse_337.bin").read_bytes()
        client._client.on_message(None, None, _msg("c/33/QMN000ABC1D2E3FG", data))
        info = [r.getMessage() for r in caplog.records if r.levelno >= 20]
        assert "Writing config register 19 of QMN000ABC1D2E3FG" in info
        assert "Read config register 4 of QMN000ABC1D2E3FG" in info
        assert not any("dyndns" in line for line in info)
        assert not any(line.endswith(": 5") for line in info)

    def test_config_write_ack_280(self, client):
        data = (Path(DATA_DIR) / "NeoConfigWriteAck_DataInterval.bin").read_bytes()
        msg = _msg("c/33/QMN000ABC1D2E3FG", data)
        client._client.on_message(None, None, msg)
        # no error, returns cleanly

    def test_modbus_input_register_neo(self, client):
        data = (Path(DATA_DIR) / "NeoReadInputRegisters.bin").read_bytes()
        msg = _msg("c/33/QMN000ABC1D2E3FG", data)
        client._client.on_message(None, None, msg)
        client.on_input_register.assert_called_once()

    def test_modbus_single_register_neo(self, client):
        data = (Path(DATA_DIR) / "NeoReadSingleRegister_3.bin").read_bytes()
        msg = _msg("c/33/QMN000ABC1D2E3FG", data)
        client._client.on_message(None, None, msg)
        client.on_holding_register_input.assert_called_once()

    def test_modbus_single_register_neo_normalizes_full_power_limit(self, client):
        response = struct.pack(
            ">HHHBB30sHHH",
            1,
            7,
            38,
            1,
            5,
            b"QMN000ABC1D2E3FG".ljust(30, b"\x00"),
            3,
            3,
            1,
        ) + b"\x00\x00"
        msg = _msg("c/33/QMN000ABC1D2E3FG", scramble(response))
        client._client.on_message(None, None, msg)

        state = client.on_holding_register_input.call_args.args[0]
        assert state.payload[0].name == "output_power_limit"
        assert state.payload[0].value == 100

    @pytest.mark.parametrize(("raw", "expected"), [(1, "ON"), (0, "OFF"), (0x38, None)])
    def test_modbus_neo_inverter_power_only_takes_on_or_off(self, client, raw, expected):
        # A NEO datalogger sometimes puts the last written value (here an output power limit
        # of 56) into register 0 of its periodic block, the inverter keeps running
        response = struct.pack(
            ">HHHBB30sHHH",
            1,
            7,
            38,
            1,
            5,
            b"QMN000ABC1D2E3FG".ljust(30, b"\x00"),
            0,
            0,
            raw,
        ) + b"\x00\x00"
        msg = _msg("c/33/QMN000ABC1D2E3FG", scramble(response))
        client._client.on_message(None, None, msg)

        if expected is None:
            client.on_holding_register_input.assert_not_called()
        else:
            state = client.on_holding_register_input.call_args.args[0]
            assert [(v.name, v.value) for v in state.payload] == [("inverter_power", expected)]

    def test_modbus_preset_single_neo_publishes_confirmed_value(self, client):
        response = struct.pack(
            ">HHHBB30sHBH",
            1,
            7,
            37,
            1,
            6,
            b"QMN000ABC1D2E3FG".ljust(30, b"\x00"),
            3,
            0,
            74,
        ) + b"\x00\x00"
        msg = _msg("c/33/QMN000ABC1D2E3FG", scramble(response))

        client._client.on_message(None, None, msg)

        state = client.on_holding_register_input.call_args.args[0]
        assert state.payload[0].name == "output_power_limit"
        assert state.payload[0].value == 74

    def test_modbus_preset_single_neo_ignores_unknown_register(self, client):
        response = struct.pack(
            ">HHHBB30sHBH",
            1,
            7,
            37,
            1,
            6,
            b"QMN000ABC1D2E3FG".ljust(30, b"\x00"),
            65535,
            0,
            74,
        ) + b"\x00\x00"
        msg = _msg("c/33/QMN000ABC1D2E3FG", scramble(response))

        client._client.on_message(None, None, msg)

        client.on_holding_register_input.assert_not_called()

    def test_modbus_preset_single_nexa_publishes_confirmed_value_259(self, client):
        # Write acknowledgement of a NEXA 2000 for Default Out Power (register 322)
        response = struct.pack(
            ">HHHBB30sHBH",
            1,
            7,
            37,
            1,
            6,
            b"0HVR0000TEST0001".ljust(30, b"\x00"),
            322,
            0,
            192,
        ) + b"\x48\xf7"
        msg = _msg("c/33/0HVR0000TEST0001", scramble(response))

        client._client.on_message(None, None, msg)

        state = client.on_holding_register_input.call_args.args[0]
        assert state.device_id == "0HVR0000TEST0001"
        assert [(v.name, v.value) for v in state.payload] == [("default_power", 192)]

    def test_modbus_preset_single_noah_uses_generic_parser(self, client):
        data = (Path(DATA_DIR) / "NoahPresetSingle_OutputLimit.bin").read_bytes()
        msg = _msg("c/33/0PVP0000TEST0001", data)

        with patch.object(
            GrowattModbusMessage,
            "parse_grobro",
            wraps=GrowattModbusMessage.parse_grobro,
        ) as parse_grobro:
            client._client.on_message(None, None, msg)

        parse_grobro.assert_called_once_with(grobro_client.parser.unscramble(data))
        client.on_holding_register_input.assert_not_called()

    def test_modbus_input_noah(self, client):
        data = (Path(DATA_DIR) / "NoahReadInputRegisters_0-124.bin").read_bytes()
        msg = _msg("c/33/0PVP0000TEST0001", data)
        client._client.on_message(None, None, msg)
        client.on_input_register.assert_called_once()

    def test_modbus_input_noah_extra_sensors(self, client):
        data = (Path(DATA_DIR) / "NoahReadInputRegisters_0-124.bin").read_bytes()
        msg = _msg("c/33/0PVP0000TEST0001", data)
        client._client.on_message(None, None, msg)
        payload = client.on_input_register.call_args.args[0].payload
        # Temperatures are reported in 0.1 K like the battery temperatures
        assert payload["pv1_temp"] == pytest.approx(32.0, abs=0.01)
        assert payload["pv2_temp"] == pytest.approx(32.2, abs=0.01)
        assert payload["system_temp"] == pytest.approx(32.7, abs=0.01)
        assert payload["bat_soh"] == 100

    @pytest.mark.parametrize("raw, expected", [(0, "Off"), (1, "1 On"), (3, "1&2 On")])
    def test_modbus_input_noah_heater_from_register_14(self, client, raw, expected):
        data = (Path(DATA_DIR) / "NoahReadInputRegisters_0-124.bin").read_bytes()
        frame = bytearray(grobro_client.parser.unscramble(data))
        # Register 0 starts after the 38 byte header, 37 byte metadata and 4 byte block header
        reg14 = 79 + 14 * 2
        frame[reg14 : reg14 + 2] = struct.pack(">H", raw)
        msg = _msg("c/33/0PVP0000TEST0001", scramble(bytes(frame)))
        client._client.on_message(None, None, msg)
        payload = client.on_input_register.call_args.args[0].payload
        assert payload["heater"] == expected

    @patch("grobro.settings.GROWATT_CLOUD", "true")
    @patch("grobro.settings.GROWATT_CLOUD_ENABLED", True)
    def test_growatt_cloud_forwarding(self, client):
        client._forward_clients = {}
        with patch.object(client, "_connect_to_growatt_server") as mock_connect:
            fc = MagicMock()
            mock_connect.return_value = fc
            data = (Path(DATA_DIR) / "NeoConfigTLV_340.bin").read_bytes()
            msg = _msg("c/33/QMN000ABC1D2E3FG", data)
            client._client.on_message(None, None, msg)
            mock_connect.assert_called_once_with("QMN000ABC1D2E3FG")
            fc.publish.assert_called_once()

    def test_noah_type0103(self, client):
        data = (Path(DATA_DIR) / "NoahType0103_HoldingRegs.bin").read_bytes()
        msg = _msg("c/33/0PVP0000TEST0001", data)
        client._client.on_message(None, None, msg)
        # NOAH type 259 is not handled by client, no callback called

    def test_noah_type0110(self, client):
        data = (Path(DATA_DIR) / "NoahType0110_PresetMResp.bin").read_bytes()
        msg = _msg("c/33/0PVP0000TEST0001", data)
        client._client.on_message(None, None, msg)
        # This is a preset response, handled gracefully

    def test_noah_type0125(self, client):
        data = (Path(DATA_DIR) / "NoahType0125_SerialResp.bin").read_bytes()
        msg = _msg("c/33/0PVP0000TEST0001", data)
        client._client.on_message(None, None, msg)
        # Serial response, handled gracefully

    def test_noah_type_fe19_config(self, client):
        data = (Path(DATA_DIR) / "NoahTypeFE19_Config.bin").read_bytes()
        msg = _msg("c/33/0PVP0000TEST0001", data)
        client._client.on_message(None, None, msg)
        client.on_config.assert_called_once()

    def test_noah_type_fe19_config2(self, client):
        data = (Path(DATA_DIR) / "NoahTypeFE19_Config2.bin").read_bytes()
        msg = _msg("c/33/0PVP0000TEST0001", data)
        client._client.on_message(None, None, msg)
        client.on_config.assert_called_once()

    def test_noah_type_fe19_config3(self, client):
        data = (Path(DATA_DIR) / "NoahTypeFE19_Config3.bin").read_bytes()
        msg = _msg("c/33/0PVP0000TEST0001", data)
        client._client.on_message(None, None, msg)
        client.on_config.assert_called_once()

    def test_noah_type_fe19_devstatus(self, client):
        data = (Path(DATA_DIR) / "NoahTypeFE19_DevStatus.bin").read_bytes()
        msg = _msg("c/33/0PVP0000TEST0001", data)
        client._client.on_message(None, None, msg)
        # DevStatus (msg_type=53) not handled as config, just no crash

    def test_noah_type_fe25(self, client):
        data = (Path(DATA_DIR) / "NoahTypeFE25_Empty.bin").read_bytes()
        msg = _msg("c/33/0PVP0000TEST0001", data)
        client._client.on_message(None, None, msg)
        # keepalive, no callbacks

    def test_shinewelink_fe19_fullconfig(self, client):
        data = (Path(DATA_DIR) / "ShineWeLinkFE19_FullConfig.bin").read_bytes()
        msg = _msg("c/33/RAQ0E8H042", data)
        client._client.on_message(None, None, msg)
        client.on_config.assert_not_called()

    def test_shinewelink_config_0129(self, client):
        data = (Path(DATA_DIR) / "ShineWeLinkConfigDump.bin").read_bytes()
        msg = _msg("c/33/RAQ0TEST01", data)
        client._client.on_message(None, None, msg)
        assert client.on_config.call_count == 2
        raq_call, ptq_call = client.on_config.call_args_list
        assert raq_call[0][0] == "RAQ0TEST01"
        assert ptq_call[0][0].startswith("PTQ")

    def test_topic_sanitization_normal(self, client):
        data = (Path(DATA_DIR) / "NeoConfigTLV_340.bin").read_bytes()
        msg = _msg("c/33/QMN000ABC1D2E3FG", data)
        client._client.on_message(None, None, msg)
        client.on_config.assert_called_once()
        dev_id, _ = client.on_config.call_args[0]
        assert dev_id == "QMN000ABC1D2E3FG"

    def test_topic_sanitization_control_chars(self, client):
        data = (Path(DATA_DIR) / "NeoConfigTLV_340.bin").read_bytes()
        msg = _msg("c/33/QMN000ABC1D2E3FG\x10", data)
        client._client.on_message(None, None, msg)
        client.on_config.assert_called_once()
        dev_id, _ = client.on_config.call_args[0]
        assert "\x10" not in dev_id
        assert dev_id == "QMN000ABC1D2E3FG"

    def test_shinewelink_fe19_devstatus(self, client):
        data = (Path(DATA_DIR) / "ShineWeLinkFE19_DevStatus1.bin").read_bytes()
        msg = _msg("c/33/RAQ0E8H042", data)
        client._client.on_message(None, None, msg)
        client.on_config.assert_not_called()

    def test_shinewelink_fe19_devstatus2(self, client):
        data = (Path(DATA_DIR) / "ShineWeLinkFE19_DevStatus2.bin").read_bytes()
        msg = _msg("c/33/RAQ0E8H042", data)
        client._client.on_message(None, None, msg)
        client.on_config.assert_not_called()

    def test_shinewelink_input_register(self, client):
        data = (Path(DATA_DIR) / "ShineWeLinkReadInputRegisters.bin").read_bytes()
        msg = _msg("c/33/RAQ0E8H042", data)
        client._client.on_message(None, None, msg)
        client.on_input_register.assert_called_once()

    def test_shinewelink_holding_register(self, client):
        data = (Path(DATA_DIR) / "ShineWeLinkReadHoldingRegisters.bin").read_bytes()
        msg = _msg("c/33/RAQ0E8H042", data)
        # Function 3 is parsed by parse_grobro but not routed to a callback
        client._client.on_message(None, None, msg)

    def test_shinewelink_fe25_keepalive(self, client):
        data = (Path(DATA_DIR) / "ShineWeLinkFE25_Keepalive.bin").read_bytes()
        msg = _msg("c/33/RAQ0E8H042", data)
        client._client.on_message(None, None, msg)
        # keepalive, no callbacks

    def test_dump_messages_in_on_message(self, client):
        with patch("grobro.settings.DUMP_MESSAGES", True):
            with patch("grobro.grobro.client.dump_message_binary") as mock_dump:
                data = (Path(DATA_DIR) / "NeoConfigTLV_340.bin").read_bytes()
                msg = _msg("c/33/QMN000ABC1D2E3FG", data)
                client._client.on_message(None, None, msg)
                mock_dump.assert_called_once()

    def test_unknown_device_type_modbus(self, client):
        data = (Path(DATA_DIR) / "NeoReadInputRegisters.bin").read_bytes()
        msg = _msg("c/33/UNKN00000000001", data)
        client._client.on_message(None, None, msg)
        client.on_input_register.assert_not_called()

    def test_modbus_input_nexa(self, client):
        data = (Path(DATA_DIR) / "NeoReadInputRegisters.bin").read_bytes()
        msg = _msg("c/33/0HVR000TEST0001", data)
        client._client.on_message(None, None, msg)
        client.on_input_register.assert_called_once()

    def test_modbus_input_spf(self, client):
        data = (Path(DATA_DIR) / "NeoReadInputRegisters.bin").read_bytes()
        msg = _msg("c/33/HAQ000TEST0001", data)
        client._client.on_message(None, None, msg)
        client.on_input_register.assert_called_once()

    def test_invalid_payload_processing(self, client):
        msg = _msg("c/33/QMN000ABC1D2E3FG", b"garbage")
        client._client.on_message(None, None, msg)


class TestClientCloudConfig:
    @patch("grobro.settings.GROWATT_CLOUD", "true")
    @patch("grobro.settings.GROWATT_CLOUD_ENABLED", True)
    @patch("grobro.settings.GROWATT_CLOUD_FILTER", set())
    @patch("grobro.settings.GROWATT_CLOUD_CONFIG_FILTER", "true")
    def test_config_filter_blocks_0118(self, client):
        with patch.object(client, "_connect_to_growatt_server") as mock_connect:
            data = (Path(DATA_DIR) / "NeoConfigWriteAck_DataInterval.bin").read_bytes()
            msg = _msg("c/33/QMN000ABC1D2E3FG", data)
            client._client.on_message(None, None, msg)
            mock_connect.assert_not_called()

    @patch("grobro.settings.GROWATT_CLOUD", "true")
    @patch("grobro.settings.GROWATT_CLOUD_ENABLED", True)
    @patch("grobro.settings.GROWATT_CLOUD_FILTER", set())
    @patch("grobro.settings.GROWATT_CLOUD_CONFIG_FILTER", "true")
    def test_config_filter_invalid_payload(self, client):
        with patch.object(client, "_connect_to_growatt_server") as mock_connect:
            msg = _msg("c/33/QMN000ABC1D2E3FG", b"garbage")
            client._client.on_message(None, None, msg)
            mock_connect.assert_not_called()

    @patch("grobro.settings.GROWATT_CLOUD", "true")
    @patch("grobro.settings.GROWATT_CLOUD_ENABLED", True)
    @patch("grobro.settings.GROWATT_CLOUD_FILTER", set())
    def test_cloud_forwarding_exception(self, client):
        with patch.object(
            client, "_connect_to_growatt_server", side_effect=Exception("boom")
        ):
            data = (Path(DATA_DIR) / "NeoConfigTLV_340.bin").read_bytes()
            msg = _msg("c/33/QMN000ABC1D2E3FG", data)
            client._client.on_message(None, None, msg)
            client.on_config.assert_called_once()


class TestClientForward:
    def test_forward_client_message(self, client):
        with patch("grobro.settings.GROWATT_CLOUD", "true"), patch("grobro.settings.GROWATT_CLOUD_ENABLED", True):
            client._on_message_forward_client(None, None, _msg(
                "s/QMN000ABC1D2E3FG", b"data", [("forwarded-for", "growatt")],
            ))
        client._client.publish.assert_called_once()

    def test_connect_to_growatt_server(self, client):
        with patch("grobro.grobro.client.mqtt.Client") as mc:
            fc = MagicMock()
            mc.return_value = fc
            result = client._connect_to_growatt_server("test-dev")
            assert result is fc
            fc.connect.assert_called_once()
            fc.subscribe.assert_called_once_with("+/test-dev")
            fc.loop_start.assert_called_once()
            # second call returns cached
            result2 = client._connect_to_growatt_server("test-dev")
            assert result2 is fc
            assert mc.call_count == 1

    def test_forward_client_dump_messages(self, client):
        with patch("grobro.settings.DUMP_MESSAGES", True):
            with patch("grobro.grobro.client.dump_message_binary") as mock_dump:
                with patch("grobro.settings.GROWATT_CLOUD", "true"):
                    client._on_message_forward_client(None, None, _msg(
                        "s/device1", b"data",
                    ))
                    mock_dump.assert_called_once()

    def test_forward_client_cloud_disabled(self, client):
        with patch("grobro.settings.GROWATT_CLOUD_ENABLED", False):
            client._on_message_forward_client(None, None, _msg(
                "s/device1", b"data",
            ))
            client._client.publish.assert_not_called()

    def test_forward_client_device_not_in_filter(self, client):
        client._on_message_forward_client(None, None, _msg(
            "s/device1", b"data",
        ))
        client._client.publish.assert_not_called()

    def test_forward_client_publish_exception(self, client):
        with patch("grobro.settings.GROWATT_CLOUD", "true"):
            with patch.object(client._client, "publish", side_effect=Exception("boom")):
                client._on_message_forward_client(None, None, _msg(
                    "s/device1", b"data",
                ))


class TestExtractDeviceId:
    """Tests for _extract_device_id, which sanitizes the device serial from MQTT topics."""

    def test_clean_neo_serial(self):
        from grobro.grobro.client import _extract_device_id
        assert _extract_device_id("c/33/QMN000ABC123") == "QMN000ABC123"

    def test_clean_noah_serial(self):
        from grobro.grobro.client import _extract_device_id
        assert _extract_device_id("c/0PVP000ABC123") == "0PVP000ABC123"

    def test_strips_trailing_control_char(self):
        """ShineWiFi-X2 (XH/XH2 dongle) appends 0x18 after the serial in
        SUBSCRIBE topics. Must be stripped to produce a clean device_id."""
        from grobro.grobro.client import _extract_device_id
        assert _extract_device_id("s/33/ZGQ0F5601J\x18") == "ZGQ0F5601J"

    def test_strips_question_mark(self):
        """The same XH dongle quirk also produces topics like
        `s/33/ZGQ0F5601J?\\x18` — the `?` is printable but not a valid
        serial character, must be stripped."""
        from grobro.grobro.client import _extract_device_id
        assert _extract_device_id("s/33/ZGQ0F5601J?\x18") == "ZGQ0F5601J"

    def test_strips_non_alphanumeric(self):
        from grobro.grobro.client import _extract_device_id
        assert _extract_device_id("c/X/AB-CD_EF.GH") == "ABCDEFGH"


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("true", ("true", True, set())),
        ("True", ("true", True, set())),
        (" TRUE ", ("true", True, set())),
        ("false", ("false", False, set())),
        ("False", ("false", False, set())),
        ("", ("false", False, set())),
        ("QMN000ABC1D2E3FG, 0PVP0000TEST0001", ("QMN000ABC1D2E3FG, 0PVP0000TEST0001", True, {"QMN000ABC1D2E3FG", "0PVP0000TEST0001"})),
    ],
)
def test_parse_growatt_cloud(raw, expected):
    from grobro.settings import parse_growatt_cloud as _parse_growatt_cloud
    assert _parse_growatt_cloud(raw) == expected

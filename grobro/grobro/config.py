"""Datalogger config messages: reading and writing config registers, config TLVs, NOAH/NEXA config."""

from __future__ import annotations

import logging
import struct

from grobro import model, settings
from grobro.grobro import parser
from grobro.grobro.base import DeviceClientState
from grobro.grobro.builder import append_crc, scramble
from grobro.grobro.forward import MQTT_PROP_FORWARD_HA
from grobro.model.growatt_registers import get_known_registers

LOG = logging.getLogger(__name__)


class ConfigMixin(DeviceClientState):
    def send_config_read_message(self, device_id: str, register_no: int):

        HEADER = b"\x00\x01\x00\x07"
        MSG_TYPE = 0x0119

        dev = device_id.encode("ascii").ljust(16, b"\x00")
        body = (
            struct.pack(">H", 1)
            + struct.pack(">H", register_no)
        )
        payload = b"\x00" * 14 + body
        msg_len = len(payload) + 2 + 16

        msg = (
            HEADER
            + struct.pack(">H", msg_len)
            + struct.pack(">H", MSG_TYPE)
            + dev
            + payload
        )

        final_payload = append_crc(scramble(msg))
        topic = f"s/33/{device_id}"

        LOG.info("Reading config register %s of %s", register_no, device_id)
        self._client.publish(topic, final_payload, properties=MQTT_PROP_FORWARD_HA)


    def send_config_message(self, device_id: str, register_no: int, value: str):

        def build_config_message(device_id: str, register_no: int, value: str):
            HEADER = b"\x00\x01\x00\x07"
            MSG_TYPE = 0x0118
            dev = device_id.encode("ascii").ljust(16, b"\x00")
            value_bytes = value.encode("ascii")

            tlv = (
                struct.pack(">H", 1)
                + struct.pack(">H", len(value_bytes) + 4)
                + struct.pack(">H", register_no)
                + struct.pack(">H", len(value_bytes))
                + value_bytes
            )
            payload = b"\x00" * 14 + tlv
            msg_len = len(payload) + 2 + 16

            msg = (
                HEADER
                + struct.pack(">H", msg_len)
                + struct.pack(">H", MSG_TYPE)
                + dev
                + payload
            )
            return msg

        raw = build_config_message(device_id, register_no, value)
        scrambled = scramble(raw)
        final_payload = append_crc(scrambled)

        topic = f"s/33/{device_id}"
        # The value stays out of INFO, the support bundle keeps those lines (hostnames, IPs)
        LOG.info("Writing config register %s of %s", register_no, device_id)
        LOG.debug("Value for config register %s of %s: %s", register_no, device_id, value)

        self._client.publish(
            topic,
            final_payload,
            properties=MQTT_PROP_FORWARD_HA,
        )

    def _handle_config(self, device_id: str, unscrambled: bytes, msg_type_4: int, msg_type: int):
        """Datalogger config (TLV)."""
        config_offset = parser.find_config_offset(unscrambled)
        config = parser.parse_config_type(unscrambled, config_offset)
        if not config:
            return
        self._deliver(self.on_config, device_id, config)
        LOG.info("Received config message for %s", device_id)
        # Extract PTQ inverter serial from ShineWeLink dongle config
        if msg_type == 0x0129 and len(unscrambled) >= 68:
            ptq_serial = unscrambled[38:68].rstrip(b"\x00").decode("ascii", errors="replace").strip()
            if ptq_serial.startswith("PTQ"):
                self._ptq_for_raq[device_id] = ptq_serial
                ptq_config = model.DeviceConfig(serial_number=ptq_serial)
                ptq_config.device_type = "55"
                if getattr(config, 'model_id', None):
                    ptq_config.model_id = config.model_id
                if getattr(config, 'sw_version', None):
                    ptq_config.sw_version = config.sw_version
                self._deliver(self.on_config, ptq_serial, ptq_config)
                LOG.info("Registered PTQ inverter %s behind %s", ptq_serial, device_id)

    def _handle_config_read_response(self, unscrambled: bytes):
        """Config read response (msg type 281)."""
        cfg = parser.parse_config_message(unscrambled)
        # The value stays out of INFO, the support bundle keeps those lines (hostnames, IPs)
        LOG.info("Read config register %s of %s", cfg["register_no"], cfg["device_id"])
        LOG.debug("Config register %s of %s: %s", cfg["register_no"], cfg["device_id"], cfg["value"])

        value = cfg["value"]

        # Cast value for HA number entities (INT config registers)
        try:
            known_registers = get_known_registers(cfg["device_id"])
            if known_registers:
                for reg in known_registers.config_registers.values():
                    if reg.growatt.register_no == cfg["register_no"]:
                        if reg.growatt.data.data_type == "INT":
                            value = int(value)
                        break
        except Exception as e:
            LOG.debug("Config register %s of %s has an unexpected value: %s", cfg["register_no"], cfg["device_id"], e)

        if self.on_config_read_response:
            self._deliver(self.on_config_read_response, cfg["device_id"], cfg["register_no"], value)

    def _handle_smart_meter(self, unscrambled: bytes):
        """Smart meter readings (EcoTracker, Shelly etc.) reported by NOAH and NEXA (msg type 0x6F64)."""
        smart_meter = parser.parse_noah_6f64(unscrambled)
        LOG.debug("Smart meter data of %s: %s", smart_meter["device_id"], smart_meter["data"])
        topic = f"{settings.HA_BASE_TOPIC}/sensor/grobro/{smart_meter['device_id']}/smart_meter/state"
        self._client.publish(topic, smart_meter["data"], retain=settings.PUBLISH_SENSORS_RETAINED)

    def _handle_noah_config(self, device_id: str, unscrambled: bytes) -> bool:
        """NOAH and NEXA config (msg type 0xFE19)."""
        noah_msg = parser.parse_noah_message(unscrambled)
        if not noah_msg or noah_msg.get("message_type") != 0xFE19:
            return False
        if not device_id.startswith(("0PVP", "0HVR")):
            return False
        config = noah_msg.get("config")
        if not (config and config.serial_number):
            return False
        LOG.info("Received the config of %s, firmware %s", config.serial_number, config.sw_version or "unknown")
        self._deliver(self.on_config, device_id, config)
        return True

"""
Client for the grobro mqtt side, handling messages from and to the Growatt devices.
The parts live in mixins: config.py (datalogger config), modbus.py (register messages,
device detection) and forward.py (Growatt Cloud forwarding).
"""

import logging
import os
import struct

import paho.mqtt.client as mqtt
from paho.mqtt.client import MQTTMessage

from grobro import model, settings
from grobro.broker.transport import BuiltinTransport
from grobro.grobro import parser
from grobro.grobro.builder import append_crc, scramble
from grobro.grobro.config import ConfigMixin
from grobro.grobro.forward import MQTT_PROP_FORWARD_HA, CloudForwardMixin
from grobro.grobro.modbus import ModbusMixin
from grobro.model.modbus_function import GrowattModbusFunctionMultiple, GrowattModbusFunctionSingle
from grobro.model.mqtt_config import MQTTConfig
from grobro.serials import clean_serial
from grobro.stats import BridgeStats


def _extract_device_id(topic: str) -> str:
    """Extract the device serial from the last segment of an MQTT topic.

    Growatt device serials are alphanumeric (A-Z, 0-9). Some dongles
    (e.g. ShineWiFi-X2 / XH family) include stray trailing bytes in the
    SUBSCRIBE topic, such as `s/33/ZGQ0F5601J?\\x18`. Strip everything
    that isn't a valid serial character.
    """
    return clean_serial(topic.split("/")[-1])


LOG = logging.getLogger(__name__)


class Client(ConfigMixin, ModbusMixin, CloudForwardMixin):
    _client: mqtt.Client
    _forward_mqtt_config: model.MQTTConfig

    def __init__(self, grobro_mqtt: MQTTConfig, forward_mqtt: MQTTConfig, stats: BridgeStats | None = None):
        self._forward_clients: dict[str, mqtt.Client] = {}
        self._stats = stats or BridgeStats()
        self._type_code_requested: set[str] = set()

        if settings.DEVICE_BROKER == "builtin":
            LOG.info("Using the built-in device broker on port %s", settings.DEVICE_BROKER_PORT)
            self._client = BuiltinTransport(self._stats)  # type: ignore[assignment]
        else:
            LOG.info("Connecting to the device broker at '%s:%s'", grobro_mqtt.host, grobro_mqtt.port)
            client_id_suffix = settings.MQTT_CLIENT_SUFFIX
            client_id = f"grobro-grobro{('-' + client_id_suffix) if client_id_suffix else ''}"
            self._client = mqtt.Client(
                client_id=client_id,
                callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
                protocol=mqtt.MQTTv5,
            )
            if grobro_mqtt.username and grobro_mqtt.password:
                self._client.username_pw_set(grobro_mqtt.username, grobro_mqtt.password)
            grobro_mqtt.configure_tls(self._client)
            self._client.connect(grobro_mqtt.host, grobro_mqtt.port, 60)
        self._client.on_message = self._on_message
        self._client.on_connect = self._on_connect
        self._client.on_disconnect = self._on_disconnect
        self._forward_mqtt_config = forward_mqtt
        self._ptq_for_raq: dict[str, str] = {}

    def set_external_publish(self, publish) -> None:
        """Where messages that aren't for a device go, only used with the built-in broker."""
        if isinstance(self._client, BuiltinTransport):
            self._client.external_publish = publish

    def start(self):
        LOG.info("Starting the device broker connection")
        self._client.loop_start()

    def stop(self):
        LOG.info("Stopping the device broker connection")
        self._client.loop_stop()
        self._client.disconnect()
        for client in self._forward_clients.values():
            client.loop_stop()
            client.disconnect()

    def send_command(self, cmd: GrowattModbusFunctionSingle | GrowattModbusFunctionMultiple):
        scrambled = scramble(cmd.build_grobro())
        final_payload = append_crc(scrambled)

        topic = f"s/33/{cmd.device_id}"
        LOG.debug("Sending %s on %s: %s", type(cmd).__name__, topic, cmd)

        result = self._client.publish(
            topic,
            final_payload,
            properties=MQTT_PROP_FORWARD_HA,
        )
        status = result[0]
        if status != 0:
            LOG.warning("Sending to %s failed with code %s", topic, status)


    def _on_connect(self, client, userdata, flags, reason_code, properties):
        failed = getattr(reason_code, "is_failure", False)
        if failed:
            LOG.warning("Connecting to the device broker failed: %s", reason_code)
        else:
            LOG.info("Connected to the device broker")
        self._stats.set_source_connected(not failed)
        self._client.subscribe("c/#")

    def _on_disconnect(self, client, userdata, flags, reason_code, properties):
        LOG.warning("Disconnected from the device broker: %s", reason_code)
        self._stats.set_source_connected(False)

    def _on_message(self, client, userdata, msg: MQTTMessage):
        # check for forwarded messages and ignore them
        forwarded_for = get_property(msg, "forwarded-for")
        if forwarded_for and forwarded_for in ["ha", "growatt"]:
            LOG.debug("Skipping a message forwarded from %s", forwarded_for)
            return

        file = get_property(msg, "file")
        LOG.debug("Received %s (file %s): %s", msg.topic, file, msg.payload)
        if settings.DUMP_MESSAGES:
            dump_message_binary(msg.topic, msg.payload)
        device_id = None
        try:
            device_id = _extract_device_id(msg.topic)
            self._stats.message_received(device_id)
            self._forward_to_cloud(msg, device_id)

            unscrambled = parser.unscramble(bytes(msg.payload))
            LOG.debug("Unscrambled %s: %s", msg.topic, unscrambled.hex(" "))

            # Read msg_type from both possible offsets
            msg_type_4 = struct.unpack_from(">H", unscrambled, 4)[0]
            msg_type = struct.unpack_from(">H", unscrambled, 6)[0]

            # Config TLV: NEO=340,341 / NOAH=387 at offset 4; ShineWeLink=0x0129 at offset 6
            if msg_type_4 in (340, 341, 387) or msg_type == 0x0129:
                self._handle_config(device_id, unscrambled, msg_type_4, msg_type)
            elif msg_type == 281:
                self._handle_config_read_response(unscrambled)
            elif msg_type == 280:
                cfg = parser.parse_config_ack(unscrambled)
                LOG.info("%s accepted the write of config register %s", cfg["device_id"], cfg["register_no"])
            elif msg_type == 0x6F64:
                self._handle_smart_meter(unscrambled)
            elif msg_type == parser.METER_MSG_TYPE and self._handle_meter(device_id, unscrambled):
                pass
            elif self._handle_noah_config(device_id, unscrambled):
                pass
            elif self._handle_preset_response(device_id, unscrambled):
                pass
            elif not self._handle_modbus(device_id, unscrambled):
                # NOAH: msg type 37 is the response when setting a register was successful,
                # msg type 831 looks like published holding registers. Both aren't handled yet.
                LOG.debug("Unknown message type %s from %s: %s", msg_type, device_id, unscrambled.hex())
                self._stats.unknown_frames.record(device_id, unscrambled)
        except Exception as e:
            self._stats.decode_error(device_id)
            LOG.error("Processing the message of %s on %s failed: %s", device_id, msg.topic, e)


# Ensure that the dump directory exists
if settings.DUMP_MESSAGES and not os.path.exists(settings.DUMP_DIR):
    os.makedirs(settings.DUMP_DIR, exist_ok=True)
    LOG.info("Created the dump directory %s", settings.DUMP_DIR)


def dump_message_binary(topic, payload):
    try:
        # Build path following topic structure
        topic_parts = topic.strip("/").split("/")
        dir_path = os.path.join(settings.DUMP_DIR, *topic_parts)
        os.makedirs(dir_path, exist_ok=True)

        # Write each message to a new file with timestamp
        import time

        timestamp = int(time.time() * 1000)
        file_path = os.path.join(dir_path, f"{timestamp}.bin")

        with open(file_path, "wb") as f:
            f.write(payload)
    except Exception as e:
        LOG.error("Dumping the message on %s failed: %s", topic, e)




def get_property(msg, prop) -> str | None:
    # Messages of the built-in device broker have no MQTT 5 properties
    if msg.properties is None:
        return None
    props = msg.properties.json().get("UserProperty", [])
    for key, value in props:
        if key == prop:
            return value
    return None

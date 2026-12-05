"""
Home Assistant extension for GroBro to act as a MQTT bridge
between source and target MQTT brokers.
Reads Growatt MQTT packets, decodes them, maps registers
and republishes values for Home Assistant auto-discovery.
"""

import logging
import os
import signal
import time

from grobro import addon, grobro, ha, health, model, settings, support
from grobro.certcheck import CertificateMonitor
from grobro.stats import BridgeStats

# Setup Logger
try:
    logging.basicConfig(level=settings.LOG_LEVEL, format=support.LOG_FORMAT)
except (TypeError, ValueError) as e:
    logging.basicConfig(level=logging.ERROR, format=support.LOG_FORMAT)
    print(f"Invalid LOG_LEVEL {settings.LOG_LEVEL}, using ERROR: {e}")
# The support bundle keeps the last INFO lines, even when the console only shows errors
_root = logging.getLogger()
_console_level = _root.level
for _handler in _root.handlers:
    _handler.setLevel(_console_level)
_root.setLevel(min(_console_level, logging.INFO))
_root.addHandler(support.LOG_RECORDER)
support.init_console_level(_console_level)
LOG = logging.getLogger(__name__)

# Configuration from environment variables
GROBRO_MQTT_CONFIG = model.MQTTConfig.from_env(
    prefix="SOURCE",
    defaults=model.MQTTConfig(host="localhost", port=1883),
)
def target_config() -> model.MQTTConfig:
    """The Home Assistant broker: TARGET_*, or in the add-on the one Home Assistant knows."""
    if settings.RUNNING_AS_ADDON and os.getenv("TARGET_MQTT_HOST", "").strip().lower() in ("", "auto"):
        service = addon.mqtt_service()
        if service:
            addon.using_service = True
            return service
        LOG.warning("Home Assistant has no MQTT broker, install the Mosquitto add-on or set TARGET_MQTT_HOST")
    return model.MQTTConfig.from_env(prefix="TARGET", defaults=GROBRO_MQTT_CONFIG)


HA_MQTT_CONFIG = target_config()
FORWARD_MQTT_CONFIG = model.MQTTConfig.from_env(
    prefix="FORWARD",
    defaults=model.MQTTConfig(host="mqtt.growatt.com", port=7006),
)

RUNNING = True


class SignalHandler:
    """
    Catches SIGINT and SIGTERM in order to trigger
    graceful shutdown.
    """

    _caught: bool

    def __init__(self):
        self._running = True
        # Register signal handlers for graceful shutdown
        signal.signal(signal.SIGINT, self._handle)
        signal.signal(signal.SIGTERM, self._handle)

    def _handle(self, _, __):
        """
        Handles signal by setting RUNNING to false.
        """
        LOG.info("Signal received, shutting down")
        self._running = False

    @property
    def caught(self) -> bool:
        """
        Wether the signal was caught.
        """
        return self._running


if __name__ == "__main__":
    stats = BridgeStats()
    certificate_monitor = None
    builtin = settings.DEVICE_BROKER == "builtin"
    if builtin:
        # The certificate the devices see is the one of the built-in broker
        broker_host, broker_port = "127.0.0.1", settings.DEVICE_BROKER_PORT
    else:
        broker_host, broker_port = GROBRO_MQTT_CONFIG.host, GROBRO_MQTT_CONFIG.port
    if builtin or GROBRO_MQTT_CONFIG.use_tls:
        stats.certificate_check = True
    ha_client = ha.Client(HA_MQTT_CONFIG, stats=stats)
    devices_verify = ha_client.devices_verify_certificate
    if builtin and not settings.DEVICE_BROKER_CERT:
        # GroBro's own self-signed certificate is meant for devices set to an IP address, no
        # warning about it before the first device config tells where the devices point to
        def devices_verify():
            verify = ha_client.devices_verify_certificate()
            return False if verify is None else verify
    if stats.certificate_check:
        certificate_monitor = CertificateMonitor(broker_host, broker_port, stats, devices_verify)
    grobro_client = grobro.Client(GROBRO_MQTT_CONFIG, FORWARD_MQTT_CONFIG, stats=stats)
    # With the built-in broker, smart meter readings of NOAH and NEXA go to the Home Assistant broker
    grobro_client.set_external_publish(ha_client._client.publish)

    # setup com: grobro -> ha
    grobro_client.on_input_register = ha_client.publish_input_register
    grobro_client.on_holding_register_input = ha_client.publish_holding_register_input
    grobro_client.on_config = ha_client.set_config
    grobro_client.on_config_read_response = ha_client.handle_config_read_response
    grobro_client.on_meter = ha_client.publish_meter

    # setup com: ha -> grobro
    ha_client.on_command = grobro_client.send_command
    ha_client.on_config_read = grobro_client.send_config_read_message
    ha_client.on_config_command = lambda dev, reg, val: grobro_client.send_config_message(dev, reg, val)

    RUNNING = True
    signal_handler = SignalHandler()

    # Assume client1 and client2 have .start() and .stop()
    ha_client.start()
    grobro_client.start()
    if certificate_monitor:
        certificate_monitor.start()

    try:
        last_health = 0.0
        while signal_handler.caught:
            now = time.monotonic()
            if now - last_health >= health.HEALTH_INTERVAL:
                health.write_status(ha_client.connected)
                last_health = now
            time.sleep(0.1)
    finally:
        if certificate_monitor:
            certificate_monitor.stop()
        ha_client.stop()
        grobro_client.stop()
        LOG.info("Stopped both clients, exiting")

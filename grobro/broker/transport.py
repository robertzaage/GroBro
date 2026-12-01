"""The built-in device broker behind the interface the device client uses from paho.

The device client keeps calling publish(), loop_start() and on_message as with an external
broker, so the rest of GroBro doesn't notice which one runs.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass

from grobro import settings
from grobro.broker.certs import certificate_files
from grobro.broker.server import DeviceBroker, server_context

LOG = logging.getLogger(__name__)


@dataclass
class DeviceMessage:
    """What the device client reads from a paho MQTTMessage."""

    topic: str
    payload: bytes
    qos: int = 0
    retain: bool = False
    properties: None = None


class BuiltinTransport:
    def __init__(self, stats):
        self._stats = stats
        cert, key = certificate_files()
        self.broker = DeviceBroker(
            settings.DEVICE_BROKER_PORT,
            server_context(cert, key),
            on_message=self._deliver,
            allowed=settings.DEVICE_BROKER_ALLOW or None,
        )
        stats.device_broker_info = self.broker.device_info
        # Set like on a paho client
        self.on_message: Callable | None = None
        self.on_connect: Callable | None = None
        self.on_disconnect: Callable | None = None
        # Messages GroBro publishes that aren't for a device (smart meter readings), set to the
        # publish of the Home Assistant broker
        self.external_publish: Callable[..., object] | None = None

    def loop_start(self) -> None:
        self.broker.start()
        self._stats.set_source_connected(True)

    def loop_stop(self) -> None:
        self.broker.stop()
        self._stats.set_source_connected(False)

    def disconnect(self) -> None:
        pass

    def subscribe(self, *args, **kwargs) -> None:
        pass

    def publish(self, topic: str, payload=None, qos: int = 0, retain: bool = False, properties=None):
        if topic.startswith("s/"):
            if not self.broker.publish(topic, bytes(payload or b"")):
                # Like a broker without subscriber: dropped, e.g. a NEO asleep at night
                LOG.debug("Not sending on %s, the device isn't connected", topic)
        elif self.external_publish:
            self.external_publish(topic, payload, retain=retain)
        return (0, 0)

    def _deliver(self, serial: str, topic: str, payload: bytes) -> None:
        if self.on_message:
            self.on_message(None, None, DeviceMessage(topic, payload))

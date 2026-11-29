"""METER_TOPIC: passes the readings of a meter that publishes to MQTT to a NOAH or NEXA.

Same as the `Smart Meter Reading` control, without an automation. A new reading is sent at
most every METER_MIN_INTERVAL seconds (also those from the control, see _write_meter_reading) and repeated every METER_KEEPALIVE seconds, so the
device keeps it (it drops a reading after about two minutes). When the meter stops
publishing, GroBro stops repeating the last reading: the device must never act on an old one.
"""

from __future__ import annotations

import json
import logging
import math
import time
from dataclasses import dataclass
from threading import Lock, Timer

import paho.mqtt.client as mqtt

from grobro import settings
from grobro.ha.base import ClientState
from grobro.ha.commands import make_meter_reading_command, supports_meter_reading
from grobro.model.growatt_registers import get_known_registers

LOG = logging.getLogger(__name__)

# The NEXA confirms about one write every 4-5 s, faster writes pile up in the datalogger (#258)
METER_MIN_INTERVAL = 5
METER_KEEPALIVE = 30
# A reading older than this isn't sent any more
METER_MAX_AGE = 60
METER_TICK = 1


def parse_meter_payload(payload: bytes, json_path: str = "") -> float | None:
    """Power in W from a plain number or a JSON payload (dot path, e.g. `ENERGY.Power` or `em.0.power`)."""
    try:
        text = payload.decode().strip()
    except UnicodeDecodeError:
        return None
    try:
        value = json.loads(text)
    except ValueError:
        return None
    for key in filter(None, json_path.split(".")):
        if isinstance(value, dict):
            value = value.get(key)
        elif isinstance(value, list) and key.lstrip("-").isdigit() and -len(value) <= int(key) < len(value):
            value = value[int(key)]
        else:
            return None
    if isinstance(value, str):
        try:
            value = float(value)
        except ValueError:
            return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


@dataclass
class _MeterGate:
    sent_at: float | None = None
    watts: int | None = None
    timer: Timer | None = None


class MeterMixin(ClientState):
    """Forwards meter readings from METER_TOPIC to METER_DEVICE."""

    def _init_meter(self):
        self._meter_lock = Lock()
        self._meter_watts: int | None = None
        self._meter_received_at = 0.0
        self._meter_sent_at = 0.0
        self._meter_pending = False
        self._meter_active = False
        self._meter_timer: Timer | None = None
        self._meter_warned: set[str] = set()
        self._meter_gates: dict[str, _MeterGate] = {}

    @staticmethod
    def _meter_enabled() -> bool:
        return bool(settings.METER_TOPIC and settings.METER_DEVICE)

    def _subscribe_meter(self):
        if settings.METER_TOPIC and not settings.METER_DEVICE:
            LOG.error("METER_TOPIC is set, but METER_DEVICE isn't. Set the serial of the NOAH or NEXA")
            return
        if self._meter_enabled():
            LOG.info("Passing meter readings from %s to %s", settings.METER_TOPIC, settings.METER_DEVICE)
            self._client.subscribe(settings.METER_TOPIC)

    def _is_meter_topic(self, topic: str) -> bool:
        return self._meter_enabled() and mqtt.topic_matches_sub(settings.METER_TOPIC, topic)

    def _handle_meter_message(self, payload: bytes):
        value = parse_meter_payload(payload, settings.METER_JSON_PATH)
        if value is None or abs(value) > 0xFFFF:
            self._warn_once("payload", "Ignoring meter payload %r, expected a power value in W", payload[:100])
            return
        if settings.METER_INVERT:
            value = -value
        with self._meter_lock:
            self._meter_watts = int(round(value))
            self._meter_received_at = time.monotonic()
            self._meter_pending = True
        self._send_meter_reading()

    def _send_meter_reading(self, keepalive: bool = False):
        """Send the latest reading, if it is due and not too old."""
        now = time.monotonic()
        with self._meter_lock:
            if self._meter_watts is None or now - self._meter_received_at > METER_MAX_AGE:
                return
            due = self._meter_pending and now - self._meter_sent_at >= METER_MIN_INTERVAL
            if keepalive:
                due = due or now - self._meter_sent_at >= METER_KEEPALIVE
            if not due:
                return
            watts = self._meter_watts
            self._meter_pending = False
            self._meter_sent_at = now
        device_id = settings.METER_DEVICE
        if not supports_meter_reading(get_known_registers(device_id)):
            self._warn_once("device", "METER_DEVICE %s is no NOAH or NEXA, not passing meter readings", device_id)
            return
        LOG.debug("Passing meter reading %s W to %s", watts, device_id)
        self._meter_active = True
        self._write_meter_reading(device_id, watts)

    def _write_meter_reading(self, device_id: str, watts: int | None):
        """Send a reading at most every METER_MIN_INTERVAL seconds per device, the latest one wins.

        Withdrawing a reading (None) is sent right away.
        """
        now = time.monotonic()
        with self._meter_lock:
            gate = self._meter_gates.setdefault(device_id, _MeterGate())
            if watts is not None and gate.sent_at is not None and now - gate.sent_at < METER_MIN_INTERVAL:
                gate.watts = watts
                if gate.timer is None:
                    gate.timer = Timer(METER_MIN_INTERVAL - (now - gate.sent_at), self._flush_meter_reading, (device_id,))
                    gate.timer.daemon = True
                    gate.timer.start()
                return
            if gate.timer is not None:
                gate.timer.cancel()
                gate.timer = None
            gate.sent_at = now
        self._send_command(make_meter_reading_command(device_id, watts))

    def _flush_meter_reading(self, device_id: str):
        """Send the latest reading that came in while the last one was too recent."""
        try:
            with self._meter_lock:
                gate = self._meter_gates.get(device_id)
                if gate is None or gate.timer is None:
                    return
                gate.timer = None
                gate.sent_at = time.monotonic()
                watts = gate.watts
            self._send_command(make_meter_reading_command(device_id, watts))
        except Exception:  # never raise in a timer
            LOG.exception("Passing the meter reading failed")

    def _schedule_meter_tick(self):
        if not self._meter_enabled() or getattr(self, "_stopped", False):
            return

        def tick():
            try:
                self._send_meter_reading(keepalive=True)
            except Exception:  # never let the timer die
                LOG.exception("Passing the meter reading failed")
            self._schedule_meter_tick()

        self._meter_timer = Timer(METER_TICK, tick)
        self._meter_timer.daemon = True
        self._meter_timer.start()

    def _stop_meter(self):
        if self._meter_timer:
            self._meter_timer.cancel()
        with self._meter_lock:
            for gate in self._meter_gates.values():
                if gate.timer is not None:
                    gate.timer.cancel()
                    gate.timer = None
        if self._meter_active and self.on_command:
            # Hand control back to the device right away instead of after two minutes
            try:
                self._send_command(make_meter_reading_command(settings.METER_DEVICE, None))
            except Exception:
                LOG.exception("Withdrawing the meter reading failed")
            self._meter_active = False

    def _warn_once(self, key: str, message: str, *args):
        if key not in self._meter_warned:
            self._meter_warned.add(key)
            LOG.warning(message, *args)

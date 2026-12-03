"""Runtime statistics of the bridge, shown on the GroBro device in Home Assistant."""

from __future__ import annotations

import time
from collections.abc import Callable
from threading import Lock

from grobro.support import UNKNOWN_FRAMES_PER_DEVICE, FrameRecorder


class BridgeStats:
    """Counts what the device side receives. Shared by both clients, so it is thread safe."""

    def __init__(self):
        self._lock = Lock()
        self.started_at = time.time()
        self.source_connected = False
        self.messages = 0
        self.decode_errors = 0
        self._devices: dict[str, dict] = {}
        # Last register frames per device, for the support bundle
        self.frames = FrameRecorder()
        # Modbus frames the Growatt Cloud sent to the devices, to see what it changes (#194)
        self.cloud_frames = FrameRecorder()
        # Messages GroBro doesn't decode, to find values it doesn't read yet (#281)
        self.unknown_frames = FrameRecorder(UNKNOWN_FRAMES_PER_DEVICE)
        # Per device what the built-in device broker saw, set by its transport (DEVICE_BROKER=builtin)
        self.device_broker_info: Callable[[], dict[str, dict]] | None = None
        self.last_support_bundle: str | None = None
        # TLS certificate of the device broker, see certcheck.py. None: not checked (no TLS)
        self.certificate_check = False
        self.broker_certificate: dict | None = None

    def message_received(self, device_id: str):
        with self._lock:
            self.messages += 1
            device = self._devices.setdefault(device_id, {"messages": 0})
            device["messages"] += 1
            device["last_seen"] = time.time()

    def decode_error(self, device_id: str | None = None):
        with self._lock:
            self.decode_errors += 1
            if device_id:
                device = self._devices.setdefault(device_id, {"messages": 0})
                device["decode_errors"] = device.get("decode_errors", 0) + 1

    def set_source_connected(self, connected: bool):
        with self._lock:
            self.source_connected = connected

    def devices(self) -> dict[str, dict]:
        with self._lock:
            return {device_id: dict(info) for device_id, info in self._devices.items()}

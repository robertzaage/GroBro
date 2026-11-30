"""Clock sync of the devices: the Sync Time button, AUTO_TIME_SYNC and the Auto Time Sync switch.

AUTO_TIME_SYNC is the default of every device. The Auto Time Sync switch of a device overrides
it, and its setting is persisted in time_sync.json, so it survives restarts.
"""

from __future__ import annotations

import json
import logging
import os
import time
from datetime import datetime, timedelta
from threading import Lock, Timer

from grobro import settings
from grobro.ha.base import ClientState
from grobro.model.growatt_registers import get_known_registers

LOG = logging.getLogger(__name__)

FILE_NAME = "time_sync.json"
SWITCH_NAME = "auto_time_sync"


def _path() -> str:
    return os.path.join(settings.CONFIG_DIR, FILE_NAME)


def supports_time_sync(device_id: str) -> bool:
    """Devices with the system time config register 31."""
    known_registers = get_known_registers(device_id)
    if not known_registers:
        return False
    return any(reg.growatt.register_no == 31 for reg in known_registers.config_registers.values())


class TimeSyncMixin(ClientState):
    _time_sync_overrides: dict[str, bool]
    _time_sync_lock: Lock
    # Devices whose switch state was published on this connection, it is retained
    _time_sync_state_sent: set[str]

    def _init_time_sync(self) -> None:
        self._time_sync_timer: Timer | None = None
        self._last_message_at: dict[str, float] = {}
        self._time_sync_lock = Lock()
        self._time_sync_state_sent = set()
        self._time_sync_overrides = {}
        self._last_time_sync = {}
        try:
            with open(_path(), encoding="utf-8") as f:
                data = json.load(f)
        except FileNotFoundError:
            data = {}
        except (OSError, ValueError) as e:
            LOG.warning("Reading %s failed: %s", _path(), e)
            data = {}
        if isinstance(data, dict):
            self._time_sync_overrides = {k: v for k, v in data.items() if isinstance(v, bool)}
        # Always scheduled, the switch can turn the sync on for single devices
        self._schedule_time_sync()

    def auto_time_sync_enabled(self, device_id: str) -> bool:
        return self._time_sync_overrides.get(device_id, settings.AUTO_TIME_SYNC)

    def _set_auto_time_sync(self, device_id: str, enabled: bool) -> None:
        with self._time_sync_lock:
            self._time_sync_overrides[device_id] = enabled
            data = dict(self._time_sync_overrides)
            try:
                tmp = f"{_path()}.tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(data, f, indent=2, sort_keys=True)
                os.replace(tmp, _path())
            except OSError as e:
                LOG.warning("Saving %s failed: %s", _path(), e)
        LOG.info("Auto time sync of %s %s", device_id, "on" if enabled else "off")
        self._publish_time_sync_state(device_id)
        if enabled and self._is_awake(device_id):
            self._sync_time(device_id)

    def _handle_time_sync_switch(self, device_id: str, payload: str) -> None:
        if payload in ("ON", "OFF") and supports_time_sync(device_id):
            self._set_auto_time_sync(device_id, payload == "ON")

    def _publish_time_sync_state(self, device_id: str) -> None:
        topic = f"{settings.HA_BASE_TOPIC}/switch/grobro/{device_id}/{SWITCH_NAME}/get"
        self._client.publish(topic, "ON" if self.auto_time_sync_enabled(device_id) else "OFF", retain=True)
        self._time_sync_state_sent.add(device_id)

    def _publish_time_sync_state_once(self, device_id: str) -> None:
        if device_id not in self._time_sync_state_sent and supports_time_sync(device_id):
            self._publish_time_sync_state(device_id)

    def _time_sync_component(self, device_id: str) -> dict:
        return {
            "platform": "switch",
            "name": "Auto Time Sync",
            "unique_id": f"grobro_{device_id}_{SWITCH_NAME}",
            "command_topic": f"{settings.HA_BASE_TOPIC}/switch/grobro/{device_id}/{SWITCH_NAME}/set",
            "state_topic": f"{settings.HA_BASE_TOPIC}/switch/grobro/{device_id}/{SWITCH_NAME}/get",
            "entity_category": "config",
            "icon": "mdi:clock-check-outline",
        }

    def _schedule_time_sync(self) -> None:
        now = datetime.now()
        candidates = [now.replace(hour=h, minute=0, second=0, microsecond=0) for h in settings.TIME_SYNC_HOURS]
        candidates += [c + timedelta(days=1) for c in candidates]
        next_sync = min(c for c in candidates if c > now)
        self._time_sync_timer = Timer((next_sync - now).total_seconds(), self._scheduled_time_sync)
        self._time_sync_timer.daemon = True
        self._time_sync_timer.start()

    def _scheduled_time_sync(self) -> None:
        # Runs in a timer thread, which must not die
        try:
            for device_id in list(self._discovery_cache):
                if self.auto_time_sync_enabled(device_id) and self._is_awake(device_id):
                    self._sync_time(device_id)
        except Exception as e:
            LOG.error("Time sync failed: %s", e)
        if not self._stopped:
            self._schedule_time_sync()

    def _is_awake(self, device_id: str) -> bool:
        """A device asleep, like a NEO at night, would never receive the time. It gets it when it wakes up."""
        last = self._last_message_at.get(device_id)
        return last is not None and time.monotonic() - last < settings.TIME_SYNC_WAKE_GAP

    def _sync_time(self, device_id: str) -> None:
        if not self.on_config_command or not supports_time_sync(device_id):
            return
        LOG.info("Synchronizing time of %s", device_id)
        self._last_time_sync[device_id] = time.time()
        self.on_config_command(device_id, 31, datetime.now().strftime("%Y-%m-%d %H:%M:%S"))

    def _sync_time_on_wake(self, device_id: str) -> None:
        """Set the clock of a device that sends again after a pause, see TIME_SYNC_WAKE_GAP."""
        now = time.monotonic()
        last = self._last_message_at.get(device_id)
        self._last_message_at[device_id] = now
        if not self.auto_time_sync_enabled(device_id):
            return
        if last is None or now - last >= settings.TIME_SYNC_WAKE_GAP:
            self._sync_time(device_id)

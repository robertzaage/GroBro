"""Shared state of the Home Assistant client, declared once for the mixins.

`Client` (client.py) sets these attributes in its `__init__`. The mixins only use them, this
base class tells the type checker which attributes and methods they can rely on, and holds the
one helper they share.
"""

from __future__ import annotations

import logging
from collections import deque
from collections.abc import Callable
from threading import Lock, Timer
from typing import TYPE_CHECKING, Any

import paho.mqtt.client as mqtt

if TYPE_CHECKING:
    import grobro.model as model
    from grobro.stats import BridgeStats

LOG = logging.getLogger(__name__)


class ClientState:
    _client: mqtt.Client
    _stats: BridgeStats
    _stopped: bool

    # Callbacks to the device side, set by ha_bridge
    on_command: Callable[[Any], None] | None
    on_config_command: Callable[[str, int, str], None] | None
    on_config_read: Callable[[str, int], None] | None

    # Devices
    _config_cache: dict[str, model.DeviceConfig]
    _discovery_cache: list[str]
    _discovery_payload_cache: dict[str, str]
    _migrated_devices: set[str]
    _combined_firmware_versions: dict[str, str]
    _neo_pv_count: dict[str, int]
    _device_timers: dict[str, Timer]

    # States
    _last_states: dict[str, str]
    _holding_values: dict[tuple[str, str], str]
    _last_energy_values: dict[tuple[str, str], float]
    _status_inputs: dict[str, dict]
    _fault_states: dict[str, tuple[int, set[str]]]

    # KEEP_LAST_VALUES
    _value_cache: dict[str, dict]
    _value_miss_counts: dict[str, dict[str, int]]
    _value_cache_dirty: set[str]
    _value_cache_saved_at: dict[str, float]

    # Config reads and timers
    _config_read_queues: dict[str, deque[int]]
    _config_read_inflight: dict[str, int]
    _config_read_timers: dict[str, Timer]
    _config_read_answered: set[str]
    _config_read_lock: Lock
    _read_all_seen: set[str]
    # When the settings of a device were last read and its clock last set (time.time()), for the support bundle
    _last_read_all: dict[str, float]
    # When each device last sent its values, so the hourly read skips devices that are off
    _last_values_at: dict[str, float]
    _last_time_sync: dict[str, float]
    _read_all_timer: Timer | None
    _time_sync_timer: Timer | None
    _last_message_at: dict[str, float]
    _bridge_timer: Timer | None
    _update_timer: Timer | None

    def _send_command(self, command) -> None:
        """Send a Modbus command to a device, through the device side wired up in ha_bridge."""
        if self.on_command is None:
            LOG.warning("Not connected to the device side, dropping %s", command)
            return
        self.on_command(command)

    if TYPE_CHECKING:
        # Implemented by Client or another mixin
        def _save_config(self, config: model.DeviceConfig, path: str) -> None: ...
        def _reset_device_timer(self, device_id: str) -> None: ...
        def _publish_availability(self, device_id: str, online: bool) -> None: ...
        def _publish_device_discovery(self, device_id: str, effective_max_bat: int | None = None) -> None: ...
        def _fill_in_last_values(
            self, device_id: str, known_registers, raw_payload: dict, payload: dict, absent_keys: set[str], effective_max_bat: int
        ) -> None: ...
        def _maybe_save_value_cache(self, device_id: str) -> None: ...
        def _save_value_cache(self, device_id: str) -> None: ...
        def _read_all_once_seen(self, device_id: str) -> None: ...
        def _bridge_topic(self, name: str) -> str: ...
        def _sync_time_on_wake(self, device_id: str) -> None: ...
        def _handle_time_sync_switch(self, device_id: str, payload: str) -> None: ...
        def _time_sync_component(self, device_id: str) -> dict: ...
        def _publish_time_sync_state_once(self, device_id: str) -> None: ...
        def auto_time_sync_enabled(self, device_id: str) -> bool: ...
        def _handle_bridge_command(self, cmd_type: str, cmd_name: str, payload: str = "") -> None: ...
        def _write_meter_reading(self, device_id: str, watts: int | None) -> None: ...

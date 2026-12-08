"""MQTT connection to Home Assistant.

The client itself only holds the connection, availability and the persisted device
configs. The other parts live in mixins:
- discovery.py: Home Assistant device discovery
- state.py: input and holding register values as states
- value_cache.py: KEEP_LAST_VALUES
- commands.py: commands from Home Assistant and config reads
- time_sync.py: clock sync of the devices, AUTO_TIME_SYNC and the Auto Time Sync switch
- bridge.py: the GroBro device itself
"""

from __future__ import annotations

import logging
import os
from collections import deque
from collections.abc import Callable
from threading import Lock, Timer

import paho.mqtt.client as mqtt

import grobro.model as model
from grobro import detection, settings
from grobro.ha.bridge import BridgeMixin
from grobro.ha.commands import COMMAND_PLATFORMS, CommandsMixin
from grobro.ha.discovery import DiscoveryMixin
from grobro.ha.meter import MeterMixin
from grobro.ha.state import StateMixin
from grobro.ha.time_sync import TimeSyncMixin
from grobro.ha.update import UpdateMixin
from grobro.ha.value_cache import ValueCacheMixin
from grobro.model.device_config import CONFIG_REGISTER_FIELDS
from grobro.model.growatt_registers import get_known_registers
from grobro.model.modbus_function import GrowattModbusFunctionSingle
from grobro.stats import BridgeStats

LOG = logging.getLogger(__name__)


class Client(DiscoveryMixin, StateMixin, ValueCacheMixin, CommandsMixin, TimeSyncMixin, BridgeMixin, MeterMixin, UpdateMixin):
    on_command: Callable[[GrowattModbusFunctionSingle], None] | None = None
    on_config_command: Callable[[str, int, str], None] | None = None
    on_config_read: Callable[[str, int], None] | None = None
    on_config_read_response: Callable[[str, int], None] | None = None

    _client: mqtt.Client

    def __init__(self, mqtt_config: model.MQTTConfig, stats: BridgeStats | None = None):
        self._stats = stats or BridgeStats()
        self._bridge_timer: Timer | None = None
        self._stopped = False
        self._connected = False
        self._read_all_timer: Timer | None = None
        self._update_timer: Timer | None = None
        # Devices whose values were read once after they first sent data (READ_ALL_INTERVAL)
        self._read_all_seen: set[str] = set()
        self._last_read_all: dict[str, float] = {}
        self._last_values_at: dict[str, float] = {}
        self._init_meter()
        self._config_cache: dict[str, model.DeviceConfig] = {}
        self._discovery_cache: list[str] = []
        self._device_timers: dict[str, Timer] = {}
        self._last_energy_values: dict[tuple[str, str], float] = {}
        # Config read sequencing
        self._config_read_queues: dict[str, deque[int]] = {}
        self._config_read_inflight: dict[str, int] = {}
        self._config_read_timers: dict[str, Timer] = {}
        self._config_read_answered: set[str] = set()
        self._config_read_lock = Lock()

        # Setup target MQTT client for publishing
        LOG.info("Connecting to the Home Assistant broker at '%s:%s'", mqtt_config.host, mqtt_config.port)

        client_id_suffix = settings.MQTT_CLIENT_SUFFIX
        client_id = f"grobro-ha{('-' + client_id_suffix) if client_id_suffix else ''}"

        self._client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2,
            client_id=client_id
        )

        if mqtt_config.username and mqtt_config.password:
            self._client.username_pw_set(mqtt_config.username, mqtt_config.password)
        mqtt_config.configure_tls(self._client)
        self._client.will_set(settings.BRIDGE_AVAILABILITY_TOPIC, "offline", retain=True)
        self._last_states: dict[str, str] = {}
        self._init_time_sync()
        mqtt_config.connect(self._client, "Home Assistant broker")

        # Subscriptions are (re)established in _on_connect so they survive
        # broker restarts and reconnects (clean session drops them).
        self._client.on_message = self._on_message
        self._client.on_connect = self._on_connect
        self._client.on_disconnect = self._on_disconnect

        self._discovery_payload_cache: dict[str, str] = {}
        # Devices whose legacy per-entity discovery was already migrated, see _publish_device_discovery
        self._migrated_devices: set[str] = set()
        # Firmware versions of NOAH and NEXA devices, see compose_combined_firmware
        self._combined_firmware_versions: dict[str, str] = {}
        # Last published holding register values, needed to update packed registers
        self._holding_values: dict[tuple[str, str], str] = {}
        self._neo_pv_count: dict[str, int] = {}
        # Last known status, derating, fault and warning values per device, see STATUS_KEYS
        self._status_inputs: dict[str, dict] = {}
        # Last fault code and warnings per device, for the fault events
        self._fault_states: dict[str, tuple[int, set[str]]] = {}

        # Values to publish for keys missing from a payload, per device,
        # persisted to disk so they survive both GroBro and HA restarts.
        self._value_cache: dict[str, dict] = {}
        self._value_miss_counts: dict[str, dict[str, int]] = {}
        self._value_cache_dirty: set[str] = set()
        self._value_cache_saved_at: dict[str, float] = {}

        try:
            os.makedirs(settings.CONFIG_DIR, exist_ok=True)
        except OSError as e:
            LOG.warning("Creating the config dir %s failed, nothing is saved: %s", settings.CONFIG_DIR, e)

        # Detected devices first, the register maps decide what the value cache keeps
        detection.load()
        # Load from cached files
        cached_files = os.listdir(settings.CONFIG_DIR) if os.path.isdir(settings.CONFIG_DIR) else []
        for fname in cached_files:
            if fname.startswith("config_") and fname.endswith(".json"):
                config = model.DeviceConfig.from_file(os.path.join(settings.CONFIG_DIR, fname))
                if config:
                    self._config_cache[config.device_id] = config
        self._load_value_cache(cached_files)

    # ------------------- Lifecycle -------------------

    def start(self):
        self._client.loop_start()
        self._schedule_bridge_state()
        self._schedule_read_all()
        self._schedule_meter_tick()
        self._schedule_update_check()

    def stop(self):
        self._stopped = True
        for timer in (self._bridge_timer, self._time_sync_timer, self._read_all_timer, self._update_timer):
            if timer:
                timer.cancel()
        self._stop_meter()
        for device_id in list(self._value_cache_dirty):
            self._save_value_cache(device_id)
        # The broker doesn't send the last will on a clean disconnect
        try:
            self._client.publish(settings.BRIDGE_AVAILABILITY_TOPIC, "offline", retain=True).wait_for_publish(timeout=3)
        except (RuntimeError, ValueError) as e:
            LOG.warning("Publishing the offline state failed: %s", e)
        self._client.loop_stop()
        self._client.disconnect()

    # ------------------- Config Handling -------------------

    def set_config(self, device_id: str, config: model.DeviceConfig):
        config_path = os.path.join(settings.CONFIG_DIR, f"config_{device_id}.json")
        existing_config = model.DeviceConfig.from_file(config_path)
        if existing_config is None or existing_config != config:
            LOG.info("Saving the updated config of %s", device_id)
            self._save_config(config, config_path)
        else:
            LOG.debug("No config change for %s", device_id)
        self._config_cache[device_id] = config

        if device_id in self._discovery_cache:
            self._discovery_cache.remove(device_id)
        self._publish_device_discovery(device_id)
        self._publish_config_values(device_id, config)

    def _publish_config_values(self, device_id: str, config: model.DeviceConfig):
        """Fill the datalogger settings from its config message, so they don't stay unknown until a read."""
        known_registers = get_known_registers(device_id)
        if not known_registers:
            return
        for reg in known_registers.config_registers.values():
            register_no = reg.growatt.register_no
            field = CONFIG_REGISTER_FIELDS.get(register_no)
            value = getattr(config, field, None) if field and field != "password" else None
            if value not in (None, ""):
                if reg.growatt.data.data_type == "INT":
                    # The config message sends numbers as text, e.g. "-064" for the Wi-Fi signal
                    try:
                        value = int(value)
                    except (TypeError, ValueError):
                        pass
                topic = f"{settings.HA_BASE_TOPIC}/config/grobro/{device_id}/{register_no}/get"
                self._client.publish(topic, value, retain=True)

    def _save_config(self, config: model.DeviceConfig, path: str):
        try:
            config.to_file(path)
        except OSError as e:
            LOG.warning("Saving config %s failed: %s", path, e)

    # ------------------- MQTT Callbacks -------------------

    @property
    def connected(self) -> bool:
        return self._connected

    def _on_disconnect(self, client, userdata, flags, reason_code, properties):
        LOG.warning("Disconnected from the Home Assistant broker: %s", reason_code)
        self._connected = False

    def _on_connect(self, client, userdata, flags, reason_code, properties):
        self._connected = not getattr(reason_code, "is_failure", False)
        if self._connected:
            LOG.info("Connected to the Home Assistant broker")
        else:
            LOG.warning("Connecting to the Home Assistant broker failed: %s", reason_code)
        # A restarted broker may have lost the retained migration stubs, send them once more
        self._migrated_devices.clear()
        self._time_sync_state_sent.clear()
        self._client.publish(settings.BRIDGE_AVAILABILITY_TOPIC, "online", retain=True)
        self._client.subscribe(settings.HA_STATUS_TOPIC)
        self._subscribe_commands()
        self._subscribe_meter()
        self._publish_bridge_discovery()
        self._publish_bridge_state()
        self._republish_cached_values()

    def _subscribe_commands(self):
        for cmd_type in COMMAND_PLATFORMS:
            for action in ["set", "read"]:
                topic = f"{settings.HA_BASE_TOPIC}/{cmd_type}/grobro/+/+/{action}"
                self._client.subscribe(topic)

    def _on_message(self, client, userdata, msg: mqtt.MQTTMessage):
        # paho stops its network loop on an exception in a callback, so nothing may escape
        try:
            if self._is_meter_topic(msg.topic):
                self._handle_meter_message(bytes(msg.payload))
                return
            if msg.topic == settings.HA_STATUS_TOPIC:
                if msg.payload.decode(errors="ignore").strip() == "online":
                    self._republish_after_ha_restart()
                return
            self._handle_command(msg)
        except Exception:
            LOG.exception("Handling %s failed", msg.topic)

    def _republish_after_ha_restart(self):
        """Home Assistant restarted: send discovery and the last states again."""
        LOG.info("Home Assistant came online, republishing discovery and states")
        self._publish_bridge_discovery()
        self._publish_bridge_state()
        for device_id in list(self._discovery_cache):
            # Republish without clearing, so Home Assistant keeps the device
            self._discovery_payload_cache.pop(device_id, None)
            self._publish_device_discovery(device_id)
        for topic, state_str in list(self._last_states.items()):
            self._client.publish(topic, state_str, retain=settings.PUBLISH_SENSORS_RETAINED)

    # ------------------- Availability -------------------

    def _reset_device_timer(self, device_id: str):
        def set_device_unavailable(d_id: str):
            LOG.warning("No data from %s for %s seconds, marking it unavailable", d_id, settings.DEVICE_TIMEOUT)
            self._publish_offline_values(d_id)
            self._publish_availability(d_id, False)

        if device_id in self._device_timers:
            self._device_timers[device_id].cancel()

        timer = Timer(settings.DEVICE_TIMEOUT, set_device_unavailable, args=[device_id])
        timer.daemon = True
        self._device_timers[device_id] = timer
        timer.start()

    def _publish_availability(self, device_id: str, online: bool):
        LOG.debug("Set device %s availability: %s", device_id, online)
        if (not online and not settings.AVAILABILITY_SENSOR) or online:
            self._client.publish(
                f"{settings.HA_BASE_TOPIC}/grobro/{device_id}/availability",
                "online" if online else "offline",
                retain=True,
            )
        if settings.AVAILABILITY_SENSOR:
            self._client.publish(
                f"{settings.HA_BASE_TOPIC}/grobro/{device_id}/online",
                "ON" if online else "OFF",
                retain=settings.PUBLISH_SENSORS_RETAINED,
            )

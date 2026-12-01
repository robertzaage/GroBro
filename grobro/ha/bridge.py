"""The GroBro device in Home Assistant: version, broker connection and the devices it sees."""

from __future__ import annotations

import json
import logging
import os
from datetime import UTC, datetime
from threading import Timer

from grobro import certcheck, settings, support, version
from grobro.ha.base import ClientState
from grobro.ha.time_sync import supports_time_sync
from grobro.model.growatt_registers import INVERTER_SERIALS, get_device_type_name

LOG = logging.getLogger(__name__)

BRIDGE_STATE_INTERVAL = 60


def bridge_id() -> str:
    """Identifier of the GroBro device, unique per instance (MQTT_CLIENT_SUFFIX)."""
    suffix = settings.MQTT_CLIENT_SUFFIX
    return f"grobro_bridge{('_' + suffix) if suffix else ''}"


def _iso(ts: float | None) -> str | None:
    if ts is None:
        return None
    return datetime.fromtimestamp(ts, UTC).isoformat(timespec="seconds")


class BridgeMixin(ClientState):
    """Publishes the GroBro device and refreshes its state every minute."""

    def _bridge_topic(self, name: str) -> str:
        return f"{settings.HA_BASE_TOPIC}/grobro/{bridge_id()}/{name}"

    def _bridge_device_info(self) -> dict:
        return {
            "identifiers": [bridge_id()],
            "name": "GroBro",
            "manufacturer": "GroBro",
            "model": "Growatt MQTT Bridge",
            "sw_version": version.VERSION,
        }

    def _publish_bridge_discovery(self):
        uid = bridge_id()
        state_topic = self._bridge_topic("state")
        components = {
            f"{uid}_version": {
                "platform": "sensor",
                "name": "Version",
                "value_template": "{{ value_json.version }}",
                "entity_category": "diagnostic",
                "icon": "mdi:tag-outline",
            },
            f"{uid}_source_connected": {
                "platform": "binary_sensor",
                "name": "Device Broker",
                "value_template": "{{ value_json.source_connected }}",
                "device_class": "connectivity",
                "entity_category": "diagnostic",
            },
            f"{uid}_devices": {
                "platform": "sensor",
                "name": "Devices",
                "value_template": "{{ value_json.devices }}",
                "json_attributes_topic": self._bridge_topic("devices"),
                "state_class": "measurement",
                "icon": "mdi:solar-power-variant",
            },
            f"{uid}_messages": {
                "platform": "sensor",
                "name": "Messages Received",
                "value_template": "{{ value_json.messages }}",
                "state_class": "total_increasing",
                "entity_category": "diagnostic",
                "icon": "mdi:message-processing-outline",
            },
            f"{uid}_decode_errors": {
                "platform": "sensor",
                "name": "Decode Errors",
                "value_template": "{{ value_json.decode_errors }}",
                "state_class": "total_increasing",
                "entity_category": "diagnostic",
                "icon": "mdi:alert-circle-outline",
            },
            f"{uid}_last_support_bundle": {
                "platform": "sensor",
                "name": "Last Support Bundle",
                "value_template": "{{ value_json.last_support_bundle | default('none', true) }}",
                "entity_category": "diagnostic",
                "icon": "mdi:file-document-outline",
            },
            f"{uid}_started": {
                "platform": "sensor",
                "name": "Started",
                "value_template": "{{ value_json.started }}",
                "device_class": "timestamp",
                "entity_category": "diagnostic",
            },
        }
        if self._stats.certificate_check:
            components[f"{uid}_certificate"] = {
                "platform": "sensor",
                "name": "Broker Certificate",
                "value_template": "{{ value_json.certificate | default('unknown', true) }}",
                "json_attributes_topic": self._bridge_topic("certificate"),
                "entity_category": "diagnostic",
                "icon": "mdi:certificate-outline",
            }
            components[f"{uid}_certificate_expires"] = {
                "platform": "sensor",
                "name": "Broker Certificate Expires",
                "value_template": "{{ value_json.certificate_expires }}",
                "device_class": "timestamp",
                "entity_category": "diagnostic",
            }
        for component_id, component in components.items():
            component["unique_id"] = component_id
            component["state_topic"] = state_topic
        components[f"{uid}_support_bundle"] = {
            "platform": "button",
            "name": "Create Support Bundle",
            "unique_id": f"{uid}_support_bundle",
            "command_topic": f"{settings.HA_BASE_TOPIC}/button/grobro/{uid}/support_bundle/set",
            "entity_category": "diagnostic",
            "icon": "mdi:lifebuoy",
        }
        components[f"{uid}_debug_logging"] = {
            "platform": "switch",
            "name": "Debug Logging",
            "unique_id": f"{uid}_debug_logging",
            "command_topic": f"{settings.HA_BASE_TOPIC}/switch/grobro/{uid}/debug_logging/set",
            "state_topic": state_topic,
            "value_template": "{{ value_json.debug_logging }}",
            "entity_category": "config",
            "icon": "mdi:bug-outline",
        }
        components[f"{uid}_update"] = self._update_component(uid)
        payload = {
            "dev": self._bridge_device_info(),
            "avty": [{"t": settings.BRIDGE_AVAILABILITY_TOPIC}],
            "o": {"name": "grobro", "sw": version.VERSION, "url": "https://github.com/robertzaage/GroBro"},
            "cmps": components,
        }
        self._client.publish(
            f"{settings.HA_BASE_TOPIC}/device/{uid}/config",
            json.dumps(payload, sort_keys=True, separators=(",", ":")),
            retain=True,
        )

    def _publish_bridge_state(self):
        stats = self._stats
        devices = stats.devices()
        state = {
            "version": version.VERSION,
            "source_connected": "ON" if stats.source_connected else "OFF",
            "devices": len(devices),
            "messages": stats.messages,
            "decode_errors": stats.decode_errors,
            "started": _iso(stats.started_at),
            "last_support_bundle": os.path.basename(stats.last_support_bundle) if stats.last_support_bundle else None,
            "debug_logging": "ON" if support.debug_logging() else "OFF",
        }
        attributes = {}
        # With the built-in device broker: whether a device is logged in right now, also one
        # that is connected but sends nothing
        broker_info = stats.device_broker_info() if stats.device_broker_info else {}
        for device_id in sorted(set(devices) | set(broker_info)):
            info = devices.get(device_id, {})
            entry = {
                "type": get_device_type_name(device_id),
                "last_seen": _iso(info.get("last_seen")),
                "messages": info.get("messages", 0),
                "decode_errors": info.get("decode_errors", 0),
            }
            if device_id in INVERTER_SERIALS:
                entry["inverter_serial"] = INVERTER_SERIALS[device_id]
            if device_id in broker_info:
                connected = broker_info[device_id].get("connected", False)
                entry["connected"] = connected
                entry["connected_since"] = _iso(broker_info[device_id].get("connected_since")) if connected else None
            attributes[device_id] = entry
        certificate = certcheck.for_devices(stats.broker_certificate, self.devices_verify_certificate())
        if stats.certificate_check:
            state["certificate"] = certificate.get("status") if certificate else None
            state["certificate_expires"] = certificate.get("expires") if certificate else None
        self._client.publish(self._bridge_topic("state"), json.dumps(state, sort_keys=True), retain=True)
        if certificate is not None:
            self._client.publish(self._bridge_topic("certificate"), json.dumps(certificate, sort_keys=True), retain=True)
        self._client.publish(self._bridge_topic("devices"), json.dumps(attributes, sort_keys=True), retain=True)

    def devices_verify_certificate(self) -> bool | None:
        """Whether the devices verify the broker certificate, see certcheck.devices_verify."""
        hosts = [config.remote_ip or config.remote_url for config in list(self._config_cache.values())]
        return certcheck.devices_verify(hosts)

    def _bundle_device_details(self) -> dict[str, dict]:
        """Per device: datalogger firmware and model, last settings read and clock sync."""
        details: dict[str, dict] = {}
        devices = set(self._config_cache) | set(self._last_read_all) | set(self._last_time_sync)
        for device_id in devices:
            entry: dict = {
                "last_read_all": support.iso(self._last_read_all.get(device_id)),
                "last_time_sync": support.iso(self._last_time_sync.get(device_id)),
            }
            if supports_time_sync(device_id):
                entry["auto_time_sync"] = self.auto_time_sync_enabled(device_id)
            config = self._config_cache.get(device_id)
            if config:
                entry["datalogger"] = support.datalogger_details(config)
            details[device_id] = entry
        return details

    def _handle_bridge_command(self, cmd_type: str, cmd_name: str, payload: str = ""):
        if cmd_type == "switch" and cmd_name == "debug_logging":
            if payload in ("ON", "OFF"):
                support.set_debug_logging(payload == "ON")
                self._publish_bridge_state()
            return
        if cmd_type != "button" or cmd_name != "support_bundle":
            return
        bundle = support.build_bundle(
            self._stats, dict(self._last_states), dict(self._holding_values), self._bundle_device_details()
        )
        path = support.write_bundle(bundle)
        if path:
            self._stats.last_support_bundle = path
            self._publish_bridge_state()

    def _schedule_bridge_state(self):
        if getattr(self, "_stopped", False):
            return

        def refresh():
            try:
                self._publish_bridge_state()
            except Exception as e:  # never let the refresh timer die
                LOG.error("Publishing the bridge state failed: %s", e)
            self._schedule_bridge_state()

        timer = Timer(BRIDGE_STATE_INTERVAL, refresh)
        timer.daemon = True
        self._bridge_timer = timer
        timer.start()

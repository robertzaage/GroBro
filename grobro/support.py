"""Support bundle: one anonymized file with what is needed to analyze a device in an issue.

Only Modbus register frames are kept, never the datalogger config (Wi-Fi, IP addresses,
broker settings). With GROWATT_CLOUD, also the Modbus frames the cloud sent to the devices.
Messages GroBro doesn't decode are kept with all text in them masked, they could hold anything. Serials of devices, inverters and battery packs are masked in all values
and frames, keeping their first characters so the device family stays recognizable.
"""

from __future__ import annotations

import json
import logging
import os
import platform
import re
from collections import deque
from datetime import UTC, datetime
from threading import Lock

from grobro import addon, settings, version
from grobro.certcheck import _is_ip as is_ip
from grobro.model.growatt_registers import (
    DETECTED_DEVICES,
    INVERTER_SERIALS,
    get_device_type_name,
)

LOG = logging.getLogger(__name__)

FRAMES_PER_DEVICE = 50
UNKNOWN_FRAMES_PER_DEVICE = 20
LOG_LINES = 300
LOG_FORMAT = "%(asctime)s [%(levelname)s] %(message)s"
IPV4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
# A firmware version such as 4.0.2.6 looks like an IPv4 address
VERSION_CONTEXT = re.compile(r"(?:^|[\s(])(?:sw_|fw_|hw_|datalogger_)?version\s*=\s*$", re.IGNORECASE)
KEEP_PREFIX = 4
# Serial-like ASCII runs in raw frames, e.g. battery serials the published state doesn't show
SERIAL_RUN = re.compile(rb"[A-Za-z0-9]{8,}")
# Any text in unknown messages: Wi-Fi names, passwords, hosts
TEXT_RUN = re.compile(rb"[\x20-\x7e]{4,}")
# Transaction id, protocol, length and msg type, the rest of an unknown message is masked
HEADER_SIZE = 8

# Options without secrets, hosts or serials
SAFE_SETTINGS = (
    "LOG_LEVEL", "HA_BASE_TOPIC", "PUBLISH_SENSORS_RETAINED", "DEVICE_TIMEOUT", "AVAILABILITY_SENSOR",
    "MAX_SLOTS", "MAX_BAT", "FILTER_DATA_GLITCHES", "KEEP_BATTERY_POSITION", "KEEP_LAST_VALUES",
    "AUTO_TIME_SYNC", "TIME_SYNC_HOURS", "READ_ALL_INTERVAL", "METER_JSON_PATH", "METER_INVERT", "GROWATT_CLOUD_ENABLED", "GROWATT_CLOUD_CONFIG_FILTER", "DUMP_MESSAGES",
    "DEVICE_BROKER", "DEVICE_BROKER_PORT",
)


class FrameRecorder:
    """The last register frames of every device, kept in memory for the support bundle."""

    def __init__(self, maxlen: int = FRAMES_PER_DEVICE):
        self._lock = Lock()
        self._maxlen = maxlen
        self._frames: dict[str, deque] = {}

    def record(self, device_id: str, frame: bytes):
        with self._lock:
            frames = self._frames.setdefault(device_id, deque(maxlen=self._maxlen))
            frames.append((datetime.now(UTC).isoformat(timespec="seconds"), bytes(frame)))

    def frames(self) -> dict[str, list[tuple[str, bytes]]]:
        with self._lock:
            return {device_id: list(frames) for device_id, frames in self._frames.items()}


class LogRecorder(logging.Handler):
    """The last log lines (INFO and above), kept in memory for the support bundle."""

    def __init__(self, maxlen: int = LOG_LINES):
        super().__init__(level=logging.INFO)
        self._lines: deque[str] = deque(maxlen=maxlen)
        self.setFormatter(logging.Formatter(LOG_FORMAT))

    def emit(self, record: logging.LogRecord):
        try:
            self._lines.append(self.format(record))
        except Exception:  # logging must never fail
            self.handleError(record)

    def lines(self) -> list[str]:
        return list(self._lines)


LOG_RECORDER = LogRecorder()

# Console level from LOG_LEVEL, restored when the Debug Logging switch is turned off
_console_level = logging.ERROR


def init_console_level(level: int) -> None:
    global _console_level
    _console_level = level


def debug_logging() -> bool:
    return logging.getLogger().getEffectiveLevel() <= logging.DEBUG


def set_debug_logging(on: bool) -> None:
    """Switch the console log to DEBUG and back to LOG_LEVEL, or ERROR if that is DEBUG.

    The support bundle keeps INFO lines: debug lines contain raw frames, whose serials and
    network settings the anonymizer can't mask.
    """
    level = logging.DEBUG if on else (_console_level if _console_level > logging.DEBUG else logging.ERROR)
    # Logged while debug is on, so the console shows where the debug output starts and ends
    if not on:
        LOG.debug("Debug logging off")
    root = logging.getLogger()
    for handler in root.handlers:
        if handler is not LOG_RECORDER:
            handler.setLevel(level)
    root.setLevel(min(level, logging.INFO))
    if on:
        LOG.debug("Debug logging on")


class Anonymizer:
    """Replaces serials by masked values of the same length, so frames keep their layout."""

    def __init__(self):
        self._masks: dict[str, str] = {}
        # Other identifying values (hosts, user names), replaced by a placeholder in texts
        self._literals: dict[str, str] = {}

    def add_literal(self, value, placeholder: str) -> None:
        if isinstance(value, str) and len(value.strip()) > 2:
            self._literals[value.strip()] = placeholder

    def log_line(self, line: str) -> str:
        """Mask a log line: serials, configured hosts and user names, IP addresses."""
        line = self.text(line)
        for value in sorted(self._literals, key=len, reverse=True):
            line = line.replace(value, self._literals[value])

        def mask_ip(match: re.Match[str]) -> str:
            # A firmware version like 4.0.2.6 is not an IP address
            before = match.string[max(0, match.start() - 40) : match.start()]
            return match.group(0) if VERSION_CONTEXT.search(before) else "<ip>"

        return IPV4.sub(mask_ip, line)

    def add(self, serial) -> None:
        if not isinstance(serial, str):
            return
        serial = serial.strip("\x00 ")
        if len(serial) <= KEEP_PREFIX or serial in self._masks or not serial.isalnum():
            return
        number = str(len(self._masks) + 1)
        filler = max(0, len(serial) - KEEP_PREFIX - len(number))
        self._masks[serial] = (serial[:KEEP_PREFIX] + "X" * filler + number)[: len(serial)]

    def text(self, value: str) -> str:
        # Longest first, a serial can contain another one
        for serial in sorted(self._masks, key=len, reverse=True):
            value = value.replace(serial, self._masks[serial])
        return value

    def frame(self, frame: bytes) -> bytes:
        for serial in sorted(self._masks, key=len, reverse=True):
            frame = frame.replace(serial.encode("ascii"), self._masks[serial].encode("ascii"))
        return frame


def _mask_text(frame: bytes) -> bytes:
    """Replace all text after the msg type by X, serials included, numbers keep their place."""
    body = TEXT_RUN.sub(lambda m: b"X" * len(m.group(0)), frame[HEADER_SIZE:])
    return frame[:HEADER_SIZE] + body


def iso(ts: float | None) -> str | None:
    return datetime.fromtimestamp(ts, UTC).isoformat(timespec="seconds") if ts else None


# Datalogger config fields without network settings (Wi-Fi, IP, MAC, broker host)
DATALOGGER_FIELDS = ("sw_version", "hw_version", "model_id", "device_type", "protocol_version", "data_interval")


def datalogger_details(config) -> dict:
    """Firmware and model of a datalogger, and whether its broker is an IP address or a hostname."""
    details = {field: getattr(config, field, None) for field in DATALOGGER_FIELDS}
    details = {key: value for key, value in details.items() if value not in (None, "")}
    host = getattr(config, "remote_ip", None) or getattr(config, "remote_url", None)
    if host:
        details["broker_set_as"] = "ip" if is_ip(host) else "hostname"
    return details


def certificate_details(result: dict | None) -> dict | None:
    """The certificate check without the names in the chain, they contain the domain."""
    if not result:
        return None
    keep = ("status", "days_left", "expires", "key_type", "root_included", "verified_by_devices")
    details = {key: result.get(key) for key in keep if key in result}
    if result.get("chain") is not None:
        details["chain_length"] = len(result["chain"])
    return details


def _broker_details(info: dict) -> dict:
    """What the built-in device broker saw of a device, with readable times."""
    details = dict(info)
    for key in ("connected_since", "last_disconnect"):
        if key in details:
            details[key] = iso(details[key])
    return details


def environment(stats) -> dict:
    now = datetime.now().astimezone()
    return {
        "addon": settings.RUNNING_AS_ADDON,
        "python": platform.python_version(),
        "machine": platform.machine(),
        "time_zone": os.getenv("TZ") or now.tzname(),
        "local_time": now.isoformat(timespec="seconds"),
        "started": iso(stats.started_at),
        "device_broker_connected": stats.source_connected,
    }


def _string_values(state: dict) -> list[str]:
    return [value for value in state.values() if isinstance(value, str)]


def _serial_runs(frame: bytes) -> list[str]:
    """ASCII runs in a frame that look like a serial: letters and digits mixed."""
    runs = []
    for match in SERIAL_RUN.findall(frame):
        run = match.decode("ascii")
        if any(c.isdigit() for c in run) and any(c.isalpha() for c in run):
            runs.append(run)
    return runs


def _mask(value, anonymizer: Anonymizer):
    """Mask the strings in a JSON-like value, numbers stay numbers."""
    if isinstance(value, str):
        return anonymizer.text(value)
    if isinstance(value, dict):
        return {key: _mask(item, anonymizer) for key, item in value.items()}
    if isinstance(value, list):
        return [_mask(item, anonymizer) for item in value]
    return value


def build_bundle(
    stats,
    last_states: dict[str, str],
    holding_values: dict[tuple[str, str], str],
    device_details: dict[str, dict] | None = None,
) -> dict:
    """Collect the bundle. last_states and holding_values are the HA client's caches, device_details
    the per device additions of the HA client (datalogger, last read and sync)."""
    device_details = device_details or {}
    broker_info = stats.device_broker_info() if getattr(stats, "device_broker_info", None) else {}
    frames = stats.frames.frames()
    cloud_frames = stats.cloud_frames.frames()
    unknown_frames = stats.unknown_frames.frames()
    devices = stats.devices()
    device_ids = sorted(
        set(devices) | set(frames) | set(cloud_frames) | set(unknown_frames) | set(device_details) | set(broker_info)
    )

    states: dict[str, dict] = {}
    for device_id in device_ids:
        raw = last_states.get(f"{settings.HA_BASE_TOPIC}/grobro/{device_id}/state")
        try:
            state = json.loads(raw) if raw else {}
        except ValueError:
            state = {}
        # Pieces of serials, the combined serials are kept and masked
        states[device_id] = {key: value for key, value in state.items() if "_ser_part_" not in key and not key.startswith("ser_part_")}

    anonymizer = Anonymizer()
    for device_id in device_ids:
        anonymizer.add(device_id)
        anonymizer.add(INVERTER_SERIALS.get(device_id))
        for _, frame in frames.get(device_id, []) + cloud_frames.get(device_id, []):
            # Device serial and the inverter serial in the metadata of register frames
            anonymizer.add(frame[8:38].split(b"\x00")[0].decode("ascii", errors="ignore"))
            anonymizer.add(frame[38:68].split(b"\x00")[0].decode("ascii", errors="ignore"))
            # Battery serials and others the published state may not contain (MAX_BAT,
            # serial parts, values of another frame type)
            for run in _serial_runs(frame[68:]):
                anonymizer.add(run)
        for value in _string_values(states[device_id]):
            # Battery serials and similar identifiers
            if any(c.isdigit() for c in value):
                anonymizer.add(value)

    bundle_devices = {}
    for device_id in device_ids:
        info = devices.get(device_id, {})
        inverter_serial = INVERTER_SERIALS.get(device_id)
        holding = {name: value for (dev, name), value in sorted(holding_values.items()) if dev == device_id}
        bundle_devices[anonymizer.text(device_id)] = {
            "type": get_device_type_name(device_id),
            "detected_by_inverter": device_id in DETECTED_DEVICES,
            "inverter_serial": anonymizer.text(inverter_serial) if inverter_serial else None,
            "messages": info.get("messages", 0),
            "decode_errors": info.get("decode_errors", 0),
            "last_seen": iso(info.get("last_seen")),
            "state": _mask(states[device_id], anonymizer),
            "holding_registers": _mask(holding, anonymizer),
            **_mask(device_details.get(device_id, {}), anonymizer),
            **({"device_broker": _broker_details(broker_info[device_id])} if device_id in broker_info else {}),
            "frames": [
                {"time": ts, "hex": anonymizer.frame(frame).hex()}
                for ts, frame in frames.get(device_id, [])
            ],
            "cloud_frames": [
                {"time": ts, "hex": anonymizer.frame(frame).hex()}
                for ts, frame in cloud_frames.get(device_id, [])
            ],
            "unknown_frames": [
                {"time": ts, "hex": _mask_text(anonymizer.frame(frame)).hex()}
                for ts, frame in unknown_frames.get(device_id, [])
            ],
        }

    for prefix in ("SOURCE", "TARGET", "FORWARD"):
        anonymizer.add_literal(os.getenv(f"{prefix}_MQTT_HOST"), f"<{prefix.lower()}-host>")
        anonymizer.add_literal(os.getenv(f"{prefix}_MQTT_USER"), f"<{prefix.lower()}-user>")
        anonymizer.add_literal(os.getenv(f"{prefix}_MQTT_PASS"), "<password>")

    return {
        "grobro_version": version.VERSION,
        "generated": datetime.now(UTC).isoformat(timespec="seconds"),
        "settings": {
            **{name: getattr(settings, name, None) for name in SAFE_SETTINGS},
            # Facts instead of values: certificate paths can name a domain, the allow list holds serials
            "DEVICE_BROKER_OWN_CERT": bool(settings.DEVICE_BROKER_CERT),
            "DEVICE_BROKER_ALLOW_COUNT": len(settings.DEVICE_BROKER_ALLOW),
            "TARGET_FROM_HOME_ASSISTANT": addon.using_service,
        },
        "environment": environment(stats),
        "broker_certificate": certificate_details(stats.broker_certificate),
        "messages": stats.messages,
        "decode_errors": stats.decode_errors,
        "devices": bundle_devices,
        "log": [anonymizer.log_line(line) for line in LOG_RECORDER.lines()],
    }


def write_bundle(bundle: dict) -> str | None:
    """Write the bundle to CONFIG_DIR/support and return the file path."""
    directory = os.path.join(settings.CONFIG_DIR, "support")
    name = f"grobro-support-{datetime.now().strftime('%Y%m%d-%H%M%S')}.json"
    path = os.path.join(directory, name)
    try:
        os.makedirs(directory, exist_ok=True)
        with open(path, "w") as f:
            json.dump(bundle, f, indent=2, sort_keys=True, default=str)
    except OSError as e:
        LOG.error("Writing the support bundle failed: %s", e)
        return None
    LOG.warning("Support bundle written to %s, check it before attaching it to an issue", path)
    return path

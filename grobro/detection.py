"""Persists the devices identified behind unknown or generic dataloggers and which have a meter.

Detection only happens with the first register message of a device. Without this file a
restart would publish the discovery with the fallback map first and change it once the
device is detected again, which makes Home Assistant delete and recreate the device.
"""

from __future__ import annotations

import json
import logging
import os
from threading import Lock

from grobro import settings
from grobro.model.growatt_registers import (
    DETECTED_DEVICES,
    INVERTER_SERIALS,
    KNOWN_MOD_REGISTERS,
    KNOWN_SPF_REGISTERS,
    KNOWN_SPH_REGISTERS,
    KNOWN_XH2_REGISTERS,
    METER_DEVICES,
)

LOG = logging.getLogger(__name__)

FILE_NAME = "detected_devices.json"

# Register maps a device can be detected as, by a stable name for the file
REGISTER_MAPS = {
    "xh2": KNOWN_XH2_REGISTERS,
    "mod": KNOWN_MOD_REGISTERS,
    "sph": KNOWN_SPH_REGISTERS,
    "spf": KNOWN_SPF_REGISTERS,
}

_lock = Lock()
_saved: dict = {}


def _path() -> str:
    return os.path.join(settings.CONFIG_DIR, FILE_NAME)


def snapshot() -> dict:
    map_names = {id(registers): name for name, registers in REGISTER_MAPS.items()}
    devices: dict[str, dict] = {}
    for device_id, (type_name, registers) in list(DETECTED_DEVICES.items()):
        map_name = map_names.get(id(registers))
        if map_name:
            devices.setdefault(device_id, {}).update({"type": type_name, "map": map_name})
    for device_id, serial in list(INVERTER_SERIALS.items()):
        devices.setdefault(device_id, {})["inverter_serial"] = serial
    for device_id in list(METER_DEVICES):
        devices.setdefault(device_id, {})["meter"] = True
    return devices


def load() -> None:
    """Restore the detected devices and inverter serials of the last run."""
    global _saved
    try:
        with open(_path(), encoding="utf-8") as f:
            devices = json.load(f)
    except FileNotFoundError:
        return
    except (OSError, ValueError) as e:
        LOG.warning("Reading %s failed: %s", _path(), e)
        return
    if not isinstance(devices, dict):
        return
    for device_id, info in devices.items():
        if not isinstance(info, dict):
            continue
        registers = REGISTER_MAPS.get(str(info.get("map")))
        if registers is not None and isinstance(info.get("type"), str):
            DETECTED_DEVICES.setdefault(device_id, (info["type"], registers))
        if isinstance(info.get("inverter_serial"), str):
            INVERTER_SERIALS.setdefault(device_id, info["inverter_serial"])
        if info.get("meter") is True:
            METER_DEVICES.add(device_id)
    with _lock:
        _saved = snapshot()


def save_if_changed() -> None:
    """Write the file when a device was detected or an inverter serial changed."""
    global _saved
    with _lock:
        current = snapshot()
        path = _path()
        if current == _saved and (not current or os.path.exists(path)):
            return
        try:
            tmp = f"{path}.tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(current, f, indent=2, sort_keys=True)
            os.replace(tmp, path)
            _saved = current
        except OSError as e:
            LOG.warning("Saving %s failed: %s", path, e)

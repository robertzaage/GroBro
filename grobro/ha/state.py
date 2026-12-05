"""Processing of input and holding register values into Home Assistant states."""

from __future__ import annotations

import json
import logging
import re
import time

from grobro import detection, settings
from grobro.ha.base import ClientState
from grobro.ha.firmware import _COMBINED_FIRMWARE_PREFIXES, compose_combined_firmware
from grobro.model.growatt_codes import fault_text, warning_keys, warning_texts
from grobro.model.growatt_registers import (
    METER_DEVICES,
    HomeAssistantHoldingRegisterInput,
    HomeAssistantInputRegister,
    get_known_registers,
)

LOG = logging.getLogger(__name__)


# Highest detected battery count per device (persisted with the value cache)
_MAX_BAT_CACHE: dict[str, int] = {}
# Devices whose payloads don't tell the battery count, all four are kept for them
_BAT_COUNT_UNKNOWN: set[str] = set()
# KEEP_BATTERY_POSITION: the slot every battery pack keeps, by its serial, per device
_BAT_SLOTS: dict[str, dict[str, int]] = {}
_LAST_BAT_MOVES: dict[str, dict[int, int]] = {}
_LAST_BAT_LAYOUT: dict[str, tuple] = {}
_BAT_KEY = re.compile(r"^(battery|bat_?)(\d+)")


def _detect_bat_count(payload: dict) -> int:
    bat_cnt = payload.get("bat_cnt")
    if isinstance(bat_cnt, int) and bat_cnt >= 1:
        return bat_cnt
    count = 1
    any_found = False
    for bat_num in range(2, 5):
        key = f"bat{bat_num}_ser_part_1"
        val = payload.get(key)
        if val is not None and str(val).strip():
            count += 1
            any_found = True
    if not any_found:
        return 4
    return count


def _can_detect_bat_count(device_id: str) -> bool:
    known_registers = get_known_registers(device_id)
    if not known_registers:
        return False
    return any(
        name == "bat_cnt" or (name.startswith("bat") and name.endswith("_ser_part_1"))
        for name in known_registers.input_registers
    )


def _has_bat_info(payload: dict) -> bool:
    bat_cnt = payload.get("bat_cnt")
    if isinstance(bat_cnt, int) and bat_cnt >= 1:
        return True
    return any(str(payload.get(f"bat{n}_ser_part_1") or "").strip() for n in range(2, 5))


def _resolve_max_bat(device_id: str, payload: dict | None = None) -> int:
    if isinstance(settings.MAX_BAT, int):
        return settings.MAX_BAT
    if payload is not None and _has_bat_info(payload):
        # The count only ever grows (and is persisted with the value cache):
        # a battery that stops reporting, e.g. because it was disconnected,
        # keeps its entities and last known values. Set MAX_BAT to drop it.
        c = max(_detect_bat_count(payload), _MAX_BAT_CACHE.get(device_id, 0))
        _MAX_BAT_CACHE[device_id] = c
        _BAT_COUNT_UNKNOWN.discard(device_id)
        return c
    if device_id in _MAX_BAT_CACHE:
        return _MAX_BAT_CACHE[device_id]
    if payload is not None:
        # Remembered, so a discovery without payload (config message, HA restart)
        # uses the same count and doesn't recreate the device
        _BAT_COUNT_UNKNOWN.add(device_id)
        return 4
    if device_id in _BAT_COUNT_UNKNOWN or not _can_detect_bat_count(device_id):
        return 4
    # No payload seen yet and no persisted count: assume a single battery.
    # Entities of further batteries are added once a payload reports them,
    # which (unlike removing entities again) leaves no orphans behind in HA.
    return 1


def _bat_count_known(device_id: str) -> bool:
    return isinstance(settings.MAX_BAT, int) or device_id in _MAX_BAT_CACHE


def meter_state_topic(device_id: str) -> str:
    return f"{settings.HA_BASE_TOPIC}/grobro/{device_id}/meter/state"


def map_enum_value(reg, value):
    """Text of an ENUM value with an INT_MAP, the value itself if there is none."""
    try:
        data = getattr(reg.growatt, "data", None)
        if not data or getattr(data, "data_type", None) != "ENUM":
            return value
        enum_opts = getattr(data, "enum_options", None)
        if not enum_opts or getattr(enum_opts, "enum_type", None) != "INT_MAP":
            return value
        return enum_opts.values.get(str(value), enum_opts.values.get(value, str(value)))
    except Exception as e:
        LOG.warning("Mapping value %s of %s failed: %s", value, reg, e)
        return value


def _has_status_summary(known_registers) -> bool:
    regs = known_registers.input_registers
    has_status = "Inverter_Status" in regs or "System_Status" in regs
    return has_status and ("Derating_Mode" in regs or "Fault_code" in regs)


# Inputs of the status summary. They can arrive in different frames (SPH: status in
# 1000-1124, derating and fault code in 0-124), so the last known values are combined.
STATUS_KEYS = ("Inverter_Status", "System_Status", "Derating_Mode", "Fault_code")


# NEXA: `PV total power` (ppv) includes the PV of NOAHs stacked under it, which the NEXA doesn't
# report separately (#243). Their share is the total minus the NEXA's own PV1-PV4.
STACKED_PV_KEY = "Stacked_PV_Power"
_OWN_PV = tuple((f"pv{n}Voltage", f"pv{n}Current") for n in range(1, 5))


def has_stacked_pv(known_registers) -> bool:
    regs = known_registers.input_registers if known_registers else {}
    return "ppv" in regs and "batteryPackageQuantity" in regs and all(v in regs and i in regs for v, i in _OWN_PV)


def stacked_pv_power(payload: dict) -> float | None:
    """PV power of stacked NOAHs, None if the frame doesn't carry the inputs."""
    total = payload.get("ppv")
    count = payload.get("batteryPackageQuantity")
    if not isinstance(total, (int, float)) or not isinstance(count, (int, float)):
        return None
    if count <= 1:
        return 0.0
    own = 0.0
    for voltage_key, current_key in _OWN_PV:
        voltage, current = payload.get(voltage_key), payload.get(current_key)
        if not isinstance(voltage, (int, float)) or not isinstance(current, (int, float)):
            return None
        own += voltage * current
    return round(max(0.0, total - own), 1)


def has_fault_events(known_registers) -> bool:
    return bool(known_registers) and "Fault_code" in known_registers.input_registers


def _status_summary(payload: dict, known_registers=None) -> str | None:
    """Combine status, derating reason, fault code and warnings into one readable text."""
    status = payload.get("Inverter_Status", payload.get("System_Status"))
    if not isinstance(status, str) or status == "unknown":
        return None
    parts = [status.removesuffix("Status") or status]
    derating = payload.get("Derating_Mode")
    if isinstance(derating, str) and derating not in ("No derating", "unknown"):
        parts.append(derating)
    fault = payload.get("Fault_code")
    if isinstance(fault, (int, float)) and fault > 0:
        parts.append(fault_text(known_registers, int(fault)))
    warnings = warning_texts(known_registers, payload)
    if warnings:
        parts.append(", ".join(warnings))
    return " – ".join(parts)


def _get_bat_number(name: str) -> int | None:
    if name.startswith("battery"):
        rest = name[7:]
        digits = ""
        for c in rest:
            if c.isdigit():
                digits += c
            else:
                break
        if digits:
            return int(digits)
    elif name.startswith("bat"):
        rest = name[3:]
        if rest.startswith("_"):
            rest = rest[1:]
        digits = ""
        for c in rest:
            if c.isdigit():
                digits += c
            else:
                break
        if digits:
            return int(digits)
    return None


def _mark_absent_temperatures(payload: dict, known_registers) -> set[str]:
    """Absent temperature sensors report a raw 0 K, which decodes to -273.1 °C.

    They are published as unknown and never filled in from the value cache.
    """
    absent_keys: set[str] = set()
    if not known_registers:
        return absent_keys
    for key, value in list(payload.items()):
        reg = known_registers.input_registers.get(key)
        if not reg:
            continue
        if getattr(reg.homeassistant, "device_class", None) != "temperature":
            continue
        if isinstance(value, (int, float)) and value == -273.1:
            payload[key] = None
            absent_keys.add(key)
    return absent_keys


def _drop_batteries_above(payload: dict, max_bat: int):
    for key in list(payload.keys()):
        bat_num = _get_bat_number(key)
        if bat_num is not None and bat_num > max_bat:
            del payload[key]


def _combine_battery_serials(payload: dict):
    """Combine the serial parts of battery 2-4 into single values."""
    for bat_num in range(2, 5):
        parts = []
        for i in range(1, 5):
            key = f"bat{bat_num}_ser_part_{i}"
            val = payload.pop(key, None)
            if val is not None:
                parts.append(str(val))
        combined = "".join(parts).strip()
        if combined:
            payload[f"bat{bat_num}_serial"] = combined
        else:
            payload.pop(f"bat{bat_num}_serial", None)


def _serial_slots(known_registers) -> set[int]:
    """Battery positions that report a pack serial: NOAH bat2-4, NEXA battery1-4."""
    slots = set()
    for name in known_registers.input_registers if known_registers else ():
        match = re.fullmatch(r"bat(\d+)_ser_part_1|battery(\d+)Serial", name)
        if match:
            slots.add(int(match.group(1) or match.group(2)))
    return slots


def _pack_serial(payload: dict, position: int) -> str:
    for key in (f"bat{position}_serial", f"battery{position}Serial"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _keep_battery_positions(
    device_id: str, known_registers, payload: dict, absent_keys: set[str], last_state: str | None = None
) -> bool:
    """KEEP_BATTERY_POSITION: publish every pack in the slot it had first, by its serial.

    NOAH and NEXA number stacked packs in the order they register and close gaps when one drops
    out (#196, #257). Positions without a serial register (the NOAH head unit) never move. A slot
    whose pack is offline gets unknown values. Returns whether a new pack got a slot.
    """
    serial_positions = _serial_slots(known_registers)
    if not serial_positions:
        return False
    serials = {n: _pack_serial(payload, n) for n in serial_positions}
    if not any(serials.values()):
        return False

    def pack_position(key: str) -> int | None:
        match = _BAT_KEY.match(key)
        if not match or _get_bat_number(key) != int(match.group(2)):
            return None
        position = int(match.group(2))
        return position if position in serial_positions else None

    # When packs come or go, the NEXA moves the data registers one frame before the serials (#257).
    # The pack values of such a frame can't be trusted, the last published ones are kept instead.
    layout = (payload.get("batteryPackageQuantity"), tuple(serials[n] for n in sorted(serials)))
    previous_layout = _LAST_BAT_LAYOUT.get(device_id)
    _LAST_BAT_LAYOUT[device_id] = layout
    if previous_layout is not None and previous_layout != layout and last_state:
        try:
            previous = json.loads(last_state)
        except ValueError:
            previous = {}
        for key in [key for key in payload if pack_position(key)]:
            del payload[key]
            absent_keys.discard(key)
        payload.update({key: value for key, value in previous.items() if pack_position(key)})
        return False

    templates = {(m.group(1), key[m.end(2):]) for key in payload if pack_position(key) and (m := _BAT_KEY.match(key))}
    slots = _BAT_SLOTS.setdefault(device_id, {})
    used = set(slots.values()) | {n for n in range(1, 5) if n not in serial_positions}
    added = False
    for position, serial in sorted(serials.items()):
        if serial and serial not in slots:
            free = [n for n in sorted(serial_positions) if n not in used]
            slot = position if position not in used else (free[0] if free else None)
            if slot is None:
                LOG.warning("No free slot for battery %s of %s, keeping its position %d", serial, device_id, position)
                continue
            slots[serial] = slot
            used.add(slot)
            added = True
    # Reported position -> slot. Positions with an empty serial are empty slots and dropped.
    moves = {n: n for n in range(1, 5) if n not in serial_positions}
    moves.update({n: slots[s] for n, s in serials.items() if s in slots})
    if moves != _LAST_BAT_MOVES.get(device_id):
        _LAST_BAT_MOVES[device_id] = moves
        moved = {n: t for n, t in moves.items() if n != t}
        if moved:
            LOG.info("Keeping battery positions of %s: reported %s", device_id, ", ".join(f"Bat{n} as Bat{t}" for n, t in sorted(moved.items())))

    def renamed(key: str) -> str | None:
        match = _BAT_KEY.match(key)
        if not match or _get_bat_number(key) != int(match.group(2)):
            return key
        target = moves.get(int(match.group(2)))
        return None if target is None else f"{match.group(1)}{target}{key[match.end(2):]}"

    remapped = {}
    for key in list(payload):
        new_key = renamed(key)
        if new_key != key:
            value = payload.pop(key)
            if new_key is not None:
                remapped[new_key] = value
    payload.update(remapped)
    # A slot without its pack gets unknown values, otherwise Home Assistant keeps the last state
    for slot in serial_positions - set(moves.values()):
        for prefix, suffix in templates:
            payload.setdefault(f"{prefix}{slot}{suffix}", None)
    new_absent = {renamed(key) for key in absent_keys}
    absent_keys.clear()
    absent_keys.update(key for key in new_absent if key)
    return added


def keeps_battery_positions(device_id: str) -> bool:
    return settings.KEEP_BATTERY_POSITION and bool(_BAT_SLOTS.get(device_id))


class StateMixin(ClientState):
    """Publishes device values as Home Assistant states."""

    def publish_input_register(self, state: HomeAssistantInputRegister):
        LOG.debug("Publishing %s", state)
        device_id = state.device_id
        state = self._add_combined_firmware(state)
        prev_max_bat = _MAX_BAT_CACHE.get(device_id)
        effective_max_bat = _resolve_max_bat(device_id, state.payload)
        if _MAX_BAT_CACHE.get(device_id) != prev_max_bat:
            self._value_cache_dirty.add(device_id)
        self._detect_neo_pv_count(device_id, state.payload)
        self._sync_time_on_wake(device_id)
        # discovery + availability
        self._publish_device_discovery(device_id, effective_max_bat)
        self._publish_availability(device_id, True)
        self._read_all_once_seen(device_id)
        self._last_values_at[device_id] = time.time()
        if settings.DEVICE_TIMEOUT > 0:
            self._reset_device_timer(device_id)

        payload = dict(state.payload)
        known_registers = get_known_registers(device_id)
        absent_keys = _mark_absent_temperatures(payload, known_registers)
        _drop_batteries_above(payload, effective_max_bat)
        # ENUM mapping, must come after the replacements above
        if known_registers:
            for key, value in list(payload.items()):
                reg = known_registers.input_registers.get(key)
                if reg:
                    payload[key] = map_enum_value(reg, value)

        status_inputs = self._status_inputs.setdefault(device_id, {})
        for key in STATUS_KEYS + tuple(warning_keys(known_registers)):
            if payload.get(key) is not None:
                status_inputs[key] = payload[key]
        status_summary = _status_summary(status_inputs, known_registers)
        self._publish_fault_events(device_id, status_inputs, known_registers)
        if status_summary:
            payload["Status_Summary"] = status_summary
        if has_stacked_pv(known_registers):
            stacked = stacked_pv_power(state.payload)
            if stacked is not None:
                payload[STACKED_PV_KEY] = stacked

        if settings.FILTER_DATA_GLITCHES and known_registers:
            self._filter_energy_glitches(device_id, payload, known_registers)
        _combine_battery_serials(payload)
        topic = f"{settings.HA_BASE_TOPIC}/grobro/{device_id}/state"
        if settings.KEEP_BATTERY_POSITION and _keep_battery_positions(
            device_id, known_registers, payload, absent_keys, self._last_states.get(topic)
        ):
            self._save_value_cache(device_id)

        if settings.KEEP_LAST_VALUES:
            self._fill_in_last_values(device_id, known_registers, state.payload, payload, absent_keys, effective_max_bat)
        self._maybe_save_value_cache(device_id)

        state_str = json.dumps(payload, separators=(",", ":"))
        # Also used when Home Assistant restarts, see _republish_after_ha_restart
        self._last_states[topic] = state_str
        self._client.publish(topic, state_str, retain=settings.PUBLISH_SENSORS_RETAINED)

    def publish_meter(self, device_id: str, values: dict):
        """Values of the meter wired to the inverter. They come in their own message, so they
        get their own topic and don't replace the inverter values."""
        if not get_known_registers(device_id):
            return
        if device_id not in METER_DEVICES:
            LOG.info("Found a meter at %s", device_id)
            METER_DEVICES.add(device_id)
            detection.save_if_changed()
        self._publish_device_discovery(device_id)
        topic = meter_state_topic(device_id)
        state_str = json.dumps(values, separators=(",", ":"))
        self._last_states[topic] = state_str
        self._client.publish(topic, state_str, retain=settings.PUBLISH_SENSORS_RETAINED)

    def _filter_energy_glitches(self, device_id: str, payload: dict, known_registers):
        """Prevent glitches on total_increasing sensors (energy counters): a value never decreases."""
        for key, value in list(payload.items()):
            reg = known_registers.input_registers.get(key)
            if not reg:
                continue
            if getattr(reg.homeassistant, "state_class", None) == "total_increasing":
                device_key = (device_id, key)
                last_value = self._last_energy_values.get(device_key)
                if isinstance(value, (int, float)):
                    if last_value is not None and value < last_value:
                        payload[key] = last_value
                        LOG.debug("Suppressed decrease for %s/%s: %.1f -> %.1f", device_id, key, last_value, value)
                    else:
                        self._last_energy_values[device_key] = value

    def _add_combined_firmware(self, state: HomeAssistantInputRegister) -> HomeAssistantInputRegister:
        """Add the firmware version of NOAH and NEXA devices, composed like the ShinePhone app shows it."""
        if not state.device_id.startswith(_COMBINED_FIRMWARE_PREFIXES):
            return state
        config = self._config_cache.get(state.device_id)
        datalogger_version = getattr(config, "sw_version", None) if config else None
        firmware_version = compose_combined_firmware(state.payload, datalogger_version)
        if not firmware_version:
            return state
        if self._combined_firmware_versions.get(state.device_id) != firmware_version:
            self._combined_firmware_versions[state.device_id] = firmware_version
            # Republish the discovery with the new version, without clearing it first
            self._discovery_payload_cache.pop(state.device_id, None)
        return HomeAssistantInputRegister(device_id=state.device_id, payload={**state.payload, "fw_version": firmware_version})

    def _publish_fault_events(self, device_id: str, status_inputs: dict, known_registers) -> None:
        """Fault event entity: a new fault code, new warnings or a cleared fault."""
        if not has_fault_events(known_registers):
            return
        fault = status_inputs.get("Fault_code")
        fault = int(fault) if isinstance(fault, (int, float)) else 0
        warnings = set(warning_texts(known_registers, status_inputs))
        previous_fault, previous_warnings = self._fault_states.get(device_id, (0, set()))
        self._fault_states[device_id] = (fault, warnings)
        topic = f"{settings.HA_BASE_TOPIC}/grobro/{device_id}/event"
        events = []
        if fault > 0 and fault != previous_fault:
            events.append({"event_type": "fault", "code": fault, "text": fault_text(known_registers, fault)})
        new_warnings = sorted(warnings - previous_warnings)
        if new_warnings:
            events.append({"event_type": "warning", "text": ", ".join(new_warnings)})
        if (previous_fault > 0 or previous_warnings) and fault == 0 and not warnings:
            events.append({"event_type": "cleared"})
        for event in events:
            self._client.publish(topic, json.dumps(event))

    def publish_holding_register_input(self, ha_input: HomeAssistantHoldingRegisterInput):
        try:
            LOG.debug("Publishing %s", ha_input)
            for value in ha_input.payload:
                topic = f"{settings.HA_BASE_TOPIC}/{value.register_def.type}/grobro/{ha_input.device_id}/{value.name}/get"
                self._holding_values[(ha_input.device_id, value.name)] = str(value.value)
                self._client.publish(topic, value.value, retain=True)
        except Exception as e:
            LOG.error("Publishing the settings of %s failed: %s", ha_input.device_id, e)

    def _detect_neo_pv_count(self, device_id: str, payload: dict) -> None:
        if not (device_id.startswith("QMN") or device_id.startswith("PTQ") or device_id.startswith("VWQ")):
            return
        if device_id in self._neo_pv_count:
            return

        pv = payload.get("Ppv", 0) or 0
        p1 = payload.get("Ppv1", 0) or 0
        p2 = payload.get("Ppv2", 0) or 0
        p3 = payload.get("Ppv3", 0) or 0
        p4 = payload.get("Ppv4", 0) or 0

        if pv > 0:
            if abs(pv - (p1 + p2 + p3 + p4)) < 10 and (p3 > 0 or p4 > 0):
                LOG.info("Detected a NEO with 4 PV inputs: %s (Ppv %s, PV1-4 %s)", device_id, pv, p1 + p2 + p3 + p4)
                self._neo_pv_count[device_id] = 4
                return
            if abs(pv - (p1 + p2)) < 10:
                self._neo_pv_count[device_id] = 2
                return

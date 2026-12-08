"""Commands from Home Assistant and config reads."""

from __future__ import annotations

import logging
import math
import struct
import time
from collections import deque
from collections.abc import Callable
from datetime import datetime
from threading import Timer

from grobro import settings
from grobro.ha.base import ClientState
from grobro.ha.bridge import bridge_id
from grobro.ha.time_sync import SWITCH_NAME
from grobro.model.growatt_registers import (
    KNOWN_NEXA_REGISTERS,
    KNOWN_NOAH_REGISTERS,
    WEEKDAY_BITS,
    get_known_registers,
)
from grobro.model.modbus_function import GrowattModbusFunctionMultiple, GrowattModbusFunctionSingle
from grobro.model.modbus_message import GrowattModbusFunction

LOG = logging.getLogger(__name__)

# Devices send their values every 5 minutes, after 15 minutes without any they are off
DEVICE_OFF_AFTER = 15 * 60

# Seconds between the reads of Read All Values
READ_SPACING = 1.0
# Seconds between a write and reading the register back
READBACK_DELAY = 3.0


def make_modbus_command(device_id: str, func: GrowattModbusFunction, register_no: int, value: int | None = None) -> GrowattModbusFunctionSingle:
    """Build a single register Modbus command."""
    return GrowattModbusFunctionSingle(
        device_id=device_id,
        function=func,
        register_no=register_no,
        value=value if value is not None else register_no,
    )


def _to_register_value(reg, cmd_type: str, raw_value: str) -> int:
    """Convert a Home Assistant value into the raw 16 bit register value of a holding register."""
    if cmd_type == "switch":
        return 1 if raw_value.upper() == "ON" else 0
    if cmd_type == "time":
        hour, minute = map(int, raw_value.split(":")[:2])
        return (hour * 256) + minute
    if cmd_type == "select":
        options = getattr(reg.homeassistant, "options", None)
        if options:
            reverse_options = {value: int(key) for key, value in options.items()}
            if raw_value not in reverse_options:
                raise ValueError(f"unknown option {raw_value}")
            return reverse_options[raw_value]
        return int(raw_value)

    data = reg.growatt.data
    value = float(raw_value)
    if data.float_options and data.data_type in ("FLOAT", "SIGNED_FLOAT"):
        value = (value - data.float_options.delta) / data.float_options.multiplier
    elif data.mult:
        value = value / data.mult
    raw = int(round(value))
    # Negative values are written as two's complement
    return raw & 0xFFFF if raw < 0 else raw


# Holding registers 310-312 take a smart meter reading (NOAH, NEXA). Direction is carried by the
# register holding the magnitude: 310 export, 311 import, 312 marks the reading as valid. All zero
# withdraws the reading. The device drops a reading after about 120 s, so it has to be sent at least
# every minute. The NOAH gets it the way the Growatt Cloud writes it. The NEXA gets the block the
# datalogger writes for a paired meter, 309-312 with 0 in 309, because it drops 310-312 (#258).
METER_READING_START = 310
METER_READING_END = 312
NEXA_METER_READING_START = 309


def supports_meter_reading(known_registers) -> bool:
    return known_registers is KNOWN_NEXA_REGISTERS or known_registers is KNOWN_NOAH_REGISTERS


def make_meter_reading_command(device_id: str, watts: int | None) -> GrowattModbusFunctionMultiple:
    """Build the write of a meter reading in watts (positive import, negative export), None withdraws it."""
    values: tuple[int, ...]
    if watts is None:
        values = (0, 0, 0)
    else:
        magnitude = abs(watts)
        values = (magnitude if watts < 0 else 0, magnitude if watts >= 0 else 0, 1)
    start = METER_READING_START
    if get_known_registers(device_id) is KNOWN_NEXA_REGISTERS:
        start, values = NEXA_METER_READING_START, (0, *values)
    return GrowattModbusFunctionMultiple(
        device_id=device_id,
        function=GrowattModbusFunction.PRESET_MULTIPLE_REGISTER,
        start=start,
        end=METER_READING_END,
        values=struct.pack(f">{len(values)}H", *values),
    )


def start_readback_timer(send_reads: Callable[[list], None], command) -> Timer:
    timer = Timer(READBACK_DELAY, send_reads, args=([command],))
    timer.daemon = True
    timer.start()
    return timer


# Home Assistant platforms GroBro receives commands for
COMMAND_PLATFORMS = ("number", "time", "button", "switch", "select", "config")


class CommandsMixin(ClientState):
    """Turns Home Assistant commands into Modbus and config messages."""

    def _handle_command(self, msg):
        """Handle a command topic: <base>/<platform>/grobro/<device_id>/<name>/<set|read>."""
        parts = msg.topic.removeprefix(f"{settings.HA_BASE_TOPIC}/").split("/")
        if len(parts) != 5 or parts[0] not in COMMAND_PLATFORMS:
            return
        cmd_type, _, device_id, cmd_name, action = parts

        LOG.debug("Received %s %s command %s for device %s", cmd_type, action, cmd_name, device_id)

        if device_id == bridge_id():
            if action == "set":
                self._handle_bridge_command(cmd_type, cmd_name, msg.payload.decode(errors="ignore").strip())
            return

        known_registers = get_known_registers(device_id)
        if not known_registers:
            LOG.info("Unknown device type of %s", device_id)
            return

        if cmd_type == "switch" and cmd_name == SWITCH_NAME and action == "set":
            self._handle_time_sync_switch(device_id, msg.payload.decode(errors="ignore").strip())
        elif cmd_name == "meter_reading" and action == "set":
            self._handle_meter_reading(device_id, known_registers, cmd_type, msg.payload.decode().strip())
        elif cmd_type == "button":
            self._handle_button(device_id, known_registers, cmd_name, action)
        elif cmd_type in {"number", "switch", "time", "select"} and action == "set":
            self._handle_set(device_id, known_registers, cmd_type, cmd_name, msg.payload.decode().strip())
        elif cmd_type == "config" and action == "set":
            if not cmd_name.isdigit():
                LOG.error("Invalid config register %s for %s", cmd_name, device_id)
                return
            self._handle_config(device_id, int(cmd_name), msg.payload.decode().strip())

    def _handle_button(self, device_id: str, known_registers, cmd_name: str, action: str):
        if cmd_name == "read_all":
            self._read_all(device_id, known_registers)
            return

        if action == "read":
            reg = known_registers.holding_registers.get(cmd_name)
            if not reg:
                LOG.error("Unknown read command %s for device %s", cmd_name, device_id)
                return
            self._send_command(
                make_modbus_command(
                    device_id,
                    GrowattModbusFunction.READ_SINGLE_REGISTER,
                    reg.growatt.position.register_no,
                )
            )

    def _read_all(self, device_id: str, known_registers):
        """Read all holding registers and queue the config reads (Read All Values)."""
        self._last_read_all[device_id] = time.time()
        # Packed registers are read only once
        read_registers: list[int] = []
        for name, register in known_registers.holding_registers.items():
            if name.startswith("slot"):
                try:
                    if int(name[4]) > settings.MAX_SLOTS:
                        continue
                except ValueError:
                    continue
            if register.growatt.position.register_no not in read_registers:
                read_registers.append(register.growatt.position.register_no)
        self._send_reads(
            [make_modbus_command(device_id, GrowattModbusFunction.READ_SINGLE_REGISTER, n) for n in read_registers]
        )

        # Queue config reads, unless the reads of an earlier request are still running
        if self.on_config_read and known_registers.config_registers:
            with self._config_read_lock:
                q = self._config_read_queues.setdefault(device_id, deque())
                if q or device_id in self._config_read_inflight:
                    LOG.debug("Config reads of %s still running, not queueing them again", device_id)
                    return
                for cfg in known_registers.config_registers.values():
                    q.append(cfg.growatt.register_no)
                self._config_read_answered.discard(device_id)

            # give the datalogger time to answer modbus reads
            kickoff = Timer(3.0 + READ_SPACING * len(read_registers), self._kickoff_next_config_read, args=(device_id,))
            kickoff.daemon = True
            kickoff.start()

    def _send_reads(self, commands: list):
        """Send reads one after another: dataloggers drop most reads sent back to back (#241)."""
        if not commands:
            return
        self._send_command(commands[0])
        if len(commands) > 1:
            timer = Timer(READ_SPACING, self._send_reads_safe, args=(commands[1:],))
            timer.daemon = True
            timer.start()

    def _send_reads_safe(self, commands: list):
        try:
            self._send_reads(commands)
        except Exception:  # never raise in a timer
            LOG.exception("Reading the settings failed")

    def _schedule_read_all(self):
        """READ_ALL_INTERVAL: read all values of every device periodically."""
        if settings.READ_ALL_INTERVAL <= 0 or getattr(self, "_stopped", False):
            return
        self._read_all_timer = Timer(settings.READ_ALL_INTERVAL * 60, self.read_all_devices, args=(True,))
        self._read_all_timer.daemon = True
        self._read_all_timer.start()

    def read_all_devices(self, reschedule: bool = False):
        try:
            for device_id in list(self._discovery_cache):
                # A NEO is off at night and would only time out on every read
                last_values_at = self._last_values_at.get(device_id)
                if last_values_at is None or time.time() - last_values_at > DEVICE_OFF_AFTER:
                    LOG.debug("No values from %s for a while, skipping it", device_id)
                    continue
                known_registers = get_known_registers(device_id)
                if known_registers and (known_registers.holding_registers or known_registers.config_registers):
                    LOG.info("Reading all values of %s", device_id)
                    self._read_all(device_id, known_registers)
        except Exception:  # never let the timer die
            LOG.exception("Reading all values failed")
        finally:
            if reschedule:
                self._schedule_read_all()

    def _read_all_once_seen(self, device_id: str):
        """With READ_ALL_INTERVAL, read the settings of a device soon after it sent its first values."""
        if settings.READ_ALL_INTERVAL <= 0 or device_id in self._read_all_seen:
            return
        self._read_all_seen.add(device_id)
        known_registers = get_known_registers(device_id)
        if not known_registers or not (known_registers.holding_registers or known_registers.config_registers):
            return
        timer = Timer(settings.READ_ALL_FIRST_DELAY, self._read_all, args=(device_id, known_registers))
        timer.daemon = True
        timer.start()

    def _handle_set(self, device_id: str, known_registers, cmd_type: str, cmd_name: str, raw_value: str):
        """Number / switch / time / select: write the holding register and read it back."""
        reg = known_registers.holding_registers.get(cmd_name)
        if not reg:
            LOG.error("Unknown holding register %s for device %s", cmd_name, device_id)
            return

        condition = reg.homeassistant.available_if
        if condition:
            current = self._holding_values.get((device_id, condition.key))
            if current not in condition.values:
                # Same register, other meaning: a voltage written as SoC would set a wrong limit
                LOG.warning(
                    "Not writing %s of %s: it needs %s %s, the device reports %s",
                    cmd_name, device_id, condition.key, " or ".join(condition.values), current or "nothing yet",
                )
                other = known_registers.holding_registers[condition.key]
                self._send_command(
                    make_modbus_command(
                        device_id, GrowattModbusFunction.READ_SINGLE_REGISTER, other.growatt.position.register_no
                    )
                )
                return

        try:
            parsed_value = _to_register_value(reg, cmd_type, raw_value)
        except ValueError as e:
            LOG.error("Invalid value %s for %s: %s", raw_value, cmd_name, e)
            return

        # Packed registers hold several fields, keep the other fields unchanged
        if reg.growatt.data.bit_width is not None:
            packed = self._pack_register_value(device_id, known_registers, cmd_name, parsed_value)
            if packed is None:
                return
            if reg.growatt.data.weekdays and packed & WEEKDAY_BITS == 0:
                LOG.warning(
                    "Not turning off the last day of %s for %s: a slot without days runs every day, "
                    "turn the slot off instead",
                    cmd_name, device_id,
                )
                return
            parsed_value = packed
            # The next change of another field in this register builds on this value,
            # even before the read-after-write confirms it
            self._holding_values[(device_id, cmd_name)] = raw_value

        pos = reg.growatt.position
        LOG.debug("Setting %s register %s to value %s", cmd_name, pos.register_no, parsed_value)
        self._send_command(
            make_modbus_command(
                device_id,
                GrowattModbusFunction.PRESET_SINGLE_REGISTER,
                pos.register_no,
                parsed_value,
            )
        )

        # Some dataloggers (SPF) handle one request at a time, a read right after the write gets
        # in its way (#241). The write confirmation updates the value already, the read is a fallback.
        LOG.debug("Reading back %s, register %s in %s s", cmd_name, pos.register_no, READBACK_DELAY)
        self._schedule_readback(make_modbus_command(device_id, GrowattModbusFunction.READ_SINGLE_REGISTER, pos.register_no))

    def _schedule_readback(self, command) -> None:
        start_readback_timer(self._send_reads_safe, command)

    def _handle_meter_reading(self, device_id: str, known_registers, cmd_type: str, raw_value: str):
        """Pass a smart meter reading from Home Assistant to the device (number), or withdraw it (button)."""
        if not supports_meter_reading(known_registers):
            LOG.error("Device %s does not take smart meter readings", device_id)
            return
        watts = None
        if cmd_type == "number":
            try:
                value = float(raw_value)
                if not math.isfinite(value) or abs(value) > 0xFFFF:
                    raise ValueError("out of range")
                watts = int(round(value))
            except ValueError:
                LOG.error("Invalid smart meter reading %r for %s", raw_value, device_id)
                return
        elif cmd_type != "button":
            return
        LOG.debug("Supplying smart meter reading %s W to %s", watts, device_id)
        self._write_meter_reading(device_id, watts)

    def _handle_config(self, device_id: str, register_no: int, raw_value: str):
        # Special case: Sync Time (register 31) sends the current time
        if register_no == 31:
            value = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        # Normal config registers: use numeric or string value as-is
        else:
            value = raw_value

        if self.on_config_command:
            self.on_config_command(device_id, register_no, value)

    def _pack_register_value(self, device_id: str, known_registers, cmd_name: str, field_value: int) -> int | None:
        """Combine a new field value with the last known values of the other fields in the same register."""
        reg = known_registers.holding_registers[cmd_name]
        register_no = reg.growatt.position.register_no
        raw = 0
        for name, other in known_registers.holding_registers.items():
            data = other.growatt.data
            if other.growatt.position.register_no != register_no or data.bit_width is None:
                continue
            if name == cmd_name:
                value = field_value
            else:
                current = self._holding_values.get((device_id, name))
                if current is None:
                    LOG.warning(
                        "Unknown value of %s for %s, reading register %s first, please try again",
                        name, device_id, register_no,
                    )
                    self._send_command(
                        make_modbus_command(device_id, GrowattModbusFunction.READ_SINGLE_REGISTER, register_no)
                    )
                    return None
                try:
                    value = _to_register_value(other, other.homeassistant.type, current)
                except ValueError:
                    LOG.error(
                        "Invalid value %s of %s for %s, cannot change %s, set %s first",
                        current, name, device_id, cmd_name, name,
                    )
                    return None
            raw |= (value & ((1 << data.bit_width) - 1)) << data.bit_shift
        return raw

    def _kickoff_next_config_read(self, device_id: str):
        with self._config_read_lock:
            # already waiting for a response
            if device_id in self._config_read_inflight:
                return

            q = self._config_read_queues.get(device_id)
            if not q:
                return

            register_no = q.popleft()
            self._config_read_inflight[device_id] = register_no

        if self.on_config_read:
            self.on_config_read(device_id, register_no)

        # start 1 minute timeout
        timer = Timer(
            60,
            self._config_read_timeout,
            args=(device_id, register_no),
        )
        timer.daemon = True
        self._config_read_timers[device_id] = timer
        timer.start()

    def _config_read_timeout(self, device_id: str, register_no: int):
        with self._config_read_lock:
            inflight = self._config_read_inflight.get(device_id)
            if inflight != register_no:
                return

            self._config_read_inflight.pop(device_id, None)
            self._config_read_timers.pop(device_id, None)

            # A device that didn't answer at all has most likely just turned off, e.g. a NEO at sunset
            queue = self._config_read_queues.get(device_id)
            if device_id not in self._config_read_answered and queue:
                LOG.warning("No answer from %s for config register %s, skipping its other settings", device_id, register_no)
                queue.clear()
            else:
                LOG.warning("No answer from %s for config register %s", device_id, register_no)

        # continue with next queued register
        self._kickoff_next_config_read(device_id)

    def handle_config_read_response(self, device_id: str, register_no: int, value: str | int):
        topic = f"{settings.HA_BASE_TOPIC}/config/grobro/{device_id}/{register_no}/get"
        self._client.publish(topic, value, retain=True)

        with self._config_read_lock:
            inflight = self._config_read_inflight.get(device_id)
            if inflight != register_no:
                return

            LOG.debug("Config read of register %s of %s completed", register_no, device_id)
            self._config_read_answered.add(device_id)

            timer = self._config_read_timers.pop(device_id, None)
            if timer:
                timer.cancel()

            self._config_read_inflight.pop(device_id, None)

        # continue with next queued read
        self._kickoff_next_config_read(device_id)

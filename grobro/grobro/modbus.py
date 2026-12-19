"""Modbus register messages: device detection and the values passed to Home Assistant."""

from __future__ import annotations

import logging

from grobro import detection
from grobro.grobro import parser
from grobro.grobro.base import DeviceClientState
from grobro.model.growatt_registers import (
    DEVICE_TYPE_CODE_REGISTERS,
    GENERIC_DATALOGGER_PREFIXES,
    KNOWN_METER_REGISTERS,
    GrowattRegisterPosition,
    HomeAssistantHoldingRegisterInput,
    HomeAssistantHoldingRegisterValue,
    HomeAssistantInputRegister,
    detect_device_by_inverter_serial,
    detect_device_by_type_code,
    get_device_type_name,
    get_known_registers,
    remember_inverter_serial,
)
from grobro.model.modbus_function import GrowattModbusFunctionSingle
from grobro.model.modbus_message import GrowattModbusBlock, GrowattModbusFunction, GrowattModbusMessage

LOG = logging.getLogger(__name__)


def _normalize_neo_output_power_limit(value: float | int) -> float | int:
    # NEO encodes its 100% output-power limit as raw value 1 in read responses.
    return 100 if value == 1 else value


def _device_type_code(modbus_message: GrowattModbusMessage):
    """Return the device type code if the message contains register 43 or 30000."""
    for register_no in DEVICE_TYPE_CODE_REGISTERS:
        data = modbus_message.get_data(GrowattRegisterPosition(register_no=register_no, size=2))
        if data:
            return int.from_bytes(data, "big")
    return None


class ModbusMixin(DeviceClientState):
    def _handle_preset_response(self, device_id: str, unscrambled: bytes) -> bool:
        """Write acknowledgements of NEO, NEXA and others carry the confirmed register value
        after a one-byte status field, unlike standard Modbus register blocks."""
        preset_response = GrowattModbusFunctionSingle.parse_response_grobro(unscrambled)
        if not preset_response:
            return False
        modbus_device_id = self._ptq_for_raq.get(device_id) or device_id
        known_registers = get_known_registers(modbus_device_id)
        if known_registers:
            register_no = preset_response.register_no
            message = GrowattModbusMessage(
                transaction_id=0,
                metadata=None,
                device_id=modbus_device_id,
                function=GrowattModbusFunction.PRESET_SINGLE_REGISTER,
                register_blocks=[
                    GrowattModbusBlock(start=register_no, end=register_no, values=preset_response.value.to_bytes(2, "big"))
                ],
            )
            self._publish_holding_registers(modbus_device_id, known_registers, message)
        return True

    def _handle_modbus(self, device_id: str, unscrambled: bytes) -> bool:
        """Modbus register blocks (input and holding registers)."""
        modbus_message = GrowattModbusMessage.parse_grobro(unscrambled)
        LOG.debug("Received Modbus response: %s", modbus_message)
        if not modbus_message:
            return False

        # The LoRa inverter behind a ShineWeLink datalogger reports under the datalogger serial
        modbus_device_id = self._ptq_for_raq.get(device_id) or device_id
        self._stats.frames.record(modbus_device_id, unscrambled)
        known_registers = self._identify_device(modbus_device_id, modbus_message)
        if not known_registers:
            LOG.info("Unknown device type of %s", device_id)
            self._request_device_type_code(modbus_device_id)
            return True

        if modbus_message.function in (
            GrowattModbusFunction.READ_SINGLE_REGISTER,
            GrowattModbusFunction.READ_HOLDING_REGISTER,
        ):
            self._publish_holding_registers(modbus_device_id, known_registers, modbus_message)

        if modbus_message.function == GrowattModbusFunction.READ_INPUT_REGISTER:
            self._publish_input_registers(device_id, modbus_device_id, known_registers, modbus_message)
        return True

    def _identify_device(self, modbus_device_id: str, modbus_message: GrowattModbusMessage):
        """Register map of a device. Unknown and generic dataloggers are identified by
        the serial of their inverter, then by its device type code."""
        known_registers = get_known_registers(modbus_device_id)
        unknown_or_generic = not known_registers or modbus_device_id.startswith(GENERIC_DATALOGGER_PREFIXES)
        if modbus_message.metadata and unknown_or_generic:
            detected = detect_device_by_inverter_serial(modbus_device_id, modbus_message.metadata.device_sn)
            if detected:
                known_registers = detected
                LOG.info(
                    "Detected %s inverter %s behind datalogger %s",
                    get_device_type_name(modbus_device_id),
                    modbus_message.metadata.device_sn,
                    modbus_device_id,
                )
        if modbus_message.metadata:
            remember_inverter_serial(modbus_device_id, modbus_message.metadata.device_sn)
        if modbus_message.function in (
            GrowattModbusFunction.READ_SINGLE_REGISTER,
            GrowattModbusFunction.READ_HOLDING_REGISTER,
        ) and (not known_registers or modbus_device_id.startswith(GENERIC_DATALOGGER_PREFIXES)):
            detected = detect_device_by_type_code(modbus_device_id, _device_type_code(modbus_message))
            if detected:
                known_registers = detected
                LOG.info(
                    "Detected %s by device type code behind datalogger %s",
                    get_device_type_name(modbus_device_id),
                    modbus_device_id,
                )
        detection.save_if_changed()
        return known_registers

    def _publish_holding_registers(self, modbus_device_id: str, known_registers, modbus_message: GrowattModbusMessage):
        state = HomeAssistantHoldingRegisterInput(device_id=modbus_device_id)
        for name, register in known_registers.holding_registers.items():
            data_raw = modbus_message.get_data(register.growatt.position)
            if data_raw is None:
                continue
            value = register.growatt.data.parse(data_raw)
            if value is None:
                continue
            ha = register.homeassistant
            if data_raw == b"\xff\xff" and (
                ha.type == "sensor" or (ha.type == "number" and ha.max is not None and ha.max < 0xFFFF)
            ):
                # Not supported by this model (e.g. the SPF generator charge current)
                continue
            if modbus_device_id.startswith("QMN") and name == "output_power_limit":
                value = _normalize_neo_output_power_limit(value)
            if register.homeassistant.type == "switch":
                if value not in (0, 1):
                    # A NEO datalogger sometimes puts the last written register value into register 0
                    # of its periodic holding register block, e.g. the output power limit 56. That is
                    # no on/off state, so the switch keeps its state until a valid value arrives.
                    LOG.debug("Ignoring %s value %s of %s, not 0 or 1", name, value, modbus_device_id)
                    continue
                value = "ON" if value == 1 else "OFF"
            state.payload.append(
                HomeAssistantHoldingRegisterValue(
                    name=name,
                    value=value,
                    register_def=register.homeassistant,
                )
            )
        if state.payload:
            self._deliver(self.on_holding_register_input, state)

    def _publish_input_registers(self, device_id: str, modbus_device_id: str, known_registers, modbus_message: GrowattModbusMessage):
        state = HomeAssistantInputRegister(device_id=modbus_device_id)
        for name, register in known_registers.input_registers.items():
            data_raw = modbus_message.get_data(register.growatt.position)
            value = register.growatt.data.parse(data_raw)
            # NEO inverters sometimes send broken messages at night with an incredibly high
            # wattage, which spoils the HA statistics. Nobody runs a balcony plant with more
            # than a million watts peak, so such messages are dropped.
            if name == "Ppv" and value > 1000000:
                LOG.debug("Dropping an unreadable message of %s", device_id)
                return
            state.payload[name] = value
        self._deliver(self.on_input_register, state)

    def _handle_meter(self, device_id: str, unscrambled: bytes) -> bool:
        """Values of the meter wired to the inverter (#281)."""
        meter = parser.parse_meter(unscrambled)
        if not meter:
            return False
        modbus_device_id = self._ptq_for_raq.get(device_id) or device_id
        self._stats.frames.record(modbus_device_id, unscrambled)
        block = GrowattModbusBlock(start=0, end=len(meter["values"]) // 2 - 1, values=meter["values"])
        message = GrowattModbusMessage(
            transaction_id=0,
            metadata=None,
            device_id=modbus_device_id,
            function=GrowattModbusFunction.READ_INPUT_REGISTER,
            register_blocks=[block],
        )
        values = {}
        for name, register in KNOWN_METER_REGISTERS.input_registers.items():
            value = register.growatt.data.parse(message.get_data(register.growatt.position))
            if value is not None:
                values[name] = value
        LOG.debug("Meter values of %s: %s", modbus_device_id, values)
        if values:
            self._deliver(self.on_meter, modbus_device_id, values)
        return True

    def _request_device_type_code(self, device_id: str):
        """Ask an unknown device once for its device type code (holding register 43)."""
        if device_id in self._type_code_requested:
            return
        self._type_code_requested.add(device_id)
        LOG.info("Requesting device type code of unknown device %s", device_id)
        self.send_command(
            GrowattModbusFunctionSingle(
                device_id=device_id,
                function=GrowattModbusFunction.READ_SINGLE_REGISTER,
                register_no=DEVICE_TYPE_CODE_REGISTERS[0],
                value=DEVICE_TYPE_CODE_REGISTERS[0],
            )
        )

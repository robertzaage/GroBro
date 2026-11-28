"""Modbus register messages: device detection and the values passed to Home Assistant."""

from __future__ import annotations

import logging

from grobro import detection
from grobro.grobro.base import DeviceClientState
from grobro.model.growatt_registers import (
    DEVICE_TYPE_CODE_REGISTERS,
    GENERIC_DATALOGGER_PREFIXES,
    KNOWN_NEO_REGISTERS,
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
from grobro.model.modbus_message import GrowattModbusFunction, GrowattModbusMessage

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
    def _handle_neo_preset_response(self, device_id: str, unscrambled: bytes) -> bool:
        """NEO preset-single responses carry the confirmed register value after
        a one-byte status field, unlike standard Modbus register blocks."""
        preset_response = GrowattModbusFunctionSingle.parse_response_grobro(unscrambled)
        if not (preset_response and device_id.startswith("QMN")):
            return False
        state = HomeAssistantHoldingRegisterInput(device_id=device_id)
        for name, register in KNOWN_NEO_REGISTERS.holding_registers.items():
            if register.growatt.position.register_no != preset_response.register_no:
                continue
            value = register.growatt.data.parse(preset_response.value.to_bytes(2, "big"))
            if name == "output_power_limit":
                value = _normalize_neo_output_power_limit(value)
            if value is not None:
                state.payload.append(
                    HomeAssistantHoldingRegisterValue(
                        name=name,
                        value=value,
                        register_def=register.homeassistant,
                    )
                )
            break
        if state.payload:
            self._deliver(self.on_holding_register_input, state)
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
            LOG.info("Modbus message from unknown device type: %s", device_id)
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
            if value == 0xFFFF and ha.type == "number" and ha.max is not None and ha.max < 0xFFFF:
                # Not supported by this model (e.g. the SPF generator charge current)
                continue
            if modbus_device_id.startswith("QMN") and name == "output_power_limit":
                value = _normalize_neo_output_power_limit(value)
            if register.homeassistant.type == "switch":
                value = "ON" if value == 1 else "OFF"
            state.payload.append(
                HomeAssistantHoldingRegisterValue(
                    name=name,
                    value=value,
                    register_def=register.homeassistant,
                )
            )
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
                LOG.debug("Dropping bad payload: %s", device_id)
                return
            state.payload[name] = value
        self._deliver(self.on_input_register, state)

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

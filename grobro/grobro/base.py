"""Shared state of the device side client, declared once for its mixins.

`Client` (client.py) sets these attributes, the mixins (config.py, modbus.py) use them.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import TYPE_CHECKING

import paho.mqtt.client as mqtt

if TYPE_CHECKING:
    from grobro import model
    from grobro.model.growatt_registers import HomeAssistantHoldingRegisterInput, HomeAssistantInputRegister
    from grobro.model.modbus_function import GrowattModbusFunctionMultiple, GrowattModbusFunctionSingle
    from grobro.stats import BridgeStats

LOG = logging.getLogger(__name__)


class DeviceClientState:
    _client: mqtt.Client
    _stats: BridgeStats
    # The LoRa inverter (PTQ) behind a ShineWeLink datalogger (RAQ)
    _ptq_for_raq: dict[str, str]
    _type_code_requested: set[str]

    # Callbacks to the Home Assistant side, set by ha_bridge
    on_config: Callable[[str, model.DeviceConfig], None]
    on_input_register: Callable[[HomeAssistantInputRegister], None]
    on_holding_register_input: Callable[[HomeAssistantHoldingRegisterInput], None]
    on_config_read_response: Callable[[str, int, str | int], None] | None = None
    on_meter: Callable[[str, dict], None]

    @staticmethod
    def _deliver(callback, *args):
        """Pass decoded values on. Errors on the Home Assistant side aren't decode errors."""
        try:
            callback(*args)
        except Exception:
            LOG.exception("Passing values to Home Assistant failed")

    if TYPE_CHECKING:
        def send_command(self, cmd: GrowattModbusFunctionSingle | GrowattModbusFunctionMultiple) -> None: ...

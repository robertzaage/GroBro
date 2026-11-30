import json
import logging
import os
from typing import Optional

from pydantic import BaseModel

LOG = logging.getLogger(__name__)

# Config register number -> DeviceConfig field, as sent in the config message of a datalogger
CONFIG_REGISTER_FIELDS = {
    4: "data_interval",
    5: "unknown_5",
    6: "unknown_6",
    7: "password",
    8: "serial_number",
    9: "protocol_version",
    10: "unknown_10",
    11: "unknown_11",
    12: "dns_address",
    13: "device_type",
    14: "local_ip",
    15: "unknown_port",
    16: "mac_address",
    17: "remote_ip",
    18: "remote_port",
    19: "remote_url",
    20: "model_id",
    21: "sw_version",
    22: "hw_version",
    23: "unknown_23",
    24: "unknown_24",
    25: "subnet_mask",
    26: "default_gateway",
    27: "unknown_27",
    28: "unknown_28",
    29: "unknown_29",
    30: "timezone",
    31: "datetime",
    76: "wifi_signal",
}


class DeviceConfig(BaseModel):
    data_interval: str | None = None
    unknown_5: str | None = None
    unknown_6: str | None = None
    password: str | None = None
    serial_number: str | None = None
    protocol_version: str | None = None
    unknown_10: str | None = None
    unknown_11: str | None = None
    dns_address: str | None = None
    device_type: str | None = None
    local_ip: str | None = None
    unknown_port: str | None = None
    mac_address: str | None = None
    remote_ip: str | None = None
    remote_port: str | None = None
    remote_url: str | None = None
    model_id: str | None = None
    sw_version: str | None = None
    hw_version: str | None = None
    unknown_23: str | None = None
    unknown_24: str | None = None
    subnet_mask: str | None = None
    default_gateway: str | None = None
    unknown_27: str | None = None
    unknown_28: str | None = None
    unknown_29: str | None = None
    timezone: str | None = None
    datetime: str | None = None
    wifi_signal: str | None = None
    raw: str | None = None

    @property
    def device_id(self) -> str:
        return self.serial_number or ""

    def to_file(self, file_path: str) -> None:
        with open(file_path, "w") as f:
            f.write(self.model_dump_json(exclude_none=True))

    @staticmethod
    def from_file(file_path: str) -> Optional["DeviceConfig"]:
        if not os.path.exists(file_path):
            return None
        try:
            with open(file_path) as f:
                data = json.load(f)
                # Not the data itself, it contains the datalogger password and network settings
                LOG.debug("Loaded config %s", file_path)
                return DeviceConfig(**data)
        except Exception as e:
            LOG.error("Loading config %s failed: %s", file_path, e)
            return None

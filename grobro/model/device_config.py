import json
import logging
import os
from typing import Optional

from pydantic import BaseModel

LOG = logging.getLogger(__name__)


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
                LOG.debug(f"Loaded {data}")
                return DeviceConfig(**data)
        except Exception as e:
            LOG.error(f"Failed to load config {file_path}: {e}")
            return None

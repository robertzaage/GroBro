"""Home Assistant add-on: the MQTT broker of Home Assistant, from the Supervisor.

With `services: mqtt:want` in config.yaml the Supervisor tells the add-on host, port and a login
of the MQTT broker add-on (usually Mosquitto). GroBro uses it when TARGET_MQTT_HOST is empty or
`auto`, so the add-on works without entering the broker.
"""

from __future__ import annotations

import json
import logging
import os
import urllib.request

from grobro.model.mqtt_config import MQTTConfig

LOG = logging.getLogger(__name__)

SERVICE_URL = "http://supervisor/services/mqtt"
TIMEOUT = 10

# Whether GroBro uses the broker it got from Home Assistant, for the support bundle
using_service = False


def mqtt_service() -> MQTTConfig | None:
    """The MQTT broker the Supervisor knows, None without one or outside the add-on."""
    token = os.getenv("SUPERVISOR_TOKEN")
    if not token:
        return None
    request = urllib.request.Request(SERVICE_URL, headers={"Authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            body = json.load(response)
    except (OSError, ValueError) as e:
        LOG.warning("Reading the MQTT broker of Home Assistant failed: %s", e)
        return None
    # The Supervisor wraps answers in {"result": "ok", "data": {...}}, the docs also show it bare
    data = body.get("data") if isinstance(body, dict) and isinstance(body.get("data"), dict) else body
    if not isinstance(data, dict):
        return None
    if not data.get("host"):
        return None
    LOG.info("Using the MQTT broker of Home Assistant (%s)", data.get("addon") or "unknown add-on")
    return MQTTConfig(
        host=str(data["host"]),
        port=int(data.get("port") or 1883),
        use_tls=bool(data.get("ssl")),
        username=data.get("username") or None,
        password=data.get("password") or None,
    )

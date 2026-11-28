"""Container health check.

The bridge writes its state to a file every HEALTH_INTERVAL seconds, the Docker HEALTHCHECK runs
`python -m grobro.health`. Healthy means the bridge loop runs and the Home Assistant broker is
connected. A missing device broker is shown on the GroBro device instead, a restart doesn't fix it.
"""

from __future__ import annotations

import os
import sys
import tempfile
import time

HEALTH_FILE = os.getenv("GROBRO_HEALTH_FILE", os.path.join(tempfile.gettempdir(), "grobro-health"))
HEALTH_INTERVAL = 30
MAX_AGE = 3 * HEALTH_INTERVAL


def write_status(ha_connected: bool, path: str = HEALTH_FILE) -> None:
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write("ok" if ha_connected else "home-assistant-broker-disconnected")
    except OSError:
        pass


def check(path: str | None = None, now: float | None = None) -> tuple[bool, str]:
    path = path or HEALTH_FILE
    try:
        age = (now or time.time()) - os.path.getmtime(path)
        with open(path, encoding="utf-8") as f:
            status = f.read().strip()
    except OSError:
        return False, "no health file yet"
    if age > MAX_AGE:
        return False, f"bridge loop stalled ({int(age)} s)"
    return status == "ok", status


def main() -> int:
    healthy, message = check()
    print(message)
    return 0 if healthy else 1


if __name__ == "__main__":
    sys.exit(main())

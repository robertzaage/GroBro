"""UPDATE_CHECK: a Home Assistant update entity for GroBro itself, for container installs.

Opt-in, because it contacts GitHub once a day, which a local-first setup doesn't do by default.
Notify only: GroBro can't replace its own container. The add-on never shows it, Home Assistant
already offers add-on updates there.
"""

from __future__ import annotations

import json
import logging
import urllib.request
from threading import Timer

from grobro import settings, version
from grobro.ha.base import ClientState

LOG = logging.getLogger(__name__)

RELEASES_URL = "https://api.github.com/repos/robertzaage/GroBro/releases/latest"
RELEASES_PAGE = "https://github.com/robertzaage/GroBro/releases"
UPDATE_CHECK_INTERVAL = 24 * 3600
UPDATE_CHECK_FIRST_DELAY = 60
TIMEOUT = 15
SUMMARY_LENGTH = 255


def update_check_enabled() -> bool:
    return settings.UPDATE_CHECK and not settings.RUNNING_AS_ADDON


def fetch_latest_release() -> dict:
    request = urllib.request.Request(
        RELEASES_URL,
        headers={"Accept": "application/vnd.github+json", "User-Agent": f"GroBro/{version.VERSION}"},
    )
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        return json.load(response)


def update_state(release: dict | None) -> dict:
    state = {"installed_version": version.VERSION, "title": "GroBro"}
    if release and isinstance(release.get("tag_name"), str):
        state["latest_version"] = release["tag_name"].removeprefix("v")
        state["release_url"] = release.get("html_url") or RELEASES_PAGE
        summary = (release.get("body") or "").strip()
        if len(summary) > SUMMARY_LENGTH:
            summary = summary[: SUMMARY_LENGTH - 1] + "…"
        state["release_summary"] = summary
    return state


class UpdateMixin(ClientState):
    """Checks for a new GroBro release and publishes it as an update entity of the GroBro device."""

    def _update_component(self, uid: str) -> dict:
        if not update_check_enabled():
            # Removes the entity if it was enabled before
            return {"platform": "update"}
        return {
            "platform": "update",
            "name": "Update",
            "unique_id": f"{uid}_update",
            "state_topic": self._bridge_topic("update"),
            "entity_category": "config",
            "entity_picture": "https://raw.githubusercontent.com/robertzaage/GroBro/main/icon.png",
        }

    def _schedule_update_check(self, delay: float = UPDATE_CHECK_FIRST_DELAY):
        if not update_check_enabled() or getattr(self, "_stopped", False):
            return
        self._update_timer = Timer(delay, self._check_for_update)
        self._update_timer.daemon = True
        self._update_timer.start()

    def _check_for_update(self):
        release = None
        try:
            release = fetch_latest_release()
        except Exception as e:  # network errors must not stop the timer
            LOG.info("Checking for a GroBro update failed: %s", e)
        try:
            state = update_state(release)
            latest = state.get("latest_version")
            if latest and latest != version.VERSION:
                LOG.info("GroBro %s is available, running %s", latest, version.VERSION)
            if release is not None or not getattr(self, "_update_published", False):
                self._client.publish(self._bridge_topic("update"), json.dumps(state, sort_keys=True), retain=True)
                self._update_published = True
        except Exception:
            LOG.exception("Publishing the update state failed")
        self._schedule_update_check(UPDATE_CHECK_INTERVAL)

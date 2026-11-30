import pytest


@pytest.fixture(autouse=True)
def _tmp_config_dir(tmp_path, monkeypatch):
    """Redirect GroBro's persistent /config storage into a per-test tmp dir."""
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    monkeypatch.setattr("grobro.settings.CONFIG_DIR", str(config_dir))
    return config_dir


@pytest.fixture(autouse=True)
def _reset_bat_count_cache():
    from grobro.ha.state import _BAT_COUNT_UNKNOWN, _MAX_BAT_CACHE
    _MAX_BAT_CACHE.clear()
    _BAT_COUNT_UNKNOWN.clear()
    yield
    _MAX_BAT_CACHE.clear()
    _BAT_COUNT_UNKNOWN.clear()


@pytest.fixture(autouse=True)
def _immediate_readback(monkeypatch):
    """The read-back after a write waits READBACK_DELAY, tests see it right away."""
    from grobro.ha.commands import CommandsMixin

    monkeypatch.setattr(CommandsMixin, "_schedule_readback", lambda self, command: self._send_command(command))


@pytest.fixture(autouse=True)
def _no_read_all_interval(monkeypatch):
    """READ_ALL_INTERVAL is on by default, no reads and timer threads unless a test turns it on."""
    monkeypatch.setattr("grobro.settings.READ_ALL_INTERVAL", 0)


@pytest.fixture(autouse=True)
def _no_time_sync_timer(monkeypatch):
    """The 00:00/12:00 time sync is always scheduled, no real timer threads in tests."""
    from unittest.mock import MagicMock
    monkeypatch.setattr("grobro.ha.time_sync.Timer", MagicMock())

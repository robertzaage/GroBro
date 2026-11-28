"""Home Assistant blueprints and dashboard examples in the repository."""

from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).parent.parent
BLUEPRINTS = sorted((ROOT / "blueprints").rglob("*.yaml"))
DASHBOARDS = sorted((ROOT / "docs" / "dashboards").glob("*.yaml"))


class _Input(str):
    pass


class BlueprintLoader(yaml.SafeLoader):
    pass


BlueprintLoader.add_constructor("!input", lambda loader, node: _Input(loader.construct_scalar(node)))


def test_there_are_blueprints():
    assert BLUEPRINTS and DASHBOARDS


@pytest.mark.parametrize("path", BLUEPRINTS, ids=lambda p: p.name)
def test_blueprint(path):
    data = yaml.load(path.read_text(), Loader=BlueprintLoader)
    meta = data["blueprint"]
    assert meta["domain"] == "automation"
    assert meta["source_url"].endswith(str(path.relative_to(ROOT)))
    inputs = set(meta["input"])
    used = set()

    def walk(value):
        if isinstance(value, _Input):
            used.add(str(value))
        elif isinstance(value, dict):
            for item in value.values():
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)

    walk({key: value for key, value in data.items() if key != "blueprint"})
    assert used == inputs, f"unused or undefined inputs: {used ^ inputs}"
    assert data["triggers"] and data["actions"]


@pytest.mark.parametrize("path", DASHBOARDS, ids=lambda p: p.name)
def test_dashboard(path):
    data = yaml.safe_load(path.read_text())
    assert data["type"] == "sections" and data["sections"]
    text = path.read_text()
    assert "<serial>" in text

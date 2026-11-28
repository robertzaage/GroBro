"""The version bump of the release workflow."""

from pathlib import Path

import pytest

from grobro.tools.release_version import main, set_version
from grobro.version import read_version

CONFIG = Path(__file__).parent.parent / "config.yaml"
# config.yaml as it was before the first release with a prebuilt image
BEFORE_IMAGE = CONFIG.read_text().replace("\nimage: ghcr.io/robertzaage/grobro\n", "\n# image: ghcr.io/robertzaage/grobro (enabled by the release workflow)\n")


def test_sets_the_version_and_enables_the_image(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text(BEFORE_IMAGE)
    assert main(["v9.8.7", "--file", str(path), "--enable-image"]) == 0
    text = path.read_text()
    assert read_version(path) == "9.8.7"
    assert "\nimage: ghcr.io/robertzaage/grobro\n" in text
    assert "# image:" not in text
    # Everything else stays as it is
    assert len(text.splitlines()) == len(BEFORE_IMAGE.splitlines())


def test_image_stays_disabled_without_the_flag():
    assert "\nimage:" not in set_version(BEFORE_IMAGE, "9.8.7")


def test_enabling_twice_changes_nothing():
    once = set_version(BEFORE_IMAGE, "9.8.7", enable_image=True)
    assert set_version(once, "9.8.7", enable_image=True) == once


@pytest.mark.parametrize("version", ["3.1", "3.1.0-beta", "latest", ""])
def test_rejects_other_tags(version):
    with pytest.raises(ValueError):
        set_version(CONFIG.read_text(), version)


def test_config_uses_the_prebuilt_image():
    assert "\nimage: ghcr.io/robertzaage/grobro\n" in CONFIG.read_text()
    # A later release only changes the version
    assert set_version(CONFIG.read_text(), "9.8.7", enable_image=True) == CONFIG.read_text().replace(
        f'version: "{read_version(CONFIG)}"', 'version: "9.8.7"'
    )

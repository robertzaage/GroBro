"""Sets the add-on version in config.yaml, used by the release workflow.

The image of a release is pushed first and the version is set on main afterwards, because Home
Assistant offers the update as soon as config.yaml changes and pulls `image:` with that version.

    python -m grobro.tools.release_version 3.1.0 [--file config.yaml] [--enable-image]
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

VERSION = re.compile(r"^\d+\.\d+\.\d+$")
IMAGE_PLACEHOLDER = re.compile(r"^# image: (\S+).*$", re.MULTILINE)


def set_version(text: str, version: str, enable_image: bool = False) -> str:
    if not VERSION.match(version):
        raise ValueError(f"not a version: {version}")
    text, count = re.subn(r'^version: .*$', f'version: "{version}"', text, count=1, flags=re.MULTILINE)
    if count != 1:
        raise ValueError("no version line in config.yaml")
    if enable_image:
        text = IMAGE_PLACEHOLDER.sub(r"image: \1", text, count=1)
    return text


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("version", help="e.g. 3.1.0 or v3.1.0")
    parser.add_argument("--file", default="config.yaml")
    parser.add_argument("--enable-image", action="store_true", help="use the prebuilt image from now on")
    args = parser.parse_args(argv)
    path = Path(args.file)
    path.write_text(set_version(path.read_text(), args.version.removeprefix("v"), args.enable_image))
    return 0


if __name__ == "__main__":
    sys.exit(main())

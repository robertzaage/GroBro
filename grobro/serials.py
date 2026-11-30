"""Growatt serials, cleaned of the stray bytes some dataloggers send."""

import re

_NOT_SERIAL = re.compile(r"[^A-Za-z0-9]")


def clean_serial(raw: bytes | str) -> str:
    """Only the letters and digits of a serial.

    Some dataloggers pad serials with junk bytes, e.g. `s/33/ZGQ0F5601J?\\x18` in a topic or
    `RAQ0E8H042` followed by two non-ASCII bytes in a frame. They would end up in topics and
    file names.
    """
    if isinstance(raw, bytes):
        raw = raw.decode("ascii", errors="ignore")
    return _NOT_SERIAL.sub("", raw)

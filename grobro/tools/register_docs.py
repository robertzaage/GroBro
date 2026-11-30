#!/usr/bin/env python3
"""Generate the register reference pages of the docs site from the register maps.

Usage: python -m grobro.tools.register_docs <output dir>
The pages are generated at build time and not checked in, so they always match the maps.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

from grobro.model import growatt_registers as gr

SAFETY_NOTE = (
    '!!! warning "Writing to your device"\n'
    "    Controls change settings of your device. Wrong values can damage it or the battery. Read\n"
    "    [Controlling NOAH, NEXA and NEO safely]"
    "(https://github.com/robertzaage/GroBro/blob/main/HOME_ASSISTANT.md#controlling-noah-nexa-and-neo-safely)"
    " first.\n"
)
EXPERIMENTAL = "🧪 experimental"
MAX_INLINE_OPTIONS = 8


@dataclass(frozen=True)
class Family:
    slug: str
    title: str
    description: str
    registers: gr.GroBroRegisters
    values_experimental: bool
    controls_experimental: bool


# Mirrors the supported devices table in the README
FAMILIES = [
    Family("noah", "NOAH", "Balcony battery NOAH 2000", gr.KNOWN_NOAH_REGISTERS, False, False),
    Family("nexa", "NEXA", "Balcony battery NEXA 2000", gr.KNOWN_NEXA_REGISTERS, False, False),
    Family("neo", "NEO", "Balcony inverters like the NEO 800M-X, also behind a ShineWeLink-X2",
           gr.KNOWN_NEO_REGISTERS, False, False),
    Family("spf", "SPF", "Off-grid inverters with a Shine WiFi-X", gr.KNOWN_SPF_REGISTERS, False, True),
    Family("xh2", "MIN TL-X / TL-XH", "Single-phase inverters, e.g. the TL-XH2 with a ShineWiFi-X2",
           gr.KNOWN_XH2_REGISTERS, False, True),
    Family("mod", "MOD / MID / MAX / WIT", "Three-phase inverters, e.g. the MOD series with a ShineWiFi-X",
           gr.KNOWN_MOD_REGISTERS, True, True),
    Family("sph", "SPH / SPA", "Storage inverters", gr.KNOWN_SPH_REGISTERS, True, True),
]


def _used_by(registers: gr.GroBroRegisters) -> tuple[list[str], list[str]]:
    """Datalogger serial prefixes and inverter models that use this register map."""
    prefixes = [f"`{p}` ({name})" for p, name, regs in gr.DEVICE_PREFIXES if regs is registers]
    models: dict[str, list[str]] = {}
    for prefix, (name, regs) in gr.INVERTER_PREFIXES.items():
        if regs is registers:
            models.setdefault(name, []).append(prefix)
    return prefixes, [f"{name} ({', '.join(f'`{p}`' for p in ps)})" for name, ps in models.items()]


def _cell(text: object) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def _position(pos: gr.GrowattRegisterPosition, data: gr.GrowattRegisterDataType) -> str:
    """Register number, the bytes in it for sizes other than one register, and bit fields."""
    regs = max(1, (pos.offset + pos.size + 1) // 2)
    text = str(pos.register_no) if regs == 1 else f"{pos.register_no}–{pos.register_no + regs - 1}"
    if pos.size == 1:
        text += " low byte" if pos.offset else " high byte"
    elif pos.offset:
        text += f" +{pos.offset} byte"
    if data.bit_width is not None:
        last = data.bit_shift + data.bit_width - 1
        text += f" bit {data.bit_shift}" if data.bit_width == 1 else f" bits {data.bit_shift}–{last}"
    return text


def _data_type(data: gr.GrowattRegisterDataType) -> str:
    text = data.data_type.value
    factor = data.mult
    delta = 0.0
    if factor is None and data.float_options:
        factor = data.float_options.multiplier
        delta = data.float_options.delta
    if data.data_type in (gr.GrowattRegisterDataTypes.FLOAT, gr.GrowattRegisterDataTypes.SIGNED_FLOAT):
        formula = "raw"
        if factor not in (None, 1):
            formula += f" × {factor:g}"
        if delta:
            formula += f" {'+' if delta > 0 else '−'} {abs(delta):g}"
        if formula != "raw":
            text += f" ({formula})"
    return text


def _options(values: dict) -> str:
    items = [f"{k} = {v}" for k, v in values.items()]
    if len(items) > MAX_INLINE_OPTIONS:
        return f"{len(items)} values"
    return ", ".join(items)


def _notes(entry, family_experimental: bool, extra: list[str]) -> str:
    notes = list(extra)
    if getattr(entry.homeassistant, "enabled_by_default", True) is False:
        notes.append("hidden by default")
    if entry.experimental or family_experimental:
        notes.append(EXPERIMENTAL)
    if entry.note:
        notes.append(entry.note)
    return "; ".join(notes)


def _table(header: list[str], rows: list[list[str]]) -> str:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(_cell(c) for c in row) + " |" for row in rows]
    return "\n".join(lines) + "\n"


def _sensor_rows(family: Family) -> list[list[str]]:
    rows = []
    for key, entry in sorted(family.registers.input_registers.items(), key=_sort_key):
        g, ha = entry.growatt, entry.homeassistant
        extra = []
        if g.data.enum_options:
            extra.append(_options(g.data.enum_options.values))
        rows.append([
            f"`{key}`", ha.name, _position(g.position, g.data), _data_type(g.data),
            ha.unit_of_measurement or "", _notes(entry, family.values_experimental, extra),
        ])
    return rows


def _range(ha) -> str:
    options = getattr(ha, "options", None)
    if options:
        return _options(options)
    if ha.min is not None or ha.max is not None:
        text = f"{ha.min:g} to {ha.max:g}" if ha.min is not None and ha.max is not None else ""
        if ha.step not in (None, 1):
            text += f", step {ha.step:g}"
        return text
    return ""


def _control_rows(family: Family) -> list[list[str]]:
    rows = []
    for key, entry in sorted(family.registers.holding_registers.items(), key=_sort_key):
        g, ha = entry.growatt, entry.homeassistant
        extra = []
        if ha.type == "sensor":
            extra.append("read-only")
        if ha.available_if:
            extra.append(f"only with `{ha.available_if.key}` {' or '.join(ha.available_if.values)}")
        rows.append([
            f"`{key}`", ha.name, _position(g.position, g.data), ha.type, _range(ha),
            ha.unit_of_measurement or "", _notes(entry, family.controls_experimental, extra),
        ])
    return rows


def _config_rows(family: Family) -> list[list[str]]:
    rows = []
    for key, entry in sorted(family.registers.config_registers.items(), key=lambda kv: kv[1].growatt.register_no):
        ha = entry.homeassistant
        rows.append([
            f"`{key}`", ha.name, str(entry.growatt.register_no), ha.type, _range(ha),
            ha.unit_of_measurement or "", _notes(entry, False, []),
        ])
    return rows


def _sort_key(item) -> tuple:
    pos = item[1].growatt.position
    return (pos.register_no, pos.offset, item[1].growatt.data.bit_shift, item[0])


def family_page(family: Family) -> str:
    prefixes, models = _used_by(family.registers)
    out = [f"# {family.title}\n", f"{family.description}.\n"]
    if prefixes:
        out.append(f"**Datalogger serials:** {', '.join(prefixes)}\n")
    if models:
        out.append("**Inverters behind other dataloggers:** " + ", ".join(models) + "\n")
    status = {
        (False, False): "Values and controls are confirmed by users.",
        (False, True): "Values are confirmed by users, controls are experimental.",
        (True, True): "Values and controls are experimental.",
    }[(family.values_experimental, family.controls_experimental)]
    out.append(
        f"{status} Experimental means based on the Growatt protocol documents, not confirmed on a real "
        "device yet. If yours works or shows wrong values, please "
        "[tell us in an issue](https://github.com/robertzaage/GroBro/issues/new/choose).\n"
    )
    out.append(
        "Name is the entity name in Home Assistant, the key is part of its unique ID "
        "(`grobro_<serial>_<key>`). Registers are Modbus register numbers. Values hidden by default can be "
        "enabled on the device page in Home Assistant.\n"
    )
    out.append("## Sensors\n")
    out.append(_table(["Key", "Name", "Register", "Data type", "Unit", "Notes"], _sensor_rows(family)))
    if family.registers.holding_registers:
        out.append("## Controls\n")
        out.append(SAFETY_NOTE)
        out.append(_table(["Key", "Name", "Register", "Entity", "Range", "Unit", "Notes"], _control_rows(family)))
    if family.registers.config_registers:
        out.append("## Datalogger settings\n")
        out.append(
            "Settings of the datalogger itself, read and written with config messages instead of Modbus.\n"
        )
        out.append(_table(["Key", "Name", "Config no.", "Entity", "Range", "Unit", "Notes"], _config_rows(family)))
    return "\n".join(out)


def index_page() -> str:
    rows = []
    for f in FAMILIES:
        r = f.registers
        rows.append([
            f"[{f.title}]({f.slug}.md)", f.description, str(len(r.input_registers)),
            str(len(r.holding_registers)),
            f"values {'🧪' if f.values_experimental else '✅'}, controls {'🧪' if f.controls_experimental else '✅'}",
        ])
    return "\n".join([
        "# Register maps\n",
        "Every value and control GroBro knows, generated from the register maps in "
        "[`grobro/model`](https://github.com/robertzaage/GroBro/tree/main/grobro/model).\n",
        _table(["Family", "Devices", "Sensors", "Controls", "Status"], rows),
        "✅ confirmed by users, 🧪 experimental. Single registers can be experimental in a confirmed family, "
        "they are marked in the tables.\n",
    ])


def generate(out_dir: Path) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    written = [out_dir / "index.md"]
    written[0].write_text(index_page(), encoding="utf-8")
    for family in FAMILIES:
        path = out_dir / f"{family.slug}.md"
        path.write_text(family_page(family), encoding="utf-8")
        written.append(path)
    return written


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print(__doc__.strip().splitlines()[2], file=sys.stderr)
        return 2
    for path in generate(Path(args[0])):
        print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())

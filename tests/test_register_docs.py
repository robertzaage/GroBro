from grobro.model import growatt_registers as gr
from grobro.tools import register_docs


def test_generates_a_page_per_family(tmp_path):
    written = register_docs.generate(tmp_path)
    assert {p.name for p in written} == {"index.md"} | {f"{f.slug}.md" for f in register_docs.FAMILIES}


def test_every_register_map_has_a_family():
    maps = {id(regs) for _, _, regs in gr.DEVICE_PREFIXES}
    maps |= {id(regs) for _, regs in gr.INVERTER_PREFIXES.values()}
    assert maps == {id(f.registers) for f in register_docs.FAMILIES}


def test_family_page_lists_every_register():
    for family in register_docs.FAMILIES:
        page = register_docs.family_page(family)
        regs = family.registers
        for key in [*regs.input_registers, *regs.holding_registers, *regs.config_registers]:
            assert f"| `{key}` |" in page, (family.slug, key)


def test_controls_carry_the_safety_note():
    page = register_docs.family_page(next(f for f in register_docs.FAMILIES if f.slug == "noah"))
    assert "Writing to your device" in page


def test_experimental_register_in_confirmed_family():
    nexa = next(f for f in register_docs.FAMILIES if f.slug == "nexa")
    row = next(line for line in register_docs.family_page(nexa).splitlines() if "`slot1_monday`" in line)
    assert register_docs.EXPERIMENTAL in row
    row = next(line for line in register_docs.family_page(nexa).splitlines() if "`slot1_power`" in line)
    assert register_docs.EXPERIMENTAL not in row


def test_position_and_data_type():
    pos = gr.GrowattRegisterPosition
    data = gr.GrowattRegisterDataType
    assert register_docs._position(pos(register_no=3000, offset=0, size=1), data(data_type="INT")) == "3000 high byte"
    assert register_docs._position(pos(register_no=3001, size=4), data(data_type="INT")) == "3001–3002"
    assert register_docs._position(pos(register_no=342), data(data_type="INT", bit_shift=2, bit_width=1)) == "342 bit 2"
    temp = data(data_type="FLOAT", float_options={"multiplier": 0.1, "delta": -273.1})
    assert register_docs._data_type(temp) == "FLOAT (raw × 0.1 − 273.1)"


def test_docs_fields_stay_out_of_discovery():
    entry = gr.KNOWN_NEXA_REGISTERS.holding_registers["slot1_monday"]
    assert entry.experimental
    assert "experimental" not in entry.homeassistant.model_dump()


def test_power_factor_data_type():
    data = gr.GrowattRegisterDataType(data_type="POWER_FACTOR")
    assert data.parse((19967).to_bytes(2, "big")) == 0.9967
    assert data.parse((20000).to_bytes(2, "big")) == 1.0
    assert data.parse((9950).to_bytes(2, "big")) == 0.995
    assert data.parse((0xFFFF).to_bytes(2, "big")) is None
    assert register_docs._data_type(data) == "POWER_FACTOR"

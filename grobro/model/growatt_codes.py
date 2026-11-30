"""Readable texts for Growatt fault and warning codes, used by the combined status sensor.

Only tables from the official Growatt protocol documents are listed here:
- SPH/SPA: inverter fault code (input register 105), Modbus RTU Protocol II V1.20 (&*1)
- SPF: fault code (input register 40) and warning bits (41/42), OffGrid Modbus Protocol V0.26 (&*1, &*8)

The fault and warning main codes of TL-X, TL-XH and MOD inverters (input registers 3105/3106)
have no table in the protocol documents. Their texts come from the troubleshooting tables of the
MOD TL3-XH manual (GR-UM-246-A-02), the MIN TL-XH manual uses the same codes. That the registers
hold the code shown on the display is an assumption. The NEO has no table, its raw code is shown.
"""

from dataclasses import dataclass, field

from grobro.model.growatt_registers import (
    KNOWN_MOD_REGISTERS,
    KNOWN_SPF_REGISTERS,
    KNOWN_SPH_REGISTERS,
    KNOWN_XH2_REGISTERS,
    GroBroRegisters,
)

# Inverter fault code &*1, values 1-23 are shown as "Error 100" to "Error 122" on the inverter
LEGACY_FAULT_TEXTS: dict[int, str] = {
    **{code: f"Error {99 + code}" for code in range(1, 24)},
    24: "Auto test failed",
    25: "No AC connection",
    26: "PV isolation low",
    27: "Residual current high",
    28: "Output DC current high",
    29: "PV voltage high",
    30: "AC voltage out of range",
    31: "AC frequency out of range",
    32: "Module hot",
}

SPF_FAULT_TEXTS: dict[int, str] = {
    1: "Fan lock",
    2: "Over temperature",
    3: "Battery voltage high",
    4: "Battery voltage low",
    5: "Output short circuit",
    6: "Output voltage high",
    7: "Overload",
    8: "Bus voltage high",
    9: "Bus soft start failed",
    11: "Main relay failed",
    51: "Over current",
    52: "Bus voltage low",
    53: "Inverter soft start failed",
    56: "IGBT over current",
    58: "Output voltage low",
    60: "Negative power",
    61: "PV voltage high",
    62: "Internal communication error",
    80: "CAN communication failed",
    81: "Host lost",
}

SPF_WARNING_BITS: dict[int, str] = {
    0: "Fan lock",
    1: "Battery overcharged",
    2: "Battery voltage low",
    3: "Overload",
    4: "Output power derating",
    5: "Solar stopped, battery low",
    6: "Solar stopped, PV voltage high",
    7: "Solar stopped, overload",
    8: "Parallel grid input different",
    9: "Parallel grid phase error",
    10: "Parallel output phase loss",
    11: "Over temperature",
    12: "Buck current high",
    13: "Battery disconnected",
    14: "BMS communication error",
    15: "PV power insufficient",
}

SPF_WARNING_BITS_HIGH: dict[int, str] = {
    0: "No battery, parallel disabled",
    1: "Parallel version different",
    3: "Parallel capacity different",
    4: "Host lost",
    5: "BMS cell over voltage",
    6: "BMS total over voltage",
    7: "BMS discharge over current",
    8: "BMS charge over current",
    9: "BMS over temperature",
    10: "Battery voltage inconsistent",
}

# TL-X, TL-XH and MOD inverters: Error codes of the MOD TL3-XH manual
INVERTER_ERROR_TEXTS: dict[int, str] = {
    200: "AFCI fault",
    201: "Leakage current too high",
    202: "DC input voltage too high",
    203: "PV isolation low",
    300: "AC voltage out of range",
    301: "AC terminals reversed",
    302: "No AC connection",
    303: "Neutral or earth abnormal",
    304: "AC frequency out of range",
    305: "Overload",
    306: "CT L and N reversed",
    307: "No data from the smart meter CT",
    308: "Smart meter pairing took too long",
    400: "DC injection abnormal",
    401: "DC voltage high",
    402: "Output DC current too high",
    403: "Output current unbalanced",
    404: "Bus sampling fault",
    405: "Relay fault",
    406: "Model initialization fault",
    407: "Auto test failed",
    408: "Temperature too high",
    409: "Bus voltage abnormal",
    410: "Battery voltage sampling inconsistent",
    411: "Internal communication fault",
    412: "Temperature sensor connection abnormal",
    413: "IGBT drive fault",
    414: "EEPROM fault",
    415: "Internal power test failed",
    416: "Software overcurrent protection",
    417: "Grid voltage sampling inconsistent",
    418: "DSP and COM firmware don't match",
    419: "Leakage current sampling inconsistent",
    420: "GFCI module damaged",
    421: "CPLD abnormal",
    422: "Sampling inconsistent",
    425: "AFCI self-test failed",
    500: "BMS communication fault",
    501: "BMS fault, no charging or discharging",
    502: "Battery voltage low",
    503: "Battery voltage high",
    505: "Battery terminals reversed",
    506: "Battery terminal open",
    507: "Battery overload",
    508: "Bus 2 voltage abnormal",
    509: "Battery charge overcurrent",
    510: "Battery discharge overcurrent",
    511: "Battery soft start failed",
    600: "Backup output short circuit",
    601: "Bus voltage low",
    602: "AC port voltage abnormal",
    603: "Soft start timeout",
    604: "Off-grid output voltage too low",
    605: "Balance circuit fault",
    606: "DC voltage high",
    607: "Backup output overload",
    608: "Off-grid parallel signal error",
    609: "Off-grid box not detected",
    700: "No communication with the inverter",
    701: "Off-grid box grid relay fault",
    702: "Off-grid box generator relay fault",
    703: "Off-grid box overloaded",
    704: "Off-grid box split-phase overload",
    705: "Off-grid box too hot",
}

# TL-X, TL-XH and MOD inverters: Warning codes of the MOD TL3-XH manual
INVERTER_WARNING_TEXTS: dict[int, str] = {
    200: "String fault",
    201: "String PID terminal detection error",
    202: "DC surge protection abnormal",
    203: "PV short circuit",
    204: "Dry contact abnormal",
    205: "PV boost driver broken",
    206: "AC surge protection abnormal",
    207: "USB overcurrent",
    208: "DC fuse open",
    209: "DC input voltage too high",
    210: "PV reversed",
    300: "No grid",
    301: "Grid voltage out of range",
    302: "Grid frequency out of range",
    303: "Backup output overload",
    304: "CT open or wrong",
    305: "CT reversed or ground fault",
    306: "No data from the smart meter CT",
    307: "Communication fault",
    400: "Fan abnormal",
    401: "Meter abnormal",
    402: "Optimizer communication abnormal",
    403: "String communication abnormal",
    404: "EEPROM abnormal",
    405: "DSP and COM firmware don't match",
    406: "Boost module error",
    500: "No communication with the lithium battery",
    501: "Battery terminal open",
    502: "Battery voltage high",
    503: "Battery voltage low",
    504: "Battery terminals reversed",
    505: "Lead-acid battery temperature sensor open",
    506: "Battery temperature out of range",
    507: "BMS fault, no charging or discharging",
    508: "Battery overload",
    509: "BMS message failure",
    510: "Battery surge protection abnormal",
    600: "DC injection abnormal",
    601: "DC voltage high",
    602: "Off-grid output voltage too low",
    603: "Off-grid output voltage too high",
    604: "Off-grid output overcurrent",
    605: "Off-grid bus voltage too low",
    606: "Off-grid output overloaded",
    607: "No communication with the off-grid box",
    608: "Off-grid box alarm",
    700: "Off-grid box fan fault",
    701: "Generator start abnormal",
}


@dataclass(frozen=True)
class CodeTables:
    """Fault code, warning bits and warning code registers of a register map and their texts."""

    fault: tuple[str, dict[int, str]] | None = None
    warning_bits: list[tuple[str, dict[int, str]]] = field(default_factory=list)
    warning_code: tuple[str, dict[int, str]] | None = None


_CODE_TABLES: list[tuple[GroBroRegisters, CodeTables]] = [
    (KNOWN_SPH_REGISTERS, CodeTables(fault=("Fault_code", LEGACY_FAULT_TEXTS))),
    (
        KNOWN_SPF_REGISTERS,
        CodeTables(
            fault=("Fault_code", SPF_FAULT_TEXTS),
            warning_bits=[("Warning_code", SPF_WARNING_BITS), ("Fault_value", SPF_WARNING_BITS_HIGH)],
        ),
    ),
    *(
        (
            registers,
            CodeTables(
                fault=("Fault_code", INVERTER_ERROR_TEXTS),
                warning_code=("Warning_code", INVERTER_WARNING_TEXTS),
            ),
        )
        for registers in (KNOWN_XH2_REGISTERS, KNOWN_MOD_REGISTERS)
    ),
]


def _tables(known_registers: GroBroRegisters | None) -> CodeTables:
    for registers, tables in _CODE_TABLES:
        if registers is known_registers:
            return tables
    return CodeTables()


def fault_text(known_registers: GroBroRegisters | None, code: int) -> str:
    """Readable text of a fault code, e.g. "PV isolation low (26)", or "Code 26" if unknown."""
    fault = _tables(known_registers).fault
    text = fault[1].get(code) if fault else None
    return f"{text} ({code})" if text else f"Code {code}"


def warning_keys(known_registers: GroBroRegisters | None) -> list[str]:
    """Payload keys holding warning bits or a warning code."""
    tables = _tables(known_registers)
    keys = [key for key, _ in tables.warning_bits]
    if tables.warning_code:
        keys.append(tables.warning_code[0])
    return keys


def warning_texts(known_registers: GroBroRegisters | None, payload: dict) -> list[str]:
    """Readable texts of all active warnings in a payload."""
    tables = _tables(known_registers)
    texts: list[str] = []
    for key, bits in tables.warning_bits:
        value = payload.get(key)
        if not isinstance(value, (int, float)) or value <= 0:
            continue
        value = int(value)
        texts.extend(text for bit, text in bits.items() if value & (1 << bit))
    if tables.warning_code:
        key, codes = tables.warning_code
        value = payload.get(key)
        if isinstance(value, (int, float)) and value > 0:
            code = int(value)
            texts.append(f"{codes[code]} ({code})" if code in codes else f"Warning {code}")
    return texts

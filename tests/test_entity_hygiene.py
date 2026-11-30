"""Entities new installs see by default, and readable entity names."""

import pytest

from grobro.model import growatt_registers as regs

MAPS = {
    "neo": regs.KNOWN_NEO_REGISTERS, "noah": regs.KNOWN_NOAH_REGISTERS, "nexa": regs.KNOWN_NEXA_REGISTERS,
    "spf": regs.KNOWN_SPF_REGISTERS, "xh2": regs.KNOWN_XH2_REGISTERS, "mod": regs.KNOWN_MOD_REGISTERS,
    "sph": regs.KNOWN_SPH_REGISTERS,
}
# Hidden entities must never be what people use for the Energy dashboard or automations
ALWAYS_VISIBLE_DEVICE_CLASSES = {"power", "energy", "battery"}
# Hidden on purpose: wrong on at least one model, see the note in their map
KNOWN_UNRELIABLE = {"spf.Battery_Charge_Today", "spf.Battery_Charge_Total"}


@pytest.mark.parametrize("family", MAPS)
def test_important_entities_stay_visible(family):
    for name, reg in MAPS[family].input_registers.items():
        ha = reg.homeassistant
        if ha.enabled_by_default or f"{family}.{name}" in KNOWN_UNRELIABLE:
            continue
        assert ha.device_class not in ALWAYS_VISIBLE_DEVICE_CLASSES, f"{family}.{name}"
        assert ha.state_class not in ("total", "total_increasing"), f"{family}.{name}"
        assert "status" not in name.lower() and "soc" not in name.lower(), f"{family}.{name}"


@pytest.mark.parametrize("family", MAPS)
def test_entity_names_are_tidy(family):
    registers = MAPS[family]
    for group in (registers.input_registers, registers.holding_registers, registers.config_registers):
        for name, reg in group.items():
            if not reg.homeassistant.publish:
                continue
            label = reg.homeassistant.name
            assert label == label.strip(), f"{family}.{name}: {label!r}"
            assert len(label) <= 40, f"{family}.{name}: {label!r}"
            assert label.lower() != "reserved" and "(reserved)" not in label.lower(), f"{family}.{name}: {label!r}"


def test_hidden_entities_are_discovered_disabled():
    import json
    from unittest.mock import MagicMock, patch

    from grobro import ha
    from grobro.model.mqtt_config import MQTTConfig
    with patch("paho.mqtt.client.Client", return_value=MagicMock()):
        client = ha.Client(MQTTConfig(host="localhost", port=1883))
    client._publish_device_discovery("QMN0000TEST0001")
    payload = json.loads(next(c.args[1] for c in client._client.publish.call_args_list if c.args[0] == "homeassistant/device/QMN0000TEST0001/config"))
    assert payload["cmps"]["grobro_QMN0000TEST0001_Temp4"]["enabled_by_default"] is False
    assert "enabled_by_default" not in payload["cmps"]["grobro_QMN0000TEST0001_Pac"]

# GroBro

GroBro brings Growatt inverters, NOAH and NEXA batteries into Home Assistant over your local MQTT broker. No cloud needed.

This site lists every value and control GroBro knows, per device family:

- [Register maps](registers/index.md)

Setup and everything else lives in the repository:

- [Installation and configuration](https://github.com/robertzaage/GroBro/blob/main/CONFIGURATION.md)
- [Home Assistant guide](https://github.com/robertzaage/GroBro/blob/main/HOME_ASSISTANT.md)
- [Troubleshooting](https://github.com/robertzaage/GroBro/blob/main/TROUBLESHOOTING.md)

## Missing a value?

The register maps are JSON files in [`grobro/model`](https://github.com/robertzaage/GroBro/tree/main/grobro/model). If your device shows a wrong value or one is missing, open a [device report](https://github.com/robertzaage/GroBro/issues/new?template=device_report.yml) with a support bundle.

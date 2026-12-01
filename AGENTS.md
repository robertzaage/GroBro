# AGENTS.md

Guidance for coding agents working on GroBro. Humans: see [DEVELOPMENT.md](DEVELOPMENT.md).

GroBro bridges Growatt devices (inverters, NOAH/NEXA batteries, dataloggers) that publish to
a local MQTT broker into Home Assistant via MQTT discovery. It runs as a Home Assistant add-on
and as a container image. It is local-first: nothing leaves the local network unless the user
enables `GROWATT_CLOUD`.

## Setup and checks

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
pytest                                   # must pass
ruff check grobro tests                  # must pass
mypy                                     # must pass
GROBRO_UPDATE_SNAPSHOTS=1 pytest tests/test_snapshots.py   # only after intended output changes
```

Run all three checks before finishing a change. Review every snapshot diff: the snapshots pin all
MQTT output (discovery, states, commands), so an unexpected diff is a regression.

## Layout

- `grobro/broker/`: built-in MQTT 3.1.1 server for the dataloggers (`DEVICE_BROKER=builtin`).
- `grobro/grobro/`: device side, split into mixins (`config`, `modbus`, `forward`) combined in
  `client.py`. Unscrambling, parsing, device detection, commands to devices.
- `grobro/ha/`: Home Assistant side, split into mixins (`discovery`, `state`, `value_cache`,
  `commands`, `time_sync`, `bridge`, `meter`, `update`) combined in `client.py`. Shared state is declared in
  `base.py`.
- `grobro/model/*.json`: register maps per device family. Prefer changing JSON over code.
- `grobro/settings.py`: every option, read once from the environment.
- `tests/model/data/*.bin`: real captured messages. Every fixture needs a test.
- `docs/`: protocol, register system and Home Assistant internals.
- `website/` + `mkdocs.yml`: the docs site, built with Zensical. Its register pages are generated
  into `website/registers/` by `grobro/tools/register_docs.py` before the build, never edit or
  commit them.

## Rules

- **Options**: a new option goes into `grobro/settings.py`, `config.yaml` (`options` and
  `schema`), every file in `translations/` and the table in `CONFIGURATION.md`. A test checks
  the translations.
- **Writing to devices**: controls that write registers can damage hardware or batteries. Only
  map writable registers from a protocol document or a real capture, set `min`/`max` to the
  documented range, and mark new controls as experimental in `CHANGELOG.md`, the README
  device list and with `"experimental": true` in the map until someone confirmed them on a real
  device.
- **Discovery stability**: Home Assistant deletes and recreates a device when its discovery is
  cleared. Don't change unique IDs or entity keys without a migration (see
  `_migrate_entity_discovery`), and avoid discovery payloads that differ between restarts.
- **Callbacks**: paho stops its network loop on an exception in a callback. Code running in
  `on_message` or in timers must not raise.
- **Privacy**: never log or publish credentials. The support bundle must not contain serials,
  network settings or secrets; extend the anonymizer tests when adding data to it.
- **Fixtures**: captured messages contain serials. Anonymize them before adding a fixture
  (CRCs then no longer match, tests compare frames without the CRC).

## Style

- Python 3.11+, line length 120, ruff rules `F`, `I`, `B`, `UP`.
- Comments explain why, not what. Docstrings are short.
- User-facing text (docs, entity names, log messages) is plain English, short sentences.
- Log messages: `%s` arguments instead of f-strings, no prefixes, no closing period or `...`.
  Errors read "<doing something> failed: <error>" and name the device or topic. INFO lines and
  above go into the support bundle, so config values, hosts and raw frames are logged at DEBUG.
- `CHANGELOG.md`: newest section on top, `### New Features` / `### Bug Fixes`, bullets start
  with `+ `, written as user-facing sentences, ending with ` (#issue)` if there is one.
- Commit messages: one short subject line.

## Releases

Add the `## vX.Y.Z` changelog section, then publish a GitHub release tagged `vX.Y.Z` with that
section as notes. Don't bump `version:` in `config.yaml` by hand: `release.yml` pushes the images
first and then sets the version, because Home Assistant offers the update as soon as it changes.

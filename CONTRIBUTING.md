# Contributing to GroBro

Thanks for helping! Here's how to get your contribution in quickly.

## Questions and setup help

Please ask in the [discussions](https://github.com/robertzaage/GroBro/discussions) or on Matrix at [#grobro:matrix.org](https://matrix.to/#/#grobro:matrix.org). Issues are for bugs, device reports and feature requests.

## Device reports

Wrong values, a control that doesn't work or a device that works fine: open a "Device report" issue and attach a support bundle (`Create Support Bundle` on the GroBro device in Home Assistant). Serials are masked, but please have a look at the file before attaching it.

Message dumps of devices GroBro doesn't know yet help a lot. They contain your serials, so send them via Matrix instead of posting them.

## Pull requests

1. Set up the project as described in [DEVELOPMENT.md](DEVELOPMENT.md#getting-started)
2. Keep a PR to one topic and add tests for your change
3. Run `pytest` and `ruff check grobro tests` before you push
4. Add a line to `CHANGELOG.md` for changes users will notice

New options go into `config.yaml`, all files in `translations/` and `CONFIGURATION.md`. Controls that write to a device stay experimental until someone confirmed them on a real device.

## Security issues

Please don't open a public issue. Report it privately via [Security → Report a vulnerability](https://github.com/robertzaage/GroBro/security/advisories/new).

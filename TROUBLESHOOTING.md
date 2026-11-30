# MQTT and network troubleshooting

Use these checks before changing device settings. They apply to a Linux Docker deployment with separate source and Home Assistant target brokers. Adapt names, hostnames and ports to your installation.

## Device availability and DNS

- Identify the device by its serial/MAC in your router's client list and record its current server configuration. Some solar-powered devices may disappear after dark. Retry during adequate daylight.
- Ping confirms IP reachability only. An inverter initiating an outbound MQTT connection does not need to expose an inbound MQTT listener or web interface.
- Check the local broker hostname with `getent ahostsv4 mqtt.example.com`. If using a local DNS resolver, check that the device actually uses it. No matching DNS log entry does not prove there is no connection: cached answers, alternate DNS or fixed IPs are possible.
- On your own gateway, inspect connection tracking for the device's IP, if supported. A capture on a switched LAN host normally cannot see all other clients' unicast traffic. Avoid publishing packet captures, serials or sensitive identifiers.
- An established TCP connection to port 7006 is evidence of transport connectivity, not proof of MQTT authentication or successful decoding.

## TLS checks

```sh
openssl s_client -connect mqtt.example.com:7006 \
  -servername mqtt.example.com -verify_hostname mqtt.example.com \
  -verify_return_error -tls1_2 -brief </dev/null
```

Inspect the peer hostname, expiry and certificate chain. Repeat with `-tls1_3` if relevant. The minimum TLS setting on a broker can permit newer versions too. See [Certificates](CERTIFICATES.md). A successful OpenSSL handshake proves the test client's trust path only, not the embedded firmware's trust store or MQTT login. Do not bypass certificate checks to conceal a chain/hostname problem.

With TLS to the device broker, the `Broker Certificate` sensor of the GroBro device shows whether the certificate is self-signed, when it expires and its key type. Devices set to the IP address of the broker don't verify the certificate at all, so a TLS failure there isn't caused by the certificate.

If OpenSSL accepts the chain but the device still aborts the handshake, try an RSA certificate. Some dataloggers (e.g. the ShineWeLink) were reported to reject ECDSA certificates, see [Certificates](CERTIFICATES.md#tips).

## Source versus target authentication

```sh
docker compose ps
docker logs --since 5m grobro
docker logs --since 5m grobro-mosquitto
docker logs --since 5m mosquitto
```

Check each broker separately. A source connection can succeed while the target reports `not authorised`. Confirm the configured username and the corresponding account in the correct password file, target TLS setting, port and host. GroBro connection attempt messages alone are not proof of successful authentication; check broker-side acceptance.

If `mosquitto_passwd` reports `Read-only file system` inside a running broker, inspect its mounts (`docker inspect --format '{{range .Mounts}}{{println .Source .Destination .RW}}{{end}}' mosquitto`). Keep the runtime config mount read-only. Back up the host-side password file and use an administrative tool or a temporary container with a writable mount to edit that file interactively. Never use `mosquitto_passwd -c` on a populated file. Restore appropriate ownership/permissions and reload the broker if supported. Check existing clients still authenticate. Do not print password hashes or Compose-expanded secrets into shared logs.

## Device connects but Mosquitto drops it

Some dataloggers (e.g. ShineWeLink, the ShineWiFi-X of MOD inverters, MIN TL-XH) use an MQTT client that isn't fully spec conform: they pad the serial in their topic with bytes that aren't valid UTF-8, and some send a second CONNECT on the same connection. Mosquitto enforces the spec and can't be told otherwise, so the TLS handshake succeeds but no messages arrive. The Mosquitto log shows `disconnected due to malformed packet` right after `Received SUBSCRIBE`, or `sending multiple CONNECT messages`.

In this case use [EMQX](https://github.com/emqx/emqx) as source broker on the TLS port. Since EMQX 6.3 it checks this too, so turn off its strict mode, at best only for the zone of the device listener (`mqtt.strict_mode = false`, see the [EMQX docs](https://docs.emqx.com/en/emqx/latest/configuration/mqtt.html)). Use its TLS listener, the plain listener rejects the connection with `invalid_proto_name`.

Or use the [built-in device broker](CONFIGURATION.md#built-in-device-broker-experimental) of GroBro (`DEVICE_BROKER=builtin`), it accepts these dataloggers.

## Device doesn't connect to the built-in device broker

- The GroBro log shows `Device broker listening on port 7006` after the start and `Device <serial> connected to the device broker` when a device logs in.
- Add-on: the port is only reachable with a host port for `7006/tcp` in the **Network** section. Container: publish it, e.g. `-p 7006:7006`. Use that host port on your device.
- Nothing else may listen on that host port, e.g. a TLS listener of the Mosquitto add-on.
- Devices set to a hostname reject the self-signed certificate of GroBro, use their IP address or set `DEVICE_BROKER_CERT` and `DEVICE_BROKER_KEY`, see [Certificates](CERTIFICATES.md).
- With `DEVICE_BROKER_ALLOW`, only the serials listed there get in. The log shows `refused <serial>` for the others.

## Discovery and telemetry

Once both bridge logins work, verify a real device connects to the source broker, publishes messages, and GroBro decodes them. The GroBro device in Home Assistant shows the source broker connection and lists every device it received messages from, with its decoding errors. Then check MQTT discovery and sensor values in Home Assistant. Controls stay empty until the settings were read, see [Controls without a value](HOME_ASSISTANT.md#controls-without-a-value). The `DEVICE_TIMEOUT` option enables offline tracking when greater than zero; tune it to the reporting interval. Do not interpret unavailable power as measured zero unless the device actually reports it.

If a device is absent from the Growatt portal, check account/installer association and ask the seller or manufacturer for supported datalogger configuration access. Do not redirect the original cloud hostname to a broker with a different certificate or disable device certificate validation. Change one device at a time, retain a rollback path and verify whether the manufacturer's app still works.

## What to include in a support request

For problems with values or controls of a device, press `Create Support Bundle` on the GroBro device in Home Assistant and attach the file, see [Support bundle](HOME_ASSISTANT.md#support-bundle). It contains the last messages of your devices and the last log lines, with masked serials, hosts and IP addresses. For connection problems also provide:

Provide GroBro version/image digest, device model and firmware (if known), relevant redacted logs, source/target connectivity outcomes, certificate issuer and chain, and whether the device was online. Remove passwords, tokens, private keys, public IPs, serial numbers and personal hostnames. Describe whether the failure occurs at transport, TLS, MQTT authentication, decoding or discovery.

# Certificates

## Broker set as an IP address

Growatt dataloggers don't verify the certificate when their broker is set as an IP address instead of a hostname: the firmware turns verification off (`MBEDTLS_SSL_VERIFY_NONE`). TLS is still required, but any certificate works, also a self-signed one. You don't need a domain, a DynDNS address or an open port.

Create a self-signed certificate for your broker, valid for ten years:

```bash
openssl req -x509 -newkey rsa:2048 -nodes -days 3650 -subj "/CN=grobro" \
  -keyout privkey.pem -out fullchain.pem
```

Use `fullchain.pem` as `certfile` and `privkey.pem` as `keyfile` in Mosquitto, then enter the IP address of your broker on your device (see [Point your device to the broker](CONFIGURATION.md#point-your-device-to-the-broker)).

With the [built-in device broker](CONFIGURATION.md#built-in-device-broker-experimental) you don't need this step: GroBro creates such a certificate itself in `/config/device_broker`.

The connection is encrypted, but the device can't tell your broker from another device on your network that pretends to be it. Keep the logins on your broker. If you set a hostname instead, you need a certificate from a public CA, see below.

## Broker set as a hostname

Set to a hostname, Growatt devices verify the certificate against the root certificates built into their firmware (see the list below). A self-signed certificate or your own CA is rejected, even with the complete chain. A certificate from a public CA like Let's Encrypt works, and you don't need to add the root certificate: the device has it built in. This was tested on a NEO with a Let's Encrypt chain without the root and reported for a NOAH.

Use the `fullchain.pem` your ACME client creates, e.g. certbot in `/etc/letsencrypt/live/<your-domain>/`. It contains your certificate and the intermediate certificate. With the built-in device broker, set `DEVICE_BROKER_CERT` to it and `DEVICE_BROKER_KEY` to `privkey.pem`. In the add-on these are e.g. `/ssl/fullchain.pem` and `/ssl/privkey.pem` from the Let's Encrypt add-on.

### Tips

- Check the chain your broker sends with `openssl s_client -showcerts -connect mqtt.example.com:7006`. It must contain at least your certificate and the intermediate. With TLS to the device broker or the built-in device broker, the `Broker Certificate` sensor of the GroBro device checks it every 12 hours.
- Renewed certificates may come from a different intermediate. Make sure your broker picks up the new `fullchain.pem` after every renewal.
- Some dataloggers were reported to reject ECDSA certificates (e.g. the ShineWeLink with a Let's Encrypt `E8` chain) and only connect with an RSA certificate (`R13` chain with `ISRG Root X1`). If the TLS handshake fails although the chain is fine, request an RSA certificate, e.g. with `certbot --key-type rsa`.
- If a device still refuses the connection, append the root certificate of your chain as a last resort. The `issuer` of the last certificate in `fullchain.pem` names it, download it from the [Let's Encrypt certificate list](https://letsencrypt.org/certificates/) and run `cat fullchain.pem root.pem > chain-full.pem`.

## Supported Root Certificates

These root certificates are embedded in the firmware and are considered trusted by the device.

**Amazon**
- Amazon Root CA 1
- Amazon Root CA 2
- Amazon Root CA 3
- Amazon Root CA 4

**Atos**
- Atos TrustedRoot 2011

**Baltimore**
- Baltimore CyberTrust Root

**Buypass**
- Buypass Class 2 Root CA
- Buypass Class 3 Root CA

**CA Disig**
- CA Disig Root R2

**Certigna**
- Certigna Root CA

**CertSIGN**
- certSIGN ROOT CA
- certSIGN ROOT CA G2

**CFCA**
- CFCA EV ROOT

**DigiCert**
- DigiCert Global Root CA
- DigiCert Global Root G2
- DigiCert Global Root G3
- DigiCert Trusted Root G4
- DigiCert Assured ID Root CA
- DigiCert Assured ID Root G2
- DigiCert Assured ID Root G3
- DigiCert High Assurance EV Root CA

**D-TRUST**
- D-TRUST BR Root CA 1 2020
- D-TRUST EV Root CA 1 2020
- D-TRUST Root Class 3 CA 2 2009
- D-TRUST Root Class 3 CA 2 EV 2009

**emSign**
- emSign Root CA - C1
- emSign ECC Root CA - C3
- emSign Root CA - G1
- emSign ECC Root CA - G3

**Entrust**
- Entrust Root Certification Authority
- Entrust Root Certification Authority - G2
- Entrust Root Certification Authority - G4
- Entrust Root Certification Authority - EC1

**GDCA**
- GDCA TrustAUTH R5 ROOT

**GlobalSign**
- GlobalSign Root CA - R3
- GlobalSign Root CA - R6
- GlobalSign ECC Root CA - R4
- GlobalSign ECC Root CA - R5
- GlobalSign Root E46
- GlobalSign Root R46
- GlobalSign Root CA

**GoDaddy / Starfield**
- Go Daddy Root Certificate Authority - G2
- Starfield Root Certificate Authority - G2
- Starfield Services Root Certificate Authority - G2

**GTS (Google Trust Services)**
- GTS Root R1
- GTS Root R2
- GTS Root R3
- GTS Root R4

**HARICA**
- HARICA TLS ECC Root CA 2021
- HARICA TLS RSA Root CA 2021

**Hellenic Academic and Research Institutions**
- Hellenic Academic and Research Institutions Root CA 2011
- Hellenic Academic and Research Institutions Root CA 2015
- Hellenic Academic and Research Institutions ECC Root CA 2015

**HiPKI**
- HiPKI Root CA - G1

**Hongkong Post**
- Hongkong Post Root CA 1
- Hongkong Post Root CA 3

**IdenTrust**
- IdenTrust Commercial Root CA 1
- IdenTrust Public Sector Root CA 1

**ISRG (Let's Encrypt)**
- ISRG Root X1
- ISRG Root X2

**Microsec**
- Microsec e-Szigno Root CA 2009

**Microsoft**
- Microsoft ECC Root Certificate Authority 2017
- Microsoft RSA Root Certificate Authority 2017

**NAVER**
- NAVER Global Root Certification Authority

**OISTE WISeKey**
- OISTE WISeKey Global Root GB CA
- OISTE WISeKey Global Root GC CA

**QuoVadis**
- QuoVadis Root CA 1 G3
- QuoVadis Root CA 2 G3
- QuoVadis Root CA 3 G3
- QuoVadis Root CA 2
- QuoVadis Root CA 3

**Security Communication**
- Security Communication RootCA1
- Security Communication RootCA2

**SSL.com**
- SSL.com Root Certification Authority ECC
- SSL.com Root Certification Authority RSA
- SSL.com EV Root Certification Authority ECC
- SSL.com EV Root Certification Authority RSA R2

**SZAFIR**
- SZAFIR ROOT CA2

**TeliaSonera / Telia**
- TeliaSonera Root CA v1
- Telia Root CA v2

**TrustCor**
- TrustCor RootCert CA-1
- TrustCor RootCert CA-2

**T-TeleSec**
- T-TeleSec GlobalRoot Class 2
- T-TeleSec GlobalRoot Class 3

**TWCA**
- TWCA Global Root CA
- TWCA Root Certification Authority

**UCA**
- UCA Global G2 Root
- UCA Extended Validation Root

**vTrus**
- vTrus Root CA
- vTrus ECC Root CA

**Actalis**
- Actalis Authentication Root CA

**e-Szigno**
- e-Szigno Root CA 2017

**ANF**
- ANF Secure Server Root CA

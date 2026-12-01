"""Certificate of the built-in device broker.

Devices set to an IP address accept any certificate, so without DEVICE_BROKER_CERT GroBro creates
a self-signed one in CONFIG_DIR once. RSA, because some dataloggers reject ECDSA keys. Devices
set to a hostname need a certificate from a public CA, see CERTIFICATES.md.
"""

from __future__ import annotations

import logging
import os
import subprocess

from grobro import settings

LOG = logging.getLogger(__name__)

SELF_SIGNED_DIR = "device_broker"
VALID_DAYS = 3650


def certificate_files() -> tuple[str, str]:
    """Paths of the certificate and key, the self-signed pair is created if needed."""
    if settings.DEVICE_BROKER_CERT or settings.DEVICE_BROKER_KEY:
        if not (settings.DEVICE_BROKER_CERT and settings.DEVICE_BROKER_KEY):
            raise ValueError("DEVICE_BROKER_CERT and DEVICE_BROKER_KEY must be set together")
        return settings.DEVICE_BROKER_CERT, settings.DEVICE_BROKER_KEY
    directory = os.path.join(settings.CONFIG_DIR, SELF_SIGNED_DIR)
    cert, key = os.path.join(directory, "cert.pem"), os.path.join(directory, "key.pem")
    if not (os.path.exists(cert) and os.path.exists(key)):
        os.makedirs(directory, exist_ok=True)
        LOG.info("Creating a self-signed certificate for the device broker in %s", directory)
        try:
            subprocess.run(
                [
                    "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-sha256",
                    "-days", str(VALID_DAYS), "-subj", "/CN=GroBro device broker",
                    "-keyout", key, "-out", cert,
                ],
                check=True,
                capture_output=True,
            )
        except (OSError, subprocess.CalledProcessError) as e:
            raise RuntimeError(
                f"Creating the device broker certificate failed: {e}. Set DEVICE_BROKER_CERT and DEVICE_BROKER_KEY"
            ) from e
        os.chmod(key, 0o600)
    return cert, key

"""Checks the TLS certificate the device broker presents, as the Growatt devices will see it.

Growatt devices set to a hostname verify the certificate against the roots built into their
firmware: a self-signed certificate is rejected, a chain from a public CA works without the root.
Some dataloggers reject ECDSA keys. Devices set to an IP address don't verify the certificate. A renewal that breaks the chain disconnects every device,
so GroBro shows the expiry, the chain and the key type on the GroBro device and warns early.

Only the standard library is used. The chain needs Python 3.13 (`get_unverified_chain`), older
versions only see the server certificate.
"""

from __future__ import annotations

import ipaddress
import logging
import socket
import ssl
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from threading import Timer

LOG = logging.getLogger(__name__)

CHECK_INTERVAL = 12 * 3600
EXPIRY_WARNING_DAYS = 14
TIMEOUT = 10

_OID_RSA = bytes.fromhex("2a864886f70d010101")
_OID_EC = bytes.fromhex("2a8648ce3d0201")
_OID_COMMON_NAME = bytes.fromhex("550403")


@dataclass
class CertificateInfo:
    subject: str
    issuer: str
    self_signed: bool
    not_after: datetime
    key_type: str


def _read_tlv(data: bytes, pos: int) -> tuple[int, bytes, int]:
    """One DER element at pos: (tag, content, position after it)."""
    tag = data[pos]
    length = data[pos + 1]
    pos += 2
    if length & 0x80:
        count = length & 0x7F
        length = int.from_bytes(data[pos:pos + count], "big")
        pos += count
    end = pos + length
    if end > len(data):
        raise ValueError("truncated DER element")
    return tag, data[pos:end], end


def _children(content: bytes) -> list[tuple[int, bytes]]:
    items, pos = [], 0
    while pos < len(content):
        tag, value, pos = _read_tlv(content, pos)
        items.append((tag, value))
    return items


def _common_name(name: bytes) -> str:
    """CN of an X.509 name, or a short hex digest of it if there is none."""
    for _, rdn in _children(name):
        for _, attribute in _children(rdn):
            parts = _children(attribute)
            if len(parts) == 2 and parts[0][1] == _OID_COMMON_NAME:
                return parts[1][1].decode("utf-8", errors="replace")
    return name.hex()[:16]


def _time(tag: int, value: bytes) -> datetime:
    text = value.decode("ascii")
    fmt = "%y%m%d%H%M%SZ" if tag == 0x17 else "%Y%m%d%H%M%SZ"
    return datetime.strptime(text, fmt).replace(tzinfo=UTC)


def parse_certificate(der: bytes) -> CertificateInfo:
    """The few fields of a DER certificate GroBro needs."""
    _, certificate, _ = _read_tlv(der, 0)
    _, tbs, _ = _read_tlv(certificate, 0)
    fields = _children(tbs)
    if fields and fields[0][0] == 0xA0:  # explicit version
        fields = fields[1:]
    # serial, signature algorithm, issuer, validity, subject, public key info
    issuer, validity, subject, key_info = fields[2][1], fields[3][1], fields[4][1], fields[5][1]
    not_after_tag, not_after = _children(validity)[1]
    algorithm = _children(_children(key_info)[0][1])[0][1]
    key_type = {_OID_RSA: "RSA", _OID_EC: "ECDSA"}.get(algorithm, "other")
    return CertificateInfo(
        subject=_common_name(subject),
        issuer=_common_name(issuer),
        self_signed=issuer == subject,
        not_after=_time(not_after_tag, not_after),
        key_type=key_type,
    )


def fetch_chain(host: str, port: int, timeout: float = TIMEOUT) -> tuple[list[bytes], bool]:
    """DER certificates the broker sends, and whether that is the full chain (Python 3.13+)."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    # Only reads the certificate, verifying it is what the result reports on
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    with socket.create_connection((host, port), timeout=timeout) as raw:
        with context.wrap_socket(raw, server_hostname=host) as tls:
            if hasattr(tls, "get_unverified_chain"):
                return [bytes(c) for c in tls.get_unverified_chain() or []], True
            leaf = tls.getpeercert(binary_form=True)
            return ([leaf] if leaf else []), False


def evaluate(chain: list[CertificateInfo], complete: bool, now: datetime | None = None) -> dict:
    """Status and details for the GroBro device."""
    now = now or datetime.now(UTC)
    leaf = chain[0]
    days_left = (leaf.not_after - now).total_seconds() / 86400
    root_included = chain[-1].self_signed if complete else None
    if days_left < 0:
        status = "expired"
    elif leaf.self_signed:
        status = "self_signed"
    elif days_left < EXPIRY_WARNING_DAYS:
        status = "expires_soon"
    else:
        status = "ok"
    return {
        "status": status,
        "expires": leaf.not_after.isoformat(timespec="seconds"),
        "days_left": int(days_left),
        "subject": leaf.subject,
        "key_type": leaf.key_type,
        "chain": [cert.subject for cert in chain] if complete else None,
        "root_included": root_included,
    }


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


def devices_verify(hosts: Iterable[str | None]) -> bool | None:
    """Whether the devices verify the certificate, from the broker host they are set to.

    Set to an IP address, Growatt dataloggers skip the verification. None: no host known yet.
    """
    known = [host.strip() for host in hosts if host and host.strip()]
    if not known:
        return None
    return not all(_is_ip(host) for host in known)


def for_devices(result: dict | None, verify: bool | None) -> dict | None:
    """The check result as it matters to the devices: no warning when none of them verifies."""
    if result is None or verify is None or result.get("status") == "unreachable":
        return result
    result = {**result, "verified_by_devices": verify}
    if not verify:
        result["status"] = "ok"
    return result


def check(host: str, port: int, warn: bool = True) -> dict:
    try:
        ders, complete = fetch_chain(host, port)
        result = evaluate([parse_certificate(der) for der in ders], complete)
    except (OSError, ValueError, IndexError) as e:
        LOG.warning("Checking the certificate of %s:%s failed: %s", host, port, e)
        return {"status": "unreachable", "error": str(e)}
    if result["status"] != "ok" and warn:
        LOG.warning("Certificate of the device broker: %s (%s)", result["status"], result)
    return result


class CertificateMonitor:
    """Checks the device broker certificate at start and every 12 hours."""

    def __init__(self, host: str, port: int, stats, devices_verify: Callable[[], bool | None] | None = None):
        self._host = host
        self._port = port
        self._stats = stats
        # Devices set to an IP address don't verify the certificate, no need to warn then
        self._devices_verify = devices_verify or (lambda: None)
        self._timer: Timer | None = None
        self._stopped = False

    def start(self):
        # In the background, a broker that doesn't answer mustn't delay the start
        self._timer = Timer(5, self._run)
        self._timer.daemon = True
        self._timer.start()

    def _run(self):
        if self._stopped:
            return
        try:
            warn = self._devices_verify() is not False
            self._stats.broker_certificate = check(self._host, self._port, warn=warn)
        except Exception:  # never let the timer die
            LOG.exception("Checking the broker certificate failed")
        if not self._stopped:
            self._timer = Timer(CHECK_INTERVAL, self._run)
            self._timer.daemon = True
            self._timer.start()

    def stop(self):
        self._stopped = True
        if self._timer:
            self._timer.cancel()

"""MQTT 3.1.1 packets of the built-in device broker, only what Growatt dataloggers use.

Tolerant on purpose, where dataloggers break the spec: any protocol name, reserved flag bits,
strings that aren't valid UTF-8 (serials padded with junk bytes). Strings stay bytes here,
the server decides what to make of them.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

CONNECT = 1
CONNACK = 2
PUBLISH = 3
PUBACK = 4
PUBREC = 5
PUBREL = 6
PUBCOMP = 7
SUBSCRIBE = 8
SUBACK = 9
UNSUBSCRIBE = 10
UNSUBACK = 11
PINGREQ = 12
PINGRESP = 13
DISCONNECT = 14

CONNACK_ACCEPTED = 0
CONNACK_BAD_PROTOCOL = 1
CONNACK_NOT_AUTHORIZED = 5


class MalformedPacket(ValueError):
    """A packet that can't be read at all, the connection is closed."""


def encode_remaining_length(length: int) -> bytes:
    out = bytearray()
    while True:
        byte = length % 128
        length //= 128
        out.append(byte | 0x80 if length else byte)
        if not length:
            return bytes(out)


def decode_remaining_length(data: bytes) -> tuple[int, int] | None:
    """Remaining length and the number of bytes it took, None if more bytes are needed."""
    value = 0
    for i in range(4):
        if i >= len(data):
            return None
        value += (data[i] & 0x7F) << (7 * i)
        if not data[i] & 0x80:
            return value, i + 1
    raise MalformedPacket("remaining length longer than 4 bytes")


class _Reader:
    def __init__(self, data: bytes):
        self._data = data
        self._pos = 0

    def u8(self) -> int:
        if self._pos + 1 > len(self._data):
            raise MalformedPacket("packet too short")
        value = self._data[self._pos]
        self._pos += 1
        return value

    def u16(self) -> int:
        if self._pos + 2 > len(self._data):
            raise MalformedPacket("packet too short")
        value = struct.unpack_from(">H", self._data, self._pos)[0]
        self._pos += 2
        return value

    def string(self) -> bytes:
        length = self.u16()
        if self._pos + length > len(self._data):
            raise MalformedPacket("string longer than the packet")
        value = self._data[self._pos : self._pos + length]
        self._pos += length
        return value

    def rest(self) -> bytes:
        value = self._data[self._pos :]
        self._pos = len(self._data)
        return value

    def remaining(self) -> int:
        return len(self._data) - self._pos


@dataclass
class Connect:
    protocol_name: bytes
    protocol_level: int
    keepalive: int
    client_id: bytes
    username: bytes | None = None
    password: bytes | None = None


@dataclass
class Publish:
    topic: bytes
    payload: bytes
    qos: int = 0
    packet_id: int | None = None
    retain: bool = False
    dup: bool = False


@dataclass
class Subscribe:
    packet_id: int
    topics: list[tuple[bytes, int]] = field(default_factory=list)


def parse_connect(body: bytes) -> Connect:
    r = _Reader(body)
    protocol_name = r.string()
    protocol_level = r.u8()
    flags = r.u8()
    keepalive = r.u16()
    client_id = r.string()
    if flags & 0x04:  # will flag: topic and message, not used by GroBro
        r.string()
        r.string()
    # A datalogger sending a flag without the field still gets in
    username = r.string() if flags & 0x80 and r.remaining() >= 2 else None
    password = r.string() if flags & 0x40 and r.remaining() >= 2 else None
    return Connect(protocol_name, protocol_level, keepalive, client_id, username, password)


def parse_publish(flags: int, body: bytes) -> Publish:
    r = _Reader(body)
    topic = r.string()
    qos = (flags >> 1) & 0x03
    if qos == 3:
        # Reserved, treated like QoS 1 instead of closing the connection
        qos = 1
    packet_id = r.u16() if qos else None
    return Publish(topic, r.rest(), qos, packet_id, bool(flags & 0x01), bool(flags & 0x08))


def parse_subscribe(body: bytes) -> Subscribe:
    r = _Reader(body)
    sub = Subscribe(r.u16())
    while r.remaining() >= 3:
        topic = r.string()
        sub.topics.append((topic, r.u8() & 0x03))
    return sub


def parse_packet_id(body: bytes) -> int:
    return _Reader(body).u16()


def _packet(packet_type: int, flags: int, body: bytes = b"") -> bytes:
    return bytes([(packet_type << 4) | flags]) + encode_remaining_length(len(body)) + body


def connack(code: int = CONNACK_ACCEPTED) -> bytes:
    return _packet(CONNACK, 0, bytes([0, code]))


def puback(packet_id: int) -> bytes:
    return _packet(PUBACK, 0, struct.pack(">H", packet_id))


def pubrec(packet_id: int) -> bytes:
    return _packet(PUBREC, 0, struct.pack(">H", packet_id))


def pubcomp(packet_id: int) -> bytes:
    return _packet(PUBCOMP, 0, struct.pack(">H", packet_id))


def suback(packet_id: int, granted: list[int]) -> bytes:
    return _packet(SUBACK, 0, struct.pack(">H", packet_id) + bytes(granted))


def unsuback(packet_id: int) -> bytes:
    return _packet(UNSUBACK, 0, struct.pack(">H", packet_id))


def pingresp() -> bytes:
    return _packet(PINGRESP, 0)


def publish(topic: bytes, payload: bytes) -> bytes:
    """QoS 0, commands to devices are confirmed by their answer, not by MQTT."""
    return _packet(PUBLISH, 0, struct.pack(">H", len(topic)) + topic + payload)

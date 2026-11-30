"""Built-in device broker: the TLS port the Growatt dataloggers connect to (DEVICE_BROKER=builtin).

Not a general broker. Device messages go straight to GroBro, commands from GroBro straight to
the session of the device. A device is known by its serial (client ID or user name) and may only
publish to topics of its own serial. Runs its own asyncio loop in a daemon thread.
"""

from __future__ import annotations

import asyncio
import logging
import ssl
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from grobro.broker import packets
from grobro.serials import clean_serial

LOG = logging.getLogger(__name__)

MAX_PACKET = 128 * 1024
MAX_CONNECTIONS = 64
# CONNECT must follow the TLS handshake within this time
LOGIN_TIMEOUT = 10.0
# Without keepalive a silent connection is closed after this time
IDLE_TIMEOUT = 30 * 60.0

MessageCallback = Callable[[str, str, bytes], None]
StateCallback = Callable[[str, bool], None]


@dataclass
class Limits:
    max_packet: int = MAX_PACKET
    max_connections: int = MAX_CONNECTIONS
    login_timeout: float = LOGIN_TIMEOUT
    idle_timeout: float = IDLE_TIMEOUT


@dataclass(eq=False)
class _Session:
    writer: asyncio.StreamWriter
    peer: str
    serial: str = ""
    keepalive: int = 0
    # Topics the device subscribed to, as it sent them. Commands go out on these exact bytes,
    # some dataloggers subscribe with junk after the serial and expect it back.
    subscriptions: list[bytes] = field(default_factory=list)
    # Deviations from the spec this device showed, for the support bundle
    quirks: set[str] = field(default_factory=set)

    def send(self, data: bytes) -> None:
        if not self.writer.is_closing():
            self.writer.write(data)

    def quirk(self, key: str, message: str, *args) -> None:
        if key not in self.quirks:
            self.quirks.add(key)
            LOG.debug(message, *args)


def _printable(value: bytes) -> str:
    """Bytes as text, control and non-ASCII bytes written as \\xNN."""
    return "".join(chr(b) if 32 <= b < 127 else f"\\x{b:02x}" for b in value)


def _text(value: bytes | None) -> str:
    return value.decode("ascii", errors="replace") if value else ""


class DeviceBroker:
    def __init__(
        self,
        port: int,
        ssl_context: ssl.SSLContext | None,
        on_message: MessageCallback,
        on_device: StateCallback | None = None,
        allowed: set[str] | None = None,
        host: str = "0.0.0.0",
        limits: Limits | None = None,
    ):
        self.port = port
        self._host = host
        self._ssl = ssl_context
        self._on_message = on_message
        self._on_device = on_device
        self._allowed = {s.upper() for s in allowed} if allowed else None
        self._limits = limits or Limits()
        self._sessions: dict[str, _Session] = {}
        # What each device did, kept after it disconnects, see device_info()
        self._info: dict[str, dict] = {}
        self._info_lock = threading.Lock()
        self._connections = 0
        self._loop: asyncio.AbstractEventLoop | None = None
        self._server: asyncio.Server | None = None
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._error: BaseException | None = None

    # Interface for the other threads

    def start(self, timeout: float = 10.0) -> None:
        self._thread = threading.Thread(target=self._run, name="device-broker", daemon=True)
        self._thread.start()
        if not self._ready.wait(timeout):
            raise RuntimeError("the device broker didn't start")
        if self._error:
            raise self._error

    def stop(self) -> None:
        loop = self._loop
        if loop and loop.is_running():
            loop.call_soon_threadsafe(self._shutdown)
        if self._thread:
            self._thread.join(5)

    def publish(self, topic: str, payload: bytes) -> bool:
        """Send to the device of the topic's serial, False if it isn't connected."""
        serial = clean_serial(topic.split("/")[-1])
        loop = self._loop
        if not loop or serial not in self._sessions:
            return False
        loop.call_soon_threadsafe(self._send_to_device, serial, topic, payload)
        return True

    def connected_devices(self) -> list[str]:
        return sorted(self._sessions)

    def device_info(self) -> dict[str, dict]:
        """Per serial: connected, since when, logins, protocol and the quirks it showed."""
        with self._info_lock:
            return {serial: {**info, "quirks": sorted(info["quirks"])} for serial, info in self._info.items()}

    # Event loop

    def _run(self) -> None:
        loop = asyncio.new_event_loop()
        self._loop = loop
        try:
            self._server = loop.run_until_complete(
                asyncio.start_server(
                    self._handle_connection,
                    self._host,
                    self.port,
                    ssl=self._ssl,
                    ssl_handshake_timeout=self._limits.login_timeout if self._ssl else None,
                    limit=self._limits.max_packet + 8,
                )
            )
            if self.port == 0:
                self.port = self._server.sockets[0].getsockname()[1]
            LOG.info("Device broker listening on port %s", self.port)
        except BaseException as e:  # reported to start()
            self._error = e
            self._ready.set()
            loop.close()
            return
        self._ready.set()
        try:
            loop.run_forever()
        finally:
            loop.close()

    def _shutdown(self) -> None:
        if self._server:
            self._server.close()
        for session in list(self._sessions.values()):
            session.writer.close()
        assert self._loop
        self._loop.stop()

    def _send_to_device(self, serial: str, topic: str, payload: bytes) -> None:
        session = self._sessions.get(serial)
        if not session:
            return
        wanted = clean_serial(topic.split("/")[-1])
        raw_topic = next(
            (t for t in session.subscriptions if b"#" not in t and b"+" not in t
             and clean_serial(t.split(b"/")[-1]) == wanted and t.startswith(topic.rsplit("/", 1)[0].encode())),
            topic.encode(),
        )
        session.send(packets.publish(raw_topic, payload))

    async def _handle_connection(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        peer = writer.get_extra_info("peername")
        session = _Session(writer, peer[0] if peer else "?")
        if self._connections >= self._limits.max_connections:
            LOG.warning("Device broker: refusing a connection from %s, too many connections", session.peer)
            writer.close()
            return
        self._connections += 1
        try:
            await self._serve(reader, session)
        except (packets.MalformedPacket, asyncio.IncompleteReadError, ConnectionError, TimeoutError, ssl.SSLError) as e:
            LOG.debug("Device broker: connection of %s ended: %s", session.serial or session.peer, e)
        except Exception:  # never let one device take down the loop
            LOG.exception("Device broker: handling %s failed", session.serial or session.peer)
        finally:
            self._connections -= 1
            self._end_session(session)
            writer.close()

    async def _read_packet(self, reader: asyncio.StreamReader, session: _Session) -> tuple[int, int, bytes]:
        if not session.serial:
            timeout = self._limits.login_timeout
        elif session.keepalive:
            timeout = session.keepalive * 1.5
        else:
            timeout = self._limits.idle_timeout
        async with asyncio.timeout(timeout):
            first = await reader.readexactly(1)
            header = b""
            while True:
                header += await reader.readexactly(1)
                decoded = packets.decode_remaining_length(header)
                if decoded:
                    length = decoded[0]
                    break
            if length > self._limits.max_packet:
                raise packets.MalformedPacket(f"packet of {length} bytes")
            body = await reader.readexactly(length) if length else b""
        return first[0] >> 4, first[0] & 0x0F, body

    async def _serve(self, reader: asyncio.StreamReader, session: _Session) -> None:
        packet_type, _, body = await self._read_packet(reader, session)
        if packet_type != packets.CONNECT:
            raise packets.MalformedPacket(f"first packet is type {packet_type}, not CONNECT")
        if not self._login(session, packets.parse_connect(body)):
            await session.writer.drain()
            return
        while True:
            packet_type, flags, body = await self._read_packet(reader, session)
            if packet_type == packets.DISCONNECT:
                return
            self._dispatch(session, packet_type, flags, body)
            self._update_quirks(session)
            await session.writer.drain()

    def _login(self, session: _Session, connect: packets.Connect) -> bool:
        if connect.protocol_level not in (3, 4):
            LOG.warning(
                "Device broker: %s uses MQTT protocol level %s, only 3.1 and 3.1.1 are supported",
                session.peer, connect.protocol_level,
            )
            session.send(packets.connack(packets.CONNACK_BAD_PROTOCOL))
            return False
        if connect.protocol_name not in (b"MQTT", b"MQIsdp"):
            session.quirk("protocol_name", "Device broker: %s sends protocol name %r", session.peer, connect.protocol_name)
        serial = clean_serial(connect.client_id) or clean_serial(connect.username or b"")
        if not connect.client_id:
            session.quirk("no_client_id", "Device broker: %s sends no client ID", session.peer)
        elif connect.client_id != serial.encode():
            session.quirk("junk_in_client_id", "Device broker: %s sends client ID %r", session.peer, connect.client_id)
        if not serial or (self._allowed is not None and serial.upper() not in self._allowed):
            LOG.warning("Device broker: refused %s from %s, not in DEVICE_BROKER_ALLOW", serial or "a device", session.peer)
            session.send(packets.connack(packets.CONNACK_NOT_AUTHORIZED))
            return False
        old = self._sessions.get(serial)
        if old is not None and old is not session:
            # The datalogger reconnected, e.g. after a Wi-Fi drop, before the old connection timed out
            LOG.debug("Device broker: %s reconnected, closing its old connection", serial)
            old.serial = ""
            old.writer.close()
        session.serial = serial
        session.keepalive = connect.keepalive
        new = old is None
        self._sessions[serial] = session
        session.send(packets.connack())
        with self._info_lock:
            info = self._info.setdefault(serial, {"logins": 0, "quirks": set()})
            info["logins"] += 1
            info["connected"] = True
            info["connected_since"] = time.time() if new else info.get("connected_since", time.time())
            info["protocol"] = f"{_printable(connect.protocol_name)} {connect.protocol_level}"
            info["keepalive"] = connect.keepalive
            info["quirks"] |= session.quirks
        if new:
            LOG.info("Device %s connected to the device broker", serial)
            self._notify(serial, True)
        return True

    def _dispatch(self, session: _Session, packet_type: int, flags: int, body: bytes) -> None:
        if packet_type == packets.PUBLISH:
            self._handle_publish(session, packets.parse_publish(flags, body))
        elif packet_type == packets.SUBSCRIBE:
            sub = packets.parse_subscribe(body)
            for topic, _ in sub.topics:
                self._check_topic(session, topic)
                if topic not in session.subscriptions:
                    session.subscriptions.append(topic)
            session.send(packets.suback(sub.packet_id, [min(qos, 1) for _, qos in sub.topics]))
        elif packet_type == packets.UNSUBSCRIBE:
            session.send(packets.unsuback(packets.parse_packet_id(body)))
        elif packet_type == packets.PINGREQ:
            session.send(packets.pingresp())
        elif packet_type == packets.PUBREL:
            session.send(packets.pubcomp(packets.parse_packet_id(body)))
        elif packet_type == packets.CONNECT:
            # Against the spec, but some dataloggers log in again on the same connection
            session.quirk("second_connect", "Device broker: %s sent a second CONNECT", session.serial)
            self._login(session, packets.parse_connect(body))
        elif packet_type in (packets.PUBACK, packets.PUBREC, packets.PUBCOMP):
            pass  # answers to QoS 1/2, GroBro only sends QoS 0
        else:
            session.quirk(f"packet_type_{packet_type}", "Device broker: %s sent packet type %s", session.serial, packet_type)

    def _handle_publish(self, session: _Session, pub: packets.Publish) -> None:
        if pub.qos == 1 and pub.packet_id is not None:
            session.send(packets.puback(pub.packet_id))
        elif pub.qos == 2 and pub.packet_id is not None:
            session.send(packets.pubrec(pub.packet_id))
        self._check_topic(session, pub.topic)
        topic = _text(pub.topic)
        if clean_serial(pub.topic.split(b"/")[-1]) != session.serial:
            session.quirk("other_serial", "Device broker: dropping messages of %s on %r, not its serial", session.serial, topic)
            return
        try:
            self._on_message(session.serial, topic, pub.payload)
        except Exception:  # the device side handles its own errors, this is a last guard
            LOG.exception("Device broker: processing a message of %s failed", session.serial)

    def _update_quirks(self, session: _Session) -> None:
        with self._info_lock:
            info = self._info.get(session.serial)
            if info is not None and not session.quirks <= info["quirks"]:
                info["quirks"] |= session.quirks

    def _check_topic(self, session: _Session, topic: bytes) -> None:
        last = topic.split(b"/")[-1]
        if last not in (b"#", b"+") and last != clean_serial(last).encode():
            session.quirk("junk_in_topic", "Device broker: %s uses topic %r", session.serial, topic)

    def _end_session(self, session: _Session) -> None:
        if session.serial:
            self._update_quirks(session)
        if session.serial and self._sessions.get(session.serial) is session:
            del self._sessions[session.serial]
            with self._info_lock:
                if session.serial in self._info:
                    self._info[session.serial]["connected"] = False
                    self._info[session.serial]["last_disconnect"] = time.time()
            LOG.info("Device %s disconnected from the device broker", session.serial)
            self._notify(session.serial, False)

    def _notify(self, serial: str, connected: bool) -> None:
        if self._on_device:
            try:
                self._on_device(serial, connected)
            except Exception:
                LOG.exception("Device broker: reporting the state of %s failed", serial)


def server_context(cert_file: str, key_file: str) -> ssl.SSLContext:
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(cert_file, key_file)
    return context


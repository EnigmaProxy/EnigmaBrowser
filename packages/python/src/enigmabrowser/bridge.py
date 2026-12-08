"""Local SOCKS5 bridge for authenticated upstream proxies.

Chromium supports SOCKS5 proxies but not SOCKS5 username/password authentication
(RFC 1929), and it cannot take HTTP proxy credentials on its command line (only from
an automation client or a login prompt). The bridge listens on 127.0.0.1 on an
ephemeral port, accepts unauthenticated SOCKS5 CONNECT requests from the browser, and
relays them to the upstream proxy:

* SOCKS5 upstream: RFC 1929 username/password authentication;
* HTTP or HTTPS upstream: an HTTP ``CONNECT host:port`` tunnel with
  ``Proxy-Authorization: Basic`` (RFC 7235), over TLS with certificate validation for
  ``https://`` proxies. Plain-HTTP sites are tunnelled the same way (CONNECT to port 80).

The credentials stay in this process's memory; the browser never sees them.

Privacy properties:

* Destination hostnames are forwarded unresolved (ATYP=DOMAINNAME), so DNS
  resolution happens at the upstream proxy, never locally.
* UDP ASSOCIATE and BIND are refused, so no UDP traffic can bypass the proxy.
* The listener binds to loopback only. Other local processes running as any user
  could connect to it while it runs; see docs/security.md#local-proxy-bridge.
"""

from __future__ import annotations

import asyncio
import base64
import ipaddress
import socket
import ssl
import struct
import threading
from typing import Optional

from .errors import ProxyError
from .log import get_logger
from .proxy import ProxyConfig

log = get_logger("bridge")

SOCKS_VERSION = 5
REP_SUCCEEDED = 0x00
REP_GENERAL_FAILURE = 0x01
REP_NETWORK_UNREACHABLE = 0x03
REP_HOST_UNREACHABLE = 0x04
REP_CONNECTION_REFUSED = 0x05
REP_COMMAND_NOT_SUPPORTED = 0x07
REP_ADDRESS_NOT_SUPPORTED = 0x08


class _HandshakeError(Exception):
    def __init__(self, reply: int, message: str) -> None:
        super().__init__(message)
        self.reply = reply


async def _read_address(reader: asyncio.StreamReader, atyp: int) -> bytes:
    """Read ADDR+PORT for the given ATYP and return the raw bytes (including ATYP)."""
    if atyp == 0x01:
        raw = await reader.readexactly(4 + 2)
    elif atyp == 0x04:
        raw = await reader.readexactly(16 + 2)
    elif atyp == 0x03:
        length = await reader.readexactly(1)
        raw = length + await reader.readexactly(length[0] + 2)
    else:
        raise _HandshakeError(REP_ADDRESS_NOT_SUPPORTED, f"unsupported address type {atyp}")
    return bytes([atyp]) + raw


def describe_address(raw: bytes) -> str:
    atyp = raw[0]
    if atyp == 0x01:
        host = socket.inet_ntop(socket.AF_INET, raw[1:5])
    elif atyp == 0x04:
        host = "[" + socket.inet_ntop(socket.AF_INET6, raw[1:17]) + "]"
    else:
        host = raw[2:2 + raw[1]].decode("idna", "replace")
    port = struct.unpack("!H", raw[-2:])[0]
    return f"{host}:{port}"


async def _pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while True:
            data = await reader.read(64 * 1024)
            if not data:
                break
            writer.write(data)
            await writer.drain()
    except (ConnectionError, asyncio.CancelledError, OSError):
        pass
    finally:
        try:
            writer.close()
        except Exception:  # noqa: S110  # pragma: no cover - best-effort close
            pass


def _connect_target(address: bytes) -> str:
    """``host:port`` for an HTTP CONNECT request from a raw SOCKS5 address (ATYP + ADDR + PORT)."""
    atyp, port = address[0], struct.unpack("!H", address[-2:])[0]
    if atyp == 0x03:
        host = address[2:-2].decode("idna")
        if not host or any(ch in host for ch in " \r\n/@"):
            raise _HandshakeError(REP_ADDRESS_NOT_SUPPORTED, "invalid destination host name")
    elif atyp == 0x01:
        host = str(ipaddress.IPv4Address(address[1:5]))
    else:
        host = f"[{ipaddress.IPv6Address(address[1:17])}]"
    return f"{host}:{port}"


_MAX_CONNECT_RESPONSE = 16 * 1024


class Socks5Bridge:
    """Relay unauthenticated local SOCKS5 to an authenticated upstream proxy (SOCKS5, HTTP or HTTPS)."""

    def __init__(self, upstream: ProxyConfig, *, host: str = "127.0.0.1", connect_timeout: float = 20.0) -> None:
        if upstream.scheme not in ("socks5", "http", "https"):
            raise ProxyError(f"unsupported upstream proxy scheme {upstream.scheme!r}")
        self.upstream = upstream
        self.host = host
        self.connect_timeout = connect_timeout
        self.port: Optional[int] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._server: Optional[asyncio.base_events.Server] = None
        self._thread: Optional[threading.Thread] = None
        self._ready = threading.Event()
        self._error: Optional[BaseException] = None
        self._tasks: set[asyncio.Task] = set()
        self.connections_total = 0

    # ---------------------------------------------------------------- lifecycle
    @property
    def local_proxy(self) -> ProxyConfig:
        if self.port is None:
            raise ProxyError("bridge is not running")
        return ProxyConfig(scheme="socks5", host=self.host, port=self.port)

    def start(self) -> Socks5Bridge:
        if self._thread is not None:
            return self
        self._thread = threading.Thread(target=self._run, name="enigmabrowser-socks5-bridge", daemon=True)
        self._thread.start()
        if not self._ready.wait(10):
            raise ProxyError("SOCKS5 bridge failed to start within 10s")
        if self._error is not None:
            raise ProxyError(f"SOCKS5 bridge failed to start: {self._error}") from self._error
        log.debug("SOCKS5 bridge listening on %s:%s -> %s", self.host, self.port, self.upstream.redacted())
        return self

    def _run(self) -> None:
        loop = asyncio.new_event_loop()
        self._loop = loop
        asyncio.set_event_loop(loop)
        try:
            self._server = loop.run_until_complete(asyncio.start_server(self._handle, self.host, 0))
            self.port = self._server.sockets[0].getsockname()[1]
        except BaseException as exc:  # surface bind errors to start()
            self._error = exc
            self._ready.set()
            loop.close()
            return
        self._ready.set()
        try:
            loop.run_forever()
        finally:
            pending = asyncio.all_tasks(loop)
            for task in pending:
                task.cancel()
            if pending:
                loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
            loop.run_until_complete(loop.shutdown_asyncgens())
            loop.close()

    def stop(self) -> None:
        loop, thread = self._loop, self._thread
        if loop is None or thread is None:
            return

        async def _shutdown() -> None:
            if self._server is not None:
                self._server.close()
                await self._server.wait_closed()
            loop.stop()

        if loop.is_running():
            asyncio.run_coroutine_threadsafe(_shutdown(), loop)
        thread.join(timeout=10)
        self._thread = None
        self._loop = None

    def __enter__(self) -> Socks5Bridge:
        return self.start()

    def __exit__(self, *exc: object) -> None:
        self.stop()

    # ---------------------------------------------------------------- protocol
    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        task = asyncio.current_task()
        if task is not None:
            self._tasks.add(task)
        self.connections_total += 1
        upstream_writer: Optional[asyncio.StreamWriter] = None
        try:
            header = await reader.readexactly(2)
            if header[0] != SOCKS_VERSION:
                return
            methods = await reader.readexactly(header[1])
            if 0x00 not in methods:
                writer.write(b"\x05\xff")
                await writer.drain()
                return
            writer.write(b"\x05\x00")
            await writer.drain()

            ver, cmd, _rsv, atyp = await reader.readexactly(4)
            if ver != SOCKS_VERSION:
                return
            try:
                address = await _read_address(reader, atyp)
                if cmd != 0x01:
                    raise _HandshakeError(REP_COMMAND_NOT_SUPPORTED, f"SOCKS command {cmd} refused (CONNECT only)")
                up_reader, upstream_writer, bound = await asyncio.wait_for(
                    self._open_upstream(address), timeout=self.connect_timeout)
            except _HandshakeError as exc:
                log.debug("bridge request failed: %s", exc)
                writer.write(bytes([5, exc.reply, 0, 1, 0, 0, 0, 0, 0, 0]))
                await writer.drain()
                return
            except asyncio.TimeoutError:
                writer.write(bytes([5, REP_HOST_UNREACHABLE, 0, 1, 0, 0, 0, 0, 0, 0]))
                await writer.drain()
                return

            writer.write(b"\x05\x00\x00" + bound)
            await writer.drain()
            await asyncio.gather(_pipe(reader, upstream_writer), _pipe(up_reader, writer))
        except (asyncio.IncompleteReadError, ConnectionError, OSError):
            pass
        finally:
            if upstream_writer is not None:
                upstream_writer.close()
            writer.close()
            if task is not None:
                self._tasks.discard(task)

    async def _open_upstream(self, address: bytes):
        up = self.upstream
        tls = ssl.create_default_context() if up.scheme == "https" else None
        try:
            reader, writer = await asyncio.open_connection(up.host, up.port, ssl=tls,
                                                           server_hostname=up.host if tls else None)
        except (OSError, ssl.SSLError) as exc:
            raise _HandshakeError(REP_GENERAL_FAILURE, f"cannot reach upstream proxy {up.server}: {exc}") from exc
        if up.scheme in ("http", "https"):
            try:
                await self._http_connect(reader, writer, address)
            except BaseException:
                writer.close()
                raise
            return reader, writer, b"\x01\x00\x00\x00\x00\x00\x00"
        try:
            writer.write(b"\x05\x01\x02")  # offer username/password only
            await writer.drain()
            ver, method = await reader.readexactly(2)
            if ver != SOCKS_VERSION or method != 0x02:
                raise _HandshakeError(REP_GENERAL_FAILURE, "upstream proxy did not accept username/password authentication")
            user = (up.username or "").encode()
            password = (up.password or "").encode()
            writer.write(bytes([1, len(user)]) + user + bytes([len(password)]) + password)
            await writer.drain()
            _auth_ver, status = await reader.readexactly(2)
            if status != 0x00:
                raise _HandshakeError(REP_GENERAL_FAILURE, "upstream proxy rejected the credentials")
            writer.write(b"\x05\x01\x00" + address)
            await writer.drain()
            ver, rep, _rsv, atyp = await reader.readexactly(4)
            bound = await _read_address(reader, atyp)
            if rep != REP_SUCCEEDED:
                raise _HandshakeError(rep, f"upstream proxy refused {describe_address(address)} (reply {rep})")
            return reader, writer, bound
        except BaseException:
            writer.close()
            raise

    async def _http_connect(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, address: bytes) -> None:
        """Open a CONNECT tunnel through an HTTP(S) proxy; afterwards the stream carries the raw connection."""
        up = self.upstream
        target = _connect_target(address)
        lines = [f"CONNECT {target} HTTP/1.1", f"Host: {target}"]
        if up.username is not None:
            token = base64.b64encode(f"{up.username}:{up.password or ''}".encode()).decode("ascii")
            lines.append(f"Proxy-Authorization: Basic {token}")
        writer.write(("\r\n".join(lines) + "\r\n\r\n").encode("utf-8"))
        await writer.drain()
        try:
            head = await reader.readuntil(b"\r\n\r\n")
        except asyncio.LimitOverrunError as exc:
            raise _HandshakeError(REP_GENERAL_FAILURE, "upstream proxy sent an oversized CONNECT response") from exc
        except asyncio.IncompleteReadError as exc:
            raise _HandshakeError(REP_GENERAL_FAILURE, "upstream proxy closed the connection during CONNECT") from exc
        if len(head) > _MAX_CONNECT_RESPONSE:
            raise _HandshakeError(REP_GENERAL_FAILURE, "upstream proxy sent an oversized CONNECT response")
        status_line = head.split(b"\r\n", 1)[0].decode("latin-1")
        parts = status_line.split(" ", 2)
        code = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
        if 200 <= code < 300:
            return
        reason = status_line[:120]
        if code == 407:
            raise _HandshakeError(REP_GENERAL_FAILURE, f"upstream proxy rejected the credentials ({reason})")
        reply = REP_HOST_UNREACHABLE if code in (502, 503, 504) else (
            REP_CONNECTION_REFUSED if code in (403, 405) else REP_GENERAL_FAILURE)
        raise _HandshakeError(reply, f"upstream proxy refused {target} ({reason})")

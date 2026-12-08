"""Local diagnostic test environment.

* :class:`DiagnosticSite` — a loopback HTTP server with probe pages (WebRTC ICE
  gathering, cookie/storage isolation, permission queries, request echo).
* :class:`TestProxy` — a loopback proxy speaking HTTP (absolute-form and CONNECT)
  and SOCKS5 (optionally with RFC 1929 authentication). It records every
  destination the browser asks for and answers requests for hosts under
  ``.enigma-probe.test`` itself, which lets tests prove that hostnames reach the
  proxy unresolved (no local DNS) without touching the internet.

Both servers bind to 127.0.0.1 only and run in a background thread.
"""

from __future__ import annotations

import asyncio
import json
import sys
import threading
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from typing import Any, Optional
from urllib.parse import parse_qs, urlsplit

PROBE_SUFFIX = ".enigma-probe.test"


def _site_file(name: str) -> bytes:
    return resources.files("enigmabrowser").joinpath(f"diagnostics/site/{name}").read_bytes()


def _drain_loop(loop: asyncio.AbstractEventLoop) -> None:
    """Cancel every pending task (including internal accept tasks) and close the loop."""
    pending = asyncio.all_tasks(loop)
    for task in pending:
        task.cancel()
    if pending:
        loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
    loop.run_until_complete(loop.shutdown_asyncgens())
    loop.close()


class _SiteHandler(BaseHTTPRequestHandler):
    server_version = "EnigmaDiagnostics/1"

    def log_message(self, format: str, *args: Any) -> None:  # silence default stderr logging
        return

    def _send(self, status: int, body: bytes, content_type: str, headers: Optional[dict[str, str]] = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802 - http.server API
        parts = urlsplit(self.path)
        query = parse_qs(parts.query)
        if parts.path in ("/", "/probe.html"):
            self._send(200, _site_file("probe.html"), "text/html; charset=utf-8")
        elif parts.path == "/echo":
            body = {"client": self.client_address[0], "method": "GET", "path": self.path,
                    "headers": {k: v for k, v in self.headers.items()}}
            self._send(200, json.dumps(body).encode(), "application/json")
        elif parts.path == "/cookie/set":
            name = query.get("name", ["enigma_probe"])[0]
            value = query.get("value", ["1"])[0]
            if not (name.isalnum() or name.replace("_", "").isalnum()) or not value.isalnum():
                self._send(400, b"bad cookie", "text/plain")
                return
            persist = "; Max-Age=3600" if query.get("persist", ["0"])[0] == "1" else ""
            self._send(200, b"<!doctype html><title>cookie set</title>", "text/html",
                       {"Set-Cookie": f"{name}={value}; Path=/; SameSite=Lax{persist}"})
        elif parts.path == "/cookie/get":
            self._send(200, json.dumps({"cookie": self.headers.get("Cookie", "")}).encode(), "application/json")
        else:
            self._send(404, b"not found", "text/plain")


class _QuietServer(ThreadingHTTPServer):
    """Browsers abort keep-alive connections at will (navigation, shutdown); that is not an error."""

    def handle_error(self, request: Any, client_address: Any) -> None:
        exc = sys.exc_info()[1]
        if isinstance(exc, (ConnectionAbortedError, ConnectionResetError, BrokenPipeError)):
            return
        super().handle_error(request, client_address)


class DiagnosticSite:
    def __init__(self) -> None:
        self._server = _QuietServer(("127.0.0.1", 0), _SiteHandler)
        self._server.daemon_threads = True
        self._thread: Optional[threading.Thread] = None

    @property
    def port(self) -> int:
        return self._server.server_address[1]

    @property
    def origin(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def url(self, path: str = "/") -> str:
        return self.origin + path

    def start(self) -> DiagnosticSite:
        self._thread = threading.Thread(target=self._server.serve_forever, name="enigma-diag-site", daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    def __enter__(self) -> DiagnosticSite:
        return self.start()

    def __exit__(self, *exc: object) -> None:
        self.stop()


@dataclass
class ProxyRequest:
    protocol: str
    host: str
    port: int
    authenticated: bool = False


@dataclass
class TestProxy:
    __test__ = False  # not a pytest test class

    """Loopback HTTP/SOCKS5 proxy for diagnostics and tests."""

    username: Optional[str] = None
    password: Optional[str] = None
    requests: list[ProxyRequest] = field(default_factory=list)
    port: Optional[int] = None
    # Behave like a remote proxy, which cannot reach this machine's loopback services.
    refuse_loopback: bool = False

    def __post_init__(self) -> None:
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None
        self._ready = threading.Event()
        self._server: Any = None
        self._lock = threading.Lock()

    # --------------------------------------------------------------- lifecycle
    def start(self) -> TestProxy:
        self._thread = threading.Thread(target=self._run, name="enigma-test-proxy", daemon=True)
        self._thread.start()
        if not self._ready.wait(10):
            raise RuntimeError("test proxy failed to start")
        return self

    def _run(self) -> None:
        loop = asyncio.new_event_loop()
        self._loop = loop
        asyncio.set_event_loop(loop)
        self._server = loop.run_until_complete(asyncio.start_server(self._handle, "127.0.0.1", 0))
        self.port = self._server.sockets[0].getsockname()[1]
        self._ready.set()
        try:
            loop.run_forever()
        finally:
            _drain_loop(loop)

    def stop(self) -> None:
        if self._loop is None:
            return

        async def _shutdown() -> None:
            self._server.close()
            await self._server.wait_closed()
            asyncio.get_running_loop().stop()

        asyncio.run_coroutine_threadsafe(_shutdown(), self._loop)
        if self._thread:
            self._thread.join(timeout=5)
        self._loop = None

    def __enter__(self) -> TestProxy:
        return self.start()

    def __exit__(self, *exc: object) -> None:
        self.stop()

    def server(self, scheme: str = "http") -> str:
        return f"{scheme}://127.0.0.1:{self.port}"

    def hosts(self) -> list[str]:
        with self._lock:
            return [r.host for r in self.requests]

    def _record(self, req: ProxyRequest) -> None:
        with self._lock:
            self.requests.append(req)

    # ---------------------------------------------------------------- protocol
    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            first = await reader.readexactly(1)
            if first == b"\x05":
                await self._socks5(reader, writer)
            else:
                await self._http(first, reader, writer)
        except (asyncio.IncompleteReadError, ConnectionError, OSError):
            pass
        finally:
            writer.close()

    @staticmethod
    async def _serve_probe(host: str, reader: asyncio.StreamReader, writer: asyncio.StreamWriter,
                           protocol: str, request_line: Optional[bytes] = None) -> None:
        if request_line is None:
            request_line = await reader.readline()
        while True:  # consume headers
            line = await reader.readline()
            if line in (b"\r\n", b"\n", b""):
                break
        body = json.dumps({"probe": "enigma-test-proxy", "host": host, "protocol": protocol}).encode()
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nCache-Control: no-store\r\n"
                     b"Connection: close\r\nContent-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body)
        await writer.drain()

    async def _tunnel(self, host: str, port: int, reader: asyncio.StreamReader,
                      writer: asyncio.StreamWriter) -> Optional[tuple[asyncio.StreamReader, asyncio.StreamWriter]]:
        if self.refuse_loopback and host.strip("[]") in ("127.0.0.1", "localhost", "::1"):
            return None
        try:
            return await asyncio.wait_for(asyncio.open_connection(host, port), 10)
        except (OSError, asyncio.TimeoutError):
            return None

    @staticmethod
    async def _pipe(src: asyncio.StreamReader, dst: asyncio.StreamWriter) -> None:
        try:
            while True:
                data = await src.read(65536)
                if not data:
                    break
                dst.write(data)
                await dst.drain()
        except (ConnectionError, OSError):
            pass
        finally:
            dst.close()

    def _check_basic_auth(self, headers: dict[str, str]) -> bool:
        if self.username is None:
            return True
        import base64

        expected = base64.b64encode(f"{self.username}:{self.password or ''}".encode()).decode()
        return headers.get("proxy-authorization", "") == f"Basic {expected}"

    async def _http(self, first: bytes, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        request_line = first + await reader.readline()
        headers: dict[str, str] = {}
        raw_headers: list[bytes] = []
        while True:
            line = await reader.readline()
            if line in (b"\r\n", b"\n", b""):
                break
            raw_headers.append(line)
            key, _, value = line.decode("latin-1").partition(":")
            headers[key.strip().lower()] = value.strip()
        method, target, _version = request_line.decode("latin-1").split(" ", 2)
        if not self._check_basic_auth(headers):
            writer.write(b"HTTP/1.1 407 Proxy Authentication Required\r\nProxy-Authenticate: Basic realm=\"enigma\"\r\n"
                         b"Content-Length: 0\r\nConnection: close\r\n\r\n")
            await writer.drain()
            return
        if method.upper() == "CONNECT":
            host, _, port_s = target.rpartition(":")
            host = host.strip("[]")
            self._record(ProxyRequest("http-connect", host, int(port_s), self.username is not None))
            upstream = None if host.endswith(PROBE_SUFFIX) else await self._tunnel(host, int(port_s), reader, writer)
            if upstream is None:
                writer.write(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n")
                await writer.drain()
                return
            writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            await writer.drain()
            up_reader, up_writer = upstream
            await asyncio.gather(self._pipe(reader, up_writer), self._pipe(up_reader, writer))
            return
        parts = urlsplit(target)
        host = parts.hostname or ""
        port = parts.port or 80
        self._record(ProxyRequest("http", host, port, self.username is not None))
        if host.endswith(PROBE_SUFFIX):
            body = json.dumps({"probe": "enigma-test-proxy", "host": host, "protocol": "http"}).encode()
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nCache-Control: no-store\r\n"
                         b"Connection: close\r\nContent-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body)
            await writer.drain()
            return
        upstream = await self._tunnel(host, port, reader, writer)
        if upstream is None:
            writer.write(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            await writer.drain()
            return
        up_reader, up_writer = upstream
        path = parts.path or "/"
        if parts.query:
            path += "?" + parts.query
        forwarded = [h for h in raw_headers if not h.lower().startswith((b"proxy-", b"connection:"))]
        up_writer.write(f"{method} {path} HTTP/1.1\r\n".encode() + b"".join(forwarded) + b"Connection: close\r\n\r\n")
        await up_writer.drain()
        await asyncio.gather(self._pipe(reader, up_writer), self._pipe(up_reader, writer))

    async def _socks5(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        nmethods = (await reader.readexactly(1))[0]
        methods = await reader.readexactly(nmethods)
        authenticated = False
        if self.username is not None:
            if 0x02 not in methods:
                writer.write(b"\x05\xff")
                await writer.drain()
                return
            writer.write(b"\x05\x02")
            await writer.drain()
            _ver, ulen = await reader.readexactly(2)
            user = (await reader.readexactly(ulen)).decode()
            plen = (await reader.readexactly(1))[0]
            password = (await reader.readexactly(plen)).decode()
            if user != self.username or password != (self.password or ""):
                writer.write(b"\x01\x01")
                await writer.drain()
                return
            writer.write(b"\x01\x00")
            authenticated = True
        else:
            if 0x00 not in methods:
                writer.write(b"\x05\xff")
                await writer.drain()
                return
            writer.write(b"\x05\x00")
        await writer.drain()
        _ver, cmd, _rsv, atyp = await reader.readexactly(4)
        if atyp == 0x03:
            length = (await reader.readexactly(1))[0]
            host = (await reader.readexactly(length)).decode("idna")
            protocol = "socks5-domain"
        elif atyp == 0x01:
            import socket

            host = socket.inet_ntoa(await reader.readexactly(4))
            protocol = "socks5-ipv4"
        else:
            import socket

            host = socket.inet_ntop(socket.AF_INET6, await reader.readexactly(16))
            protocol = "socks5-ipv6"
        port = int.from_bytes(await reader.readexactly(2), "big")
        if cmd != 0x01:
            writer.write(b"\x05\x07\x00\x01\x00\x00\x00\x00\x00\x00")
            await writer.drain()
            return
        self._record(ProxyRequest(protocol, host, port, authenticated))
        if host.endswith(PROBE_SUFFIX):
            writer.write(b"\x05\x00\x00\x01\x7f\x00\x00\x01\x00\x00")
            await writer.drain()
            await self._serve_probe(host, reader, writer, protocol)
            return
        upstream = await self._tunnel(host, port, reader, writer)
        if upstream is None:
            writer.write(b"\x05\x04\x00\x01\x00\x00\x00\x00\x00\x00")
            await writer.drain()
            return
        writer.write(b"\x05\x00\x00\x01\x00\x00\x00\x00\x00\x00")
        await writer.drain()
        up_reader, up_writer = upstream
        await asyncio.gather(self._pipe(reader, up_writer), self._pipe(up_reader, writer))

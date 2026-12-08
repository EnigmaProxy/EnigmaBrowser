"""Match a profile's language and time zone to its proxy's exit location (opt-in).

A profile with ``match_proxy_location`` turned on looks up where its proxy exits before each launch. One HTTPS
request is sent **through the proxy** to the configured GeoIP endpoint (``geo_endpoint`` in ``config.json``; by
default freeipapi.com's free API, which needs no key). The response is the exit IP's country, coordinates, the
country's time zones and languages. Nothing is sent directly from this machine, and nothing is stored.

From that response:

* the locale is ``<first language>-<country>``, e.g. ``de-DE``;
* the time zone is found offline from the exit IP's coordinates with tzfpy (time zone boundary map, see
  THIRD_PARTY_NOTICES.md), because the endpoint lists every zone of the country, not the zone of the IP (29 for the
  United States, Berlin and Büsingen for Germany). The zone is used only if it is one of the country's zones; when it
  is not, or there are no coordinates, the country's zone is used only if the country has exactly one, and otherwise
  the time zone is left as it is and ``notes`` says why.

Values the profile (or the caller) already sets are kept; matching only fills what is empty. With a rotating proxy
the browser may exit from a different IP than the lookup did; the country stays the same when the proxy targets one.
"""

from __future__ import annotations

import base64
import http.client
import ipaddress
import json
import re
import socket
import ssl
import struct
from dataclasses import asdict, dataclass, field
from typing import Any, Optional
from urllib.parse import urlsplit

from . import __version__
from .errors import ConfigurationError, ProxyError
from .proxy import ProxyConfig, ProxyLike, parse_proxy
from .settings import validate_locale, validate_timezone

DEFAULT_GEO_ENDPOINT = "https://free.freeipapi.com/api/v1/json"

_COUNTRY_RE = re.compile(r"^[A-Z]{2}$")
_LANGUAGE_RE = re.compile(r"^[a-z]{2,3}$")
_MAX_RESPONSE = 64 * 1024
_MAX_PROXY_REPLY = 16 * 1024


@dataclass
class ExitLocation:
    """Where a proxy exits, and the browser settings that match it."""

    ip: str
    country_code: str
    country: Optional[str] = None
    region: Optional[str] = None
    city: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    time_zones: list[str] = field(default_factory=list)
    languages: list[str] = field(default_factory=list)
    #: Matching settings; None when they cannot be derived reliably (see ``notes``).
    locale: Optional[str] = None
    timezone_id: Optional[str] = None
    notes: list[str] = field(default_factory=list)
    endpoint: str = DEFAULT_GEO_ENDPOINT

    def summary(self) -> str:
        place = ", ".join(p for p in (self.city, self.region, self.country or self.country_code) if p)
        return f"{place} (exit IP {self.ip})"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# ----------------------------------------------------------------- matching


def matching_locale(country_code: str, languages: list[str]) -> Optional[str]:
    """``<first language>-<country>`` (``de`` + ``CH`` -> ``de-CH``), or None without a usable language."""
    if not _COUNTRY_RE.match(country_code):
        return None
    for lang in languages:
        lang = str(lang).strip().lower()
        if _LANGUAGE_RE.match(lang):
            return f"{lang}-{country_code}"
    return None


def matching_timezone(time_zones: list[str], latitude: Optional[float] = None,
                      longitude: Optional[float] = None) -> Optional[str]:
    """The IANA zone at the coordinates, if it is one of the country's ``time_zones`` (or the list is empty);
    otherwise the country's zone when it has exactly one; otherwise None."""
    zones = [z for z in dict.fromkeys(str(z) for z in time_zones) if _valid_timezone(z)]
    if latitude is not None and longitude is not None and -90 <= latitude <= 90 and -180 <= longitude <= 180:
        import tzfpy

        found = tzfpy.get_tz(longitude, latitude)
        if found and _valid_timezone(found) and (not zones or found in zones):
            return str(found)
    return zones[0] if len(zones) == 1 else None


def _valid_timezone(value: str) -> bool:
    try:
        validate_timezone(value)
        return True
    except ConfigurationError:
        return False


def parse_location(data: Any, *, endpoint: str = DEFAULT_GEO_ENDPOINT) -> ExitLocation:
    """Build an :class:`ExitLocation` from the endpoint's JSON (freeipapi.com field names)."""
    if not isinstance(data, dict):
        raise ProxyError("the location service returned something other than a JSON object")
    ip = str(data.get("ipAddress") or "")
    try:
        ipaddress.ip_address(ip)
    except ValueError:
        raise ProxyError("the location service did not return an IP address") from None
    country_code = str(data.get("countryCode") or "").upper()
    if not _COUNTRY_RE.match(country_code):
        raise ProxyError(f"the location service did not return a country for {ip}")

    def text(key: str) -> Optional[str]:
        value = data.get(key)
        return str(value)[:120] if isinstance(value, (str, int)) and str(value).strip() else None

    def number(key: str) -> Optional[float]:
        value = data.get(key)
        return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None

    def strings(key: str) -> list[str]:
        value = data.get(key)
        return [str(v) for v in value[:64] if isinstance(v, str)] if isinstance(value, list) else []

    loc = ExitLocation(ip=ip, country_code=country_code, country=text("countryName"), region=text("regionName"),
                       city=text("cityName"), latitude=number("latitude"), longitude=number("longitude"),
                       time_zones=strings("timeZones"), languages=strings("languages"), endpoint=endpoint)
    loc.locale = matching_locale(country_code, loc.languages)
    if loc.locale is None:
        loc.notes.append(f"no language reported for {country_code}; the locale is left unchanged")
    else:
        validate_locale(loc.locale)
    loc.timezone_id = matching_timezone(loc.time_zones, loc.latitude, loc.longitude)
    if loc.timezone_id is None:
        if len(loc.time_zones) > 1:
            loc.notes.append(f"the IP's coordinates do not fall in one of the {len(loc.time_zones)} time zones of "
                             f"{loc.country or country_code}; the time zone is left unchanged")
        else:
            loc.notes.append(f"no time zone found for {country_code}; the time zone is left unchanged")
    return loc


# ----------------------------------------------------------------- lookup


def lookup_exit_location(proxy: ProxyLike, *, endpoint: Optional[str] = None, timeout: float = 20.0) -> ExitLocation:
    """Look up where ``proxy`` exits. Sends one GET request to ``endpoint`` through the proxy, never directly."""
    cfg = proxy if isinstance(proxy, ProxyConfig) else parse_proxy(proxy)
    if endpoint is None:
        from .config import load_config

        endpoint = load_config().geo_endpoint
    url = validate_geo_endpoint(endpoint)
    host, port = url.hostname or "", url.port or (443 if url.scheme == "https" else 80)
    path = (url.path or "/") + (f"?{url.query}" if url.query else "")
    sock = _open_tunnel(cfg, host, port, timeout)
    try:
        if url.scheme == "https":
            sock = ssl.create_default_context().wrap_socket(sock, server_hostname=host)
        conn = http.client.HTTPConnection(host, port, timeout=timeout)
        conn.sock = sock  # the request goes over the tunnel opened through the proxy
        conn.request("GET", path, headers={"Accept": "application/json", "User-Agent": f"EnigmaBrowser/{__version__}",
                                           "Connection": "close"})
        resp = conn.getresponse()
        body = resp.read(_MAX_RESPONSE + 1)
        if resp.status != 200:
            raise ProxyError(f"the location service answered HTTP {resp.status} through the proxy")
        if len(body) > _MAX_RESPONSE:
            raise ProxyError("the location service response is too large")
        try:
            data = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ProxyError("the location service did not return JSON") from None
    except ssl.SSLError as exc:
        raise ProxyError(f"TLS to {host} through the proxy failed: {exc}") from exc
    except (OSError, http.client.HTTPException) as exc:
        raise ProxyError(f"location lookup through the proxy failed: {exc}") from exc
    finally:
        sock.close()
    return parse_location(data, endpoint=endpoint)


def validate_geo_endpoint(endpoint: str):
    """HTTPS URLs only; plain HTTP is accepted for loopback hosts (tests)."""
    url = urlsplit(str(endpoint or ""))
    if url.scheme not in ("https", "http") or not url.hostname or url.username or url.password:
        raise ConfigurationError(f"geo_endpoint must be an https:// URL, got {endpoint!r}")
    if url.scheme == "http" and url.hostname not in ("127.0.0.1", "localhost", "::1"):
        raise ConfigurationError("geo_endpoint must use https:// (plain http is only accepted for loopback tests)")
    return url


def _open_tunnel(proxy: ProxyConfig, host: str, port: int, timeout: float) -> socket.socket:
    """A TCP stream to ``host:port`` through ``proxy``. The host name is resolved by the proxy, not locally."""
    try:
        sock: socket.socket = socket.create_connection((proxy.host, proxy.port), timeout=timeout)
    except OSError as exc:
        raise ProxyError(f"cannot connect to the proxy {proxy.server}: {exc}") from exc
    try:
        if proxy.scheme in ("http", "https"):
            if proxy.scheme == "https":
                sock = ssl.create_default_context().wrap_socket(sock, server_hostname=proxy.host)
            _http_connect(sock, proxy, host, port)
        elif proxy.scheme == "socks5":
            _socks5_connect(sock, proxy, host, port)
        else:
            raise ProxyError(f"unsupported proxy scheme {proxy.scheme!r}")
        return sock
    except BaseException:
        sock.close()
        raise


def _http_connect(sock: socket.socket, proxy: ProxyConfig, host: str, port: int) -> None:
    target = f"[{host}]:{port}" if ":" in host else f"{host}:{port}"
    lines = [f"CONNECT {target} HTTP/1.1", f"Host: {target}"]
    if proxy.username is not None:
        token = base64.b64encode(f"{proxy.username}:{proxy.password or ''}".encode()).decode()
        lines.append(f"Proxy-Authorization: Basic {token}")
    sock.sendall(("\r\n".join(lines) + "\r\n\r\n").encode())
    reply = b""
    while b"\r\n\r\n" not in reply:
        chunk = sock.recv(4096)
        if not chunk:
            raise ProxyError("the proxy closed the connection during CONNECT")
        reply += chunk
        if len(reply) > _MAX_PROXY_REPLY:
            raise ProxyError("the proxy's CONNECT reply is too large")
    status_line = reply.split(b"\r\n", 1)[0].decode("latin-1")
    parts = status_line.split(" ", 2)
    code = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
    if code == 407:
        raise ProxyError("the proxy rejected the credentials (HTTP 407)")
    if not 200 <= code < 300:
        raise ProxyError(f"the proxy refused the tunnel: {status_line[:120]}")


def _socks5_connect(sock: socket.socket, proxy: ProxyConfig, host: str, port: int) -> None:
    def read(n: int) -> bytes:
        data = b""
        while len(data) < n:
            chunk = sock.recv(n - len(data))
            if not chunk:
                raise ProxyError("the SOCKS5 proxy closed the connection")
            data += chunk
        return data

    auth = proxy.username is not None
    sock.sendall(b"\x05\x02\x00\x02" if auth else b"\x05\x01\x00")
    version, method = read(2)
    if version != 5 or method == 0xFF:
        raise ProxyError("the SOCKS5 proxy accepted none of the offered authentication methods")
    if method == 2:
        user = (proxy.username or "").encode()
        password = (proxy.password or "").encode()
        if len(user) > 255 or len(password) > 255:
            raise ProxyError("SOCKS5 user name and password must be at most 255 bytes")
        sock.sendall(bytes([1, len(user)]) + user + bytes([len(password)]) + password)
        if read(2)[1] != 0:
            raise ProxyError("the SOCKS5 proxy rejected the credentials")
    elif method != 0:
        raise ProxyError(f"the SOCKS5 proxy chose an unsupported method {method}")
    try:
        ip = ipaddress.ip_address(host)
        address = (b"\x01" if ip.version == 4 else b"\x04") + ip.packed
    except ValueError:
        name = host.encode("idna")
        address = b"\x03" + bytes([len(name)]) + name  # resolved by the proxy
    sock.sendall(b"\x05\x01\x00" + address + struct.pack("!H", port))
    head = read(4)
    if head[1] != 0:
        raise ProxyError(f"the SOCKS5 proxy could not connect to {host}:{port} (reply {head[1]})")
    atyp = head[3]
    read(4 if atyp == 1 else 16 if atyp == 4 else read(1)[0])
    read(2)

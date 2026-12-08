"""Proxy configuration parsing and validation.

Accepted inputs:

* URL form: ``http://user:pass@host:port``, ``https://...``, ``socks5://...``
  (``socks5h://`` is accepted as an alias: Chromium always resolves hostnames
  remotely through SOCKS5 proxies).
* Provider colon form: ``host:port`` or ``host:port:username:password``
  (the format EnigmaProxy uses in its dashboard), scheme defaults to ``http``.
* Mapping: ``{"server": ..., "username": ..., "password": ..., "bypass": ...}``
  (Playwright-compatible).
"""

from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass, replace
from typing import Any, Mapping, Optional, Union
from urllib.parse import quote, unquote, urlsplit

from .errors import ProxyError

SCHEMES = ("http", "https", "socks5")
_SCHEME_ALIASES = {"socks5h": "socks5", "socks": "socks5"}
_HOST_RE = re.compile(r"^[A-Za-z0-9.\-_]+$")

ProxyLike = Union[str, Mapping[str, Any], "ProxyConfig"]


@dataclass(frozen=True)
class ProxyConfig:
    scheme: str
    host: str
    port: int
    username: Optional[str] = None
    password: Optional[str] = None
    bypass: Optional[str] = None

    def __post_init__(self) -> None:
        if self.scheme not in SCHEMES:
            raise ProxyError(f"unsupported proxy scheme {self.scheme!r}; expected one of {SCHEMES}")
        _validate_host(self.host)
        if not isinstance(self.port, int) or not 1 <= self.port <= 65535:
            raise ProxyError(f"invalid proxy port {self.port!r}")
        if self.password is not None and self.username is None:
            raise ProxyError("proxy password given without a username")
        for value in (self.username, self.password):
            if value is not None and any(ch in value for ch in "\r\n\x00"):
                raise ProxyError("proxy credentials must not contain control characters")
        if self.scheme == "socks5" and self.username is not None:
            if len(self.username.encode()) > 255 or len((self.password or "").encode()) > 255:
                raise ProxyError("SOCKS5 credentials are limited to 255 bytes each (RFC 1929)")

    @property
    def host_for_url(self) -> str:
        return f"[{self.host}]" if _is_ipv6(self.host) else self.host

    @property
    def server(self) -> str:
        """Server URL without credentials (safe to log)."""
        return f"{self.scheme}://{self.host_for_url}:{self.port}"

    @property
    def has_auth(self) -> bool:
        return self.username is not None

    @property
    def requires_bridge(self) -> bool:
        """Chromium cannot authenticate to SOCKS5 proxies; a local bridge is needed."""
        return self.scheme == "socks5" and self.has_auth

    def url(self, *, include_password: bool = True) -> str:
        if not self.has_auth:
            return self.server
        user = quote(self.username or "", safe="")
        if self.password is None:
            creds = user
        elif include_password:
            creds = f"{user}:{quote(self.password, safe='')}"
        else:
            creds = f"{user}:***"
        return f"{self.scheme}://{creds}@{self.host_for_url}:{self.port}"

    def redacted(self) -> str:
        return self.url(include_password=False)

    def without_auth(self) -> ProxyConfig:
        return replace(self, username=None, password=None)

    def to_playwright(self) -> dict[str, str]:
        data: dict[str, str] = {"server": self.server}
        if self.username is not None:
            data["username"] = self.username
            data["password"] = self.password or ""
        if self.bypass:
            data["bypass"] = self.bypass
        return data

    def to_dict(self, *, include_password: bool = False) -> dict[str, Any]:
        data: dict[str, Any] = {"scheme": self.scheme, "host": self.host, "port": self.port, "username": self.username}
        if include_password:
            data["password"] = self.password
        if self.bypass:
            data["bypass"] = self.bypass
        return data

    def __repr__(self) -> str:  # never leak the password through repr/logging
        return f"ProxyConfig({self.redacted()!r})"


def _is_ipv6(host: str) -> bool:
    try:
        return isinstance(ipaddress.ip_address(host), ipaddress.IPv6Address)
    except ValueError:
        return False


def _validate_host(host: str) -> None:
    if not host:
        raise ProxyError("proxy host is empty")
    if _is_ipv6(host):
        return
    if len(host) > 253 or not _HOST_RE.match(host):
        raise ProxyError(f"invalid proxy host {host!r}")


def _parse_port(raw: str) -> int:
    if not raw.isdigit():
        raise ProxyError(f"invalid proxy port {raw!r}")
    return int(raw)


def _parse_url(value: str) -> ProxyConfig:
    parts = urlsplit(value)
    scheme = _SCHEME_ALIASES.get(parts.scheme.lower(), parts.scheme.lower())
    if parts.path not in ("", "/") or parts.query or parts.fragment:
        raise ProxyError("proxy URL must not contain a path, query or fragment")
    try:
        port = parts.port
    except ValueError as exc:
        raise ProxyError(f"invalid proxy port in {value!r}") from exc
    if parts.hostname is None:
        raise ProxyError(f"proxy URL {value!r} has no host")
    if port is None:
        raise ProxyError("proxy URL must include an explicit port")
    username = unquote(parts.username) if parts.username is not None else None
    password = unquote(parts.password) if parts.password is not None else None
    return ProxyConfig(scheme=scheme, host=parts.hostname, port=port, username=username, password=password)


def _parse_colon(value: str) -> ProxyConfig:
    pieces = value.split(":")
    if len(pieces) == 2:
        host, port = pieces
        return ProxyConfig(scheme="http", host=host, port=_parse_port(port))
    if len(pieces) >= 4:
        host, port, username = pieces[0], pieces[1], pieces[2]
        password = ":".join(pieces[3:])
        return ProxyConfig(scheme="http", host=host, port=_parse_port(port), username=username, password=password)
    raise ProxyError("expected host:port or host:port:username:password")


def parse_proxy(value: ProxyLike, *, default_scheme: str = "http") -> ProxyConfig:
    """Parse any supported proxy representation into a :class:`ProxyConfig`."""
    if isinstance(value, ProxyConfig):
        return value
    if isinstance(value, Mapping):
        server = value.get("server")
        if not server or not isinstance(server, str):
            raise ProxyError("proxy mapping requires a 'server' string")
        base = parse_proxy(server, default_scheme=default_scheme)
        username = value.get("username", base.username)
        password = value.get("password", base.password)
        if username == "":
            username, password = None, None
        return replace(base, username=username, password=password if username is not None else None,
                       bypass=value.get("bypass") or None)
    if not isinstance(value, str):
        raise ProxyError(f"unsupported proxy value of type {type(value).__name__}")
    text = value.strip()
    if not text:
        raise ProxyError("proxy value is empty")
    if any(ch.isspace() for ch in text):
        raise ProxyError("proxy value must not contain whitespace")
    if "://" in text:
        return _parse_url(text)
    if text.startswith("[") or "@" in text:
        return _parse_url(f"{default_scheme}://{text}")
    return _parse_colon(text) if default_scheme == "http" else replace(_parse_colon(text), scheme=default_scheme)

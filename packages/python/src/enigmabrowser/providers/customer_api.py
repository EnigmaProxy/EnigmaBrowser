"""EnigmaProxy Customer API: request options, response models and proxy-line parsing.

The endpoints and request fields are documented by EnigmaProxy (``spec/enigmaproxy/gateways.json`` lists the
sources). The response bodies are not documented. The models below read the fields the API returned when it was
verified on 2026-12-05, and keep the full JSON in ``raw``. A missing or unexpected field becomes ``None``; it is
never filled in with a guess.

Package responses contain proxy credentials. ``to_dict()`` leaves them out unless ``include_secrets=True``, so CLI and
UI output does not carry passwords by default.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import Any, Optional

from ..errors import ProviderError, ProxyError
from ..proxy import ProxyConfig

_COUNTRY_RE = re.compile(r"^[A-Za-z]{2}$")
# Location codes as the locations endpoints return them, e.g. "new+york", "brake+(unterweser)", "reichenbach/vogtland",
# "BeverlyHills". ':' and '@' are excluded because the code becomes part of a proxy username.
_LOCATION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.+(),/\-]{0,63}$")
_LIFETIME_RE = re.compile(r"^[A-Za-z0-9]{1,16}$")
_SCHEME_PREFIX_RE = re.compile(r"^(https?|socks5h?)://", re.IGNORECASE)


def _api_spec() -> dict[str, Any]:
    from .enigmaproxy import gateway_spec

    return dict(gateway_spec()["api"]["generate"])


def formats() -> tuple[str, ...]:
    """Output formats the API accepts for generated proxies."""
    return tuple(_api_spec()["formats"])


DEFAULT_FORMAT = "host:port:username:password"


# ------------------------------------------------------------------ request


@dataclass(frozen=True)
class GenerateOptions:
    """Options for ``POST /api/customer/proxy``. Which ones a package honours depends on the package."""

    package_id: str
    protocol: str = "http"
    format: str = DEFAULT_FORMAT
    quantity: int = 1
    country: Optional[str] = None
    state: Optional[str] = None
    city: Optional[str] = None
    session: bool = False
    session_time: Optional[int] = None  # minutes, sent as sessionTime
    lifetime: Optional[str] = None
    fast_mode: bool = False
    http3: bool = False

    def payload(self) -> dict[str, Any]:
        """Validate and build the JSON body. Raises ProviderError before any request is made."""
        spec = _api_spec()
        if self.protocol not in spec["protocols"]:
            raise ProviderError(f"protocol must be one of {', '.join(spec['protocols'])}")
        if self.format not in spec["formats"]:
            raise ProviderError(f"format must be one of: {'; '.join(spec['formats'])}")
        lo, hi = spec["qty"]["min"], spec["qty"]["max"]
        if isinstance(self.quantity, bool) or not isinstance(self.quantity, int) or not lo <= self.quantity <= hi:
            raise ProviderError(f"quantity must be between {lo} and {hi}")
        body: dict[str, Any] = {"packageId": self.package_id, "protocol": self.protocol, "format": self.format,
                                "qty": self.quantity, "session": bool(self.session)}
        if self.country is not None:
            if not _COUNTRY_RE.match(self.country):
                raise ProviderError("country must be a two-letter ISO code")
            body["country"] = self.country.lower()
        for name in ("state", "city"):
            value = getattr(self, name)
            if value is not None:
                if self.country is None:
                    raise ProviderError(f"{name} targeting needs a country")
                if not _LOCATION_RE.match(value):
                    raise ProviderError(f"invalid {name} {value!r}: use a code from `enigmaproxy locations`")
                body[name] = value
        if self.session_time is not None:
            if not self.session:
                raise ProviderError("session_time needs session=True")
            if isinstance(self.session_time, bool) or not isinstance(self.session_time, int) or not 1 <= self.session_time <= 1440:
                raise ProviderError("session_time must be between 1 and 1440 minutes")
            body["sessionTime"] = self.session_time
        if self.lifetime is not None:
            if not _LIFETIME_RE.match(self.lifetime):
                raise ProviderError("lifetime must be 1-16 letters or digits")
            body["lifetime"] = self.lifetime
        if self.fast_mode:
            body["fastMode"] = True
        if self.http3:
            body["http3"] = True
        return body


# ------------------------------------------------------------------ locations


def _locations_spec() -> dict[str, Any]:
    from .enigmaproxy import gateway_spec

    return dict(gateway_spec()["api"]["locations"])


def location_products() -> tuple[str, ...]:
    """Products the locations endpoints serve: Residential and Budget Residential."""
    return tuple(_locations_spec()["products"])


def location_product_for(package_product: Optional[str]) -> Optional[str]:
    """The locations product for a package's product (``residential_new`` -> ``residential``), or None.

    None means the package cannot choose locations; EnigmaProxy ignores country/state/city for it."""
    return _locations_spec()["package_products"].get(package_product or "")


def targeting_for(package_product: Optional[str]) -> dict[str, bool]:
    """Which of country/state/city a package's product supports (all False when it cannot choose locations)."""
    product = location_product_for(package_product)
    if product is None:
        return {"country": False, "state": False, "city": False}
    return dict(_locations_spec()["targeting"][product])


def check_targeting(package_product: Optional[str], options: GenerateOptions) -> None:
    """Raise ProviderError if the options ask for targeting the package's product cannot do."""
    wanted = [k for k in ("country", "state", "city") if getattr(options, k)]
    if not wanted:
        return
    support = targeting_for(package_product)
    if not any(support.values()):
        raise ProviderError(
            f"{package_product or 'this'} packages cannot choose a location; EnigmaProxy ignores {', '.join(wanted)}",
            hint="location targeting works with Residential and Budget Residential packages only")
    unsupported = [k for k in wanted if not support[k]]
    if unsupported:
        label = "Budget Residential" if location_product_for(package_product) == "budget_residential" else package_product
        raise ProviderError(f"{label} packages do not support {' or '.join(unsupported)} targeting",
                            hint="supported: " + ", ".join(k for k, v in support.items() if v))


# ------------------------------------------------------------------ assigned IPs (ISP)


def assigned_ip_products() -> tuple[str, ...]:
    """Package products with fixed IPs listed in the package itself (ISP), as read from the live API."""
    from .enigmaproxy import gateway_spec

    return tuple(gateway_spec()["api"]["assigned_ips"]["package_products"])


def is_assigned_ip_product(package_product: Optional[str]) -> bool:
    """True for ISP packages: they are used through their assigned IPs, never generated."""
    return (package_product or "") in assigned_ip_products()


def validate_location_query(product: str, kind: str, country: Optional[str] = None, state: Optional[str] = None) -> None:
    if product not in location_products():
        raise ProviderError(f"locations are available for {', '.join(location_products())}, not {product!r}",
                            hint="other products cannot choose locations")
    if kind not in ("countries", "states", "cities"):
        raise ProviderError(f"unknown location list {kind!r}")
    if kind == "states" and not _locations_spec()["targeting"][product]["state"]:
        raise ProviderError("Budget Residential has no state targeting", hint="list its cities by country instead")
    if kind != "countries":
        if country is None or not _COUNTRY_RE.match(country):
            raise ProviderError(f"{kind} need a two-letter country code")
    if state is not None:
        if kind != "cities":
            raise ProviderError("state filters the city list only")
        if not _locations_spec()["targeting"][product]["state"]:
            raise ProviderError("Budget Residential has no states; list its cities by country")
        if not _LOCATION_RE.match(state):
            raise ProviderError(f"invalid state {state!r}")


@dataclass(frozen=True)
class Location:
    """One entry of a locations list. ``code`` is what generation and the gateway username expect."""

    code: str
    name: str

    @property
    def label(self) -> str:
        """A readable name: Residential names are the code ("new+york"), shown as "New York"."""
        if self.name != self.code:
            return self.name
        text = self.name.replace("+", " ")
        return " ".join(w[:1].upper() + w[1:] for w in text.split(" ")) if text.islower() else text

    def to_dict(self) -> dict[str, str]:
        return {"code": self.code, "name": self.name, "label": self.label}


def _norm(text: str) -> str:
    return re.sub(r"[\s+_\-]+", " ", text).strip().casefold()


def resolve_location(value: str, locations: list[Location], what: str) -> Location:
    """Find ``value`` in a locations list by code or by name ("new york" -> "new+york", "Germany" -> "DE").

    Raises ProviderError naming the closest matches when nothing matches."""
    import difflib

    wanted = value.strip()
    for loc in locations:
        if loc.code.casefold() == wanted.casefold():
            return loc
    norm = _norm(wanted)
    for loc in locations:
        if norm in (_norm(loc.code), _norm(loc.name), _norm(loc.label)):
            return loc
    if not locations:
        raise ProviderError(f"no {what} locations are available for this selection")
    by_text = {_norm(loc.label): loc for loc in locations}
    close = difflib.get_close_matches(norm, list(by_text), n=3, cutoff=0.6)
    kinds = {"country": "countries", "state": "states", "city": "cities"}
    hint = ("did you mean " + ", ".join(f"{by_text[c].label} ({by_text[c].code})" for c in close) + "?") if close \
        else f"list them with `enigmabrowser enigmaproxy locations {kinds.get(what, what)}`"
    raise ProviderError(f"unknown {what} {value!r}", hint=hint)


def parse_locations(payload: Any) -> list[Location]:
    if not isinstance(payload, list):
        raise ProviderError("the locations response is not a list")
    out = []
    for item in payload:
        if isinstance(item, dict) and isinstance(item.get("code"), str) and item["code"]:
            name = item.get("name")
            out.append(Location(code=item["code"], name=name if isinstance(name, str) and name else item["code"]))
    return out


# ------------------------------------------------------------------ proxy lines


def parse_proxy_line(line: str, *, format: str = DEFAULT_FORMAT, protocol: str = "http") -> ProxyConfig:
    """Parse one generated line in the given output format.

    The API prefixes lines with ``socks5://`` for SOCKS5 even in colon formats
    (``socks5://host:port:user:pass``); a prefix like that sets the scheme.
    """
    text = line.strip()
    scheme = protocol
    match = _SCHEME_PREFIX_RE.match(text)
    if match:
        scheme = match.group(1).lower().rstrip("h") if match.group(1).lower().startswith("socks") else match.group(1).lower()
        text = text[match.end():]
    try:
        if format == "host:port:username:password":
            host, port, username, password = text.split(":", 3)
        elif format == "host:port:username:password:type":
            host, port, username, rest = text.split(":", 3)
            password = rest.rsplit(":", 1)[0]
        elif format == "username:password@host:port":
            creds, hostport = text.rsplit("@", 1)
            username, password = creds.split(":", 1)
            host, port = hostport.rsplit(":", 1)
        elif format == "host:port@username:password":
            hostport, creds = text.split("@", 1)
            host, port = hostport.rsplit(":", 1)
            username, password = creds.split(":", 1)
        elif format == "username:password:host:port":
            creds, host, port = text.rsplit(":", 2)
            username, password = creds.split(":", 1)
        else:
            raise ProviderError(f"unknown proxy format {format!r}")
        if not port.isdigit():
            raise ValueError("port")
        return ProxyConfig(scheme=scheme, host=host, port=int(port), username=username or None, password=password or None)
    except (ValueError, ProxyError) as exc:
        raise ProviderError(f"generated proxy line does not match format {format!r}") from exc


def proxy_lines(payload: Any) -> list[str]:
    """The proxy lines of a generate response (``{"proxies": [...]}``), or of a plain list/string of lines."""
    if isinstance(payload, dict) and isinstance(payload.get("proxies"), list):
        payload = payload["proxies"]
    if isinstance(payload, str):
        return [ln for ln in (x.strip() for x in payload.splitlines()) if ln]
    if isinstance(payload, list) and all(isinstance(x, str) for x in payload):
        return [x.strip() for x in payload if x.strip()]
    raise ProviderError("the generate response does not contain a list of proxies")


@dataclass(frozen=True)
class GeneratedProxies:
    package_id: Optional[str]
    product: Optional[str]
    format: str
    proxies: tuple[ProxyConfig, ...]
    raw: Any = field(repr=False, compare=False)

    def to_dict(self, *, include_secrets: bool = False) -> dict[str, Any]:
        return {"package_id": self.package_id, "product": self.product, "format": self.format,
                "count": len(self.proxies),
                "proxies": [p.url() if include_secrets else p.redacted() for p in self.proxies]}


def parse_generated(payload: Any, options: GenerateOptions) -> GeneratedProxies:
    meta = payload if isinstance(payload, dict) else {}
    if is_assigned_ip_product(_str(meta.get("product"))):
        # The API answers ISP packages with resi.enigmaproxy.net gateway lines that are not the package's IPs.
        raise ProviderError(
            f"package {_str(meta.get('packageId')) or options.package_id} is an ISP package: it has fixed IPs, "
            "and the generate endpoint does not return them",
            hint="use its assigned proxies instead (`enigmabrowser enigmaproxy proxies --package ID`)")
    lines = proxy_lines(payload)
    proxies = tuple(parse_proxy_line(ln, format=options.format, protocol=options.protocol) for ln in lines)
    return GeneratedProxies(package_id=_str(meta.get("packageId")) or options.package_id, product=_str(meta.get("product")),
                            format=options.format, proxies=proxies, raw=payload)


# ------------------------------------------------------------------ packages


def _str(value: Any) -> Optional[str]:
    return str(value) if isinstance(value, (str, int)) and not isinstance(value, bool) and str(value) != "" else None


def _num(value: Any) -> Optional[float]:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _int(value: Any) -> Optional[int]:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _parse_time(value: Optional[str]) -> Optional[datetime]:
    """An ISO 8601 time from the API (``2026-12-31T12:27:56.000Z``), or None if missing or unreadable."""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


# Package states derived from package details. "unknown": only the list entry is known (no details).
PACKAGE_STATES = ("active", "expired", "used_up", "unknown")


@dataclass(frozen=True)
class Connection:
    hostname: Optional[str]
    port_http: Optional[int]
    port_socks: Optional[int]


@dataclass(frozen=True)
class Package:
    """A customer package. List entries fill the summary fields; package lookups also fill the details."""

    id: str
    product: Optional[str]
    created_at: Optional[str]
    username: Optional[str]
    password: Optional[str] = field(default=None, repr=False)
    plan_id: Optional[str] = None
    used_bandwidth: Optional[float] = None
    remaining_bandwidth: Optional[float] = None
    active: Optional[bool] = None
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    proxies: tuple[ProxyConfig, ...] = ()
    connection: Optional[Connection] = None
    unparsed_proxies: int = 0  # proxyList entries that are not host:port:username:password lines
    detailed: bool = False
    raw: Any = field(default=None, repr=False, compare=False)

    @classmethod
    def from_api(cls, data: Any) -> Package:
        if not isinstance(data, dict):
            raise ProviderError("unexpected package object in the API response")
        package_id = _str(data.get("packageId")) or _str(data.get("id"))
        if package_id is None:
            raise ProviderError("package object without an id in the API response")
        detailed = "packageId" in data
        inactive = data.get("inactive")
        conn = data.get("connection")
        proxies: list[ProxyConfig] = []
        unparsed = 0
        if isinstance(data.get("proxyList"), list):
            for line in data["proxyList"]:
                try:
                    proxies.append(parse_proxy_line(line))
                except (ProviderError, AttributeError):
                    unparsed += 1
        return cls(
            id=package_id, product=_str(data.get("product")),
            created_at=_str(data.get("createdAt")) or _str(data.get("created_at")),
            username=_str(data.get("username")), password=_str(data.get("password")),
            plan_id=_str(data.get("planId")),
            used_bandwidth=_num(data.get("usedBandwidth")), remaining_bandwidth=_num(data.get("remainingBandwidth")),
            active=(not inactive) if isinstance(inactive, bool) else None,
            start_date=_str(data.get("startDate")), end_date=_str(data.get("endDate")),
            proxies=tuple(proxies), unparsed_proxies=unparsed,
            connection=Connection(_str(conn.get("hostname")), _int(conn.get("port_http")), _int(conn.get("port_socks")))
            if isinstance(conn, dict) else None,
            detailed=detailed, raw=data,
        )

    @property
    def bandwidth_used_fraction(self) -> Optional[float]:
        """used / (used + remaining), when both are reported and their sum is positive."""
        if self.used_bandwidth is None or self.remaining_bandwidth is None:
            return None
        total = self.used_bandwidth + self.remaining_bandwidth
        return self.used_bandwidth / total if total > 0 else None

    @property
    def assigned_ips(self) -> bool:
        """ISP packages: fixed IPs listed in the package; no generation, rotation, sticky sessions or locations."""
        return is_assigned_ip_product(self.product)

    def status(self, now: Optional[datetime] = None) -> tuple[str, Optional[str]]:
        """``(state, reason)``, state one of :data:`PACKAGE_STATES`, from what the package details report.

        expired: the API marks it inactive, its end date has passed, or (ISP) no IP is assigned any more.
        used_up: a bandwidth package with nothing left. Nothing is guessed for fields the API leaves empty."""
        if not self.detailed:
            return "unknown", "package details not loaded"
        now = now or datetime.now(timezone.utc)
        if self.active is False:
            return "expired", "marked inactive by EnigmaProxy"
        end = _parse_time(self.end_date)
        if end is not None and end <= now:
            return "expired", f"ended {end.date().isoformat()}"
        if self.assigned_ips and not self.proxies and not self.unparsed_proxies:
            return "expired", "no IPs assigned"
        if not self.assigned_ips and self.remaining_bandwidth is not None and self.remaining_bandwidth <= 0:
            return "used_up", "no bandwidth left"
        return "active", None

    @property
    def socks5_port(self) -> Optional[int]:
        """SOCKS5 port of the assigned IPs (ISP), when the API reports one next to the HTTP port of the list."""
        c = self.connection
        if not self.assigned_ips or c is None or c.port_socks is None or c.port_http is None:
            return None
        return c.port_socks if all(p.port == c.port_http for p in self.proxies) else None

    def assigned_proxies(self, protocol: str = "http") -> tuple[ProxyConfig, ...]:
        """The package's assigned IPs (ISP) as proxies for ``protocol`` (http, or socks5 on the reported port)."""
        if not self.assigned_ips:
            raise ProviderError(f"package {self.id} ({self.product or 'unknown product'}) has no assigned IPs",
                                hint="generate proxies from it instead")
        if not self.detailed:
            raise ProviderError(f"package {self.id}: load the package details first")
        if not self.proxies:
            raise ProviderError(f"package {self.id} has no IPs assigned",
                                hint="the plan has probably ended; renew it on enigmaproxy.net")
        if protocol == "http":
            return tuple(replace(p, scheme="http") for p in self.proxies)
        if protocol == "socks5":
            port = self.socks5_port
            if port is None:
                raise ProviderError(f"the API reports no SOCKS5 port for package {self.id}", hint="use HTTP")
            return tuple(replace(p, scheme="socks5", port=port) for p in self.proxies)
        raise ProviderError("protocol must be http or socks5")

    def to_dict(self, *, include_secrets: bool = False) -> dict[str, Any]:
        state, reason = self.status()
        out: dict[str, Any] = {"id": self.id, "product": self.product, "created_at": self.created_at,
                               "username": self.username, "has_password": self.password is not None,
                               "assigned_ips": self.assigned_ips, "status": state, "status_reason": reason}
        if include_secrets:
            out["password"] = self.password
        if self.detailed:
            out.update({
                "plan_id": self.plan_id, "used_bandwidth": self.used_bandwidth,
                "remaining_bandwidth": self.remaining_bandwidth, "bandwidth_used_fraction": self.bandwidth_used_fraction,
                "active": self.active, "start_date": self.start_date, "end_date": self.end_date,
                "proxies": [p.url() if include_secrets else p.redacted() for p in self.proxies],
                "unparsed_proxies": self.unparsed_proxies, "socks5_port": self.socks5_port,
                "connection": None if self.connection is None else {
                    "hostname": self.connection.hostname, "port_http": self.connection.port_http,
                    "port_socks": self.connection.port_socks},
            })
        return out


def parse_packages(payload: Any) -> list[Package]:
    if isinstance(payload, dict) and isinstance(payload.get("packages"), list):
        payload = payload["packages"]
    if not isinstance(payload, list):
        raise ProviderError("the packages response is not a list")
    return [Package.from_api(item) for item in payload]


def format_proxy_line(proxy: ProxyConfig, format: str = DEFAULT_FORMAT, *, kind: str = "rotating") -> str:
    """The inverse of :func:`parse_proxy_line`, used by the development mock and tests."""
    h, p, u, pw = proxy.host, proxy.port, proxy.username or "", proxy.password or ""
    lines = {
        "host:port:username:password": f"{h}:{p}:{u}:{pw}",
        "username:password@host:port": f"{u}:{pw}@{h}:{p}",
        "host:port@username:password": f"{h}:{p}@{u}:{pw}",
        "username:password:host:port": f"{u}:{pw}:{h}:{p}",
        "host:port:username:password:type": f"{h}:{p}:{u}:{pw}:{kind}",
    }
    if format not in lines:
        raise ProviderError(f"unknown proxy format {format!r}")
    return ("socks5://" if proxy.scheme == "socks5" else "") + lines[format]

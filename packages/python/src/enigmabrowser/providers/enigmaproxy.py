"""EnigmaProxy integration.

Implements only what EnigmaProxy documents publicly (see
``spec/enigmaproxy/gateways.json`` and ``docs/guides/enigmaproxy.md``):

* Gateway hosts/ports and username targeting syntax for each product.
* Customer API: ``GET /api/customer/packages``, ``GET /api/customer/packages/{id}``,
  ``POST /api/customer/proxy`` and ``GET /api/customer/{product}/countries|states|cities``
  with Bearer authentication.

``list_packages``/``get_package``/``generate_proxies`` return the JSON the API sends.
``countries``/``states``/``cities`` list the locations Residential and Budget Residential
packages can target (other products cannot choose a location).
``packages``/``package``/``generate`` return typed models (see :mod:`.customer_api`),
read from the fields the API returned when verified live; the response schemas are
not documented. ISP packages have fixed IPs: ``assigned_proxies`` returns them, and
``generate`` refuses them. Balance and order history are not documented and therefore
raise :class:`ProviderNotSupportedError`.

Learn more: https://enigmaproxy.net/?tracking=enigmabrowser
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets as _random
import string
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from importlib import resources
from typing import Any, Optional
from urllib.parse import quote, urlencode, urlsplit

from .. import __version__
from ..errors import ProviderAuthError, ProviderError, ProxyError
from ..proxy import ProxyConfig, parse_proxy
from ..secrets import get_secret
from .base import GatewayOptions, ProductInfo, ProxyProvider
from .customer_api import (
    DEFAULT_FORMAT,
    GeneratedProxies,
    GenerateOptions,
    Location,
    Package,
    parse_generated,
    parse_locations,
    parse_packages,
    validate_location_query,
)

_LOCATION_TTL = 15 * 60.0
_location_cache: dict[tuple[str, str, str], tuple[float, list[Location]]] = {}

API_KEY_SECRET = "provider:enigmaproxy:api_key"  # noqa: S105 - credential-store key name, not a secret
REFERRAL_URL = "https://enigmaproxy.net/?tracking=enigmabrowser"
# Same charset as the locations endpoints' codes (e.g. "new+york"); ':' and '@' would break the username.
_VALUE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.+(),/\-]{0,63}$")
_PACKAGE_ID_RE = re.compile(r"^[A-Za-z0-9_\-]{1,128}$")


@lru_cache(maxsize=1)
def gateway_spec() -> dict[str, Any]:
    text = resources.files("enigmabrowser").joinpath("data/gateways.json").read_text(encoding="utf-8")
    return json.loads(text)


def _apply_case(value: str, case: str) -> str:
    return value.upper() if case == "upper" else value.lower() if case == "lower" else value


def _session_id(charset: str, length: int) -> str:
    alphabet = string.digits if charset == "digits" else string.ascii_letters + string.digits
    return "".join(_random.choice(alphabet) for _ in range(length))


class EnigmaProxyProvider(ProxyProvider):
    name = "enigmaproxy"

    def __init__(self, api_key: Optional[str] = None, *, base_url: Optional[str] = None, timeout: float = 30.0) -> None:
        spec = gateway_spec()
        self.base_url = (base_url or spec["api"]["base_url"]).rstrip("/")
        parts = urlsplit(self.base_url)
        if parts.scheme != "https" and parts.hostname not in ("127.0.0.1", "localhost"):
            raise ProviderError("the EnigmaProxy API base URL must use HTTPS")
        self._api_key = api_key
        self.timeout = timeout

    # -------------------------------------------------------------- gateways
    def products(self) -> list[ProductInfo]:
        result = []
        for key, prod in gateway_spec()["products"].items():
            targeting = prod.get("targeting") or {}
            result.append(ProductInfo(
                key=key, label=prod["label"], billing=prod["billing"], host=prod.get("host"),
                ports=dict(prod.get("ports") or {}), assigned=bool(prod.get("assigned")),
                supports={k: k in targeting for k in ("country", "region", "city", "session", "session_ttl")},
            ))
        return result

    def build_proxy(self, options: GatewayOptions) -> ProxyConfig:
        products = gateway_spec()["products"]
        prod = products.get(options.product)
        if prod is None:
            raise ProxyError(f"unknown EnigmaProxy product {options.product!r}; expected one of {sorted(products)}")
        if prod.get("assigned") or not prod.get("targeting"):
            raise ProxyError(
                f"{prod['label']} proxies use the host/port assigned to your order",
                hint="copy the HOST:PORT:USERNAME:PASSWORD line from your EnigmaProxy dashboard and add it as a proxy",
            )
        if options.protocol not in prod["ports"]:
            raise ProxyError(f"{prod['label']} does not document a {options.protocol} port")
        if not options.username or not options.password:
            raise ProxyError("gateway username and password are required")
        t = prod["targeting"]
        sep, kv = t["separator"], t["key_value_separator"]
        segments: list[str] = []

        def add(field_name: str, value: Optional[str]) -> None:
            if value is None or value == "":
                return
            rule = t.get(field_name)
            if rule is None:
                raise ProxyError(f"{prod['label']} does not support {field_name} targeting")
            if not _VALUE_RE.match(value):
                raise ProxyError(f"invalid {field_name} value {value!r}: use a code from `enigmaproxy locations`")
            segments.append(f"{rule['key']}{kv}{_apply_case(value, rule.get('case', 'preserve'))}")

        if (options.region or options.city) and not options.country and "country" in t:
            raise ProxyError("region/city targeting requires a country")
        if options.region and not options.city and options.product == "budget_residential":
            raise ProxyError("Budget Residential does not support region targeting")
        add("country", options.country)
        add("region", options.region)
        add("city", options.city)
        if options.session is not None or options.session_minutes is not None:
            rule = t.get("session")
            if rule is None:
                raise ProxyError(f"{prod['label']} does not support sticky sessions")
            # Empty or "auto" generates an id in the documented format (same as the Node.js SDK).
            auto = options.session in (None, "", "auto")
            session = _session_id(rule["charset"], rule["length"]) if auto else str(options.session)
            valid = session.isdigit() if rule["charset"] == "digits" else session.isalnum()
            if len(session) != rule["length"] or not valid:
                raise ProxyError(f"session id must be {rule['length']} {'digits' if rule['charset'] == 'digits' else 'letters/digits'}")
            segments.append(f"{rule['key']}{kv}{session}")
            if options.session_minutes is not None:
                ttl = t.get("session_ttl")
                if ttl is None:
                    raise ProxyError(f"{prod['label']} does not document a session lifetime parameter")
                minutes = int(options.session_minutes)
                if minutes < 1 or (ttl.get("max_minutes") and minutes > ttl["max_minutes"]):
                    raise ProxyError(f"session lifetime must be between 1 and {ttl.get('max_minutes') or 'the plan limit'} minutes")
                segments.append(f"{ttl['key']}{kv}{minutes}{ttl.get('suffix', '')}")
        username = sep.join([options.username, *segments])
        return ProxyConfig(scheme=options.protocol, host=prod["host"], port=int(prod["ports"][options.protocol]),
                           username=username, password=options.password)

    # ----------------------------------------------------------------- API
    @property
    def api_key(self) -> str:
        key = self._api_key or get_secret(API_KEY_SECRET)
        if not key:
            raise ProviderAuthError(
                "no EnigmaProxy API key configured",
                hint="create one at https://enigmaproxy.net/dashboard/customer-api, then run "
                     "`enigmabrowser config set-secret provider:enigmaproxy:api_key` or set ENIGMAPROXY_API_KEY",
            )
        return key

    def _request(self, method: str, path: str, body: Optional[dict[str, Any]] = None) -> Any:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Authorization": f"Bearer {self.api_key}", "Accept": "application/json",
                   "User-Agent": f"EnigmaBrowser/{__version__}"}
        if data is not None:
            headers["Content-Type"] = "application/json"
        # base_url is restricted to https (or loopback http) in __init__.
        request = urllib.request.Request(self.base_url + path, data=data, method=method, headers=headers)  # noqa: S310
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:  # noqa: S310 - https enforced
                raw = response.read(16 * 1024 * 1024)
        except urllib.error.HTTPError as exc:
            message = _error_message(exc.read(4096).decode("utf-8", "replace"))
            if exc.code in (401, 403):
                raise ProviderAuthError(f"EnigmaProxy API rejected the API key (HTTP {exc.code}{': ' + message if message else ''})",
                                        hint="check the key at https://enigmaproxy.net/dashboard/customer-api") from exc
            raise ProviderError(f"EnigmaProxy API error HTTP {exc.code}: {message or 'no details'}",
                                details={"status": exc.code}) from exc
        except (urllib.error.URLError, OSError) as exc:
            raise ProviderError(f"cannot reach the EnigmaProxy API: {getattr(exc, 'reason', exc)}") from exc
        if not raw:
            return None
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return raw.decode("utf-8", "replace")

    # Raw JSON, as the API returns it (contains proxy credentials).
    def list_packages(self) -> Any:
        return self._request("GET", "/api/customer/packages")

    def get_package(self, package_id: str) -> Any:
        if not _PACKAGE_ID_RE.match(str(package_id)):
            raise ProviderError(f"invalid package id {package_id!r}")
        return self._request("GET", f"/api/customer/packages/{quote(str(package_id), safe='')}")

    def generate_proxies(self, package_id: str, *, protocol: str = "http", country: Optional[str] = None,
                         session: bool = False, quantity: int = 1, format: str = DEFAULT_FORMAT,
                         state: Optional[str] = None, city: Optional[str] = None, session_time: Optional[int] = None,
                         lifetime: Optional[str] = None, fast_mode: bool = False, http3: bool = False) -> Any:
        options = GenerateOptions(package_id=package_id, protocol=protocol, format=format, quantity=quantity,
                                  country=country, state=state, city=city, session=session, session_time=session_time,
                                  lifetime=lifetime, fast_mode=fast_mode, http3=http3)
        return self.generate_raw(options)

    def generate_raw(self, options: GenerateOptions) -> Any:
        if not _PACKAGE_ID_RE.match(str(options.package_id)):
            raise ProviderError(f"invalid package id {options.package_id!r}")
        return self._request("POST", "/api/customer/proxy", options.payload())

    # Typed views of the same endpoints.
    def packages(self) -> list[Package]:
        return parse_packages(self.list_packages())

    def package(self, package_id: str) -> Package:
        return Package.from_api(self.get_package(package_id))

    def packages_detailed(self, *, max_workers: int = 6) -> list[tuple[Package, Optional[str]]]:
        """Every package with its details (dates, status, assigned IPs), fetched in parallel.

        Returns ``(package, error)`` pairs in list order: a package whose details could not be loaded keeps its
        list entry (status "unknown") and carries the error message instead of failing the whole list."""
        summaries = self.packages()

        def load(summary: Package) -> tuple[Package, Optional[str]]:
            try:
                return self.package(summary.id), None
            except ProviderAuthError:
                raise
            except ProviderError as exc:
                return summary, str(exc)

        if not summaries:
            return []
        with ThreadPoolExecutor(max_workers=max(1, min(max_workers, len(summaries)))) as pool:
            return list(pool.map(load, summaries))

    def generate(self, options: GenerateOptions) -> GeneratedProxies:
        """Generate proxies from a package. ISP packages raise ProviderError: use :meth:`assigned_proxies`."""
        return parse_generated(self.generate_raw(options), options)

    def assigned_proxies(self, package_id: str, protocol: str = "http") -> GeneratedProxies:
        """The fixed IPs of an ISP package, for HTTP or SOCKS5 (same IPs, the SOCKS5 port the API reports)."""
        package = self.package(package_id)
        proxies = package.assigned_proxies(protocol)
        return GeneratedProxies(package_id=package.id, product=package.product, format=DEFAULT_FORMAT,
                                proxies=proxies, raw=None)

    # Locations (Residential and Budget Residential only).
    def locations(self, kind: str, product: str, *, country: Optional[str] = None,
                  state: Optional[str] = None) -> list[Location]:
        """``kind`` is countries, states or cities. Results are cached in memory for 15 minutes."""
        validate_location_query(product, kind, country, state)
        query = {k: v for k, v in (("country_code", country.upper() if country else None), ("state", state)) if v}
        path = f"/api/customer/{quote(product, safe='')}/{kind}" + (f"?{urlencode(query)}" if query else "")
        key_id = hashlib.sha256(self.api_key.encode()).hexdigest()[:16]
        cache_key = (self.base_url, key_id, path)
        hit = _location_cache.get(cache_key)
        if hit and time.monotonic() - hit[0] < _LOCATION_TTL:
            return list(hit[1])
        result = parse_locations(self._request("GET", path))
        _location_cache[cache_key] = (time.monotonic(), result)
        return list(result)

    def countries(self, product: str) -> list[Location]:
        return self.locations("countries", product)

    def states(self, product: str, country: str) -> list[Location]:
        return self.locations("states", product, country=country)

    def cities(self, product: str, country: str, state: Optional[str] = None) -> list[Location]:
        return self.locations("cities", product, country=country, state=state)


def _error_message(body: str) -> str:
    """The API's error text: ``{"error": "...", "details": {field: [messages]}}``, or the start of the body."""
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        return body.strip()[:300]
    if not isinstance(data, dict) or not isinstance(data.get("error"), str):
        return body.strip()[:300]
    message = data["error"]
    details = data.get("details")
    if isinstance(details, dict):
        parts = []
        for field_name, problems in details.items():
            text = "; ".join(str(x) for x in problems) if isinstance(problems, list) else str(problems)
            parts.append(f"{field_name}: {text}")
        if parts:
            message += " (" + ", ".join(parts) + ")"
    return message[:500]


def parse_proxy_lines(payload: Any, *, protocol: str = "http") -> list[ProxyConfig]:
    """Extract proxies from a generate response when it contains proxy lines.

    The response format is not documented, so only unambiguous shapes are parsed:
    a list of strings, a newline-separated string, or a dict with one list value.
    Anything else returns an empty list (callers should show the raw payload).
    """
    lines: list[str] = []
    if isinstance(payload, str):
        lines = payload.splitlines()
    elif isinstance(payload, list) and all(isinstance(x, str) for x in payload):
        lines = payload
    elif isinstance(payload, dict):
        lists = [v for v in payload.values() if isinstance(v, list) and v and all(isinstance(x, str) for x in v)]
        if len(lists) == 1:
            lines = lists[0]
    result = []
    for line in (ln.strip() for ln in lines):
        if not line:
            continue
        try:
            result.append(parse_proxy(line if "://" in line else line, default_scheme=protocol))
        except ProxyError:
            return []
    return result

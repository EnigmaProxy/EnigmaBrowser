"""DEVELOPMENT-ONLY mock of the EnigmaProxy account API.

Used by tests and for UI development without credentials. It is never selected
automatically: :func:`get_provider` returns it only when
``ENIGMABROWSER_PROVIDER_MOCK=1`` is set, and every payload it returns carries
``"mock": true`` so it cannot be mistaken for real account data. The shapes follow
the live responses (see :mod:`.customer_api`); the values are placeholders.
"""

from __future__ import annotations

from typing import Any, Optional

from ..errors import ProviderError
from ..proxy import ProxyConfig
from .customer_api import GenerateOptions, Location, format_proxy_line, validate_location_query
from .enigmaproxy import EnigmaProxyProvider

_MOCK_HOST = "127.0.0.1"


class MockEnigmaProxyProvider(EnigmaProxyProvider):
    name = "enigmaproxy-mock"
    is_mock = True

    def __init__(self) -> None:
        super().__init__(api_key="mock")
        self._packages = [
            {"id": "MOCKRESI", "product": "residential", "created_at": "2026-01-01T00:00:00.000Z",
             "username": "mockuser", "password": "mockpass", "mock": True},
            {"id": "MOCKISP1", "product": "isp", "created_at": "2026-01-02T00:00:00.000Z",
             "username": "mockisp", "password": "mockpass", "mock": True},
            {"id": "MOCKRESN", "product": "residential_new", "created_at": "2026-01-03T00:00:00.000Z",
             "username": "mockresn", "password": "mockpass", "mock": True},
            {"id": "MOCKBUDG", "product": "budget_residential", "created_at": "2026-01-04T00:00:00.000Z",
             "username": "mockbudg", "password": "mockpass", "mock": True},
            # An ISP plan that has ended: the live API then returns no IPs and no dates.
            {"id": "MOCKISPX", "product": "isp", "created_at": "2025-01-02T00:00:00.000Z",
             "username": "mockispx", "password": "mockpass", "mock": True, "ended": True},
        ]

    def list_packages(self) -> Any:
        return [dict(p) for p in self._packages]

    def get_package(self, package_id: str) -> Any:
        for p in self._packages:
            if p["id"] == package_id:
                isp = p["product"] == "isp"
                if p.get("ended"):
                    return {"packageId": p["id"], "product": p["product"], "planId": "mock-plan", "subuserId": None,
                            "username": p["username"], "createdAt": p["created_at"], "usedBandwidth": None,
                            "remainingBandwidth": None, "inactive": None, "startDate": None, "endDate": None,
                            "proxyList": [], "connection": None, "mock": True}
                # Live ISP shape: IPs on the HTTP port in proxyList, the SOCKS5 port of the same IPs in connection.
                return {"packageId": p["id"], "product": p["product"], "planId": "mock-plan", "subuserId": None,
                        "username": p["username"], "createdAt": p["created_at"], "usedBandwidth": 0 if isp else 25,
                        "remainingBandwidth": 0 if isp else 75, "inactive": False, "startDate": p["created_at"],
                        "endDate": "2027-01-01T00:00:00.000Z",
                        "proxyList": [f"127.0.0.{1 + i}:9100:mockisp:mockpass" for i in range(2)] if isp else [],
                        "connection": {"hostname": _MOCK_HOST, "port_http": 9100 if isp else 9000,
                                       "port_socks": 9200 if isp else 9001, "format": "user:pass@ip:port"},
                        "mock": True}
        raise ProviderError("EnigmaProxy API error HTTP 404: Package not found", details={"status": 404})

    def generate_raw(self, options: GenerateOptions) -> Any:
        options.payload()  # same validation as the real client
        package = self.get_package(options.package_id)
        proxies = [format_proxy_line(ProxyConfig(scheme=options.protocol, host=_MOCK_HOST, port=9000 + i,
                                                 username="mockuser", password="mockpass"),  # noqa: S106 - mock placeholder
                                     options.format)
                   for i in range(options.quantity)]
        return {"packageId": options.package_id, "product": package["product"], "planId": "mock-plan",
                "proxies": proxies, "mock": True}

    # Placeholder location lists in the live shape (codes like "new+york"); not EnigmaProxy's real coverage.
    _LOCATIONS = {
        ("residential", "countries", None, None): [("US", "United States"), ("DE", "Germany")],
        ("residential", "states", "US", None): [("new+york", "new+york"), ("california", "california")],
        ("residential", "cities", "US", None): [("buffalo", "buffalo"), ("los+angeles", "los+angeles")],
        ("residential", "cities", "US", "new+york"): [("buffalo", "buffalo")],
        ("budget_residential", "countries", None, None): [("US", "United States")],
        ("budget_residential", "states", "US", None): [],
        ("budget_residential", "cities", "US", None): [("alexandercity", "Alexander City")],
    }

    def locations(self, kind: str, product: str, *, country: Optional[str] = None,
                  state: Optional[str] = None) -> list[Location]:
        validate_location_query(product, kind, country, state)
        rows = self._LOCATIONS.get((product, kind, country.upper() if country else None, state), [])
        return [Location(code, name) for code, name in rows]

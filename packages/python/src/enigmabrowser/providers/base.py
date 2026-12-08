"""Proxy provider interface.

A provider has two independent halves:

* **Gateway builder** (offline): turns credentials plus targeting options into a
  :class:`~enigmabrowser.proxy.ProxyConfig` using the provider's published
  username syntax. No network access.
* **Account API** (online): lists packages, generates proxy lists, etc. Methods a
  provider does not support raise :class:`ProviderNotSupportedError` instead of
  returning fabricated data.
"""

from __future__ import annotations

import abc
from dataclasses import dataclass, field
from typing import Any, Optional

from ..errors import ProviderNotSupportedError
from ..proxy import ProxyConfig


@dataclass(frozen=True)
class ProductInfo:
    key: str
    label: str
    billing: str
    host: Optional[str]
    ports: dict[str, int]
    assigned: bool
    supports: dict[str, bool] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"key": self.key, "label": self.label, "billing": self.billing, "host": self.host,
                "ports": dict(self.ports), "assigned": self.assigned, "supports": dict(self.supports)}


@dataclass(frozen=True)
class GatewayOptions:
    product: str
    username: str
    password: str
    protocol: str = "http"
    country: Optional[str] = None
    region: Optional[str] = None
    city: Optional[str] = None
    session: Optional[str] = None
    session_minutes: Optional[int] = None


class ProxyProvider(abc.ABC):
    name: str = "provider"
    is_mock: bool = False

    # ----------------------------------------------------------- gateway (offline)
    @abc.abstractmethod
    def products(self) -> list[ProductInfo]:
        ...

    @abc.abstractmethod
    def build_proxy(self, options: GatewayOptions) -> ProxyConfig:
        ...

    # ------------------------------------------------------------- account (API)
    def list_packages(self) -> Any:
        raise ProviderNotSupportedError(f"{self.name} does not support listing packages")

    def get_package(self, package_id: str) -> Any:
        raise ProviderNotSupportedError(f"{self.name} does not support package details")

    def generate_proxies(self, package_id: str, *, protocol: str = "http", country: Optional[str] = None,
                         session: bool = False, quantity: int = 1, format: str = "host:port:username:password",
                         state: Optional[str] = None, city: Optional[str] = None, session_time: Optional[int] = None,
                         lifetime: Optional[str] = None, fast_mode: bool = False, http3: bool = False) -> Any:
        raise ProviderNotSupportedError(f"{self.name} does not support proxy generation")

    def locations(self, kind: str, product: str, *, country: Optional[str] = None,
                  state: Optional[str] = None) -> Any:
        raise ProviderNotSupportedError(f"{self.name} does not expose location lists")

    def get_balance(self) -> Any:
        raise ProviderNotSupportedError(f"{self.name} does not expose an account balance API")

    def get_usage(self, package_id: str) -> Any:
        raise ProviderNotSupportedError(f"{self.name} does not expose a traffic usage API")

    def capabilities(self) -> dict[str, bool]:
        """Which account operations are implemented by this provider."""
        cls = type(self)
        return {name: getattr(cls, name) is not getattr(ProxyProvider, name)
                for name in ("list_packages", "get_package", "generate_proxies", "locations", "get_balance", "get_usage")}

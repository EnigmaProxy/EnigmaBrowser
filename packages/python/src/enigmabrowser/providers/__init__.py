"""Proxy provider integrations."""

from __future__ import annotations

import os
from typing import Optional

from .base import GatewayOptions, ProductInfo, ProxyProvider
from .customer_api import (
    GeneratedProxies,
    GenerateOptions,
    Location,
    Package,
    assigned_ip_products,
    check_targeting,
    formats,
    is_assigned_ip_product,
    location_product_for,
    location_products,
    parse_proxy_line,
    targeting_for,
)
from .enigmaproxy import REFERRAL_URL, EnigmaProxyProvider, parse_proxy_lines

MOCK_ENV = "ENIGMABROWSER_PROVIDER_MOCK"


def get_provider(name: str = "enigmaproxy", *, api_key: Optional[str] = None) -> EnigmaProxyProvider:
    """Return a provider instance. The mock is used only when explicitly enabled."""
    if name != "enigmaproxy":
        raise ValueError(f"unknown provider {name!r}")
    if os.environ.get(MOCK_ENV) == "1":
        from .mock import MockEnigmaProxyProvider

        return MockEnigmaProxyProvider()
    return EnigmaProxyProvider(api_key=api_key)


__all__ = ["GatewayOptions", "ProductInfo", "ProxyProvider", "EnigmaProxyProvider", "get_provider",
           "parse_proxy_lines", "REFERRAL_URL", "GenerateOptions", "GeneratedProxies", "Package", "formats",
           "parse_proxy_line",
           "Location", "check_targeting", "location_product_for", "location_products", "targeting_for",
           "assigned_ip_products", "is_assigned_ip_product"]

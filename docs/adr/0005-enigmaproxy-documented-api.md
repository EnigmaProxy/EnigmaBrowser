# ADR 0005 — EnigmaProxy integration uses documented endpoints only

Status: accepted · 2026-12-04

## Decision

* Implemented account API: `GET /api/customer/packages`, `GET /api/customer/packages/{packageId}`, and
  `POST /api/customer/proxy`, at `https://enigmaproxy.net` with Bearer authentication over HTTPS only.
* Gateway proxies follow the documented username formats for Budget Residential, Residential, Unlimited ISP and
  Datacenter, encoded in `spec/enigmaproxy/gateways.json`. Static ISP and IPv6 use the credentials assigned to the
  order.
* Balance, usage, orders and location lists are **not documented**. `ProxyProvider` declares them, and the EnigmaProxy
  provider raises `ProviderNotSupportedError`; `capabilities()` reports what is available. The UI links to
  enigmaproxy.net for them instead of showing guessed data.
* A `MockEnigmaProxyProvider` exists for development. It is used only when `ENIGMABROWSER_PROVIDER_MOCK=1`, it marks
  every payload with `"mock": true`, and the CLI prints a warning while it is active.
* Third-party proxies are first-class: any HTTP, HTTPS or SOCKS5 proxy works everywhere.

## Consequences

When EnigmaProxy documents more endpoints, they are added to the spec and implemented in the provider. No
speculative code exists for them today.

# Diagnostics

`enigmabrowser doctor` tests the browser runtime, proxy and isolation in a **real browser**. Each check either
measures something and reports the measured values, or reports that it could not run (`skip`, `error`). No result is
simulated or assumed.

```bash
enigmabrowser doctor                              # local checks only; no third-party endpoint is contacted
enigmabrowser doctor --saved-proxy us-1           # with a saved proxy
enigmabrowser doctor --profile research --external
enigmabrowser doctor --check webrtc --check dns_delegation --json
```

Exit codes: `0` when all checks pass or are skipped, `10` when any check fails or errors.

The Desktop Manager's **Diagnostics** page runs the same checks and shows the measured data for each one.

## Local checks

These use only loopback servers that the diagnostics start on `127.0.0.1`: a test site and a test HTTP/SOCKS5 proxy.
The test proxy answers hostnames ending in `.enigma-probe.test` itself and never forwards them.

| Check | What it does | Fails when |
| --- | --- | --- |
| `installation` | Re-hashes the installed executable and compares it with the hash recorded at install time. Skipped when a custom executable is in use (argument, `ENIGMABROWSER_EXECUTABLE_PATH` or the `executable_path` config key). | No runtime is installed, or the hash differs (`IntegrityError`). |
| `launch` | Launches the browser, loads a page and reports startup time, user agent and process-tree memory. | The browser cannot start. |
| `proxy_reachable` | Three TCP connects to the configured proxy; reports the median latency. Skipped without a proxy. | The proxy refuses or times out. |
| `proxy_fail_closed` | Points the browser at a closed local port as its proxy and loads a page. | The page loads anyway (direct fallback). A different error gives `warn`. |
| `dns_delegation` | Loads a random `*.enigma-probe.test` hostname through the test proxy over HTTP and authenticated SOCKS5. That name cannot resolve locally, so it only works if the proxy received the hostname. | The hostname did not reach the proxy, or SOCKS5 did not use the authenticated domain-name form. |
| `background_requests` | Loads one page through the test proxy, stays idle for 5 s, and lists every other host the browser contacted. | The browser contacted any host on its own (component updates, time queries, preconnects, …). |
| `webrtc` | Gathers WebRTC ICE candidates in a page and classifies every IP address in them. | An IP is exposed while a proxy is set, or a private/local IP is exposed. A public IP without a proxy gives `warn`. |
| `context_isolation` | Sets a cookie and localStorage in one context, then reads them from a second context. | Context B sees context A's data. `error` if the control (context A reading its own data) fails. |
| `profile_isolation` | The same between two persistent profiles on disk. | One profile sees the other's data. |
| `permissions` | Reads the permission state of geolocation, notifications, camera and microphone with and without a geolocation grant. | Anything is granted by default, or a grant is missing or applies to other permissions. |

By default no STUN server is configured, so the `webrtc` check proves that no host or private addresses leak. It does
not test server-reflexive (public) exposure, and its summary says so. To test that too, add a STUN server you trust:

```bash
enigmabrowser config set diagnostics.stun_servers stun:stun.example.org:3478     # comma-separated list
```

## External checks (`--external`)

These contact third-party endpoints and run only when you ask for them. The endpoints are configurable
(`enigmabrowser config list` shows them under `diagnostics`).

| Check | Contacts | What it does |
| --- | --- | --- |
| `public_ip` | `diagnostics.ip_endpoints[0]` (default `https://api.ipify.org?format=json`) | Loads the endpoint directly and through the proxy, and compares the two IPs. Fails if they are equal. |
| `ip_connectivity` | `diagnostics.ipv4_probe` / `ipv6_probe` (default `api.ipify.org:443` / `api6.ipify.org:443`) | TCP connects over IPv4 and IPv6 directly. `warn` when only one family works. |
| `tls` | `diagnostics.ipv4_probe` | TLS handshake with certificate and hostname verification. Reports the TLS version and issuer. |

## Reading the JSON

`--json` prints a report you can store or compare:

```json
{
  "started_at": "2026-12-04T17:02:11+00:00",
  "environment": {"sdk_version": "0.1.0", "python": "3.12.8", "platform": "...", "proxy": "socks5://user:***@proxy.example.com:1080", "external_checks": false},
  "ok": true,
  "results": [
    {"id": "dns_delegation", "title": "...", "status": "pass", "summary": "...", "data": {...}, "duration_ms": 1543, "external": false}
  ]
}
```

Proxy URLs in reports never contain passwords.

## From code

```python
from enigmabrowser.diagnostics import run_diagnostics, check_ids

print(check_ids(external=False))
report = run_diagnostics(proxy="socks5://user:pass@proxy.example.com:1080", only=["dns_delegation", "webrtc"])
```

## Limits

* The diagnostics test EnigmaBrowser's own configuration with the proxy you give them. They do not audit the proxy
  provider. A proxy that logs or alters traffic is outside what a client can detect.
* `public_ip` trusts the answer of the configured IP endpoint.
* `background_requests` observes a 5-second idle window after one page load. Features that act later, or only after
  user interaction, are not covered. The switches EnigmaBrowser applies to prevent background traffic are listed in
  [browser flags](../reference/browser-flags.md).

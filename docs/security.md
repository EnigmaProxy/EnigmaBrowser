# Security and privacy

This page explains what EnigmaBrowser stores, what it sends over the network and when, and how its security
properties are kept. To report a vulnerability, see [SECURITY.md](../SECURITY.md).

## Network activity

EnigmaBrowser has **no telemetry, analytics, crash reporting or update pings**. No component contacts any server
unless you trigger it with one of the actions below. This list is complete. CONTRIBUTING.md requires any new
destination to be added here first.

### SDKs and CLI

| Destination | Triggered by | What is sent |
| --- | --- | --- |
| `googlechromelabs.github.io` (Chrome for Testing version index) | `enigmabrowser install`, `update`, `browsers available`; the SDKs' `install()`; a launch when no runtime is installed and `auto_install` is on | HTTPS GET of a public JSON file. |
| Download URL from that index (`storage.googleapis.com/chrome-for-testing-public/…`) | Same as above, when a download is needed | HTTPS GET of the browser archive. |
| `manifest_url` and `manifest_url.sig` (you configure them) | `install`/`update` with `release_source enigmabrowser` | HTTPS GET of the signed manifest, then of the archive it lists. |
| `https://enigmaproxy.net/api/customer/…` | `enigmabrowser enigmaproxy packages / package / generate / locations / proxies`, the corresponding SDK calls, and the Desktop Manager's EnigmaProxy page when you use the Customer API (the location pickers load their lists when a Residential or Budget Residential package's Generate dialog is open) | HTTPS request with your API key as a Bearer token; the `generate` request body has the package id, protocol, line format, quantity and session flag, plus only the options you set (country, state, city, session time, lifetime, fast mode, HTTP/3). Location list requests carry only the product, a country code and, for cities, a state. `generate` with a location first fetches the package and the matching lists to check them, unless `--no-location-check`. `packages --details` (used by the Desktop Manager's package list) fetches each package's details, up to six at a time; `proxies` fetches one package. |
| `diagnostics.ip_endpoints` (default `https://api.ipify.org?format=json`) | `doctor --external`, `proxy test` (unless `--no-external`) | A page load from the browser, directly and through the proxy. The endpoint sees your IP and your proxy's exit IP. |
| `geo_endpoint` (default `https://free.freeipapi.com/api/v1/json`) | Launching a profile with `match_proxy_location` turned on (off by default), `proxy locate`, and the profile editor's **Check location** button | One HTTPS GET, sent **through the profile's proxy** only, never directly. The service sees the proxy's exit IP, not yours, and returns its country, coordinates, the country's time zones and languages. The time zone at those coordinates is then found offline (tzfpy). Nothing is stored. |
| `diagnostics.ipv4_probe` / `ipv6_probe` (default `api.ipify.org:443` / `api6.ipify.org:443`) | `doctor --external` | TCP connect and TLS handshake. |
| `diagnostics.stun_servers` (default: none) | `doctor` WebRTC check, only if you configured servers | STUN binding requests from the browser. |
| Your proxy | Every browser session that uses it | The browser's traffic. Hostnames are resolved by the proxy. |
| Pages you open | Browser sessions | Normal web traffic. Browser-initiated background requests are disabled; see [browser flags](reference/browser-flags.md). |
| The vendor of an installed browser (only if you choose one with `browsers use --system`) | Every session of that browser | Branded browsers have services of their own that the same switches do not stop. In the idle-traffic test (2026-12-06), Microsoft Edge 158 contacted `data-edge.smartscreen.microsoft.com`, `nav-edge.smartscreen.microsoft.com`, `edge.microsoft.com` and `www.bing.com`, and Brave 158 contacted `usage-ping.brave.com`, all through the profile's proxy. Chrome for Testing contacted nothing. Google Chrome was not measured. `doctor` lists what the browser in use contacts. |

Opening links in the Desktop Manager (`enigmaproxy.net`, `github.com`) hands them to your default browser when you
click them. The Desktop Manager has no updater and no network access of its own. Everything goes through the CLI
actions listed above.

### Developer tooling (not part of the installed product)

| Destination | Triggered by |
| --- | --- |
| `chromiumdash.appspot.com` | `engine/build/eb_engine.py upstream`, and the daily `engine-upstream.yml` workflow |
| `chromium.googlesource.com` and the Chromium dependencies it pulls | `eb_engine.py sync` (depot_tools) |
| PyPI, npm, crates.io, GitHub | Installing dependencies, CI and release workflows |

### Loopback-only listeners

These bind to `127.0.0.1` and are never reachable from the network:

* the proxy authentication bridge (while a session with an authenticated SOCKS5 proxy runs, or an interactive window
  with any authenticated proxy);
* the diagnostics test site and test proxy (while `doctor` runs);
* the Chrome DevTools Protocol port, only if you pass `--cdp-port`;
* the development bridge of `npm run dev:web` (development only; token and Origin checked).

## Local data

Everything is stored in the data directory (see [runtime layout](reference/runtime-layout.md)) and nowhere else:

| Data | Where | Notes |
| --- | --- | --- |
| Profiles, saved proxies (without passwords), activity log | `enigmabrowser.db` (SQLite) | The activity log records profile/proxy changes and launches with timestamps, locally only. |
| Browsing data of each profile | `profiles/<id>/user-data/` | Chromium's own profile format. Deleting the profile deletes it, unless you pass `--keep-data`. |
| Browser runtimes | `browsers/` | With `install.json` records (hashes, source URL). |
| Configuration | `config.json` | Never contains secrets. |
| Session records | `runs/` | PIDs of running browsers, used for status, stop and crash cleanup. |

## Secrets

Proxy passwords and the EnigmaProxy API key are stored **only** in the OS credential store: Windows Credential
Manager, macOS Keychain, or the freedesktop Secret Service on Linux. The `keyring` library provides access. Each
secret has the service name `EnigmaBrowser:<key>` and the account `enigmabrowser`, for example
`EnigmaBrowser:proxy:<uuid>` and `EnigmaBrowser:provider:enigmaproxy:api_key`.

* If no secure backend is available, the operation fails with `SecretStoreError`. There is no plaintext fallback.
* The database stores only a `has_password` flag. Exports contain no secrets.
* Secrets are passed to the CLI on stdin (`--password-stdin`, `set-secret --stdin`), never as process arguments.
* `ENIGMAPROXY_API_KEY` can supply the API key in CI and containers. It is read, never written.
* `ProxyConfig` hides passwords in `repr()`, logs and CLI output.

See [ADR 0004](adr/0004-secrets.md).

## Browser security

* Chromium's sandbox is always on. Playwright's `chromium_sandbox` is forced to `True`, and switches that weaken
  security are refused without an explicit opt-in (see [browser flags](reference/browser-flags.md#refused-by-default)).
* Certificate validation is never disabled by EnigmaBrowser.
* Site isolation stays at Chromium's default.
* Inherited trade-offs from the automation libraries (HTTPS upgrades off, third-party storage partitioning off, pop-up
  blocking off) and the effect of `--disable-component-update` on CRLSet updates are documented in
  [browser flags](reference/browser-flags.md#added-by-the-automation-libraries).

## Local proxy bridge

Chromium cannot authenticate to SOCKS5 proxies, and a browser started without an automation library cannot take
proxy credentials at all. So for `socks5://user:pass@…` sessions, and for interactive windows with any proxy that has
a username, the SDKs run a bridge on `127.0.0.1:<random port>` for the lifetime of the session. The browser connects
without credentials, and the bridge adds them when it connects upstream. It uses RFC 1929 for SOCKS5, and an HTTP
`CONNECT` with `Proxy-Authorization: Basic` for HTTP and HTTPS proxies (TLS with certificate checks for `https://`).
Plain-HTTP sites are tunnelled with `CONNECT` to port 80. The credentials stay in the SDK process.

* **Risk:** while it runs, any process on the same machine, under any user account, that finds the port can send
  traffic through your proxy account.
* **Mitigations:** loopback only; a random port; only CONNECT (UDP ASSOCIATE and BIND are refused); stopped when the
  browser closes.
* **If this matters** (shared multi-user machines): use a proxy that authenticates by IP allow-list, which needs no
  bridge. Or use `--automation` for HTTP proxies: Playwright then answers the proxy's login itself, at the cost of an
  automated browser.

## Downloads and integrity

* HTTPS is required for every download. Plain HTTP is accepted only for loopback test servers.
* EnigmaBrowser engine archives must match the SHA-256 in their signed manifest before extraction. Chrome for Testing
  (the current runtime) publishes no checksums. Its archive and executable hashes are computed during install and
  recorded (trust on first use over HTTPS with certificate validation).
* Extraction rejects absolute paths, `..` components and symlinks that point outside the target directory.
* The executable's hash is recorded at install time. `enigmabrowser doctor` (the `installation` check) and
  `enigmabrowser.installer.verify_installation()` / `verifyInstallation()` re-check it, and a mismatch raises `IntegrityError`. Ordinary
  launches do not re-hash the executable.
* EnigmaBrowser engine releases (`release_source enigmabrowser`) are described by a manifest signed with Ed25519. The
  signature is verified against `manifest_public_key` before any artifact listed in it is downloaded.
* Release artifacts of this repository are listed in `SHA256SUMS`, which is signed with Ed25519
  (`scripts/release/checksums.py`). Python and npm packages are published with provenance. Each release carries
  CycloneDX SBOMs.

Verify a release:

```bash
python scripts/release/checksums.py verify ./downloaded-release --public-key <published base64 key>
sha256sum -c SHA256SUMS
```

## Desktop Manager IPC

The webview can call exactly two Tauri commands, `run_command` and `spawn_command`. Each takes an operation name from
the embedded `commands.json` and typed parameters, which are validated before use: enumerations, lengths, integer
ranges, and no string parameter starting with `-`. The Rust core builds the CLI argument list from the contract. The
webview never supplies a command line, a shell string or a path to execute. The content security policy forbids remote
scripts, and `opener` is limited to `enigmaproxy.net` and `github.com`. See [ADR 0003](adr/0003-desktop-cli-sidecar.md).

## Dependency and supply-chain checks

`security.yml` runs `pip-audit` (runtime dependency set), `npm audit` (SDK and Desktop Manager), `cargo audit`,
GitHub dependency review and CodeQL. Dependabot opens update PRs. `THIRD_PARTY_NOTICES.md` is generated from installed
package metadata (`scripts/third_party_notices.py`).

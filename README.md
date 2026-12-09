<p align="center">
  <a href="https://enigmaproxy.net/?tracking=enigmabrowser"><img src="apps/desktop/src-tauri/icons/128x128.png" width="96" alt="EnigmaBrowser"></a>
</p>

<h1 align="center">EnigmaBrowser</h1>

<p align="center">
  <b>Isolated browser profiles, one proxy each.</b><br>
  Free and open-source profile manager, SDK and CLI for Chromium-based browsers, by <a href="https://enigmaproxy.net/?tracking=enigmabrowser">EnigmaProxy</a>.
</p>

<p align="center">
  <a href="https://pypi.org/project/enigmabrowser/"><img src="https://img.shields.io/pypi/v/enigmabrowser?label=PyPI&color=3776ab" alt="PyPI version"></a>
  <a href="https://www.npmjs.com/package/enigmabrowser"><img src="https://img.shields.io/npm/v/enigmabrowser?label=npm&color=cb3837" alt="npm version"></a>
  <a href="https://github.com/EnigmaProxy/EnigmaBrowser/actions/workflows/ci.yml"><img src="https://github.com/EnigmaProxy/EnigmaBrowser/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache--2.0-71d543" alt="License: Apache-2.0"></a>
  <img src="https://img.shields.io/badge/python-3.10%2B-3776ab" alt="Python 3.10+">
  <img src="https://img.shields.io/badge/node-18.17%2B-5fa04e" alt="Node.js 18.17+">
  <img src="https://img.shields.io/badge/SDK-Windows%20%C2%B7%20macOS%20%C2%B7%20Linux-101010" alt="SDK: Windows, macOS, Linux">
</p>

<p align="center">
  <a href="#install">Install</a> ·
  <a href="#features">Features</a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="#enigmaproxy">EnigmaProxy</a> ·
  <a href="docs/">Docs</a> ·
  <a href="https://enigmaproxy.net/?tracking=enigmabrowser"><b>Get proxies</b></a>
</p>

<p align="center"><img src="docs/images/dashboard.png" alt="EnigmaBrowser Desktop Manager: dashboard" width="900"></p>

Every profile gets its own cookies, storage, settings and proxy. Run as many as you need, side by side, from a desktop
app, from Python or Node.js, or from the command line. With a proxy attached, WebRTC can only use the proxy and DNS is
resolved by the proxy, so the profile's traffic doesn't reveal your own IP. Chromium's sandbox and certificate checks
are never turned off.

**Now on [PyPI](https://pypi.org/project/enigmabrowser/) and [npm](https://www.npmjs.com/package/enigmabrowser):**

```bash
pip install enigmabrowser     # Python SDK and the enigmabrowser CLI
npm install enigmabrowser     # Node.js SDK
```

> [!NOTE]
> **Early release.** Everything below works and is tested against a real browser, but some things are not
> shipped yet: there are no desktop installers, so the Manager runs from this repository. Profiles run
> in the official **Chrome for Testing** build or in a Chromium-based browser already on your PC, configured by
> EnigmaBrowser at launch; a custom-built engine is planned ([`engine/`](engine/)). [PROJECT_STATUS.md](PROJECT_STATUS.md)
> lists exactly what is verified and what is not.

## Features

### Profiles that stay apart

Each profile is a separate browser identity: its own data folder, proxy, language, time zone, window size, start page
and permissions. Organise them in folders and tags, search and sort them, duplicate them, and import or export them as
files. Passwords for proxies never touch the profile files: they live in your OS credential store.

<p align="center"><img src="docs/images/profiles.png" alt="Profiles page with folders, tags and one proxy per profile" width="900"></p>

### EnigmaProxy built in

Paste your [EnigmaProxy](https://enigmaproxy.net/?tracking=enigmabrowser) API key once and see your packages, their
status and bandwidth. Generate Residential and Budget Residential proxies for a country, state or city, or load your
ISP package's static IPs, and turn them into ready-to-launch browser profiles in one click: one profile per proxy, sticky IPs, language and time zone
matched to where each proxy exits.

<table>
  <tr>
    <td width="50%"><img src="docs/images/enigmaproxy.png" alt="EnigmaProxy packages"></td>
    <td width="50%"><img src="docs/images/generate-profiles.png" alt="Generate proxies and create one profile per proxy"></td>
  </tr>
  <tr>
    <td align="center"><sub>Your packages, from the EnigmaProxy Customer API (sample data)</sub></td>
    <td align="center"><sub>Generate proxies and create one profile per proxy (sample data)</sub></td>
  </tr>
</table>

Need proxies? **[Residential, ISP, datacenter and IPv6 proxies at enigmaproxy.net →](https://enigmaproxy.net/?tracking=enigmabrowser)**

EnigmaBrowser works with any HTTP or SOCKS5 proxy, from any provider. EnigmaProxy is simply the one it knows best.

### Language and time zone that match the proxy

Turn on **Match language and time zone to the proxy** and, before each launch, EnigmaBrowser asks a location service
*through the proxy* where it exits, then sets the profile's language (`de-DE`) and time zone (`Europe/Berlin`) to
match. If the lookup fails, the profile does not start with settings that contradict its IP.

### Your choice of browser, per profile

Run profiles in the Chrome for Testing build EnigmaBrowser downloads and verifies, or in **Google Chrome, Microsoft
Edge, Brave, Chromium or Vivaldi** already installed on your PC. Set a default, or pick a browser per profile. Each
profile still uses its own data folder, so your everyday browser profile, passwords and extensions are never opened.

<table>
  <tr>
    <td width="50%"><img src="docs/images/browsers.png" alt="Browser & updates: browsers installed on this PC"></td>
    <td width="50%"><img src="docs/images/profile-editor.png" alt="Profile editor: browser, locale and time zone"></td>
  </tr>
</table>

Installed browsers bring their vendor's own services with them (for example, Edge contacts SmartScreen and Bing on its
own). The app shows what we measured for each one; see [docs/security.md](docs/security.md#network-activity).

### Diagnostics that test for real

One click runs real checks in a real browser: install integrity, proxy fail-closed (no silent fallback to your own
connection), DNS through the proxy, WebRTC exposure, background requests, profile isolation and more. A check that
cannot run says so. Nothing is simulated.

<p align="center"><img src="docs/images/diagnostics.png" alt="Diagnostics results" width="900"></p>

### Also included

* **Python SDK** (sync and async, Playwright) and **Node.js SDK** (Playwright and Puppeteer, ESM and CommonJS, typed).
* **`enigmabrowser` CLI** for profiles, proxies, EnigmaProxy, diagnostics, sessions and browser runtimes, with `--json`
  everywhere.
* **Sessions page** with live CPU and memory per running profile; graceful stop, and cleanup of orphaned browsers.
* **Proxy tests** for reachability, exit IP and WebRTC before you use a proxy.
* **Docker images** for headless automation ([guide](docs/guides/docker.md)).
* **Dark and light themes.** No telemetry, no ads, no account needed.

## Install

The Python SDK and CLI need **Python 3.10+**, the Node.js SDK **Node.js 18.17+**. Every release is also on
[GitHub Releases](https://github.com/EnigmaProxy/EnigmaBrowser/releases) with signed SHA-256 checksums and SBOMs.

**CLI and Python SDK** ([PyPI](https://pypi.org/project/enigmabrowser/))

```bash
pip install enigmabrowser
enigmabrowser install   # downloads and verifies the Chrome for Testing runtime
enigmabrowser doctor    # local leak and isolation checks in a real browser
```

**Node.js SDK** ([npm](https://www.npmjs.com/package/enigmabrowser))

```bash
npm install enigmabrowser
```

**Desktop Manager (Windows)** has no installer yet. It runs from a checkout of this repository (it also needs
**Node.js 18.17+** and **Rust**), with the CLI installed into it:

```bash
git clone https://github.com/EnigmaProxy/EnigmaBrowser.git
cd EnigmaBrowser/packages/python
python -m venv .venv
.venv/Scripts/pip install -e .        # macOS/Linux: .venv/bin/pip install -e .
.venv/Scripts/enigmabrowser install
```

Then run [`start.bat`](start.bat) from the repository root. It installs the app's dependencies on first run and opens
the Manager. On macOS and Linux, and for building an installer, see [apps/desktop/README.md](apps/desktop/README.md).

More: [installation guide](docs/guides/installation.md) · [troubleshooting](docs/guides/troubleshooting.md)

## Quick start

**Python**

```python
from enigmabrowser import launch_persistent_context

with launch_persistent_context("./profiles/research", proxy="http://user:pass@proxy.example.com:8080") as ctx:
    page = ctx.new_page()
    page.goto("https://example.com")
```

**Node.js**

```ts
import { launch } from "enigmabrowser";

const browser = await launch({ proxy: "socks5://user:pass@proxy.example.com:1080" });
const page = await browser.newPage();
await page.goto("https://example.com");
await browser.close();
```

**CLI: managed profiles**

```bash
enigmabrowser proxy add us-1 "http://user@proxy.example.com:8080" --ask-password   # password goes to the OS keychain
enigmabrowser profiles create research --proxy us-1 --locale en-US --timezone America/New_York
enigmabrowser profiles launch research
enigmabrowser doctor --profile research --external
```

## EnigmaProxy

1. Create an account and buy a plan at **[enigmaproxy.net](https://enigmaproxy.net/?tracking=enigmabrowser)**.
2. Copy your API key from the [Customer API page](https://enigmaproxy.net/dashboard/customer-api?tracking=enigmabrowser).
3. Paste it on the **EnigmaProxy** page of the Desktop Manager, or store it from the CLI:

```bash
enigmabrowser config set-secret provider:enigmaproxy:api_key    # prompts; stored in the OS credential store
enigmabrowser enigmaproxy packages
enigmabrowser enigmaproxy generate --package PACKAGE_ID --qty 3 --country de --session \
  --save de --profiles --match-proxy-location                    # 3 sticky German proxies -> 3 ready profiles
enigmabrowser profiles launch de-1
```

The key is only ever sent to `enigmaproxy.net`, over HTTPS. Full guide: [docs/guides/enigmaproxy.md](docs/guides/enigmaproxy.md).

## Privacy and security

* **No telemetry.** Nothing phones home. Every network destination, and what triggers it, is listed in
  [docs/security.md](docs/security.md#network-activity).
* **Secrets in the OS credential store.** Proxy passwords and API keys go to Windows Credential Manager, the macOS
  Keychain or the Secret Service. There is no plaintext fallback.
* **Security controls stay on.** The sandbox, site isolation and certificate validation are never disabled. Unsafe
  Chromium switches are refused unless you explicitly opt in.
* **Verified downloads.** HTTPS only, and zip extraction is protected against path traversal. Chrome for Testing
  publishes no checksums, so its hash is recorded at install time and re-checked by `enigmabrowser doctor`.
* **Honest diagnostics.** Results come from real tests in a real browser.

EnigmaBrowser does not include, and will not accept, functionality designed to defeat third-party security challenges,
impersonate trusted devices or facilitate unauthorized access. Report vulnerabilities as described in
[SECURITY.md](SECURITY.md).

## Documentation

| | |
| --- | --- |
| Guides | [Installation](docs/guides/installation.md) · [Python SDK](docs/guides/python-sdk.md) · [Node.js SDK](packages/javascript/README.md) · [Proxies](docs/guides/proxies.md) · [EnigmaProxy](docs/guides/enigmaproxy.md) · [Diagnostics](docs/guides/diagnostics.md) · [Docker](docs/guides/docker.md) · [Troubleshooting](docs/guides/troubleshooting.md) |
| Reference | [CLI](docs/reference/cli.md) · [Browser flags](docs/reference/browser-flags.md) · [Runtime layout](docs/reference/runtime-layout.md) · [Security and network activity](docs/security.md) |
| Design | [Architecture](docs/architecture.md) · [Decisions (ADRs)](docs/adr/) · [Desktop Manager](apps/desktop/README.md) · [Engine build](docs/engine/chromium-build.md) · [Releasing](docs/releasing.md) |

## Repository layout

| Path | What it is |
| --- | --- |
| [`packages/python`](packages/python) | Python SDK and the `enigmabrowser` CLI |
| [`packages/javascript`](packages/javascript) | Node.js SDK |
| [`apps/desktop`](apps/desktop) | Desktop Manager (Tauri 2 + React) |
| [`engine/`](engine) | Chromium build pipeline: pinning, patches, GN configs, packaging and signing scripts |
| [`spec/`](spec) | EnigmaProxy gateway formats and the profile database schema, shared by both SDKs |
| [`examples/`](examples) | Runnable Python and Node.js examples |
| [`docs/`](docs) | Guides, reference, architecture decisions |

## Contributing

Issues and pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md) for the development setup and the checks
every change must pass. Please read [SECURITY.md](SECURITY.md) before reporting a vulnerability.

```bash
cd packages/python && .venv/Scripts/pip install -e ".[dev]" && .venv/Scripts/python -m pytest
cd packages/javascript && npm ci && npm test
cd apps/desktop && npm ci && npm test && npm run dev:web     # the Manager UI in a browser, against the real CLI
```

## License and trademarks

[Apache-2.0](LICENSE). Third-party components are listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

EnigmaBrowser is an independent project built on the open-source Chromium project. It is not affiliated with, endorsed
by or sponsored by Google LLC, Microsoft Corporation or Brave Software. "Chrome" and "Chromium" are trademarks of Google
LLC; "Microsoft Edge" is a trademark of Microsoft Corporation; "Brave" is a trademark of Brave Software, Inc.

<p align="center">
  <sub>Made by <a href="https://enigmaproxy.net/?tracking=enigmabrowser">EnigmaProxy</a> · Residential, ISP, datacenter and IPv6 proxies</sub>
</p>

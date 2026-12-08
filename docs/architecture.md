# Architecture

```text
                         ┌──────────────────────────── Desktop Manager (apps/desktop) ──────────────────────────┐
                         │  React UI (webview)  ──invoke──►  Rust core (Tauri)  ──argv + stdin──►  CLI sidecar   │
                         │  run_command / spawn_command      validates against commands.json      (PyInstaller) │
                         └────────────────────────────────────────────────────────────────────────────┬─────────┘
                                                                                                       │
 Python code ──► enigmabrowser (Python SDK + CLI, packages/python) ◄──────────────────────────────────────┘
                     │  launcher · profiles store · proxy/bridge · installer · diagnostics · providers
                     │
 Node.js code ─► enigmabrowser (Node.js SDK, packages/javascript)
                     │  launcher (Playwright/Puppeteer) · proxy/bridge · installer · EnigmaProxy client
                     ▼
            shared data directory  ── config.json · enigmabrowser.db · browsers/ · profiles/ · runs/
                     │                (secrets: OS credential store)
                     ▼
            Browser runtime: Chrome for Testing today ─► EnigmaBrowser engine builds (engine/) later
```

## Components

| Component | Language | Responsibility |
| --- | --- | --- |
| `packages/python` | Python ≥ 3.10 | The reference implementation. Sync/async launch API on Playwright, the managed profile store (SQLite), saved proxies with credential-store secrets, the SOCKS5 auth bridge, runtime installer, diagnostics, EnigmaProxy provider, and the `enigmabrowser` CLI (including `rpc` for the desktop app). |
| `packages/javascript` | TypeScript (ESM + CJS) | Launch API for Playwright and Puppeteer, the same switches and preferences, the SOCKS5 bridge, installer (same layout and record format), EnigmaProxy gateway builder and API client. Managed profiles are created by the Python CLI or the desktop app and used from Node.js through their directories. |
| `apps/desktop` | React + Rust (Tauri 2) | Desktop Manager. All operations go through the CLI sidecar; the Rust core is a thin, validating launcher (see below). |
| `engine/` | Python (stdlib) + GN | Pipeline to build EnigmaBrowser from Chromium: pin, sync, apply customizations, configure, build, package, sign a manifest. |
| `spec/` | JSON / SQL | Data shared by both SDKs: EnigmaProxy gateway formats from the public docs, and the database schema. `scripts/sync_shared.py` copies them into the packages; CI checks the copies. |

## Launch pipeline

A launch, in either SDK:

1. **Resolve the runtime.** Explicit path → `ENIGMABROWSER_EXECUTABLE_PATH` → config → default installation →
   automatic install, if allowed.
2. **Resolve the profile.** Ephemeral (temporary directory), a directory you give, or a managed profile. A managed
   profile's stored settings are merged with explicit arguments; explicit arguments win.
3. **Resolve the proxy.** Parse and validate it. For authenticated SOCKS5, start the loopback bridge.
4. **Build switches.** Privacy and background-traffic switches, the WebRTC policy, DNS rules with a proxy, and user
   switches after validation (insecure ones are refused). See [browser flags](reference/browser-flags.md).
5. **Write preferences.** Persistent profiles get the privacy preferences in `Default/Preferences` (atomic merge).
6. **Launch with the sandbox forced on.** Write a run record (`runs/<id>.json`) with the owner PID and browser PID.
7. **Close.** Close the browser, stop the bridge, delete temporary profiles and remove the run record. If the owning
   process crashes, `enigmabrowser cleanup` finds the stale record and terminates the orphan.

## Desktop Manager

The Desktop Manager is a UI over the CLI. It does not reimplement profile or proxy logic, so the desktop app, the CLI
and the SDKs always agree ([ADR 0003](adr/0003-desktop-cli-sidecar.md)).

* The webview can invoke exactly two commands: `run_command(name, params)` and `spawn_command(name, params)`.
* `commands.json` (embedded at build time) maps each operation name to a CLI argv template and typed parameters.
  The Rust core validates parameters (types, enumerations, lengths, ranges, no leading `-`) and builds argv from the
  template. Secrets and text documents go to the CLI's stdin.
* Fast commands go to one persistent `enigmabrowser rpc` process, which speaks JSON lines. Slow ones (`doctor`,
  `proxy test`, `profiles stop`, `browsers update`) get their own process. Profile launches are long-running child
  processes; they are ready when they print `Browser running`.
* `shared/argv.mjs` implements the same contract in JavaScript for the development bridge (`npm run dev:web`), which
  runs the UI in a normal browser against the real CLI. A test parses every generated argv with the Python CLI's
  parser, so the contract cannot drift from the CLI.

## Proxy handling

| Proxy | Path |
| --- | --- |
| HTTP/HTTPS, with or without auth | Chromium → proxy. Credentials answered by Playwright (`407`) or `page.authenticate()` (Puppeteer). |
| SOCKS5 without auth | Chromium → proxy. |
| SOCKS5 with auth | Chromium → loopback bridge (no auth) → proxy (RFC 1929 auth). Hostnames stay unresolved. |

With any proxy, local DNS resolution is blocked and WebRTC is restricted to proxied UDP. See [proxies](guides/proxies.md).

## Diagnostics

Diagnostics run real browser sessions against loopback servers that the diagnostics package starts: a test site
(cookie, storage, permission and WebRTC probes) and a test proxy that records every request and answers
`*.enigma-probe.test` itself. External checks are opt-in. See [diagnostics](guides/diagnostics.md).

## Runtime and engine

The current runtime is Chrome for Testing, configured at launch ([ADR 0002](adr/0002-reference-runtime.md)). The
installer already supports a second source: EnigmaBrowser engine builds described by an Ed25519-signed manifest. The
engine pipeline that produces them is described in [Chromium build](engine/chromium-build.md); no engine build has been
produced yet.

## Decisions

| ADR | Decision |
| --- | --- |
| [0001](adr/0001-repository-layout.md) | Repository layout |
| [0002](adr/0002-reference-runtime.md) | Chrome for Testing as the reference runtime until engine builds ship |
| [0003](adr/0003-desktop-cli-sidecar.md) | Desktop Manager talks to the CLI through a fixed command contract |
| [0004](adr/0004-secrets.md) | Secrets live only in the OS credential store |
| [0005](adr/0005-enigmaproxy-documented-api.md) | EnigmaProxy integration uses documented endpoints only |

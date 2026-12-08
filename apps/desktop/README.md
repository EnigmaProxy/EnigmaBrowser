# EnigmaBrowser Manager (desktop)

Tauri 2 + React + TypeScript control center for EnigmaBrowser: profiles (folders, tags, search, filter, sort, import/export,
duplicate, launch/stop), live sessions with resource usage, proxies (any provider, OS-keychain passwords, real browser tests),
the EnigmaProxy Customer API (packages with status and end date, expired and used-up plans hidden; package details; proxy generation with searchable country, state and city pickers for Residential and Budget Residential packages; the fixed IPs of ISP packages over HTTP or SOCKS5; one browser profile per generated proxy in one step), diagnostics, automation snippets, activity log, browser runtime updates and settings.
Dark and light themes, in EnigmaProxy's brand colours.

## Architecture

```
React UI ──invoke(run_command | spawn_command)──▶ Rust core (src-tauri)
                                                   │  validates name + params against commands.json (embedded at build time)
                                                   ▼
                                     bundled `enigmabrowser` CLI (PyInstaller one-folder build)
                                       • `enigmabrowser rpc` — persistent JSON-lines sidecar for fast commands
                                       • one process per slow command (`mode: process`) and per launched profile
```

* **One contract** — [`commands.json`](commands.json) lists every operation the UI can request. Each maps typed,
  validated parameters (length, pattern, enum, integer range) to a fixed CLI argv. String parameters can never start
  with `-` (no option injection); secrets and documents travel on stdin, never in argv. There is no generic "run a
  command" path.
* **The CLI does the work** — profiles, proxies, the OS credential store, diagnostics and the EnigmaProxy API are all
  handled by the Python package (`packages/python`), the same code the SDK and CLI use and test.
* **Least privilege** — the main window's capability ([`capabilities/default.json`](src-tauri/capabilities/default.json))
  grants only the two app commands, a save dialog (profile export) and opening `https://enigmaproxy.net/*` and
  `https://github.com/*` links. A strict CSP blocks remote scripts and connections.
* **No telemetry** — the Manager makes no network requests of its own. Fonts are bundled, not fetched.
* **Single instance** — a second launch brings the running window to the front and exits
  (`tauri-plugin-single-instance`). Two Managers never share the WebView2 data folder or run two sidecars on one
  database.

## Design

The UI follows [enigmaproxy.net](https://enigmaproxy.net/?tracking=enigmabrowser):

* near-black surfaces (`#101010`) and EnigmaProxy green (`#71d543`) as the accent;
* Inter for text and Space Grotesk for headings, both bundled through `@fontsource-variable`;
* a light theme with a darker green, so text keeps its contrast on white.

All colours are CSS variables at the top of [`src/styles/app.css`](src/styles/app.css).

The logo and app icon are EnigmaProxy's server-stack mark. It was redrawn as vector shapes measured from the original
artwork, so it stays sharp at every icon size. [`scripts/make_icon.py`](scripts/make_icon.py) writes both
`public/logo.svg` and `src-tauri/app-icon.png` from the same shapes. Regenerate the platform icons with
`npx tauri icon src-tauri/app-icon.png`.

## Development

```powershell
npm install
npm run dev:web      # UI in a browser at http://127.0.0.1:5173 against the REAL CLI (dev bridge)
npm test             # commands.json contract tests (incl. parsing every argv with the Python CLI)
npm run build        # typecheck + production bundle
```

`dev:web` starts [`dev/bridge.mjs`](dev/bridge.mjs), a development-only stand-in for the Rust core that enforces the same
`commands.json` contract. It listens on 127.0.0.1 only; the Vite proxy adds a random per-run token server-side and the
bridge rejects requests whose `Origin` is not the dev server. Set `ENIGMABROWSER_CLI` to the CLI to use (for example
`packages/python/.venv/Scripts/enigmabrowser.exe`) and `ENIGMABROWSER_HOME` to a scratch data directory.

### Desktop build

Requires the Rust toolchain (stable ≥ 1.77) and the [Tauri prerequisites](https://tauri.app/start/prerequisites/).

```powershell
python scripts/build_sidecar.py --check   # PyInstaller build of the CLI into src-tauri/binaries/enigmabrowser-cli/
npm run tauri build
```

In debug builds (`npm run tauri dev`) `ENIGMABROWSER_CLI` may point at a development CLI; release builds only use the
bundled one.

## Verification status

| Part | Status |
| --- | --- |
| React UI | Typechecks and builds. Exercised in a browser against the real CLI: profile create/edit/launch/stop, proxy add/test/remove (keychain), diagnostics through a saved proxy (all local checks passed) and without a proxy (all 10 local checks, including `background_requests`: 8 pass, 2 skip as expected), all pages in dark and light themes. |
| UI unit tests | `npm test`: 30 tests. They include the paste-field parser, which is cross-checked against the Python SDK's `parse_proxy`, and a check that every React effect has a block body (an effect returning `scrollIntoView(...)`, which returns a Promise in current WebView2, crashed the Generate dialog). |
| `commands.json` contract | `npm test`: builder rules, and every command's argv is accepted by the Python CLI parser. The same test generates `test/contract-cases.json` (632 accepted and rejected cases; regenerate with `UPDATE_CONTRACT_CASES=1 npm test`), which the Rust core must reproduce exactly. |
| CLI sidecar | `scripts/build_sidecar.py --check` built and ran on Windows (version, rpc round-trip, browser launch, keyring). |
| Rust core (`src-tauri`) | Compiled with Rust 1.100.1 on Windows. `cargo test`: 4 passed, including the shared contract cases. `cargo clippy --all-targets -- -D warnings`: clean. |
| Native window (debug build) | Run on Windows 10 with WebView2 and checked over a loopback DevTools connection. The dashboard loaded through `run_command` → Rust validation → the `enigmabrowser rpc` sidecar. Unknown commands and invalid parameters were refused by the Rust core. A profile was created, launched (`spawn_command`, live in Sessions), stopped and deleted, and the local diagnostics ran (8 pass, 2 skip). The rpc sidecar exits with the app. |
| Native app with a real proxy | On 2026-12-05, an EnigmaProxy Budget Residential proxy was pasted in `host:port:user:pass` form. It filled the form, and the password went to the keychain. The proxy test passed 3/3 and the diagnostics through it gave 11 pass, 1 warn (no IPv6 on the test machine) and 1 skip (custom executable). A profile on the proxy was launched headless, shown in Sessions, stopped and deleted. Removing the proxy left no Credential Manager entry. |
| Native app with the Customer API | On 2026-12-05, with a test API key: the packages table loaded 11 packages, and details showed ISP (gateway, ports, assigned proxy) and residential (bandwidth meter) packages. Generate with "Save to Proxies" created 3 sticky US proxies with passwords in the keychain, and one passed the proxy test. Saving from a generated list (Save to Proxies under the result) was checked the same way: the 3 proxies appeared in the Proxies tab with the EnigmaProxy badge, and a second save with the same prefix was refused. All three were removed and the key was deleted afterwards. |
| Native app location pickers | On 2026-12-05, with the account owner's key: Budget Residential Germany/Berlin and Residential United States/New York/New York were picked (mouse and keyboard) and generated with matching usernames. A plain `residential` package showed why it cannot choose a location, package details showed each package's targeting, and the gateway builder offered pickers only for Residential and Budget Residential. Escape closes an open list without closing the dialog. |
| Single instance | A second launch exited in 0.13 s with code 0, started no second sidecar, and brought the running window to the front. |
| Installers / code signing | Not produced yet: `npm run tauri build` was not run, and there are no signing certificates. |

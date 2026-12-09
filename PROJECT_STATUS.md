# Project status

Last updated: 2026-12-09 · Version 0.1.2 (on PyPI and npm) · Verified on Windows 10 Pro 19045 (x64)

This file records what works, how it was verified, what has **not** been verified, and what blocks the rest. Every
"verified" entry was executed; nothing here is inferred from code review alone.

## Summary

| Area | State |
| --- | --- |
| Python SDK + CLI | **Working, tested against a real browser** (Windows). |
| Node.js SDK | **Working, tested against a real browser** (Windows); ESM + CJS builds, npm pack. |
| Diagnostics | **Working**: 10 local and 3 external checks, run in real browsers. |
| EnigmaProxy integration | **Gateway builder and Customer API verified against the live service** (2026-12-05, with a test API key) in the CLI, both SDKs and the native Desktop Manager. |
| Desktop Manager UI | **Working in a browser against the real CLI** (`npm run dev:web`). |
| Desktop Manager native shell (Rust/Tauri) | **Compiled, tested and run** (debug build, Windows), including a real-proxy flow and single-instance handling. No installers or signing yet. |
| CLI sidecar for the desktop app | **Built and checked** (PyInstaller, Windows). |
| Browser runtime | **Chrome for Testing 158**, configured at launch. **Not** a custom EnigmaBrowser engine. |
| Engine build pipeline | **Written and unit-tested; no Chromium build performed** (blockers below). |
| Docker images | **Written; the CI image build fails** (Python image; cause not found yet). Not built locally: no Docker on the build machine. |
| CI | **Passing on GitHub Actions** on Windows, Linux and macOS (Python 3.10 and 3.12, Node.js, desktop UI and Rust core). |
| Packages | **Published 2026-12-09:** `enigmabrowser` 0.1.2 on [PyPI](https://pypi.org/project/enigmabrowser/) and [npm](https://www.npmjs.com/package/enigmabrowser) (with provenance), and a [GitHub release](https://github.com/EnigmaProxy/EnigmaBrowser/releases/tag/v0.1.2) with signed checksums and SBOMs. Fresh installs from both registries were tested. |
| Docs, examples, benchmarks | Written; every example and the benchmark suite were run. |

## Test results

Runs on 2026-12-04/05, Windows 10, Python 3.10.6, Node 22.12, Rust 1.100.1, Chrome for Testing 158.0.8127.107.

| Suite | Command | Result |
| --- | --- | --- |
| Python SDK/CLI (with browser) | `cd packages/python && ENIGMABROWSER_TEST_EXECUTABLE=… .venv/Scripts/python -m pytest` | **164 passed, 1 skipped** (archive symlinks: POSIX-only), 1 deselected (network) |
| Python network test | `pytest -m network` | 1 passed |
| Python lint / types | `ruff check src tests` · `mypy src` | clean · clean (27 files) |
| Node.js SDK (with browser) | `cd packages/javascript && npm test` | **40 passed** |
| Node.js typecheck / build / pack | `npm run typecheck` · `npm run build` · `npm pack --dry-run` | clean · ok · 23 files, 138.2 kB |
| Desktop UI | `cd apps/desktop && npm test` · `npm run build` | **37 passed** · ok |
| Engine pipeline | `python -m pytest engine/build/tests` | **10 passed** |
| Release checksums | `python -m pytest tests` | **3 passed** |
| Shared specs / notices | `scripts/sync_shared.py --check` · `scripts/third_party_notices.py --check` | in sync · up to date |
| Dependency audit | `npm audit` (SDK, desktop) · `pip-audit` (runtime set, clean venv) | 0 vulnerabilities · no known vulnerabilities |
| Rust core | `cd apps/desktop/src-tauri && cargo test` · `cargo clippy --all-targets -- -D warnings` | **4 passed** (incl. 745 shared contract cases) · clean |

## Verified by hand

* **Examples:** all Python and Node.js examples run directly, and through a local authenticated HTTP and SOCKS5
  test proxy (see [examples/README.md](examples/README.md)). The EnigmaProxy examples were run only up to building
  the proxy at the time. Later, a real EnigmaProxy proxy was used (below).
* **EnigmaProxy Customer API, live** (2026-12-05). The test key was passed only through `ENIGMAPROXY_API_KEY` or stdin.
  For the native app it was stored in Windows Credential Manager and deleted afterwards. Printed output was redacted:
  * CLI and Python SDK: `packages` (11 packages across six products), `package` for an ISP package (dates, status,
    gateway host and ports, assigned proxy) and a residential package (bandwidth used and left), `generate` in all
    five line formats, SOCKS5 with a session time, and the 404 error;
  * `generate --save`: the saved proxy passed `proxy test` (reachability, WebRTC, public IP), exiting from a different
    IP than the machine's;
  * Node.js SDK: `packages()`, `package()`, `generate()` in two formats plus SOCKS5 sticky, and the 404 error;
  * native Desktop Manager: packages table, details for ISP and residential packages (bandwidth meter at 80 %), and
    Generate with save (3 sticky US proxies, passwords shown as `***`). One saved proxy passed the proxy test, then all
    three were removed. A SOCKS5 generate without saving was also checked.
* **EnigmaProxy location targeting, live** (2026-12-05, with the account owner's key from Windows Credential Manager):
  * lists: Residential 240 countries, US 51 states, 7,085 cities (228 in Alabama); Budget Residential 148 countries
    and no states; Premium, Enterprise and ISP products get a 404 from the endpoint; three-letter country codes make
    the server fail (now checked first);
  * routing, checked with ipinfo.io: Residential US/New York → New York City, California/Los Angeles → Los Angeles,
    DE/Bavaria → Kempten (Bavaria); Budget Residential US/alexandercity → Alexander City (AL), US/houston → Houston;
    Budget city targeting is best effort (GB/london → Bristol);
  * packages whose product is plain `residential` or `premium_residential` ignore country, state and city, so
    targeting them is refused; Budget Residential rejected `state` targeting (it inserted `_state-…`) and is refused;
  * CLI: names resolved to codes (`"united states"` / `"new york"` → `US` / `new+york`), typo suggestions, and the
    API's username `-country-US-region-new+york-city-new+york`;
  * native Desktop Manager: Generate dialog pickers for Budget Residential (Germany/Berlin → `_country-de_city-berlin`)
    and Residential (United States/New York/New York with the keyboard), the note for other products, the targeting
    row in package details, and the gateway builder pickers. No page errors.
* **Browsers installed on the PC** (2026-12-06): profiles can run in Google Chrome, Microsoft Edge, Brave,
  Chromium or Vivaldi already installed on the computer instead of Chrome for Testing. `browsers system` lists
  them (usual install folders, plus the Windows App Paths registry keys); `browsers use --system ID` picks one;
  the Desktop Manager's Browser & updates page has **Installed on this PC** with **Use this browser**. Every
  profile keeps its own data folder, so the everyday browser profile is never opened. Checked on this PC with
  Edge 158.0.4370.61 and Brave 158.1.100.62: the real-browser suite passes except the three idle-traffic checks
  (Edge: SmartScreen, edge.microsoft.com, Bing; Brave: usage-ping.brave.com, seen at the proxy). Fixed on the
  way: Edge restarts itself once at startup, which made interactive windows fail with "exited at once"; it now
  gets `--edge-skip-compat-layer-relaunch`, and a browser restarted after an early exit is stopped. Google Chrome
  is not installed here and was not tested; macOS and Linux detection is not tested.
* **A browser per profile** (2026-12-06): a profile's `browser` setting (`--browser ID`; the profile editor's
  Browser tab) runs it in Chrome for Testing or a given installed browser whatever the default is; the Profiles
  list shows it. A browser that is not installed stops the launch with an error. Checked live: with Brave as the
  default, a profile set to Edge opened in msedge.exe and one without the setting in brave.exe. A site's HttpOnly
  cookie set in Chrome for Testing 158 was still sent after the profile moved to Edge 158, Brave 158 and back
  (local test site). Fixed on the way: Brave asks "close N tabs?" when a window with several tabs closes, so
  stopping such a window from the app was forced after 10 s; profile windows now start with Brave's
  `brave.enable_window_closing_confirm` off unless the profile already set it, and close in under a second.
* **Profiles from a package in one step** (2026-12-06): in the Desktop Manager, a package's Generate (or ISP
  Proxies) result has "Create a browser profile for each proxy": it saves the proxies and creates one profile
  per proxy with the same name, in a folder (`EnigmaProxy <package>` by default), with location matching on by
  default. It is on by default for sticky and ISP proxies and off for rotating ones, which get a warning. CLI:
  `--profiles [--folder F] [--match-proxy-location]` on `proxy import`, `enigmaproxy generate --save` and
  `enigmaproxy proxies --save`; all-or-nothing (names checked first, rollback on failure).
* **Language and time zone matched to the proxy, live** (2026-12-06): profiles can turn on `match_proxy_location`
  (CLI `--match-proxy-location on`, the profile editor's Network tab). Before each launch, one HTTPS request
  through the proxy to `geo_endpoint` (freeipapi.com's free API by default: no key, commercial use allowed on
  its free tier) returns the exit IP's country, coordinates and languages. The locale is `<language>-<country>`;
  the time zone comes from the coordinates through tzfpy (offline map, ODbL data credited in
  THIRD_PARTY_NOTICES), because the service lists every zone of the country. Only empty settings are filled, and
  a failed lookup stops the launch. `proxy locate` previews it. Live through Budget Residential: Germany (Lower
  Saxony) gave `de-DE` / `Europe/Berlin`, east Texas `en-US` / `America/Chicago`; the ISP package (Atlanta)
  `en-US` / `America/New_York`. On Windows the time zone still applies only to headless/automation sessions.
  The Node.js SDK does not have this yet.
* **EnigmaProxy page uses the API only** (2026-12-06): the Desktop Manager's gateway proxy builder (username and password
  typed by hand) was removed; proxies come only from the account's packages through the Customer API. The desktop IPC
  commands `enigmaproxy.build` and `enigmaproxy.products` went with it. The CLI's `proxy build` and the SDKs' gateway
  builder are unchanged.
* **Interactive windows as a plain browser, live** (2026-12-06): Cloudflare Turnstile on `enigmaproxy.net/login`
  gave no token when the window was driven by Playwright (`navigator.webdriver` true, fixed 1280x720 screen) and
  passed in a plain browser process: without a proxy, through an EnigmaProxy Budget Residential gateway and through an
  ISP IP (both authenticated HTTP proxies via the bridge; plain-HTTP pages went through `CONNECT` to port 80 and
  showed the proxy's exit IP). Launched from the native Desktop Manager (Automation page, CDP port), the window had no
  `--enable-automation`, passed Turnstile, and Stop closed it. With a recording proxy, an idle window contacted only
  the page's host once `--disable-field-trial-config` and `SkipListAccountsWithoutGaiaCookies` were added. On
  Windows, `TZ` is ignored, so a profile time zone is reported as not applied.
* **EnigmaProxy ISP packages and package status, live** (2026-12-06, the account owner's key from Windows Credential
  Manager; passwords given to curl only on stdin):
  * an active ISP package lists its static IP in `proxyList` on the HTTP port (61234) with `connection.port_socks`
    62234; the IP answered on both ports and the exit IP was the proxy IP itself. `connection.hostname` is not used;
  * `POST /api/customer/proxy` answered ISP packages, expired ones included, with `resi.enigmaproxy.net:12321/32325`
    lines that are not the package's IPs; `generate` now refuses ISP packages and `enigmaproxy proxies` returns the IPs;
  * `packages --details` on 10 packages (about 2 s): 5 active, 2 ISP packages expired (empty `proxyList`, no dates),
    3 used up (`remainingBandwidth` 0); `packages --active` hid those 5.
* **Real EnigmaProxy proxy** (Budget Residential, `bresi.enigmaproxy.net:1337`, 2026-12-05). The password was supplied
  only through environment variables and stdin, and was never written to a file:
  * Python SDK: colon form (HTTP), SOCKS5 through the local bridge, and a persistent context with locale and time zone.
    All exits were in the US. The machine's own IP never appeared, and WebRTC exposed only an mDNS `.local` name;
  * Node.js SDK: Playwright (colon form, SOCKS5 bridge) and Puppeteer, all with US exits;
  * gateway builder: rotating (4 IPs in 4 requests), `session="auto"` (1 IP across new contexts), `country="de"`
    (German exits);
  * `enigmabrowser doctor --saved-proxy … --external`: all checks pass, except the IPv6 warning (no IPv6 on this
    machine) and the custom-executable skip;
  * native Desktop Manager: paste-to-fill, keychain save, proxy test, diagnostics, and a profile launched on the proxy;
  * cleanup: no EnigmaBrowser entries left in Windows Credential Manager.

  The real proxy exposed two bugs, both fixed with regression tests:
  * `proxy add --password-stdin` without `--ask-password` silently saved no password;
  * the WebRTC diagnostic loaded its probe page over loopback, which a remote proxy cannot reach.
* **Desktop Manager in the browser** (`dev:web` against the real CLI):
  * profile create, edit, launch (real session, 8 processes, ~380 MB RSS) and graceful stop;
  * proxy add (password in Windows Credential Manager), test and delete;
  * diagnostics through a saved proxy, and without a proxy (all 10 local checks: 8 pass, 2 expected skips);
  * every page in dark and light themes.
* **Native Desktop Manager** (debug build, WebView2; checked over a loopback DevTools connection):
  * the dashboard loads through `run_command`, then Rust validation, then the `enigmabrowser rpc` sidecar;
  * the Rust core refuses unknown commands and invalid parameters (`--help` as a name);
  * a profile was created, launched (`spawn_command`; live in Sessions, 8 processes, ~376 MB RSS), stopped and deleted;
  * local diagnostics ran (8 pass, 2 expected skips);
  * the sidecar exits with the app, and no processes were left behind;
  * a second launch exits in 0.13 s and brings the running window to the front (single instance);
  * EnigmaProxy brand theme (dark and light) and logo, checked from screenshots.
* **CLI sidecar:** `build_sidecar.py --check` (version, rpc round trip), plus `doctor` checks run with the frozen
  executable.
* **Background traffic:** measured with a recording proxy. The Puppeteer path contacted `update.googleapis.com`,
  `clients2.google.com` and `www.google.com` on its own. That was fixed (see [browser flags](docs/reference/browser-flags.md)),
  and regression tests now cover both SDKs and both drivers.
* **Engine:** `eb_engine.py upstream --check` against chromiumdash (exit 0 at pin time) and `check-env` (blockers
  listed below).

## Benchmarks

See [benchmarks/README.md](benchmarks/README.md) for the method and the full table; the raw data is committed. The
numbers below are medians from one Windows machine. `launch()` takes 553 ms to the first page, against 531 ms for plain
Playwright with the same executable. The proxy path, including the SOCKS5 bridge, adds no measurable client-side
latency. One page uses about 99 MiB of private memory. The benchmark found a 127 ms launch overhead (process
discovery), which was then reduced to about 20–40 ms.

## Not verified / not done

| Item | Why | What it takes |
| --- | --- | --- |
| Desktop installers (MSI/NSIS, DMG, AppImage/deb) and code signing | `npm run tauri build` not run yet; no code-signing certificates | `npm run tauri build` per platform; Authenticode certificate, Apple Developer ID |
| Docker images built and smoke-tested | Docker not installed | `docker build` both images; `docker run … doctor` with the seccomp profile |
| Linux and macOS by hand | Automated suites pass there in CI; the Desktop Manager was only run on Windows | Run the Manager and a real-proxy flow on each |
| EnigmaBrowser engine build | Blockers below | Install depot_tools and the Windows SDK debugger tools, then run the pipeline (multi-hour build, ~100 GB) |

## Blockers (exact)

1. **No Docker:** `docker` is not installed.
2. **Engine `check-env` on this machine:**
   * `gclient`, `gn`, `autoninja` and `fetch` are not on PATH (depot_tools is not installed);
   * `C:\Program Files (x86)\Windows Kits\10\Debuggers` is missing;
   * `DEPOT_TOOLS_WIN_TOOLCHAIN` is not set to `0`;
   * there is no checkout.

   Disk (186 GB free), RAM and Visual Studio 2022 17.8 are sufficient.
3. **Windows side-by-side error on this machine:** executables in newly created folders under `%LOCALAPPDATA%` fail to
   start with "side-by-side configuration is incorrect". The cause was not determined; it is machine-specific
   (see [troubleshooting](docs/guides/troubleshooting.md)). Development and tests use `ENIGMABROWSER_HOME=<repo>/.devhome`.
4. **EnigmaProxy:** only three Customer API endpoints are documented publicly. The location lists
   (`/api/customer/{product}/countries|states|cities`) come from the dashboard's endpoint reference and were verified
   live; they exist only for Residential and Budget Residential. ISP packages are used through the IPs in their
   package details, because the generate endpoint returns gateway lines that are not theirs; package status (expired,
   used up) is derived from the details fields as observed live on 2026-12-06. Balance and orders are not documented, so they are
   not implemented (`ProviderNotSupportedError`). Response bodies are not documented either; the typed
   models follow the live responses of 2026-12-05 and need updating if EnigmaProxy changes them.

## Known limitations

* The runtime is Chrome for Testing, not a custom engine. Privacy settings are applied at launch, and nothing is
  compiled in.
* An installed browser (Edge, Brave, Chrome, ...) makes background requests to its vendor that Chrome for Testing
  does not; `doctor`'s background-requests check fails with it, by design. Its integrity is not checked
  (`doctor` skips the installation check). Moving a profile between browsers of the same Chromium version kept
  its cookies in the test above; moving it to an older version was not tested and may make the browser refuse
  or reset parts of the profile.
* Chrome for Testing publishes no checksums. Its download is trust-on-first-use over HTTPS, and the recorded hash is
  re-checked by `doctor`. Only EnigmaBrowser engine manifests carry signed hashes.
* Inherited Playwright defaults: HTTPS upgrades are off, third-party storage partitioning is off, and pop-up
  blocking is off. EnigmaBrowser does not override library defaults yet (`ignore_default_args`). This is documented in
  [browser flags](docs/reference/browser-flags.md#added-by-the-automation-libraries).
* `--disable-component-update` also stops runtime updates of CRLSets. Keep the runtime current with
  `enigmabrowser update`.
* Ephemeral `launch()` sessions do not get the persistent-profile preferences, such as third-party cookie blocking.
  Their data is discarded on close.
* The authenticated SOCKS5 bridge on loopback is usable by other local processes while it runs
  ([security](docs/security.md#local-proxy-bridge)).
* `diagnostics.background_requests` covers a 5-second idle window after one page load.
* Engine branding covers product names only; icons are not replaced.
* Residential sticky sessions keep their IP only while the exit node stays online; one test session changed IP on its
  third request. Only Budget Residential was tested live; the other gateway products were not.
* The Desktop Manager sidecar is about 150 MB (PyInstaller one-folder with Playwright's driver).
* The dev virtual environment has `filelock` 4.1.0, which has a published advisory; the fix (4.2.1) was not yet on the
  index when checked. It is a development-only transitive dependency and is not part of the runtime set that CI
  audits.

## Decisions for the owner

* **License:** Apache-2.0 was chosen as a permissive default compatible with Chromium's BSD license. Please confirm.
* **Security contact:** SECURITY.md uses GitHub private vulnerability reporting. It must be enabled on the repository
  once it exists.
* **Repository:** github.com/EnigmaProxy/EnigmaBrowser, set in `pyproject.toml`, `package.json` and the README.
* **Release signing key:** generate with `python scripts/release/checksums.py keygen`, store the private key as the
  `EB_RELEASE_SIGNING_KEY` secret, and publish the public key ([docs/releasing.md](docs/releasing.md)).
* **Publishing:** 0.1.2 is published to PyPI, npm and GitHub Releases (2026-12-09). The PyPI files match the
  release's signed checksums, and fresh installs from both registries were tested (Python 3.10, Node.js ESM and
  CommonJS, both CLIs). How it got there: the release workflow ran for v0.1.0 on 2026-12-09. It published 0.1.0 to PyPI, but the npm step
  failed: `npm publish dist/…tgz` reads the path as a GitHub `owner/repo` and tries `git clone`. Version 0.1.1 fixes
  this with `./dist/…`, checked locally with `npm publish --dry-run`. The v0.1.1 run published 0.1.1 to PyPI; npm
  then refused the token with `EOTP` (the token did not bypass 2FA). 0.1.2 makes every publishing step skip what is
  already published, so a run that stops part-way can be finished with **Re-run failed jobs**.

## Security requirements checklist

| Requirement | Implementation |
| --- | --- |
| No hardcoded credentials / exposed keys | None in the repository. Secrets come only from the credential store, stdin or env (`ENIGMAPROXY_API_KEY`). |
| No plaintext credential storage | OS credential store only; no fallback ([ADR 0004](docs/adr/0004-secrets.md)). |
| No telemetry / hidden requests | Every destination is listed in [docs/security.md](docs/security.md#network-activity). Browser background traffic is disabled and verified by a diagnostic and tests. |
| Sandbox / certificate validation preserved | Sandbox forced on; insecure switches refused without an opt-in. |
| Secure IPC | Two Tauri commands with a typed, validated contract; no shell; secrets on stdin. |
| Input validation | Names, proxies, locales, time zones, viewports, permissions, URLs and config keys are validated; SQL uses bound parameters. |
| Integrity / signed releases / SBOM | Ed25519-signed engine manifests; signed `SHA256SUMS`; CycloneDX SBOMs and provenance in `release.yml` (not yet executed). |
| Dependency scanning | `security.yml`: pip-audit, npm audit, cargo audit, dependency review, CodeQL; Dependabot. |
| Disclosure policy | [SECURITY.md](SECURITY.md). |
| No anti-challenge / impersonation features | None implemented; excluded by policy. |

## Next steps

1. Build the desktop installers (`npm run tauri build`).
2. Fix the Docker image build in CI, then smoke-test both images.
3. Optionally switch npm publishing to trusted publishing and delete the `NPM_TOKEN` secret.
4. Install depot_tools and run the engine pipeline for one platform.
5. Consider overriding the inherited automation-library defaults that reduce privacy (HTTPS upgrades, storage
   partitioning).

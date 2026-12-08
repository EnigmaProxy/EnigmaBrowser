# Building the EnigmaBrowser engine

> **Status: pipeline written and unit-tested, no engine built yet.** The runtime that ships today is Chrome for
> Testing, configured at launch ([ADR 0002](../adr/0002-reference-runtime.md)). This page describes how EnigmaBrowser
> engine builds are produced from Chromium source. The blockers on the machine where the pipeline was written are
> listed under [status](#status).

EnigmaBrowser engine builds are open-source Chromium, built with official-build settings plus a small, documented set
of customizations ([customizations](customizations.md)). The sandbox, site isolation and certificate verification are
not modified.

## Prerequisites

| | Windows | Linux | macOS |
| --- | --- | --- | --- |
| Toolchain | Visual Studio 2022 with *Desktop development with C++*, Windows 11 SDK incl. *Debugging Tools for Windows*, `DEPOT_TOOLS_WIN_TOOLCHAIN=0` | Ubuntu LTS / Debian; `build/install-build-deps.sh` from the checkout | Xcode (version required by the pinned Chromium) |
| depot_tools | on `PATH` (`git clone https://chromium.googlesource.com/chromium/tools/depot_tools.git`) | same | same |
| Disk | ≥ 120 GB free | ≥ 120 GB | ≥ 120 GB |
| RAM | ≥ 16 GB (32+ recommended) | same | same |

`python engine/build/eb_engine.py check-env` checks all of these and lists each blocker. It exits `1` if there is any.

## Pipeline

All steps use `engine/build/eb_engine.py`. It uses only the Python standard library, plus `cryptography` for signing.
The checkout goes to `engine/chromium/` (git-ignored) unless `--checkout` or `EB_CHROMIUM_CHECKOUT` says otherwise.

```bash
python engine/build/eb_engine.py check-env                 # prerequisites
python engine/build/eb_engine.py upstream --check          # latest stable per platform vs. the pin (exit 3 if behind)
python engine/build/eb_engine.py pin 159.0.8154.59         # optional: move the pin (engine/configs/upstream.json)
python engine/build/eb_engine.py sync                      # fetch + check out the pinned tag, gclient sync, runhooks
python engine/build/eb_engine.py check-patches             # dry-run every customization (compatibility report)
python engine/build/eb_engine.py apply                     # apply customizations (idempotent)
python engine/build/eb_engine.py configure --config release [--target-os win|mac|linux] [--arch x64|arm64]
python engine/build/eb_engine.py build --config release    # autoninja chrome chromedriver
python engine/build/eb_engine.py package --config release --output dist/
python engine/build/eb_engine.py manifest --version 0.1.0 --artifact win64=dist/x.zip=https://…/x.zip=enigmabrowser/chrome.exe --output dist/manifest.json
```

| Step | Details |
| --- | --- |
| `sync` | `fetch --nohooks --no-history chromium` on first use, then a shallow fetch of the pinned tag, `gclient sync -D --force --reset`, `gclient runhooks`. |
| `check-patches` / `apply` | Applies the series in [`engine/patches/series.json`](../../engine/patches/series.json). Each entry reports `changed`, `already-applied` or `incompatible` (with the reason). Any `incompatible` entry gives exit code 1. `apply` writes a marker with the Chromium version and the report. |
| `configure` | Merges `configs/gn/common.gn` + `<os>.gn` (+ `debug.gn` for `--config debug`) and `target_cpu`, writes `out/EnigmaBrowser-<config>/args.gn`, runs `gn gen`. |
| `build` | `autoninja -C out/EnigmaBrowser-<config> chrome chromedriver`. |
| `package` | Zips exactly the files Chromium's own `chrome/tools/build/<os>/FILES.cfg` lists for the platform, plus `initial_preferences`, and prints the SHA-256. |
| `manifest` | Writes a release manifest (`schema`, `product`, `channel`, `version`, `chromium_version`, artifacts with URL, SHA-256, size, executable path). It is signed with the Ed25519 key in `EB_RELEASE_SIGNING_KEY` (never passed as an argument) as `<output>.sig`. Without the key it is written unsigned and the command says so; the installer refuses unsigned manifests. |

## GN arguments

[`engine/configs/gn/common.gn`](../../engine/configs/gn/common.gn), with the rationale for each value:

| Argument | Value | Why |
| --- | --- | --- |
| `is_official_build`, `is_debug=false`, `is_component_build=false` | release settings | Same optimisation and hardening as official Chromium releases. |
| `symbol_level=1` | | Enough for crash stacks, keeps the build small. |
| `is_chrome_branded` | `false` | Google Chrome branding is never used. Product names come from the branding customization. |
| `google_api_key`, `google_default_client_id/secret` | `""` | No Google API keys are compiled in. Features that need them (Sync, Google-backed Safe Browsing lookups, …) are unavailable rather than calling Google with someone else's key. |
| `use_official_google_api_keys` | `false` | Same. |
| `proprietary_codecs`, `ffmpeg_branding="Chromium"` | off | Proprietary codecs need separate licensing. |
| `enable_reporting` | `false` | Reporting API backends disabled at build level. |
| sandbox, site isolation, CFI, certificate verification | defaults | Never changed. |

`initial_preferences.json` sets first-run defaults that match the SDKs' launch-time preferences:

* third-party cookies blocked;
* Do Not Track on;
* WebRTC `default_public_interface_only`;
* no password saving;
* no default-browser prompt, welcome page or imports.

## Signing and distribution

* **Manifest:** Ed25519-signed (above). SDK users enable it with `release_source enigmabrowser`, `manifest_url` and
  `manifest_public_key`. The installer rejects unsigned or mismatching artifacts ([security](../security.md#downloads-and-integrity)).
* **Platform code signing** (Authenticode, Apple notarization) happens after `package`. It needs signing identities,
  which the project does not have yet.

## Keeping up with upstream

`engine-upstream.yml` runs `upstream --check` daily and opens an issue when stable Chromium moves past the pin. The
update procedure is `pin <new>` → `sync` → `check-patches`. Fix or retire any `incompatible` customization, then
`apply` → `build`. Chromium security fixes arrive only through new upstream versions, so the pin should track stable
closely.

## Status

* **Unit-tested** (`python -m pytest engine/build/tests`, 10 tests):
  * series consistency;
  * transforms (applied idempotently, failing on upstream format changes);
  * GN merge and rendering;
  * FILES.cfg selection and packaging;
  * manifest signing round trip;
  * version ordering;
  * upstream drift detection.
* **Live-checked:** `upstream --check` against chromiumdash: exit 0 at pin time; the pin is 159.0.8154.59.
* **Not run:** `sync`, `apply` on a real checkout, `configure`, `build`, `package` of a real build. On the development
  machine, `check-env` reported these blockers:
  * depot_tools not installed (`gclient`, `gn`, `autoninja`, `fetch` missing);
  * Windows SDK *Debugging Tools* missing;
  * `DEPOT_TOOLS_WIN_TOOLCHAIN` not set;
  * no checkout.

  Disk (186 GB free), RAM and Visual Studio 2022 were sufficient.

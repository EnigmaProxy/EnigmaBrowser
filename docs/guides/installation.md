# Installation

EnigmaBrowser has three parts you can install independently. They share one data directory, so profiles and saved
proxies created by one are visible to the others.

| You want | Install |
| --- | --- |
| Python automation, the `enigmabrowser` CLI | `pip install enigmabrowser` (Python ≥ 3.10) |
| Node.js automation | `npm install enigmabrowser` (Node ≥ 18) |
| A desktop app for profiles and sessions | The Desktop Manager, from this repository for now (see [Desktop Manager](#desktop-manager)) |

Both packages are on [PyPI](https://pypi.org/project/enigmabrowser/) and [npm](https://www.npmjs.com/package/enigmabrowser).
Each release is also on [GitHub Releases](https://github.com/EnigmaProxy/EnigmaBrowser/releases) with signed SHA-256
checksums (`SHA256SUMS`, `SHA256SUMS.sig`) and CycloneDX SBOMs.

> To run unreleased changes, install from a checkout instead: `pip install ./packages/python` and
> `npm install ./packages/javascript` (after `npm ci && npm run build` in that folder).

## Browser runtime

The SDKs need a browser runtime. Today that is the official **Chrome for Testing** build for your platform,
downloaded from Google's Chrome for Testing distribution and configured by EnigmaBrowser at launch. It is not a custom
EnigmaBrowser engine build yet; see [docs/engine/chromium-build.md](../engine/chromium-build.md).

```bash
enigmabrowser install                 # latest Stable
enigmabrowser install --channel Beta
enigmabrowser install --version 158.0.8127.107
enigmabrowser browsers list           # installed versions; * marks the default
enigmabrowser update --prune          # install the newest Stable, make it default, remove the others
```

What `install` does:

1. Downloads the version index over HTTPS from `googlechromelabs.github.io`.
2. Downloads the archive over HTTPS and streams it through SHA-256.
3. Extracts it with path-traversal and symlink checks into `<home>/browsers/<key>/`.
4. Records the archive and executable hashes in `install.json`. Chrome for Testing publishes no checksums, so this is
   trust on first use over HTTPS. `enigmabrowser doctor` re-checks the executable hash later.

When `release_source` is `enigmabrowser` (for future EnigmaBrowser engine builds), the installer also requires an
Ed25519-signed manifest, verifies it against `manifest_public_key`, and rejects any archive whose SHA-256 differs
from the manifest.

If a launch finds no runtime and `auto_install` is `true` (the default), the SDK installs one first. Set
`enigmabrowser config set auto_install false` to forbid implicit downloads.

### Using your own executable

Set `ENIGMABROWSER_EXECUTABLE_PATH`, the `executable_path` config key, or the `executable_path=` argument to use a
Chromium-based executable you already have. EnigmaBrowser's privacy switches still apply, but the integrity check only
covers runtimes it installed itself.

## Data directory

| OS | Default location |
| --- | --- |
| Windows | `%LOCALAPPDATA%\EnigmaBrowser` |
| macOS | `~/Library/Application Support/EnigmaBrowser` |
| Linux | `$XDG_DATA_HOME/enigmabrowser` (default `~/.local/share/enigmabrowser`) |

Override it with `ENIGMABROWSER_HOME`. The layout is described in [runtime layout](../reference/runtime-layout.md).

Secrets (proxy passwords, API keys) are not stored in this directory. They go to the OS credential store; see
[docs/security.md](../security.md#secrets).

## Linux system libraries

Chromium needs some shared libraries that minimal images lack. Install them with Playwright's helper, which uses your
package manager:

```bash
python -m playwright install-deps chromium      # or: npx playwright-core install-deps chromium
```

On Ubuntu 23.10 and later, AppArmor blocks the unprivileged user namespaces that Chromium's sandbox uses. See
[troubleshooting](troubleshooting.md#linux-no-usable-sandbox).

## Desktop Manager

The Desktop Manager (`apps/desktop`) is a Tauri application. It bundles the CLI as a sidecar, so it needs no separate
Python installation. Installers are produced by the `desktop.yml` workflow. No installer has been built or signed
yet; see [PROJECT_STATUS.md](../../PROJECT_STATUS.md). To run it from source:

```bash
cd apps/desktop
npm ci
npm run dev:web        # UI in your browser, backed by the real CLI (no Rust needed)
npm run tauri dev      # native window (needs Rust ≥ 1.77 and the Tauri prerequisites)
```

## Verify the installation

```bash
enigmabrowser version
enigmabrowser doctor            # local checks only: no third-party endpoints are contacted
```

`doctor` exits with `0` when every check passes and `10` when any check fails. The checks are described in
[diagnostics](diagnostics.md).

## Uninstall

```bash
enigmabrowser browsers uninstall <version>   # remove one runtime
pip uninstall enigmabrowser
```

Then delete the data directory. To remove stored secrets as well, run `enigmabrowser proxy remove <name>` for each saved
proxy and `enigmabrowser config delete-secret provider:enigmaproxy:api_key` *before* deleting the directory. You can
also remove the `enigmabrowser` entries from your OS credential manager by hand.

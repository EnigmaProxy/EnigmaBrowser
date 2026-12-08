# Contributing to EnigmaBrowser

Thanks for helping. This guide covers the development setup, the checks a change must pass, and the project rules.

## Ground rules

1. **Keep Chromium's security controls on.** Do not disable the sandbox, site isolation or certificate validation,
   and do not add switches that do so by default.
2. **No anti-security-challenge or impersonation features.** Changes meant to defeat CAPTCHAs or bot detection, or to
   impersonate trusted devices, will not be merged. See [SECURITY.md](SECURITY.md#out-of-scope-by-design).
3. **No invented APIs.** EnigmaProxy integration uses only documented endpoints (listed in
   [`spec/enigmaproxy/gateways.json`](spec/enigmaproxy/gateways.json)). Anything undocumented raises
   `ProviderNotSupportedError` rather than guessing.
4. **No fabricated results.** Diagnostics and benchmarks report what was measured, or say that something could not be
   measured.
5. **Secrets stay in the OS credential store**, never in files, logs, argv or test fixtures.
6. **No new network destinations without documentation.** Any new outbound request must be listed in
   [docs/security.md](docs/security.md#network-activity) and must only happen on explicit user action.

## Repository layout

See [docs/architecture.md](docs/architecture.md). Shared data lives in [`spec/`](spec) and is copied into the packages
by `python scripts/sync_shared.py`; CI fails if the copies drift (`--check`).

## Setup

```bash
# Python SDK / CLI (Python ≥ 3.10)
cd packages/python
python -m venv .venv
.venv/Scripts/pip install -e ".[dev]"            # .venv/bin/pip on macOS/Linux
.venv/Scripts/enigmabrowser install               # browser runtime for the browser tests

# Node.js SDK (Node ≥ 18)
cd packages/javascript && npm ci

# Desktop Manager (Node ≥ 20; Rust ≥ 1.77 for the native build)
cd apps/desktop && npm ci
```

Tip: set `ENIGMABROWSER_HOME` to a scratch directory (for example `<repo>/.devhome`, which is git-ignored) so development
never touches your real profiles.

## Checks

| Area | Command |
| --- | --- |
| Python tests | `cd packages/python && .venv/Scripts/python -m pytest` (browser tests need an installed runtime or `ENIGMABROWSER_TEST_EXECUTABLE`) |
| Python lint/types | `ruff check src tests` and `mypy src` |
| Node SDK | `cd packages/javascript && npm run typecheck && npm test && npm run build` |
| Desktop UI | `cd apps/desktop && npm run build && npm test` |
| Desktop core | `cd apps/desktop/src-tauri && cargo test && cargo clippy --all-targets -- -D warnings` |
| Command contract | After changing `apps/desktop/commands.json` or `shared/argv.mjs`: `cd apps/desktop && UPDATE_CONTRACT_CASES=1 npm test`, then `cargo test` (both builders must agree on every case) |
| Engine pipeline | `python -m pytest engine/build/tests` |
| Shared specs | `python scripts/sync_shared.py --check` |
| Notices | `python scripts/third_party_notices.py --check` (after dependency changes) |

Tests that need the public internet are marked `network` (Python) and are deselected by default.

Publishing to PyPI and npm is described in [docs/releasing.md](docs/releasing.md).

## Pull requests

* Keep changes focused, and include tests for behaviour changes.
* Update the docs and [PROJECT_STATUS.md](PROJECT_STATUS.md) when you change what works or what is verified.
* When `commands.json` changes, update both `shared/argv.mjs` (with tests) and `src-tauri/src/commands.rs`.
* Engine patches go in [`engine/patches/`](engine/patches) and are registered in `series.json`; see
  [docs/engine/customizations.md](docs/engine/customizations.md).

By contributing, you agree that your contributions are licensed under the Apache License 2.0.

# ADR 0001 — Repository layout

Status: accepted · 2026-12-04

## Context

The project brief proposed `engine/`, `packages/{python,javascript,cli}`, `apps/{desktop,website}`,
`integrations/enigmaproxy`, `diagnostics/`, `examples/`, `tests/`, `scripts/`, `docker/`, `docs/`. The brief allows
adjustments with a documented justification.

## Decision

| Proposed | Actual | Why |
| --- | --- | --- |
| `packages/cli` | CLI is `enigmabrowser` inside `packages/python` (`src/enigmabrowser/cli.py`) | The CLI drives profiles, proxies, diagnostics and the browser through the Python SDK. A separate package would either duplicate that code or be a thin wrapper with its own release cycle. One `pip install enigmabrowser` gives both. The Node SDK ships a small `enigmabrowser-js` CLI for browser installation only. |
| `diagnostics/` | `packages/python/src/enigmabrowser/diagnostics/` | Diagnostics launch the browser through the SDK and are exposed by `enigmabrowser doctor`, the Desktop Manager and `run_diagnostics()`. They are shipped code, not tooling. |
| `integrations/enigmaproxy` | `spec/enigmaproxy/gateways.json` (data) + `providers/` in each SDK (code) | The gateway formats and documented endpoints are data shared by both SDKs. A single spec file, copied into the packages by `scripts/sync_shared.py` and drift-checked in CI, keeps Python and TypeScript identical. |
| — | `spec/` | Canonical shared data: the gateway spec and the SQLite schema (`spec/store/schema.sql`). |
| `apps/website` | Not created | No website content or hosting was specified; the docs live in `docs/`. Adding a site later does not affect the other components. |
| `tests/` (root) | Tests live next to each component (`packages/*/tests`, `apps/desktop/test`, `engine/build/tests`) | Each component has its own toolchain and test runner. The root `tests/` folder is kept for cross-component tests. |

## Consequences

* `pip install enigmabrowser` provides the SDK and the full CLI.
* Spec changes must be followed by `python scripts/sync_shared.py`. CI enforces this.

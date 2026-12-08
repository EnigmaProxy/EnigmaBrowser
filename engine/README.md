# EnigmaBrowser engine

The pipeline that builds EnigmaBrowser from open-source Chromium.

> **No engine build exists yet.** The SDKs currently use Chrome for Testing as the runtime
> ([ADR 0002](../docs/adr/0002-reference-runtime.md)). This directory contains a tested pipeline, but no
> Chromium checkout has been built with it. See [PROJECT_STATUS.md](../PROJECT_STATUS.md).

| Path | Contents |
| --- | --- |
| [`build/eb_engine.py`](build/eb_engine.py) | Pipeline CLI: `check-env`, `upstream`, `pin`, `sync`, `check-patches`, `apply`, `configure`, `build`, `package`, `manifest` |
| [`build/tests/`](build/tests) | Unit tests (`python -m pytest engine/build/tests`) |
| [`configs/upstream.json`](configs/upstream.json) | Pinned Chromium version |
| [`configs/gn/`](configs/gn) | GN arguments: `common.gn`, per-OS files, `debug.gn` |
| [`configs/initial_preferences.json`](configs/initial_preferences.json) | First-run defaults shipped next to the executable |
| [`patches/series.json`](patches/series.json) | Ordered list of customizations ([docs](../docs/engine/customizations.md)) |
| `chromium/` | Default checkout location (git-ignored except its README) |

Start with [docs/engine/chromium-build.md](../docs/engine/chromium-build.md).

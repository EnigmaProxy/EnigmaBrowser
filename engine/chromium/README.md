# Chromium checkout

`python engine/build/eb_engine.py sync` places the Chromium checkout here: `.gclient`, and `src/` at the pinned tag.
Everything in this directory except this file is git-ignored. A full checkout needs roughly 100 GB.

Use `--checkout DIR` or `EB_CHROMIUM_CHECKOUT` to keep it elsewhere, for example on a larger disk.

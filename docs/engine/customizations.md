# Engine customizations

EnigmaBrowser keeps its changes to Chromium **minimal, declarative and checked against upstream**. Prefer, in order:

1. **launch-time configuration** (switches and preferences in the SDKs; see [browser flags](../reference/browser-flags.md));
2. **GN arguments** (`engine/configs/gn/`);
3. **initial preferences** (`engine/configs/initial_preferences.json`);
4. **transforms**: structured edits that check the upstream file format before changing anything;
5. **diff patches** (`git apply`), only when nothing above can do it.

Upstream source files are never edited by hand. Every change is an entry in
[`engine/patches/series.json`](../../engine/patches/series.json), applied in order by `eb_engine.py apply`, and
documented on this page.

## Current series

| Id | Kind | What it changes |
| --- | --- | --- |
| `branding/product-names` | transform | `chrome/app/theme/chromium/BRANDING`: product, company, installer and copyright names become *EnigmaBrowser* / *EnigmaProxy*. The macOS bundle id becomes `net.enigmaproxy.EnigmaBrowser`. Every key must already exist upstream, or the transform reports `incompatible` instead of guessing. |

That is the whole list. Icons and other visible branding assets are not replaced yet; an engine build would show
Chromium's open-source icons. This is tracked in [PROJECT_STATUS.md](../../PROJECT_STATUS.md).

## Transform operations

A transform file contains `operations`, each with a `path` relative to `src/`:

| `type` | Fields | Behaviour |
| --- | --- | --- |
| `set_key_values` | `values` | Sets `KEY=value` lines. Fails if a key is missing upstream. |
| `replace` | `replacements: [{old, new, count}]` | Exact string replacement. Fails unless `old` occurs exactly `count` times, so upstream drift is detected rather than silently mis-patched. |
| `write_file` | `content` | Writes a new file (for files EnigmaBrowser adds). |

Every operation is idempotent: running `apply` again reports `already-applied`.

## Diff patches

`{"id": "...", "kind": "diff", "file": "path/to/change.patch", "description": "..."}`. `apply` first checks whether the
patch is already applied (`git apply --check --reverse`). Then it checks that it applies cleanly; a patch that does
not apply is reported `incompatible` with git's message.

## What will not be customized

In line with [SECURITY.md](../../SECURITY.md#out-of-scope-by-design), the series will not contain changes that:

* weaken the sandbox, site isolation, certificate verification or other security controls;
* defeat third-party security challenges (CAPTCHAs, bot detection) or impersonate other devices or browsers;
* add telemetry or network requests that are not documented in [security](../security.md#network-activity).

## Adding a customization

1. Pick the least invasive mechanism from the list at the top.
2. Add the file under `engine/patches/<area>/` and an entry in `series.json` with a one-line description.
3. Add a row to the table above, explaining why it is needed.
4. Run `python -m pytest engine/build/tests` (it checks that every series entry exists and parses). Then run
   `eb_engine.py check-patches` against a real checkout of the pinned version.

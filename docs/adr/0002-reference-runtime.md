# ADR 0002 — Chrome for Testing as the reference runtime until engine builds ship

Status: accepted · 2026-12-04

## Context

A custom Chromium build needs depot_tools, about 100 GB of checkout, and hours of build time per platform, plus build
infrastructure and code-signing identities. None were available while the first version was built. The SDKs, CLI,
Desktop Manager and diagnostics still need a real Chromium to run against and be tested with.

## Decision

* The runtime is the official **Chrome for Testing** (CfT) build for the user's platform. It is downloaded from Google's
  public CfT endpoints and verified against the SHA-256 we compute and record. EnigmaBrowser's privacy configuration
  (WebRTC policy, DNS handling, privacy switches, preferences) is applied at launch, not compiled in.
* The installer already supports a second release source, `enigmabrowser`: a manifest signed with Ed25519, with
  per-artifact SHA-256. This is the delivery path for engine builds produced by `engine/build/eb_engine.py`.
* All documentation and the UI say plainly that the current runtime is CfT and not a custom engine.

## Migration path

1. Build the engine with `engine/build/eb_engine.py` (sync → apply → configure → build → package → manifest).
2. Publish the archives and the signed manifest. Set `release_source=enigmabrowser`, `manifest_url` and
   `manifest_public_key` as the default config in a release of the SDKs.
3. Existing installs keep working. `enigmabrowser update` installs the engine build next to CfT and makes it the
   default. Profiles are unaffected; the user data directory format is Chromium's.

## Consequences

* No compiled-in branding or patches yet. Launch-time configuration covers the privacy features.
* CfT is meant for testing and automation and does not auto-update. `enigmabrowser update` handles updates.

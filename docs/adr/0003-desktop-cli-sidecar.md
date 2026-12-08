# ADR 0003 — Desktop Manager talks to the CLI through a fixed command contract

Status: accepted · 2026-12-04

## Context

The Desktop Manager needs everything the SDK does: profiles, proxies, the credential store, diagnostics, the
EnigmaProxy API, and launching and stopping browsers. Reimplementing it in Rust would duplicate the tested Python code
and double the security surface. The webview must not get a generic way to run programs.

## Decision

* The app bundles the `enigmabrowser` CLI, built with PyInstaller as a one-folder build, as a resource.
* `apps/desktop/commands.json` is the complete list of operations the UI may request. Each names a fixed CLI argv
  template and typed parameters with length, pattern, enum and range rules. The Rust core embeds this file at
  compile time.
* The webview can call exactly two IPC commands, `run_command(name, params)` and `spawn_command(name, params)`, and
  only the main window is granted them.
* Fast commands go to one persistent `enigmabrowser rpc` process speaking JSON lines. Slow commands
  (`mode: process`) and profile launches get their own processes.
* String parameters cannot begin with `-`. Secrets and documents are passed on stdin.
* A development-only Node bridge (`dev/bridge.mjs`) implements the same contract so the UI can be built and verified
  in a normal browser against the real CLI.

## Consequences

* One implementation of every feature; the UI cannot do anything the CLI does not allow.
* The bundle includes a Python runtime and the Playwright driver (about 150 MB unpacked).
* The validation rules exist twice, in `shared/argv.mjs` and `src-tauri/src/commands.rs`. Tests on both sides cover
  the same cases. `npm test` also checks that every command's argv is accepted by the Python CLI parser.

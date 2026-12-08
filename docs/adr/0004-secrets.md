# ADR 0004 — Secrets live only in the OS credential store

Status: accepted · 2026-12-04

## Decision

* Proxy passwords and API keys are stored with `keyring` under the service name `EnigmaBrowser:<key>`. That is the
  Windows Credential Manager, the macOS Keychain, or the Secret Service on Linux.
* The SQLite database stores only `has_password` flags. Profile exports never contain secrets or browsing data.
* If the only available keyring backend is insecure (`fail`, `null` or plaintext), storing a secret raises
  `SecretStoreError`. There is no fallback file.
* `ENIGMAPROXY_API_KEY` may supply the EnigmaProxy key for CI and containers. Environment variables are never written
  anywhere.
* Secrets reach the CLI on stdin, never in argv, where other local users could read them from the process list.

## Consequences

Headless Linux servers need a Secret Service, for example `gnome-keyring-daemon` or KeePassXC, or must use
environment variables for the EnigmaProxy key and pass proxy credentials in code. The Docker guide documents this.

# Security policy

## Reporting a vulnerability

Please report vulnerabilities **privately** through GitHub's private vulnerability reporting: open the repository's
**Security** tab and choose **Report a vulnerability**. Do not open a public issue for security problems.

Include the affected component (Python SDK/CLI, Node.js SDK, Desktop Manager, engine pipeline), the version, steps to
reproduce, and the impact you observed. We aim to acknowledge reports within 3 business days and to agree on a
disclosure timeline with you, normally publishing a fix and advisory within 90 days. Reporters are credited unless they
prefer otherwise.

Vulnerabilities in Chromium itself should be reported to the Chromium project
(<https://www.chromium.org/Home/chromium-security/reporting-security-bugs/>). We track and ship upstream security
fixes through the engine pipeline.

## Supported versions

Only the latest minor release of each package receives security fixes during the 0.x series.

## Scope and design commitments

These are the security properties EnigmaBrowser is designed to keep. A deviation from any of them is a vulnerability.

* **Chromium security controls stay on.** The renderer sandbox is always enabled. The SDKs refuse switches that weaken
  security (`--no-sandbox`, `--disable-web-security`, `--ignore-certificate-errors`, `--disable-site-isolation-trials`,
  and others listed in `flags.py` / `flags.ts`) unless the caller passes an explicit `allow_insecure_args` opt-in.
  Engine patches do not modify the sandbox, site isolation or certificate verification.
* **No plaintext secrets.** Proxy passwords and API keys are stored only in the OS credential store (Windows
  Credential Manager, macOS Keychain, Secret Service). If no secure backend is available, the operation fails; there
  is no plaintext fallback. Profile exports never contain passwords or browsing data.
* **No telemetry and no hidden network requests.** [docs/security.md](docs/security.md#network-activity) lists every
  outbound request and what triggers it.
* **Verified downloads.** HTTPS is required (loopback HTTP is allowed only for tests). Archives are extracted with
  path-traversal and symlink protection. EnigmaBrowser engine releases are described by a manifest signed with
  Ed25519 and verified against a pinned public key, and each archive must match the SHA-256 in that manifest before
  extraction. Chrome for Testing (the current runtime) publishes no checksums: its archive and executable hashes are
  recorded at install time (trust on first use over HTTPS) and the executable hash is re-checked by
  `enigmabrowser doctor`.
* **Constrained desktop IPC.** The Desktop Manager webview can call exactly two commands. They accept only operation
  names and typed, validated parameters from the embedded `commands.json` contract, and never a shell command or a
  free-form argv. Secrets travel on stdin, never in process arguments.
* **Loopback-only helpers.** The SOCKS5 authentication bridge, diagnostics test servers and the development bridge bind
  to 127.0.0.1 only.
* **Input validation.** Profile names, proxy URLs, locales, time zones, viewports, permissions, URLs and configuration
  keys are validated before use. SQL uses bound parameters with whitelisted identifiers.

## Out of scope by design

EnigmaBrowser does not include, and will not accept, functionality designed to defeat third-party security challenges
(CAPTCHAs, bot-detection systems), to impersonate trusted devices, or to facilitate unauthorized access to systems or
accounts. Reports asking for such functionality are closed.

## Supply chain

* Dependencies are pinned through lockfiles (`package-lock.json`) and minimum versions (`pyproject.toml`). CI runs
  `pip-audit`, `npm audit` and `cargo audit` (see `.github/workflows/security.yml`).
* Each release publishes a CycloneDX SBOM for the Python package and the Node.js package. Desktop Manager bundles
  are built for every release tag but not published yet.
* Release artifacts are listed in a signed manifest with SHA-256 hashes. Python and npm packages are published with
  provenance (Trusted Publishing / `npm publish --provenance`).

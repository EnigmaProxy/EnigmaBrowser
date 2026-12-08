# CLI reference: `enigmabrowser`

Installed with the Python package (`pip install enigmabrowser`), and bundled in the Desktop Manager. Run
`enigmabrowser COMMAND --help` for the authoritative option list. This page is written from that output.

Global options: `--log-level {debug,info,warning,error}` (logs to stderr), `--version`.

Commands that accept `--json` print machine-readable output on stdout. Errors go to stderr as `error: …` plus a
`hint: …` line.

## Browser runtime

| Command | Description |
| --- | --- |
| `install [--version V] [--channel Stable\|Beta\|Dev\|Canary] [--force] [--json]` | Download, verify (SHA-256) and install a runtime, and make it the default. Idempotent unless `--force`. |
| `update [--prune] [--json]` | Install the latest runtime of the configured channel and make it the default. `--prune` removes other versions. |
| `version [--json]` | SDK, Playwright and default runtime versions, data directory. |
| `browsers list [--json]` | Installed runtimes; `*` marks the default. |
| `browsers available [--limit N] [--json]` | Versions available for download. |
| `browsers system [--json]` | Chromium-based browsers installed on this computer (Google Chrome, Microsoft Edge, Brave, Chromium, Vivaldi; stable and pre-release channels), found in their usual install folders. `*` marks the one in use. |
| `browsers use VERSION` | Launch with a managed runtime (and make it the default). Clears an installed-browser choice. |
| `browsers use --system ID` | Launch every profile with an installed browser from `browsers system` (stores its path as `executable_path`). |
| `browsers uninstall VERSION` | Remove a runtime. |
| `browsers path` | Print the executable path of the default runtime. |
| `cleanup [--dry-run] [--json]` | Terminate orphaned browsers left by crashed SDK processes and remove stale run records. |

## Launching

| Command | Description |
| --- | --- |
| `launch [--profile NAME \| --user-data-dir DIR] [--proxy URL] [--headless] [--url URL] [--cdp-port PORT] [--automation]` | Launch an interactive browser. A visible window is a plain browser process with no automation library attached, so sites (and checks such as Cloudflare Turnstile) see a normal browser; `--automation` or `--headless` uses Playwright instead. See [browser switches](browser-flags.md#interactive-windows-no-automation-library). Without `--profile`/`--user-data-dir` the profile is temporary. Prints `Browser running …` when ready and runs until the window closes or the process gets Ctrl+C / SIGTERM. |
| `profiles launch NAME [--headless] [--url URL] [--cdp-port PORT] [--automation]` | Launch a managed profile with its stored settings, like `launch`. Settings a plain window cannot apply (time zone on Windows, permission grants) are reported as `note:` lines on stderr. |

`--cdp-port` exposes the Chrome DevTools Protocol on `127.0.0.1:PORT` (1024–65535) for Puppeteer or other CDP
clients. Any local process can then control the browser, so use it only on machines you trust.

## Profiles

| Command | Description |
| --- | --- |
| `profiles list [--search S] [--folder F] [--tag T] [--sort name\|created\|updated\|last_launched] [--json]` | List profiles. |
| `profiles create NAME [settings…] [--folder F] [--tag T]… [--notes N] [--proxy SAVED] [--json]` | Create a profile. |
| `profiles show NAME` | Profile details as JSON (no secrets). |
| `profiles update NAME [--name NEW] [settings…] [--tag T]… [--no-tags] [--no-permissions] [--folder F] [--notes N] [--proxy SAVED\|''] [--json]` | Change a profile. `--tag` replaces all tags; `--proxy ''` detaches the proxy. |
| `profiles duplicate NAME NEW_NAME [--copy-data]` | Copy settings, and with `--copy-data` also cookies and other browsing data. |
| `profiles delete NAME [--keep-data] [--yes]` | Delete a profile and, unless `--keep-data`, its browsing data. Asks for confirmation without `--yes`. |
| `profiles export NAME [-o FILE]` | Export settings as JSON. Contains no passwords and no browsing data. |
| `profiles import FILE\|- [--name NAME]` | Import an exported profile (`-` reads stdin). |
| `profiles status [--json]` | Running profiles with process count, memory and CPU. |
| `profiles stop NAME [--timeout SECONDS] [--json]` | Close a running profile gracefully, forcing it after the timeout. |

Settings options for `create` and `update`:

| Option | Meaning |
| --- | --- |
| `--locale en-US` | BCP 47 locale (`''` clears). |
| `--timezone Europe/Berlin` | IANA time zone (`''` clears). |
| `--viewport 1366x768` | Window/viewport size (`''` clears). |
| `--webrtc-policy auto\|default\|default_public_and_private_interfaces\|default_public_interface_only\|disable_non_proxied_udp` | WebRTC IP handling. `auto` is the safe default. |
| `--permission NAME` (repeatable) | Pre-grant a permission, e.g. `geolocation`. |
| `--headless` / `--headed` | Default window mode for `profiles launch`. |
| `--start-url URL` | Page opened by `profiles launch`. |
| `--third-party-cookies block\|allow` | Third-party cookie policy (default `block`). |
| `--match-proxy-location on\|off` | Before each launch, look up where the profile's proxy exits (one request through the proxy to `geo_endpoint`) and fill an empty locale and time zone to match, e.g. `de-DE` and `Europe/Berlin`. Values set with `--locale`/`--timezone` win. A failed lookup stops the launch. Default `off`. |
| `--browser ID` | The browser this profile runs in: `chrome-for-testing` (the managed runtime) or an id from `browsers system` (`edge`, `brave`, `chrome`, ...). `''` = the default set with `browsers use`. It wins over `ENIGMABROWSER_EXECUTABLE_PATH` and the config default; an explicit `executable_path` in the SDK still wins. If that browser is not installed, the launch stops with an error instead of using another one. |

## Proxies

| Command | Description |
| --- | --- |
| `proxy add NAME URL [--ask-password \| --password-stdin]` | Save a proxy. The password goes to the OS credential store. |
| `proxy import --prefix P --stdin [--provider enigmaproxy] [--package ID] [--product P] [--country C] [--session] [--profiles [--folder F] [--match-proxy-location]] [--json]` | Save proxies read from stdin (one URL or `host:port:user:pass` per line) as `P` or `P-1..N`, passwords in the OS credential store. Nothing is saved if a name is taken or a line is invalid. |
| `proxy list [--json]` | Saved proxies (no passwords). |
| `proxy remove NAME` | Delete a saved proxy and its stored password. |
| `proxy locate [URL] [--saved NAME] [--json]` | Where the proxy exits (IP, city, country) and the language and time zone `--match-proxy-location` would use. One request through the proxy to `geo_endpoint`. |
| `proxy test [URL] [--saved NAME] [--no-external] [--json]` | Reachability, WebRTC and (unless `--no-external`) public-IP checks through the proxy in a real browser. |
| `proxy build --product P --username U [--protocol http\|socks5] [--country C] [--region R] [--city C] [--session ID\|auto] [--session-minutes N] [--password-stdin] [--save NAME]` | Build an EnigmaProxy gateway proxy. See [EnigmaProxy](../guides/enigmaproxy.md). |

## Diagnostics

`doctor [--proxy URL | --saved-proxy NAME | --profile NAME] [--external] [--check ID]… [--json]` runs the checks
described in [diagnostics](../guides/diagnostics.md). Without `--external`, no third-party endpoint is contacted.

## EnigmaProxy Customer API

| Command | Description |
| --- | --- |
| `enigmaproxy products [--json]` | Gateway products, hosts, ports and supported targeting (from the bundled documentation data; no network). |
| `enigmaproxy capabilities` | What the integration supports, and what is not documented by EnigmaProxy. |
| `enigmaproxy formats` | Proxy line formats the API can generate. |
| `enigmaproxy locations countries\|states\|cities (--product residential\|budget_residential \| --package ID) [--country CC] [--state S] [--search TEXT] [--json]` | Countries, states and cities a Residential or Budget Residential package can target (`GET /api/customer/{product}/…`). States and cities need `--country`; `--state` narrows cities (Residential only). Other products cannot choose a location. |
| `enigmaproxy packages [--details] [--active] [--json] [--show-credentials]` | `GET /api/customer/packages`, as a table or JSON. `--details` also loads each package's details and adds its status (`active`, `expired`, `used_up`, `unknown`) and end date; `--active` hides expired and used-up packages. Passwords only with `--show-credentials`. |
| `enigmaproxy package ID [--json] [--show-credentials]` | `GET /api/customer/packages/{ID}`: status, dates, bandwidth (unit not stated by the API), gateway, assigned proxies. |
| `enigmaproxy proxies --package ID [--protocol http\|socks5] [--save PREFIX [--profiles [--folder F] [--match-proxy-location]]] [--show-passwords] [--json]` | The fixed IPs of an ISP package (from its details), one proxy per IP; SOCKS5 uses the SOCKS5 port the API reports for the same IPs. Errors for non-ISP packages and for ISP packages with no IPs assigned (ended plans). |
| `enigmaproxy generate --package ID [--protocol http\|socks5] [--format F] [--qty 1-100] [--country C] [--state S] [--city C] [--no-location-check] [--session] [--session-time MIN] [--fast-mode] [--lifetime L] [--http3] [--save PREFIX [--profiles [--folder F] [--match-proxy-location]]] [--show-passwords] [--json]` | `POST /api/customer/proxy`. Refused for ISP packages (use `proxies`). Country, state and city work only for Residential and Budget Residential packages (Budget Residential: no state); names are resolved to codes from the location lists unless `--no-location-check`. Passwords are hidden unless `--show-passwords`. `--save` stores the proxies as `PREFIX` or `PREFIX-1..N`, passwords in the OS credential store. |

`--profiles` (on `proxy import`, and with `--save` on `enigmaproxy proxies` and `generate`) also creates one
browser profile per saved proxy, with the same name and that proxy, optionally in `--folder F` and with
`match_proxy_location` on. All proxy and profile names are checked before anything is saved, and if a step fails,
everything the command created is removed again. `generate` warns when the proxies rotate (no `--session`),
because a profile would then get a different IP on each launch. The JSON output lists the profiles under
`profiles`.

The API key comes from the OS credential store (`provider:enigmaproxy:api_key`) or `ENIGMAPROXY_API_KEY`.

## Configuration and secrets

| Command | Description |
| --- | --- |
| `config path` | Path of `config.json`. |
| `config list` | Effective configuration as JSON. |
| `config get KEY` / `config set KEY VALUE` | Read or change a key; dotted keys for nested values (`diagnostics.stun_servers`); lists are comma-separated. |
| `config reset` | Restore defaults. |
| `config set-secret KEY [--stdin]` | Store a secret in the OS credential store (prompted, or read from stdin). |
| `config has-secret KEY` / `config delete-secret KEY` | Check or remove a stored secret. |

Configuration keys:

| Key | Default | Meaning |
| --- | --- | --- |
| `release_source` | `chrome-for-testing` | `chrome-for-testing`, or `enigmabrowser` for signed EnigmaBrowser engine builds. |
| `channel` | `Stable` | Channel for `install` / `update`. |
| `manifest_url`, `manifest_public_key` | none | Signed release manifest and its Ed25519 public key (base64). Both required for `release_source enigmabrowser`. |
| `executable_path` | none | Use this executable instead of a managed runtime. `browsers use --system ID` sets it; `browsers use VERSION` clears it. |
| `auto_install` | `true` | Allow launches to download a runtime when none is installed. |
| `log_level` | `warning` | Default CLI log level. |
| `geo_endpoint` | `https://free.freeipapi.com/api/v1/json` | Location service for `match_proxy_location` and `proxy locate`, queried through the proxy. Must be HTTPS and return freeipapi.com's JSON fields (`ipAddress`, `countryCode`, `latitude`, `longitude`, `timeZones`, `languages`). |
| `diagnostics.ip_endpoints` | `https://api.ipify.org?format=json` | Endpoint for the external `public_ip` check. |
| `diagnostics.ipv4_probe`, `diagnostics.ipv6_probe` | `api.ipify.org:443`, `api6.ipify.org:443` | Targets for the external `ip_connectivity` and `tls` checks. |
| `diagnostics.stun_servers` | empty | STUN servers for the WebRTC check (none: no STUN traffic). |

## Other

| Command | Description |
| --- | --- |
| `activity [--limit N] [--json]` | Recent entries of the local activity log (profile and proxy changes, launches). |
| `rpc` | Serve commands as JSON lines on stdin/stdout for the Desktop Manager. A request is `{"id": 1, "argv": [...], "stdin": "..."}` and the response is `{"id": 1, "code": 0, "stdout": "...", "stderr": "..."}`. `launch`, `profiles launch` and `rpc` are refused. |

## Environment variables

| Variable | Effect |
| --- | --- |
| `ENIGMABROWSER_HOME` | Data directory (profiles, runtimes, database, config). |
| `ENIGMABROWSER_EXECUTABLE_PATH` | Browser executable to use. |
| `ENIGMABROWSER_LOG_LEVEL` | Log level when `--log-level` is not given. |
| `ENIGMAPROXY_API_KEY` | EnigmaProxy API key (instead of the credential store). |
| `ENIGMABROWSER_PROVIDER_MOCK=1` | Development only: replace the EnigmaProxy account API with a mock. Output carries `"mock": true`. |

## Exit codes

| Code | Meaning |
| --- | --- |
| 0 | Success |
| 1 | Other error |
| 2 | Configuration or usage error |
| 3 | Installation error / no runtime installed |
| 4 | Integrity check failed |
| 5 | Launch error |
| 6 | Proxy error |
| 7 | Profile error (not found, in use, invalid) |
| 8 | Secret store unavailable or access denied |
| 9 | Provider (EnigmaProxy) error |
| 10 | Diagnostics found a failure |
| 130 | Interrupted (Ctrl+C) |

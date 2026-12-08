# Troubleshooting

Start with `enigmabrowser doctor`; most problems show up as a failing check with a measured reason. Add
`--log-level debug` (or `ENIGMABROWSER_LOG_LEVEL=debug`) to any command for detailed logs. Every error also prints a
`hint:` line with the suggested fix.

## Installation and launch

### `BrowserNotInstalledError` / exit code 3

No runtime is installed and implicit downloads are off (`auto_install false`). Run `enigmabrowser install`, or point
`ENIGMABROWSER_EXECUTABLE_PATH` at an existing Chromium-based executable.

### `IntegrityError` / exit code 4

The installed executable no longer matches the hash recorded at install time. Something modified it: an update tool,
antivirus quarantine, disk corruption or tampering. Reinstall with `enigmabrowser install --force`. If it happens
again, find out what is modifying the file before you keep using it.

### Linux: "No usable sandbox!"

Chromium's sandbox needs unprivileged user namespaces. On **Ubuntu 23.10 and later**, AppArmor restricts them by
default. EnigmaBrowser does not work around this with `--no-sandbox`. Allow user namespaces for the browser binary
with an AppArmor profile, for example `/etc/apparmor.d/enigmabrowser-chrome`:

```text
abi <abi/4.0>,
include <tunables/global>

profile enigmabrowser-chrome /home/*/.local/share/enigmabrowser/browsers/*/chrome-linux64/chrome flags=(unconfined) {
  userns,
  include if exists <local/enigmabrowser-chrome>
}
```

Then run `sudo apparmor_parser -r /etc/apparmor.d/enigmabrowser-chrome`. Adjust the path if you set
`ENIGMABROWSER_HOME`. The alternative, `sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0`, lifts the
restriction for every program on the machine. The project's CI uses it only on throwaway runners.

In Docker, use the bundled seccomp profile (see [Docker](docker.md)).

### Linux: missing shared libraries (`error while loading shared libraries: libnss3.so` …)

Run `python -m playwright install-deps chromium` (needs root). It installs the libraries Chromium needs with your
package manager.

### Linux/servers: headed launch fails

A window needs a display. Use `--headless` / `headless=True`, or run under a virtual display (`xvfb-run`).

### Windows: "The application has failed to start because its side-by-side configuration is incorrect"

This was seen on one development machine: executables in newly created folders under `%LOCALAPPDATA%` failed to
start with this error, while the same files in another folder worked. The cause was not determined; it is
machine-specific and not caused by EnigmaBrowser. Workaround: set `ENIGMABROWSER_HOME` to a folder outside
`%LOCALAPPDATA%`, then run `enigmabrowser install` again. `sxstrace.exe` and the Windows *Application* event log show
the exact component Windows failed to load.

### `ProfileInUseError`

A profile can only run once at a time. If no browser is actually running (for example, after a crash), run
`enigmabrowser cleanup`. It removes stale run records and terminates orphaned browsers started by EnigmaBrowser; use
`--dry-run` first to see what it would do. `enigmabrowser profiles status` lists running profiles.

### `ConfigurationError: --no-sandbox disables a browser security control …`

EnigmaBrowser refuses switches that weaken security (see [browser flags](../reference/browser-flags.md)). If you
really need one, in an isolated, disposable test environment, pass `allow_insecure_args=True` /
`allowInsecureArgs: true`.

## Proxies

| Symptom | Likely cause |
| --- | --- |
| `ERR_PROXY_CONNECTION_FAILED` | Proxy host or port wrong, or the proxy is down. `enigmabrowser proxy test` shows TCP reachability. EnigmaBrowser never falls back to a direct connection. |
| `ERR_TUNNEL_CONNECTION_FAILED` | The proxy accepted the connection but refused the destination, or the credentials are wrong. |
| `ERR_NAME_NOT_RESOLVED` for a bypassed host | Local DNS is blocked while a proxy is set. See [bypass list](proxies.md#bypass-list). |
| Repeated `407` / auth prompts | Wrong username or password. Special characters in URL-form credentials must be percent-encoded. |
| `public_ip` check fails: "proxy did not change the public IP" | The proxy is transparent, or the traffic is not going through it. Check the proxy URL. |
| EnigmaProxy `ProxyError: … does not support … targeting` | That product does not document that kind of targeting. See [EnigmaProxy](enigmaproxy.md). |

## Secrets

### `SecretStoreError` / exit code 8

No secure OS credential store is available. EnigmaBrowser never stores secrets in plaintext, so the operation stops.

* **Linux desktop:** make sure a Secret Service provider is running and unlocked: GNOME Keyring or KWallet (with
  its Secret Service API enabled).
* **Linux server / container / CI:** there is usually no credential store. Pass proxy credentials directly to
  `launch()` and use `ENIGMAPROXY_API_KEY` for the EnigmaProxy API.
* **Windows / macOS:** the Credential Manager / Keychain is always present. This error usually means access was
  denied (for example, a locked keychain).

## Desktop Manager

* **"cannot start the EnigmaBrowser CLI (…)"**: in a built app, the installer was built without the CLI sidecar
  (`python apps/desktop/scripts/build_sidecar.py` must run before `tauri build`). In debug builds and `dev:web`, set
  `ENIGMABROWSER_CLI` to the `enigmabrowser` executable of your Python virtual environment.
* **`npm run dev:web` returns 403 for bridge calls:** the development bridge accepts requests only through the Vite
  proxy on the same origin. Open the URL that `dev:web` prints, not a different host name or port.

## Reporting a problem

Include the output of `enigmabrowser version --json` and `enigmabrowser doctor --json`. Neither contains secrets (proxy
passwords are redacted), but both include local file paths; edit them out if needed. Security issues go through private reporting; see [SECURITY.md](../../SECURITY.md).

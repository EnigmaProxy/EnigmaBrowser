# Python SDK

```bash
pip install enigmabrowser
```

The SDK wraps [Playwright for Python](https://playwright.dev/python/). Every function returns, or gives you access to,
ordinary Playwright objects (`Browser`, `BrowserContext`, `Page`), so the full Playwright API is available. EnigmaBrowser
adds the runtime, profile management, proxy handling and privacy defaults.

## Ephemeral browser

```python
from enigmabrowser import launch

with launch(proxy="http://user:pass@proxy.example.com:8080") as browser:
    page = browser.new_page()
    page.goto("https://example.com")
    print(page.title())
```

`launch()` uses a temporary profile that is deleted on close. The main arguments:

| Argument | Default | Meaning |
| --- | --- | --- |
| `headless` | `True` | Run without a window. |
| `proxy` | `None` | URL string, `host:port[:user:pass]`, a Playwright-style dict, or a `ProxyConfig`. See [proxies](proxies.md). |
| `locale`, `timezone_id`, `viewport`, `permissions` | `None` | Defaults for every context created from this browser. |
| `webrtc_policy` | `"auto"` | `auto` uses `disable_non_proxied_udp` with a proxy, otherwise `default_public_interface_only`. |
| `block_local_dns` | `True` with a proxy | Map every hostname except the proxy host to NOTFOUND locally, so DNS happens at the proxy. |
| `args` | `None` | Extra Chromium switches. Switches that weaken security are rejected (see below). |
| `executable_path` | `None` | Use a specific executable instead of the installed runtime. |
| `auto_install` | config value | Download the runtime if missing. |
| `allow_insecure_args` | `False` | Explicit opt-in for switches such as `--ignore-certificate-errors`. Only for isolated test environments. |
| `**playwright_options` | | Passed through to Playwright's `chromium.launch()`. |

`browser.playwright_browser` is the underlying Playwright `Browser`. `browser.resource_usage()` reports the browser's
process tree (process count, RSS memory, CPU), measured with `psutil`.

## Persistent profiles

A persistent context keeps cookies, storage and settings between runs.

```python
from enigmabrowser import launch_persistent_context

# A managed profile from the profile store (create it first: CLI, Desktop Manager or ProfileStore).
with launch_persistent_context(profile="research", headless=False) as ctx:
    ctx.page().goto("https://example.com")

# Or any directory you manage yourself.
with launch_persistent_context("./my-profile", proxy="socks5://user:pass@proxy.example.com:1080") as ctx:
    page = ctx.new_page()
```

For a managed profile, the profile's stored settings (proxy, locale, time zone, viewport, WebRTC policy, cookie policy,
permissions) are applied, and any argument you pass overrides them for that run. An unknown name raises
`ProfileNotFoundError`. A profile can only be open once at a time: a second launch raises `ProfileInUseError`.

`ctx.context` is the Playwright `BrowserContext`. `ctx.page()` returns the first page, `ctx.wait_for_close()` blocks until
the user closes the window, and `ctx.resource_usage()` works as for `Browser`.

## Managing profiles from code

```python
from enigmabrowser import ProfileStore, ProfileSettings

store = ProfileStore()
proxy = store.add_proxy("us-1", "http://user:secret@proxy.example.com:8080")   # password -> OS credential store
profile = store.create_profile(
    "shop-us", folder="clients", tags=["us"], proxy_id=proxy.id,
    settings=ProfileSettings(locale="en-US", timezone_id="America/New_York", viewport={"width": 1366, "height": 768}),
)
for p in store.list_profiles(tag="us", sort="last_launched"):
    print(p.name, p.folder, p.tags)
store.close()
```

The store is a SQLite database in the data directory (schema: [`spec/store/schema.sql`](../../spec/store/schema.sql)).
Proxy passwords are never written to it. Other methods: `get_profile`, `update_profile`, `duplicate_profile`
(`copy_data=True` also copies browsing data), `delete_profile`, `export_profile` / `import_profile` (JSON without
secrets or browsing data), `list_proxies`, `delete_proxy`, `recent_activity`.

## Async API

```python
import asyncio
from enigmabrowser import launch_async, launch_persistent_context_async

async def main() -> None:
    async with await launch_async(proxy="http://proxy.example.com:8080") as browser:
        page = await browser.new_page()
        await page.goto("https://example.com")

    async with await launch_persistent_context_async(profile="research") as ctx:
        page = await ctx.new_page()

asyncio.run(main())
```

The async functions take the same arguments as their sync versions.

## Using an existing Playwright setup

If you already have Playwright code, pass the EnigmaBrowser executable and switches yourself:

```python
from playwright.sync_api import sync_playwright
from enigmabrowser import resolve_executable
from enigmabrowser.flags import build_args
from enigmabrowser.proxy import parse_proxy

proxy = parse_proxy("http://user:pass@proxy.example.com:8080")
with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=str(resolve_executable()),
                                args=build_args(proxy=proxy), proxy=proxy.to_playwright())
```

This skips the SOCKS5 authentication bridge and profile management. Prefer `launch()` where you can.

## Diagnostics from code

```python
from enigmabrowser.diagnostics import run_diagnostics

report = run_diagnostics(proxy="http://user:pass@proxy.example.com:8080", external=False)
for r in report.results:
    print(r.id, r.status, r.summary)
print("ok" if report.ok else "problems found")
```

See [diagnostics](diagnostics.md) for what each check measures.

## Errors

Every error derives from `EnigmaBrowserError` and carries a `hint` with a suggested fix. The CLI maps them to exit codes:

| Exception | Exit code |
| --- | --- |
| `EnigmaBrowserError` (other) | 1 |
| `ConfigurationError` | 2 |
| `InstallError`, `BrowserNotInstalledError`, `UnsupportedPlatformError` | 3 |
| `IntegrityError` | 4 |
| `LaunchError` | 5 |
| `ProxyError` | 6 |
| `ProfileError`, `ProfileNotFoundError`, `ProfileInUseError` | 7 |
| `SecretStoreError` | 8 |
| `ProviderError`, `ProviderAuthError`, `ProviderNotSupportedError` | 9 |
| `DiagnosticsError`, or a diagnostics run with failures | 10 |

## Logging

The SDK logs to the `enigmabrowser` logger and is silent by default. `configure_logging("debug")` attaches a stderr
handler; `ENIGMABROWSER_LOG_LEVEL=debug` does the same for the CLI. Log messages never contain passwords; proxy URLs are
logged with credentials redacted.

## Security defaults

* `--no-sandbox`, `--disable-web-security`, `--ignore-certificate-errors`, `--disable-site-isolation-trials`,
  `--remote-debugging-address` and similar switches raise `ConfigurationError` unless `allow_insecure_args=True`.
* `--user-data-dir` cannot be passed in `args`; use the `user_data_dir` / `profile` arguments.
* The applied switches and preferences are listed in [browser flags](../reference/browser-flags.md).

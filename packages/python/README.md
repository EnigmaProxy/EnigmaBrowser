# enigmabrowser (Python)

**EnigmaBrowser by EnigmaProxy**: privacy-focused Chromium automation for Python, with isolated profiles, one proxy
per profile, and leak protection on by default. Proxies: [enigmaproxy.net](https://enigmaproxy.net/?tracking=enigmabrowser)

```bash
pip install enigmabrowser
enigmabrowser install          # optional: the browser runtime is downloaded on first launch anyway
enigmabrowser doctor           # local leak and isolation diagnostics in a real browser
```

```python
from enigmabrowser import launch

with launch(proxy="http://user:pass@proxy.example.com:8080") as browser:
    page = browser.new_page()
    page.goto("https://example.com")
    print(page.title())
```

`launch()` returns a wrapper around a regular [Playwright](https://playwright.dev/python/) browser; every Playwright
API is available. EnigmaBrowser adds:

* **Runtime management.** The browser is downloaded over HTTPS on first use, and its hashes are recorded for later
  integrity checks. The current runtime is the official *Chrome for Testing* build, configured at launch; it is not a
  custom-compiled EnigmaBrowser engine yet.
* **Proxy leak protection.** With a proxy, DNS is resolved only by the proxy and WebRTC may only use proxied UDP.
  There is no direct fallback when the proxy fails. Authenticated SOCKS5 works through a loopback bridge.
* **No background traffic.** Component updates, network time queries, search preconnects and similar browser-initiated
  requests are disabled.
* **Security controls stay on.** The sandbox is always enabled. Switches such as `--no-sandbox` or
  `--ignore-certificate-errors` are refused unless you pass `allow_insecure_args=True`.
* **Managed profiles.** Named profiles with folders, tags, per-profile proxy, locale, time zone, viewport, WebRTC
  policy, permissions and cookie policy, stored in SQLite. Passwords go to the OS credential store, never to disk.
* **Diagnostics.** Real-browser checks for DNS and WebRTC leaks, proxy fail-closed behaviour, background requests,
  cookie/storage isolation and permissions.
* **EnigmaProxy integration.** Gateway proxies with country, region, city and sticky-session targeting, plus the
  documented account API.

## Persistent and managed profiles

```python
from enigmabrowser import launch_persistent_context

with launch_persistent_context("./profiles/shop", proxy="socks5://user:pass@proxy.example.com:1080",
                               locale="en-US", timezone_id="America/New_York") as ctx:
    ctx.page().goto("https://example.com")

# A managed profile created with the CLI or the Desktop Manager:
#   enigmabrowser proxy add us-1 "http://user@proxy.example.com:8080" --ask-password
#   enigmabrowser profiles create research --proxy us-1 --locale en-US
with launch_persistent_context(profile="research") as ctx:
    ...
```

## Async

```python
from enigmabrowser import launch_async

async with await launch_async(proxy="http://proxy.example.com:8080") as browser:
    page = await browser.new_page()
```

## CLI

```text
enigmabrowser install | update | version | browsers … | cleanup
enigmabrowser launch [--profile NAME] [--proxy URL] [--url URL]
enigmabrowser profiles list|create|show|update|duplicate|delete|export|import|status|stop|launch
enigmabrowser proxy add|list|remove|test|build
enigmabrowser doctor [--proxy URL | --saved-proxy NAME | --profile NAME] [--external]
enigmabrowser enigmaproxy products|capabilities|packages|package|generate
enigmabrowser config list|get|set|reset|set-secret|has-secret|delete-secret
```

## Privacy

No telemetry. Network requests happen only for actions you start: installing a runtime, EnigmaProxy API calls,
external diagnostics with `--external`, and the pages you open. The full list is in the project's
`docs/security.md`.

## Documentation

The project repository's `docs/` directory has guides for installation, the Python SDK, proxies, EnigmaProxy,
diagnostics, Docker and troubleshooting, and a full CLI reference.

## License

Apache-2.0. EnigmaBrowser is an independent project built on the open-source Chromium project. It is not affiliated
with, endorsed by, or sponsored by Google LLC.

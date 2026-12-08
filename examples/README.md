# Examples

Runnable examples for both SDKs. Each file starts with a comment that shows how to run it. All of them were run against
a real browser (Chrome for Testing 158) on Windows, directly and through a local authenticated HTTP and SOCKS5 test
proxy. `enigmaproxy_gateway` was run only up to building the proxy, because no real EnigmaProxy credentials were
available.

Set `ENIGMABROWSER_HOME` to a scratch directory if you do not want the examples to touch your real profiles.

## Python (`examples/python`)

```bash
pip install enigmabrowser        # or: pip install -e packages/python
python examples/python/basic.py https://example.com --proxy socks5://user:pass@host:1080
```

| File | Shows |
| --- | --- |
| [`basic.py`](python/basic.py) | Ephemeral browser, optional proxy, resource usage |
| [`persistent_profile.py`](python/persistent_profile.py) | Profile directory that keeps localStorage between runs |
| [`managed_profiles.py`](python/managed_profiles.py) | `ProfileStore`: saved proxy (password in the OS credential store), profile settings (locale, time zone, viewport), listing, cleanup |
| [`async_basic.py`](python/async_basic.py) | Async API, pages in parallel |
| [`diagnostics.py`](python/diagnostics.py) | `run_diagnostics()` with live results |
| [`playwright_interop.py`](python/playwright_interop.py) | EnigmaBrowser runtime and switches from plain Playwright code |
| [`enigmaproxy_gateway.py`](python/enigmaproxy_gateway.py) | EnigmaProxy gateway with country and sticky-session targeting |

## Node.js (`examples/javascript`)

```bash
cd examples/javascript
npm install                      # links the SDK from packages/javascript and installs puppeteer-core
node basic.mjs https://example.com http://user:pass@host:8080
```

| File | Shows |
| --- | --- |
| [`basic.mjs`](javascript/basic.mjs) | Ephemeral browser with Playwright |
| [`persistent.mjs`](javascript/persistent.mjs) | Persistent profile directory, locale and time zone |
| [`puppeteer.mjs`](javascript/puppeteer.mjs) | Puppeteer driver |
| [`commonjs.cjs`](javascript/commonjs.cjs) | CommonJS `require()` |
| [`enigmaproxy-gateway.mjs`](javascript/enigmaproxy-gateway.mjs) | EnigmaProxy gateway proxy |

Proxies: [enigmaproxy.net](https://enigmaproxy.net/?tracking=enigmabrowser)

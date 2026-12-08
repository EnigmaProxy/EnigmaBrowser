# enigmabrowser (Node.js)

**EnigmaBrowser by EnigmaProxy**: privacy-focused Chromium automation for Node.js, with Playwright and Puppeteer support.
Proxies: [enigmaproxy.net](https://enigmaproxy.net/?tracking=enigmabrowser)

```bash
npm install enigmabrowser
npx enigmabrowser-js install      # optional: the browser is downloaded on first launch anyway
```

```ts
import { launch } from "enigmabrowser";

const browser = await launch({ proxy: "http://user:pass@proxy.example.com:8080" });
const page = await browser.newPage();
await page.goto("https://example.com");
console.log(await page.title());
await browser.close();
```

`launch()` returns a regular Playwright `Browser` (from `playwright-core`) with EnigmaBrowser's defaults applied:

* The installed EnigmaBrowser runtime is used, and downloaded over HTTPS if missing. Its hashes are recorded for later
  integrity checks.
* With a proxy, WebRTC is limited to proxied UDP and local DNS resolution is blocked, so hostnames are resolved by
  the proxy.
* Authenticated SOCKS5 proxies work through a local loopback bridge, because Chromium cannot authenticate SOCKS5 itself.
* Privacy switches are on: no hyperlink-auditing pings, no domain reliability reporting, and no first-run or
  default-browser prompts.
* Chromium's sandbox is always on. Switches that weaken security (`--no-sandbox`, `--disable-web-security`,
  `--ignore-certificate-errors`, …) are rejected unless you pass `allowInsecureArgs: true`.

## Persistent profiles

```ts
import { launchPersistentContext } from "enigmabrowser";

const ctx = await launchPersistentContext({
  userDataDir: "./profiles/research",   // omit for a temporary profile that is deleted on close
  proxy: "socks5://user:pass@proxy.example.com:1080",
  locale: "en-US",
  timezoneId: "America/New_York",
  viewport: { width: 1366, height: 768 },
  blockThirdPartyCookies: true,
});
const page = await ctx.newPage();
await page.goto("https://example.com");
await ctx.close();
```

Managed profiles, with names, folders, tags, saved proxies and the activity log, live in the shared EnigmaBrowser data
directory. They are created with the Desktop Manager or the Python CLI (`pip install enigmabrowser`).

## Options

| Option | Default | Description |
| --- | --- | --- |
| `proxy` | none | URL (`http://`, `https://`, `socks5://`), `host:port[:user:pass]`, or `{ server, username, password, bypass }` |
| `headless` | `true` | Run without a window |
| `locale`, `timezoneId`, `viewport`, `permissions` | system | Applied to new contexts/pages |
| `webrtcPolicy` | `"auto"` | `auto` resolves to `disable_non_proxied_udp` with a proxy, `default_public_interface_only` without |
| `blockLocalDns` | `true` with a proxy | Map all hostnames to `NOTFOUND` locally so only the proxy resolves them |
| `executablePath` | installed runtime | Use a specific Chromium build |
| `autoInstall` | `true` | Download the runtime if none is installed |
| `args` | `[]` | Extra Chromium switches (validated) |
| `playwright` | — | Extra Playwright launch options |

`browser.enigma` exposes the resolved executable, arguments and proxy (password redacted in `toString()`).

## Puppeteer

```ts
import { launch } from "enigmabrowser/puppeteer";   // requires `npm install puppeteer-core`

const browser = await launch({ proxy: "http://user:pass@proxy.example.com:8080", timezoneId: "Europe/Berlin" });
const page = (await browser.pages())[0] ?? (await browser.newPage());
await page.goto("https://example.com");
await browser.close();
```

## EnigmaProxy

```ts
import { buildGatewayProxy, EnigmaProxyClient, launch, packageStatus } from "enigmabrowser";

// Gateway proxy with targeting and a sticky session (credentials from your EnigmaProxy dashboard)
const proxy = buildGatewayProxy({
  product: "residential", username: process.env.EP_USER!, password: process.env.EP_PASS!,
  country: "US", region: "california", city: "los_angeles", session: "auto", sessionMinutes: 30,
});
const browser = await launch({ proxy });

// Customer API (documented endpoints only); reads ENIGMAPROXY_API_KEY by default
const client = new EnigmaProxyClient();
const packages = await client.packages();            // typed; listPackages() returns the raw JSON
const pkg = await client.package(packages[0].id);    // status, dates, bandwidth, gateway, assigned proxies
const { proxies } = await client.generate(pkg.id, { quantity: 5, country: "us", session: true, sessionTime: 30 });
const browser2 = await launch({ proxy: proxies[0] }); // ProxyConfig; printing it hides the password

// Locations (Residential and Budget Residential packages only)
const cities = await client.cities("residential", "US", "new+york");   // [{ code, name }], cached 15 minutes

// ISP packages are static IPs: use them as they are (generate() refuses them)
const isp = await client.assignedProxies("RPCIX2Q8", "socks5");       // one ProxyConfig per assigned IP

// Status from package details: active, expired, used_up (unknown without details)
for (const { package: p } of await client.packagesDetailed()) console.log(p.id, packageStatus(p).state);
```

Products: `budget_residential`, `residential`, `unlimited_isp`, `datacenter` (gateway). Static ISP and IPv6 use the
credentials assigned to your order. Balance and order history are not part of the documented EnigmaProxy API and are not
implemented.

## Browser management

```ts
import { install, installed, resolveExecutable, verifyInstallation } from "enigmabrowser";

const inst = await install({ version: "158.0.8127.107" });   // idempotent
await verifyInstallation(inst);                              // re-hash the executable
console.log(installed().map((i) => i.version), await resolveExecutable());
```

Downloads require HTTPS and archives are extracted with path-traversal protection. EnigmaBrowser engine builds are
checked against the SHA-256 in an Ed25519-signed release manifest. Chrome for Testing publishes no checksums, so its
hashes are recorded at install time, and `verifyInstallation()` re-checks the executable. The
install layout is shared with the Python SDK, so either SDK can use a browser the other installed.

Environment: `ENIGMABROWSER_HOME` sets the data directory, and `ENIGMABROWSER_EXECUTABLE_PATH` sets the browser to use.

## CLI

```text
enigmabrowser-js install [--version X] [--force]
enigmabrowser-js version [--json]
enigmabrowser-js path | verify | list
```

The full CLI, covering profiles, proxies and diagnostics, is part of the Python package.

## About the runtime

This release uses the official Chrome for Testing builds as its browser runtime, with EnigmaBrowser's privacy
configuration applied at launch. The custom EnigmaBrowser engine build is not shipped yet. EnigmaBrowser is built on
the open-source Chromium project and is not affiliated with or endorsed by Google.

License: Apache-2.0

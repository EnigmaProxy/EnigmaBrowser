# EnigmaProxy integration

EnigmaBrowser is made by [EnigmaProxy](https://enigmaproxy.net/?tracking=enigmabrowser) and has built-in support for
its proxy products. The integration uses **only what EnigmaProxy documents publicly**. The source is
<https://enigmaproxy.net/llms-full.txt>; the data is in [`spec/enigmaproxy/gateways.json`](../../spec/enigmaproxy/gateways.json),
with its retrieval date. Nothing is guessed. Anything that is not documented raises `ProviderNotSupportedError`.
EnigmaProxy is not required: any HTTP, HTTPS or SOCKS5 proxy works (see [proxies](proxies.md)).

## Gateway proxies (no API key needed)

For gateway products, the proxy host and port are fixed. Targeting (country, region, city, sticky session) is encoded
in the proxy username in the format EnigmaProxy documents. Use your proxy username and password from the EnigmaProxy
dashboard.

| Product (`--product`) | Host | Ports (HTTP / SOCKS5) | Targeting |
| --- | --- | --- | --- |
| `budget_residential` | `bresi.enigmaproxy.net` | 1337 / 1337 | country, city, session (9 digits) |
| `residential` | `presi.enigmaproxy.net` | 5000 / 5000 | country, region, city, session (12 letters/digits), session lifetime ≤ 240 min |
| `unlimited_isp` | `uisp.enigmaproxy.net` | 30 / 31 | session (8 letters/digits), session time |
| `datacenter` | `dc.enigmaproxy.net` | 777 / 666 | session (8 letters/digits), session time |

Static ISP and IPv6 proxies use the host, port and credentials assigned to your order. Copy the
`HOST:PORT:USERNAME:PASSWORD` line from the dashboard and add it as a regular proxy.

```bash
# Build, print (password hidden) and save a residential proxy: US, sticky session for 30 minutes.
enigmabrowser proxy build --product residential --username YOUR_USER --country US \
    --session auto --session-minutes 30 --password-stdin --save us-sticky < password.txt
enigmabrowser profiles create research --proxy us-sticky
```

```python
from enigmabrowser import launch
from enigmabrowser.providers import EnigmaProxyProvider, GatewayOptions

proxy = EnigmaProxyProvider().build_proxy(GatewayOptions(
    product="residential", username="YOUR_USER", password=password,
    country="US", region="new+york", city="new+york", session="auto", session_minutes=30,
))
with launch(proxy=proxy) as browser:
    ...
```

```ts
import { buildGatewayProxy, launch } from "enigmabrowser";
const proxy = buildGatewayProxy({ product: "residential", username, password, country: "US", session: "auto" });
```

`session: "auto"` generates a session id in the documented format for the product. Values are validated before use:
targeting a product does not support, a country missing for region/city targeting, or a session id in the wrong format
raises `ProxyError`. Region and city values are the codes from the [location lists](#locations) (`new+york`,
`los+angeles`); with an API key, the Desktop Manager's **EnigmaProxy** page has the same builder with searchable
country, state and city pickers.

**Verified against the live service** (Budget Residential, 2026-12-05), with the Python SDK and a real browser:

* without a session, every new connection got a different exit IP (4 IPs in 4 requests);
* with `session="auto"`, the exit IP stayed the same across new browser contexts;
* `country="us"` and `country="de"` gave exits in those countries;
* the same host and port also work as SOCKS5, through EnigmaBrowser's local bridge.

The other products use the same builder but were not tested against the live service.

A residential sticky session keeps its IP only while that exit node stays online. In one test, a German session moved to
a new IP on its third request. Do not rely on a sticky session for an IP that never changes; use a static ISP proxy for
that.

## Customer API (API key required)

The Customer API uses Bearer authentication against `https://enigmaproxy.net`. EnigmaProxy's public documentation
covers the three endpoints below; the [location lists](#locations) come from the endpoint reference in the customer
dashboard. Each SDK has a raw call, which returns the JSON as received, and a typed call:

| Endpoint | CLI | Python | Node.js |
| --- | --- | --- | --- |
| `GET /api/customer/packages` | `enigmaproxy packages` | `packages()` / `list_packages()` | `packages()` / `listPackages()` |
| `GET /api/customer/packages/{packageId}` | `enigmaproxy package ID` | `package(id)` / `get_package(id)` | `package(id)` / `getPackage(id)` |
| `POST /api/customer/proxy` | `enigmaproxy generate --package ID` | `generate(GenerateOptions(...))` / `generate_proxies(id, ...)` | `generate(id, opts)` / `generateProxies(id, opts)` |
| package details of every package | `enigmaproxy packages --details` / `--active` | `packages_detailed()` | `packagesDetailed()` |
| ISP: the package's fixed IPs (from its details) | `enigmaproxy proxies --package ID` | `assigned_proxies(id, protocol)` | `assignedProxies(id, protocol)` |

```bash
enigmabrowser enigmaproxy packages                          # table: id, product, created, username
enigmabrowser enigmaproxy packages --active                 # status and end date; expired and used-up packages hidden
enigmabrowser enigmaproxy package PACKAGE_ID                  # status, dates, bandwidth, gateway, assigned proxies
enigmabrowser enigmaproxy generate --package PACKAGE_ID --qty 5 --country us --session --session-time 30 --save us-sticky
enigmabrowser enigmaproxy proxies --package RPCIX2Q8 --protocol socks5 --save isp   # ISP: its own IPs
```

`generate` options: `--protocol http|socks5`, `--format` (one of the five formats in `enigmaproxy formats`),
`--qty 1-100`, `--country`, `--state`, `--city` (see [Locations](#locations)), `--session`, `--session-time MINUTES`, `--fast-mode`, plus `--lifetime`
and `--http3`, which are sent as given because EnigmaProxy does not document their effect. The limits are the API's own
validation rules; the SDKs check them before sending anything.

Output never contains passwords unless you ask for them: package passwords need `--show-credentials`, generated proxies
`--show-passwords`. `--save PREFIX` stores generated proxies as named proxies (`PREFIX`, or `PREFIX-1` … `PREFIX-N`) with
their passwords in the OS credential store. If a name is taken, nothing is saved.

The response bodies are not documented. The typed models read the fields the live API returned on 2026-12-05 (for
example `usedBandwidth`, `inactive`, `proxyList`, `connection`) and set anything missing or of an unexpected type to
`null`. The bandwidth numbers are shown as returned, because the API does not state their unit. SOCKS5 lines come back
as `socks5://host:port:user:pass` in every format; the parsers handle that.

In the Desktop Manager, the EnigmaProxy page lists packages in a table with their status and end date, shows package
details with a bandwidth meter, and opens a Generate dialog per package (ISP packages open their fixed IPs instead; see
[ISP packages](#isp-packages)). Expired and used-up packages are hidden; a link under the table shows them. After generating, the dialog shows the proxies with passwords masked (Show
passwords reveals them), copies complete lines in any of the formats, and **Save to Proxies** stores them in the Proxies
tab under a name prefix, with their passwords in the OS credential store. Saving does not generate new proxies: it saves
the ones on screen.

To save proxy lines you already have from the CLI, use `proxy import`, which reads one proxy per line from stdin:

```bash
enigmabrowser enigmaproxy generate --package PACKAGE_ID --qty 5 --show-passwords | enigmabrowser proxy import --prefix us --stdin --provider enigmaproxy
```

Not implemented, because EnigmaProxy does not document them: balance and order history.
`enigmabrowser enigmaproxy capabilities` prints what is and is not supported.

### Package status

The package list does not include dates or status, so `packages --details` (and the Desktop Manager) loads each
package's details, up to six at a time. A package is reported as:

| Status | When |
| --- | --- |
| `expired` | the API marks it `inactive`, its `endDate` has passed, or it is an ISP package with no IPs assigned any more (the live API returns an empty `proxyList` and no dates once an ISP plan has ended) |
| `used_up` | a bandwidth package with `remainingBandwidth` of 0 |
| `active` | none of the above. Fields the API leaves empty are not guessed. |
| `unknown` | only the list entry is known (no details loaded, or loading them failed: `details_error` says why) |

`packages --active` hides expired and used-up packages and says how many it hid. Generating from them is possible but
the lines do not work, so the Desktop Manager disables Generate for them.

### ISP packages

ISP packages are **static IPs**, not a gateway: there is nothing to generate, rotate or make sticky, and no location to
choose. Their package details list the IPs in `proxyList` (`host:port:username:password`, on the HTTP port), and
`connection.port_socks` is the SOCKS5 port of the same IPs. `connection.hostname` is not where they are served, so it is
not used. Checked live on 2026-12-06: the IP answered on both ports, and the exit IP was the proxy IP itself.

`POST /api/customer/proxy` answers ISP packages with `resi.enigmaproxy.net` gateway lines that are not the package's
IPs (also for expired ISP packages), so `generate` refuses ISP packages with a pointer to `enigmaproxy proxies`. That
command returns one proxy per assigned IP, for HTTP or SOCKS5, and saves them with `--save PREFIX` like `generate`.
A plan can have several IPs; each becomes its own proxy. In the Desktop Manager, ISP packages have a **Proxies** button
that opens their IPs with an HTTP/SOCKS5 choice, copy formats and Save to Proxies.

### Locations

**Only Residential and Budget Residential packages can choose a location.** For every other product (ISP, Premium and
Enterprise Residential, and packages whose product is plain `residential`), EnigmaProxy ignores country, state and city:
a live test on 2026-12-05 got untargeted proxies back without an error. So EnigmaBrowser refuses targeting for those
packages instead of returning proxies that silently ignore it.

| Package product (`enigmaproxy packages`) | Locations product | Country | State | City |
| --- | --- | --- | --- | --- |
| `residential_new` (Residential, `presi.enigmaproxy.net`) | `residential` | yes | yes | yes |
| `budget_residential` (`bresi.enigmaproxy.net`) | `budget_residential` | yes | no | yes |
| anything else | — | no | no | no |

Three endpoints list what can be targeted. Each returns `[{"code": …, "name": …}]`; `code` is the value to send.

| Endpoint | CLI | Python | Node.js |
| --- | --- | --- | --- |
| `GET /api/customer/{product}/countries` | `enigmaproxy locations countries --product P` | `countries(product)` | `countries(product)` |
| `GET /api/customer/{product}/states?country_code=US` | `enigmaproxy locations states --product residential --country US` | `states(product, country)` | `states(product, country)` |
| `GET /api/customer/{product}/cities?country_code=US&state=…` | `enigmaproxy locations cities --product P --country US [--state S]` | `cities(product, country, state=None)` | `cities(product, country, state?)` |

```bash
enigmabrowser enigmaproxy locations countries --package PACKAGE_ID --search germ     # use the package's product
enigmabrowser enigmaproxy locations cities --product residential --country us --state new+york --search buff
# Names work too; they are looked up in the lists and sent as codes. Typos get suggestions.
enigmabrowser enigmaproxy generate --package 36E0NML9 --country "united states" --state "new york" --city "new york" --qty 5
```

What the live lists showed (2026-12-05):

* Residential lists 240 countries and Budget Residential 148. US Residential has 51 states and 7,085 cities; `state`
  narrows the cities (228 for Alabama).
* Residential codes are lowercase names with `+` for spaces (`new+york`, `brake+(unterweser)`, `ft.+pierce`), and the
  API puts them into the gateway username as they are (`-region-new+york-city-new+york`). Budget Residential codes have
  no spaces (`alexandercity`), and its states list is always empty.
* `country_code` must be two letters; other values make the server fail, so the SDKs check it first.
* Small towns can be listed but have no exit IP at a given moment (the gateway answers `502 Tunnel failed`). City
  targeting on Budget Residential is best effort: a London request exited in Bristol, and an Achern request in Emden.

Before generating, `enigmaproxy generate` fetches the package, refuses targeting it cannot do, and resolves names to
codes. `--no-location-check` skips that lookup and sends the values as given. The SDKs expose the same rules
(`check_targeting` / `checkTargeting`, `location_product_for` / `locationProductFor`, `resolve_location` /
`findLocation`). Lists are cached for 15 minutes per API key.

In the Desktop Manager, the Generate dialog shows searchable country, state and city pickers only for Residential and
Budget Residential packages; cities follow the chosen state. Other packages show why they cannot choose a location, and
package details list what each package can target.

### Storing the API key

Create a key at <https://enigmaproxy.net/dashboard/customer-api>, then either:

```bash
enigmabrowser config set-secret provider:enigmaproxy:api_key     # prompts; stored in the OS credential store
```

or set `ENIGMAPROXY_API_KEY` in the environment, which suits CI and containers. The key is never written to a file,
never passed in process arguments, and never logged. The Desktop Manager sends it to the CLI over stdin.
`enigmabrowser config delete-secret provider:enigmaproxy:api_key` removes it.

Verification status (2026-12-05, ISP and package status 2026-12-06): tested against the live API with a real key in the CLI, both SDKs and the native
Desktop Manager. That covered listing packages, details for ISP and residential packages, all five line formats, HTTP and
SOCKS5, sticky sessions with a session time, the 404 and validation errors, saving generated proxies, and the location
lists with country, state and city targeting (exits checked with ipinfo.io). A saved proxy
passed `proxy test` with a different exit IP. The automated tests use a local server that returns the live response
shapes. See [PROJECT_STATUS.md](../../PROJECT_STATUS.md).

## Development mock

`ENIGMABROWSER_PROVIDER_MOCK=1` replaces the Customer API with an in-memory mock (same response shapes, placeholder values) for UI work and tests. It is never
enabled automatically, the CLI prints a warning while it is active, and every payload it returns contains
`"mock": true`. Gateway building does not use the API, so it is not affected.

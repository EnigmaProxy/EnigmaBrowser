# Proxies

Every profile, browser or context can have its own proxy. EnigmaBrowser works with any HTTP, HTTPS or SOCKS5 proxy;
EnigmaProxy gateways get extra help (see [EnigmaProxy](enigmaproxy.md)).

## Accepted formats

| Form | Example |
| --- | --- |
| URL | `http://user:pass@proxy.example.com:8080`, `https://…`, `socks5://user:pass@proxy.example.com:1080` |
| Provider colon form | `proxy.example.com:8080` or `proxy.example.com:8080:user:pass` (scheme `http`) |
| Playwright mapping | `{"server": "http://proxy.example.com:8080", "username": "user", "password": "pass", "bypass": ".internal"}` |
| `ProxyConfig` | `ProxyConfig("socks5", "proxy.example.com", 1080, "user", "pass")` |

`socks5h://` and `socks://` are accepted as aliases for `socks5://`. Chromium always resolves hostnames at the SOCKS5
proxy. Special characters in credentials must be percent-encoded in URL form. Passwords never appear in `repr()`, logs
or CLI output; they are shown as `***`.

## What EnigmaBrowser does when a proxy is set

| Protection | How |
| --- | --- |
| DNS goes to the proxy | `--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE <proxy host>` makes local resolution of any other name fail, so hostnames are only resolved by the proxy (HTTP `CONNECT host:port`, SOCKS5 `DOMAINNAME`). Disable with `block_local_dns=False`. |
| WebRTC cannot bypass the proxy | WebRTC policy `disable_non_proxied_udp`: no UDP that does not go through the proxy. Chromium cannot send UDP through HTTP or SOCKS5 proxies, so WebRTC uses TCP relays (TURN over TCP) or fails. |
| No direct fallback | If the proxy is unreachable, navigation fails with `ERR_PROXY_CONNECTION_FAILED`. Chromium never falls back to a direct connection; the `proxy_fail_closed` diagnostic verifies this. |
| No background traffic | Browser-initiated requests (component updates, network time, search preconnect) are disabled, so only pages you load use the proxy; the `background_requests` diagnostic verifies this. |

### Authenticated SOCKS5

Chromium does not support SOCKS5 username/password authentication (RFC 1929). For `socks5://user:pass@…` proxies the
SDKs start a small bridge on `127.0.0.1` (random port). The browser connects to the bridge without credentials, and
the bridge connects to your proxy with them. Properties:

* destination hostnames are forwarded unresolved, so DNS still happens at the upstream proxy;
* UDP ASSOCIATE and BIND are refused;
* it listens on loopback only and stops when the browser closes.

Other local processes could use the bridge while it runs. See
[docs/security.md](../security.md#local-proxy-bridge).

### Authenticated HTTP proxies

Credentials are passed to Playwright, which answers the proxy's `407` challenge. With Puppeteer, the Node.js SDK calls
`page.authenticate()` on every page.

## Saved proxies

Saved proxies live in the profile database. Their passwords go to the OS credential store.

```bash
enigmabrowser proxy add us-1 "http://user@proxy.example.com:8080" --ask-password   # prompts; nothing in shell history
printf '%s' "$PASS" | enigmabrowser proxy add us-2 "socks5://user@proxy.example.com:1080" --password-stdin
enigmabrowser proxy list
enigmabrowser proxy remove us-1                     # also deletes the stored password
```

Passing the password inside the URL works, but it ends up in shell history and in the process list. Prefer
`--ask-password` or `--password-stdin`.

In the Desktop Manager, **Proxies → Add proxy** has a *Paste proxy* box. It accepts `host:port:username:password` (the
format the EnigmaProxy dashboard gives) or a proxy URL, and fills in the form fields. The password goes to its own
field and from there to the CLI on stdin. It never appears in the CLI's command line.

Attach a saved proxy to a profile with `enigmabrowser profiles create NAME --proxy us-1`, or with
`profiles update NAME --proxy us-1`. Use `--proxy ''` to detach it.

## Testing a proxy

```bash
enigmabrowser proxy test "http://user:pass@proxy.example.com:8080"
enigmabrowser proxy test --saved us-1
enigmabrowser proxy test --saved us-1 --no-external      # skip the public IP lookup
```

`proxy test` runs three diagnostics through the proxy in a real browser:

* `proxy_reachable`: TCP latency to the proxy.
* `webrtc`: WebRTC exposure.
* `public_ip`: the exit IP compared with your direct IP. It contacts `api.ipify.org`; leave it out with `--no-external`.

The exit code is `0` when everything passes and `10` otherwise.

## Bypass list

`bypass` (Playwright mapping) or `ProxyConfig(..., bypass=".internal,10.0.0.0/8")` lists hosts that connect directly
instead of through the proxy. Bypassed hosts need local DNS, which `block_local_dns` (on by default with a proxy)
forbids. Either list IP addresses and ranges, or pass `block_local_dns=False` and accept that bypassed hostnames are
resolved by your local resolver.

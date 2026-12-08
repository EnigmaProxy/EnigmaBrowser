# Browser switches and preferences

This page lists every Chromium command-line switch and profile preference that EnigmaBrowser applies, why it does so,
and what the automation libraries add on top. Each one is a documented upstream Chromium switch or preference.
EnigmaBrowser does not change Chromium's security model: the sandbox, site isolation and certificate verification stay
on.

The source of truth is `flags.py` (Python) and `flags.ts` (Node.js). Both SDKs apply the same set, which unit tests
check.

## Always applied

| Switch | Why |
| --- | --- |
| `--no-pings` | Do not send hyperlink-auditing (`<a ping>`) beacons. |
| `--disable-domain-reliability` | Do not upload network error reports to Google's Domain Reliability service. |
| `--no-first-run`, `--no-default-browser-check` | No first-run UI or default-browser prompts. |
| `--disable-background-networking` | Turn off Chromium subsystems that make network requests in the background. |
| `--disable-component-update` | No component updater requests (`update.googleapis.com`, `clients2.google.com`). |
| `--disable-sync` | No Chrome Sync. |
| `--force-webrtc-ip-handling-policy=POLICY` | See [WebRTC](#webrtc). |

Chromium features that still contact Google services on startup with the switches above are disabled through
`--disable-features`:

| Feature | Traffic it causes |
| --- | --- |
| `OptimizationHints` | Optimization guide downloads |
| `NetworkTimeServiceQuerying` | `clients2.google.com/time/…` queries |
| `AimEnabled` | AI Mode eligibility requests to `www.google.com` |
| `PreconnectToSearch` | Preconnects to the default search engine |

Playwright already disables these features. Puppeteer does not, so the Puppeteer launcher in the Node.js SDK adds them.
If you pass your own `--disable-features=…`, both SDKs merge these four into your value. Without that, a later
`--disable-features` switch would replace the earlier list.

This set was found by measurement, not assumed. A browser driven by Puppeteer with only the base switches contacted
`update.googleapis.com`, `clients2.google.com` and `www.google.com` within seconds of startup. With the set applied, the
regression tests in both SDKs and the `background_requests` diagnostic see no traffic except the page's own.

**Trade-off:** `--disable-component-update` also stops updates of security-relevant components that Chromium
downloads at runtime, such as certificate revocation sets (CRLSets). The runtime ships with the versions it was built
with. Keep the runtime current with `enigmabrowser update` (component updates arrive with new browser versions).

## With a proxy

| Switch | Why |
| --- | --- |
| `--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE <proxy host> , EXCLUDE localhost , …` | No local DNS: every hostname except the proxy's fails to resolve locally, so names are only resolved by the proxy. On by default with a proxy (`block_local_dns`). |
| `--proxy-server=…` | Set by the automation library from the `proxy` option. For authenticated SOCKS5, it points at the local bridge. |

## WebRTC

| `webrtc_policy` | Applied policy |
| --- | --- |
| `auto` with a proxy (default) | `disable_non_proxied_udp`: WebRTC may only use UDP through the proxy. HTTP and SOCKS5 proxies cannot carry UDP, so WebRTC falls back to TCP relays or fails, and no IP address leaks. |
| `auto` without a proxy | `default_public_interface_only`: only the default public interface is used; local and private addresses are never exposed. |
| explicit value | `default`, `default_public_and_private_interfaces`, `default_public_interface_only` or `disable_non_proxied_udp`. |

## Profile preferences (persistent profiles)

Written into `<profile>/Default/Preferences` before each launch of a persistent profile:

| Preference | Value | Why |
| --- | --- | --- |
| `profile.cookie_controls_mode` | `1` (block third-party cookies) unless `block_third_party_cookies=False` | Cross-site tracking protection. |
| `enable_do_not_track` | `true` unless `do_not_track=False` | Sends the `DNT` header. |
| `credentials_enable_service` | `false` | Do not offer to save passwords in automation profiles. |
| `webrtc.ip_handling_policy` | the resolved policy | Same as the switch, stored in the profile. |

Ephemeral browsers from `launch()` use a temporary profile created by Playwright. These preferences are not written
there, so Chromium's default cookie policy applies for that session. All of the session's data is deleted when it
closes.

## Refused by default

These switches disable a security control. They raise `ConfigurationError` unless the caller passes
`allow_insecure_args=True` / `allowInsecureArgs: true`:

`--no-sandbox`, `--disable-setuid-sandbox`, `--disable-web-security`, `--ignore-certificate-errors`,
`--ignore-certificate-errors-spki-list`, `--allow-running-insecure-content`, `--disable-site-isolation-trials`,
`--remote-debugging-address`, `--remote-allow-origins`.

`--user-data-dir` is always refused in `args`; use the `user_data_dir` or `profile` option. Playwright's
`chromium_sandbox` option is forced to `True`, and setting it to `False` needs the same opt-in. Without that, Playwright
would add `--no-sandbox`.

## Interactive windows (no automation library)

`enigmabrowser launch`, `profiles launch` and the Desktop Manager's Launch buttons open a visible window as a plain
browser process (`enigmabrowser.native.launch_native`). No automation library is attached, so the switches in the
next section are **not** used, `navigator.webdriver` is `false`, and the window behaves like a normal browser.
This is what lets anti-bot checks such as Cloudflare Turnstile pass: on 2026-12-06, Turnstile on
`enigmaproxy.net/login` issued no token under Playwright and passed at once in a plain window, with and without
an EnigmaProxy proxy. `--automation` (or a headless profile) uses Playwright instead.

The window gets the switches under *Always applied*, *With a proxy* and *WebRTC*, plus:

| Switch | Why |
| --- | --- |
| `--disable-field-trial-config` | Chromium builds otherwise apply the field-trial *testing* config, which turns on experiments stock Chrome does not run; one of them loaded `www.google.com/search/warmup.html` in the background. |
| `--disable-features=OptimizationHints,NetworkTimeServiceQuerying,AimEnabled,PreconnectToSearch` | The background-traffic features listed above (Playwright would disable them otherwise). |
| `--enable-features=SkipListAccountsWithoutGaiaCookies` | No `/ListAccounts` request to `accounts.google.com` without a Google sign-in. |
| `--test-type` (only with `--host-resolver-rules`) | Hides the "unsupported command-line flag" bar that `--host-resolver-rules` shows in every window. |
| `--proxy-server=…` | The proxy. One with a username goes through the [local bridge](../security.md#local-proxy-bridge), because Chromium cannot take proxy credentials on its command line. |
| `--lang=…`, `--window-size=…` | The profile's locale (also written to `intl.accept_languages`) and size. |

Measured with a recording proxy, an idle window contacts only the page's own host. Without the switches above it also
reached `www.google.com`, `fonts.gstatic.com` and `accounts.google.com`. Opening a new tab still shows the search
engine's New Tab page, as in any browser.

Not applied in interactive windows: the time zone on Windows (Chromium uses the system time zone; `TZ` is set on
Linux and macOS, not verified here) and permission grants (the browser asks as usual). Both are reported when the
window opens. The "Chrome for Testing … only for automated testing" bar comes from the Chrome for Testing build that
`enigmabrowser install` downloads, and no switch removes it. Pages cannot see it. To avoid it, point `executable_path`
at another Chromium-based browser, such as an installed Google Chrome.

## Added by the automation libraries

Playwright and Puppeteer add their own switches; EnigmaBrowser does not remove them. The ones that matter for privacy
or security:

| Library | Switch / feature | Effect |
| --- | --- | --- |
| Playwright | `--disable-features=…HttpsUpgrades,HttpsFirstBalancedModeAutoEnable…` | Chromium does not upgrade `http://` navigations to HTTPS automatically. Pages that link to `http://` load over plain HTTP. |
| Playwright | `--disable-features=…ThirdPartyStoragePartitioning…` | Third-party storage (other than cookies) is not partitioned by top-level site. Mitigated in persistent profiles by blocking third-party cookies, but not equivalent. |
| Playwright, Puppeteer | `--disable-popup-blocking` | Pop-ups are not blocked. |
| Playwright, Puppeteer | `--disable-extensions` (Playwright: always; Puppeteer: by default) | No extensions. |
| Playwright, Puppeteer | `--password-store=basic`, `--use-mock-keychain` | Chromium does not use the OS keyring for its own password storage. EnigmaBrowser disables password saving (`credentials_enable_service=false`). |
| Playwright, Puppeteer | `--metrics-recording-only` | Metrics are recorded locally but never uploaded. |

Overriding these library defaults (`ignore_default_args`) is not done yet. It is listed as future work in
[PROJECT_STATUS.md](../../PROJECT_STATUS.md), because removing them changes behaviour that automation code may rely on.

## Checking the effective command line

Open `chrome://version` in a session; *Command Line* shows every switch in effect:

```python
with launch() as b:
    page = b.new_page()
    page.goto("chrome://version")
    print(page.inner_text("#command_line"))
```

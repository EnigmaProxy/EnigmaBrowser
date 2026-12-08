"""Chromium command-line and preference hardening.

Every flag added here is a documented upstream Chromium switch; see
``docs/reference/browser-flags.md`` for rationale. Nothing here weakens Chromium's
security model: sandboxing, certificate validation and site isolation stay on, and
flags that disable them are rejected unless the caller explicitly opts in.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any, Iterable, Optional

from .errors import ConfigurationError
from .proxy import ProxyConfig

WEBRTC_POLICIES = (
    "default",
    "default_public_and_private_interfaces",
    "default_public_interface_only",
    "disable_non_proxied_udp",
)

# Switches that disable core security mechanisms. Rejected by default.
INSECURE_SWITCHES = frozenset({
    "--no-sandbox",
    "--disable-setuid-sandbox",
    "--disable-web-security",
    "--ignore-certificate-errors",
    "--ignore-certificate-errors-spki-list",
    "--allow-running-insecure-content",
    "--disable-site-isolation-trials",
    "--remote-debugging-address",
    "--remote-allow-origins",
    "--user-data-dir",
})

BASE_PRIVACY_ARGS = (
    # Do not send hyperlink auditing (<a ping>) beacons.
    "--no-pings",
    # Do not upload network error reports to Google's Domain Reliability service.
    "--disable-domain-reliability",
    # Skip first-run UI and default-browser prompts (no network side effects).
    "--no-first-run",
    "--no-default-browser-check",
    # No browser-initiated background traffic (component updates, sync, other background
    # requests). Playwright adds these too; they are listed here so the guarantee does not
    # depend on the automation library.
    "--disable-background-networking",
    "--disable-component-update",
    "--disable-sync",
)

# Chromium features that contact Google services on startup even with the switches above.
# Playwright disables them itself. A caller's own --disable-features replaces earlier values
# of the switch, so these are merged into it (see build_args).
BACKGROUND_TRAFFIC_FEATURES = (
    "OptimizationHints",           # optimization guide downloads
    "NetworkTimeServiceQuerying",  # clients2.google.com/time queries
    "AimEnabled",                  # AI Mode eligibility requests to www.google.com
    "PreconnectToSearch",          # preconnects to the default search engine
)


# Interactive windows are started as a plain browser process (see native.py), without Playwright, so the
# switches Playwright would add to keep the browser quiet are added here instead. Measured with a recording
# proxy (2026-12-06): without them an idle window contacted www.google.com, fonts.gstatic.com and
# accounts.google.com on its own. None of them changes how pages behave.
NATIVE_ARGS = (
    # Chromium builds otherwise apply the field-trial *testing* config, which turns on experiments that stock
    # Chrome does not run (one prewarms www.google.com/search/warmup.html).
    "--disable-field-trial-config",
)
# Skips /ListAccounts requests to accounts.google.com when no Google sign-in cookie exists.
NATIVE_ENABLED_FEATURES = ("SkipListAccountsWithoutGaiaCookies",)


def resolve_webrtc_policy(policy: str, proxy: Optional[ProxyConfig]) -> str:
    if policy == "auto":
        # With a proxy: forbid any UDP that does not go through the proxy (Chromium
        # cannot proxy UDP, so WebRTC falls back to TURN-over-TCP or fails).
        # Without a proxy: never expose local/private interface addresses.
        return "disable_non_proxied_udp" if proxy else "default_public_interface_only"
    if policy not in WEBRTC_POLICIES:
        raise ConfigurationError(f"invalid webrtc_policy {policy!r}; expected 'auto' or one of {WEBRTC_POLICIES}")
    return policy


def _switch_name(arg: str) -> str:
    return arg.split("=", 1)[0].strip().lower()


def validate_user_args(args: Iterable[str], *, allow_insecure: bool = False) -> list[str]:
    result = []
    for arg in args:
        if not isinstance(arg, str) or not arg.startswith("--"):
            raise ConfigurationError(f"browser arguments must be '--switch[=value]' strings, got {arg!r}")
        name = _switch_name(arg)
        if name == "--user-data-dir":
            raise ConfigurationError("set user_data_dir/profile instead of passing --user-data-dir")
        if name in INSECURE_SWITCHES and not allow_insecure:
            raise ConfigurationError(
                f"{name} disables a browser security control and is rejected by default",
                hint="pass allow_insecure_args=True only for isolated, trusted test environments",
            )
        result.append(arg)
    return result


def build_args(*, proxy: Optional[ProxyConfig], webrtc_policy: str = "auto",
               block_local_dns: Optional[bool] = None, extra_args: Iterable[str] = (),
               allow_insecure_args: bool = False) -> list[str]:
    """Build the Chromium switch list (proxy server itself is passed separately)."""
    args = list(BASE_PRIVACY_ARGS)
    args.append(f"--force-webrtc-ip-handling-policy={resolve_webrtc_policy(webrtc_policy, proxy)}")
    if block_local_dns is None:
        block_local_dns = proxy is not None
    if block_local_dns:
        if proxy is None:
            raise ConfigurationError("block_local_dns requires a proxy (all name resolution would fail)")
        # With a proxy, Chromium sends hostnames to the proxy (CONNECT host:port,
        # absolute-form HTTP, SOCKS5 DOMAINNAME), so local resolution is never
        # needed. Mapping everything to NOTFOUND guarantees no local DNS queries
        # (including speculative prefetch). The proxy host itself is excluded so the
        # browser can reach it.
        excludes = {proxy.host, "localhost", "127.0.0.1", "[::1]"}
        rules = "MAP * ~NOTFOUND , " + " , ".join(f"EXCLUDE {h}" for h in sorted(excludes))
        args.append(f"--host-resolver-rules={rules}")
    args.extend(_with_background_features(a) for a in validate_user_args(extra_args, allow_insecure=allow_insecure_args))
    return args


def build_native_args(*, proxy: Optional[ProxyConfig], webrtc_policy: str = "auto",
                      block_local_dns: Optional[bool] = None, extra_args: Iterable[str] = (),
                      allow_insecure_args: bool = False) -> list[str]:
    """Switches for a browser started without an automation client: :func:`build_args` plus what Playwright
    would otherwise add to stop background traffic. Each feature switch appears once (Chromium keeps the last)."""
    args = list(NATIVE_ARGS)
    for arg in build_args(proxy=proxy, webrtc_policy=webrtc_policy, block_local_dns=block_local_dns,
                          extra_args=extra_args, allow_insecure_args=allow_insecure_args):
        if arg not in args:
            args.append(arg)
    disabled = _merge_switch(args, "--disable-features", BACKGROUND_TRAFFIC_FEATURES)
    enabled = _merge_switch(args, "--enable-features", NATIVE_ENABLED_FEATURES)
    args = [a for a in args if _switch_name(a) not in ("--disable-features", "--enable-features")]
    if any(_switch_name(a) == "--host-resolver-rules" for a in args) and "--test-type" not in args:
        # --host-resolver-rules (no local DNS with a proxy) makes Chromium show an "unsupported command-line
        # flag" bar in every window. --test-type hides that warning; Playwright avoids it with
        # --enable-automation, which is what native windows must not use.
        args.append("--test-type")
    return [*args, disabled, enabled]


def _merge_switch(args: list[str], name: str, required: Iterable[str]) -> str:
    values: list[str] = []
    for arg in args:
        if _switch_name(arg) == name and "=" in arg:
            values += [f.strip() for f in arg.split("=", 1)[1].split(",") if f.strip()]
    return f"{name}=" + ",".join(dict.fromkeys([*values, *required]))


def _with_background_features(arg: str) -> str:
    if not arg.lower().startswith("--disable-features="):
        return arg
    features = [f.strip() for f in arg.split("=", 1)[1].split(",") if f.strip()]
    merged = list(dict.fromkeys([*features, *BACKGROUND_TRAFFIC_FEATURES]))
    return "--disable-features=" + ",".join(merged)


def privacy_preferences(*, block_third_party_cookies: bool = True, do_not_track: bool = True,
                        webrtc_policy: Optional[str] = None) -> dict[str, Any]:
    """Chromium profile preferences written into persistent profiles before launch."""
    prefs: dict[str, Any] = {
        "profile": {"cookie_controls_mode": 1 if block_third_party_cookies else 0},
        "enable_do_not_track": bool(do_not_track),
        # Do not offer to save passwords into the automation profile.
        "credentials_enable_service": False,
    }
    if webrtc_policy:
        prefs["webrtc"] = {"ip_handling_policy": webrtc_policy}
    return prefs


def _deep_merge(base: dict[str, Any], update: dict[str, Any]) -> dict[str, Any]:
    for key, value in update.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _deep_merge(base[key], value)
        else:
            base[key] = value
    return base


def write_preferences(user_data_dir: Path, prefs: dict[str, Any]) -> Path:
    """Merge ``prefs`` into ``<user_data_dir>/Default/Preferences`` atomically."""
    default_dir = user_data_dir / "Default"
    default_dir.mkdir(parents=True, exist_ok=True)
    pref_file = default_dir / "Preferences"
    current: dict[str, Any] = {}
    if pref_file.exists():
        try:
            loaded = json.loads(pref_file.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                current = loaded
        except (OSError, json.JSONDecodeError):
            current = {}
    merged = _deep_merge(current, prefs)
    fd, tmp = tempfile.mkstemp(dir=str(default_dir), prefix=".prefs-")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(merged, fh)
    os.replace(tmp, pref_file)
    return pref_file

"""Individual diagnostic checks.

Every check performs a real measurement and reports exactly what it observed.
A check that cannot run reports ``skip`` or ``error`` with the reason; no result
is ever inferred or synthesized.

Checks marked ``external`` contact third-party endpoints (configured in
``config.json`` → ``diagnostics``) and only run when explicitly requested.
"""

from __future__ import annotations

import ipaddress
import json
import os
import re
import socket
import ssl
import statistics
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Optional

from ..config import Config
from ..errors import EnigmaBrowserError
from ..installer import EXECUTABLE_ENV, default_installation, verify_installation
from ..launcher import launch, launch_persistent_context
from ..proxy import ProxyConfig
from .servers import PROBE_SUFFIX, DiagnosticSite, TestProxy, _site_file

PASS, FAIL, WARN, SKIP, ERROR = "pass", "fail", "warn", "skip", "error"


@dataclass
class CheckResult:
    id: str
    title: str
    status: str
    summary: str
    data: dict[str, Any] = field(default_factory=dict)
    duration_ms: int = 0
    external: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class CheckContext:
    config: Config
    proxy: Optional[ProxyConfig]
    site: DiagnosticSite
    executable_path: Optional[str] = None


def timed(check_id: str, title: str, external: bool = False) -> Callable:
    """Decorator: time a check and convert unexpected exceptions into ``error``."""

    def wrap(fn: Callable[..., CheckResult]) -> Callable[..., CheckResult]:
        def run(ctx: CheckContext) -> CheckResult:
            start = time.perf_counter()
            try:
                result = fn(ctx)
            except EnigmaBrowserError as exc:
                result = CheckResult(check_id, title, ERROR, exc.message, {"error": exc.to_dict()})
            except Exception as exc:  # report, never hide
                result = CheckResult(check_id, title, ERROR, f"{type(exc).__name__}: {str(exc).splitlines()[0] if str(exc) else ''}")
            result.id, result.title, result.external = check_id, title, external
            result.duration_ms = int((time.perf_counter() - start) * 1000)
            return result

        run.check_id = check_id  # type: ignore[attr-defined]
        run.external = external  # type: ignore[attr-defined]
        run.title = title  # type: ignore[attr-defined]
        return run

    return wrap


def _r(status: str, summary: str, **data: Any) -> CheckResult:
    return CheckResult("", "", status, summary, data)


# ------------------------------------------------------------------ installation


@timed("installation", "Browser installation integrity")
def check_installation(ctx: CheckContext) -> CheckResult:
    custom = ctx.executable_path or os.environ.get(EXECUTABLE_ENV) or ctx.config.executable_path
    if custom:
        return _r(SKIP, "custom executable in use; integrity is the caller's responsibility", executable=custom)
    inst = default_installation()
    if inst is None:
        return _r(FAIL, "no managed browser installed (run `enigmabrowser install`)")
    verify_installation(inst)
    return _r(PASS, f"{inst.source} {inst.version} executable hash matches install record",
              version=inst.version, source=inst.source, signature_verified=inst.signature_verified,
              executable=str(inst.executable_path))


@timed("launch", "Browser launch")
def check_launch(ctx: CheckContext) -> CheckResult:
    start = time.perf_counter()
    with launch(executable_path=ctx.executable_path, auto_install=False) as browser:
        startup_ms = int((time.perf_counter() - start) * 1000)
        page = browser.new_page()
        page.goto(ctx.site.url("/echo"))
        echo = json.loads(page.inner_text("body"))
        usage = browser.resource_usage()
        return _r(PASS, f"Chromium {browser.version} started in {startup_ms} ms", version=browser.version,
                  startup_ms=startup_ms, user_agent=echo["headers"].get("User-Agent"), resource_usage=usage)


# ------------------------------------------------------------------------ proxy


def _tcp_latency(host: str, port: int, samples: int = 3, timeout: float = 5.0) -> list[float]:
    timings = []
    for _ in range(samples):
        start = time.perf_counter()
        with socket.create_connection((host, port), timeout=timeout):
            timings.append((time.perf_counter() - start) * 1000)
    return timings


@timed("proxy_reachable", "Proxy reachability and TCP latency")
def check_proxy_reachable(ctx: CheckContext) -> CheckResult:
    if ctx.proxy is None:
        return _r(SKIP, "no proxy configured")
    try:
        timings = _tcp_latency(ctx.proxy.host, ctx.proxy.port)
    except OSError as exc:
        return _r(FAIL, f"cannot connect to {ctx.proxy.server}: {exc}", proxy=ctx.proxy.server)
    return _r(PASS, f"{ctx.proxy.server} reachable, median TCP connect {statistics.median(timings):.1f} ms",
              proxy=ctx.proxy.server, tcp_connect_ms=[round(t, 1) for t in timings])


@timed("proxy_fail_closed", "Proxy failure does not fall back to a direct connection")
def check_proxy_fail_closed(ctx: CheckContext) -> CheckResult:
    # Reserve a port and close it so nothing is listening.
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        dead_port = sock.getsockname()[1]
    dead = ProxyConfig("http", "127.0.0.1", dead_port)
    with launch(executable_path=ctx.executable_path, proxy=dead, auto_install=False) as browser:
        page = browser.new_page()
        try:
            page.goto(ctx.site.url("/echo"), timeout=15000)
        except Exception as exc:
            message = str(exc).splitlines()[0]
            if "ERR_PROXY_CONNECTION_FAILED" in message or "ERR_TUNNEL_CONNECTION_FAILED" in message:
                return _r(PASS, "navigation failed with a proxy error; no direct fallback", error=message)
            return _r(WARN, "navigation failed, but not with the expected proxy error", error=message)
        return _r(FAIL, "page loaded although the proxy was unreachable (direct fallback)")


@timed("dns_delegation", "DNS resolution delegated to the proxy (local test)")
def check_dns_delegation(ctx: CheckContext) -> CheckResult:
    """Prove hostnames reach the proxy unresolved, for HTTP and authenticated SOCKS5."""
    results = {}
    for scheme, auth in (("http", False), ("socks5", True)):
        user, password = ("probe-user", uuid.uuid4().hex) if auth else (None, None)
        with TestProxy(username=user, password=password) as proxy:
            host = f"{uuid.uuid4().hex[:12]}{PROBE_SUFFIX}"
            cfg = ProxyConfig(scheme, "127.0.0.1", proxy.port or 0, user, password)
            with launch(executable_path=ctx.executable_path, proxy=cfg, auto_install=False) as browser:
                page = browser.new_page()
                page.goto(f"http://{host}/", timeout=15000)
                body = json.loads(page.inner_text("body"))
            seen = [r for r in proxy.requests if r.host == host]
            results[scheme] = {
                "probe_host": host, "page_served_by_proxy": body.get("host") == host,
                "proxy_saw_hostname": bool(seen), "protocols": sorted({r.protocol for r in seen}),
                "authenticated": any(r.authenticated for r in seen),
            }
    ok = all(r["page_served_by_proxy"] and r["proxy_saw_hostname"] for r in results.values())
    socks_ok = results["socks5"]["protocols"] == ["socks5-domain"] and results["socks5"]["authenticated"]
    if ok and socks_ok:
        return _r(PASS, "hostnames reached the proxy unresolved over HTTP and authenticated SOCKS5", results=results)
    return _r(FAIL, "a hostname was not delegated to the proxy as expected", results=results)


@timed("background_requests", "No browser-initiated background requests (local test)")
def check_background_requests(ctx: CheckContext) -> CheckResult:
    """Route the browser through a loopback proxy, load one page, stay idle, and list every
    destination the proxy saw. Anything other than the page's own host is background traffic
    (component updates, network time queries, search preconnects, ...)."""
    idle_ms = 5000
    with TestProxy() as proxy:
        host = f"{uuid.uuid4().hex[:12]}{PROBE_SUFFIX}"
        cfg = ProxyConfig("http", "127.0.0.1", proxy.port or 0)
        with launch(executable_path=ctx.executable_path, proxy=cfg, auto_install=False) as browser:
            page = browser.new_page()
            page.goto(f"http://{host}/", timeout=15000)
            page.wait_for_timeout(idle_ms)
        others = sorted({r.host for r in proxy.requests if r.host != host})
    data = {"probe_host": host, "idle_ms": idle_ms, "other_hosts": others}
    if others:
        return _r(FAIL, f"the browser contacted {len(others)} host(s) on its own: {', '.join(others)}", **data)
    return _r(PASS, f"only the requested host was contacted during {idle_ms // 1000} s idle", **data)


# ----------------------------------------------------------------------- WebRTC

_CANDIDATE_RE = re.compile(r"candidate:\S+ \d+ (\w+) \d+ (\S+) (\d+) typ (\w+)")


def classify_candidates(candidates: list[str]) -> dict[str, Any]:
    exposed, mdns, parsed = [], [], []
    for line in candidates:
        m = _CANDIDATE_RE.search(line)
        if not m:
            continue
        protocol, address, _port, typ = m.groups()
        parsed.append({"protocol": protocol, "address": address, "type": typ})
        if address.endswith(".local"):
            mdns.append(address)
            continue
        try:
            ip = ipaddress.ip_address(address)
        except ValueError:
            continue
        exposed.append({"address": str(ip), "type": typ, "private": ip.is_private})
    return {"parsed": parsed, "exposed_ips": exposed, "mdns_hosts": len(mdns)}


@timed("webrtc", "WebRTC IP exposure")
def check_webrtc(ctx: CheckContext) -> CheckResult:
    stun = list(ctx.config.diagnostics.stun_servers)
    with launch(executable_path=ctx.executable_path, proxy=ctx.proxy, auto_install=False) as browser:
        page = browser.new_page()
        # Loaded in-process, not from the local test site: with a proxy, Playwright sends loopback traffic through it
        # too (<-loopback>), and a remote proxy cannot reach this machine's 127.0.0.1.
        page.set_content(_site_file("probe.html").decode("utf-8"))
        candidates = page.evaluate("([s, t]) => window.enigmaGatherCandidates(s, t)", [stun, 4000])
        policy = next((a.split("=", 1)[1] for a in browser._plan.args
                       if a.startswith("--force-webrtc-ip-handling-policy=")), None)
    info = classify_candidates(candidates)
    data = {"policy": policy, "stun_servers": stun, "candidates": info["parsed"],
            "exposed_ips": info["exposed_ips"], "mdns_hosts": info["mdns_hosts"]}
    exposed = info["exposed_ips"]
    if exposed and ctx.proxy is not None:
        return _r(FAIL, f"{len(exposed)} IP address(es) exposed via WebRTC despite the proxy", **data)
    private = [e for e in exposed if e["private"]]
    if private:
        return _r(FAIL, f"{len(private)} private/local IP address(es) exposed via WebRTC", **data)
    if exposed:
        return _r(WARN, "public IP visible via WebRTC STUN (expected without a proxy; use a proxy to hide it)", **data)
    note = "" if stun else " (no STUN server configured: server-reflexive exposure not tested)"
    return _r(PASS, f"no raw IP addresses exposed (policy {policy}){note}", **data)


# ------------------------------------------------------------ isolation checks


@timed("context_isolation", "Cookie and storage isolation between contexts")
def check_context_isolation(ctx: CheckContext) -> CheckResult:
    token = uuid.uuid4().hex
    with launch(executable_path=ctx.executable_path, auto_install=False) as browser:
        a, b = browser.new_context(), browser.new_context()
        pa, pb = a.new_page(), b.new_page()
        pa.goto(ctx.site.url(f"/cookie/set?name=enigma&value={token}"))
        pa.goto(ctx.site.url("/probe.html"))
        pa.evaluate("([k, v]) => window.enigmaStorage.set(k, v)", ["enigma", token])
        a_cookie = json.loads(_get_text(pa, ctx.site.url("/cookie/get")))["cookie"]
        pb.goto(ctx.site.url("/probe.html"))
        b_storage = pb.evaluate("(k) => window.enigmaStorage.get(k)", "enigma")
        b_cookie = json.loads(_get_text(pb, ctx.site.url("/cookie/get")))["cookie"]
    data = {"context_a_has_cookie": token in a_cookie, "context_b_cookie": b_cookie, "context_b_storage": b_storage}
    if token not in a_cookie:
        return _r(ERROR, "control failed: context A did not keep its own cookie", **data)
    if token in b_cookie or b_storage.get("local") == token:
        return _r(FAIL, "data set in context A is visible in context B", **data)
    return _r(PASS, "cookies and localStorage are isolated between contexts", **data)


def _get_text(page: Any, url: str) -> str:
    page.goto(url)
    return page.inner_text("body")


@timed("profile_isolation", "Cookie and storage isolation between persistent profiles")
def check_profile_isolation(ctx: CheckContext) -> CheckResult:
    token = uuid.uuid4().hex
    with launch_persistent_context(executable_path=ctx.executable_path, auto_install=False) as first:
        page = first.page()
        page.goto(ctx.site.url(f"/cookie/set?name=enigma&value={token}"))
        page.goto(ctx.site.url("/probe.html"))
        page.evaluate("([k, v]) => window.enigmaStorage.set(k, v)", ["enigma", token])
        control = token in json.loads(_get_text(page, ctx.site.url("/cookie/get")))["cookie"]
    with launch_persistent_context(executable_path=ctx.executable_path, auto_install=False) as second:
        page = second.page()
        page.goto(ctx.site.url("/probe.html"))
        storage = page.evaluate("(k) => window.enigmaStorage.get(k)", "enigma")
        cookie = json.loads(_get_text(page, ctx.site.url("/cookie/get")))["cookie"]
    data = {"control_cookie_present": control, "second_profile_cookie": cookie, "second_profile_storage": storage}
    if not control:
        return _r(ERROR, "control failed: first profile did not keep its cookie", **data)
    if token in cookie or storage.get("local") == token:
        return _r(FAIL, "data from one profile is visible in another", **data)
    return _r(PASS, "profiles do not share cookies or localStorage", **data)


@timed("permissions", "Browser permission enforcement")
def check_permissions(ctx: CheckContext) -> CheckResult:
    names = ["geolocation", "notifications", "camera", "microphone"]
    with launch(executable_path=ctx.executable_path, auto_install=False) as browser:
        default_ctx = browser.new_context()
        page = default_ctx.new_page()
        page.goto(ctx.site.url("/probe.html"))
        defaults = page.evaluate("(n) => window.enigmaPermissionStates(n)", names)
        granted_ctx = browser.new_context(permissions=["geolocation"])
        page2 = granted_ctx.new_page()
        page2.goto(ctx.site.url("/probe.html"))
        granted = page2.evaluate("(n) => window.enigmaPermissionStates(n)", names)
    data = {"default": defaults, "with_geolocation_grant": granted}
    leaked = [n for n, s in defaults.items() if s == "granted"]
    if leaked:
        return _r(FAIL, f"permissions granted without configuration: {leaked}", **data)
    if granted.get("geolocation") != "granted":
        return _r(FAIL, "configured geolocation grant was not applied", **data)
    others = [n for n in names if n != "geolocation" and granted.get(n) == "granted"]
    if others:
        return _r(FAIL, f"grant leaked to other permissions: {others}", **data)
    return _r(PASS, "nothing granted by default; configured grants applied exactly", **data)


# ------------------------------------------------------------------- external


@timed("public_ip", "Public IP address (direct vs. through proxy)", external=True)
def check_public_ip(ctx: CheckContext) -> CheckResult:
    endpoints = ctx.config.diagnostics.ip_endpoints
    if not endpoints:
        return _r(SKIP, "no IP endpoints configured (diagnostics.ip_endpoints)")
    endpoint = endpoints[0]

    def fetch(proxy: Optional[ProxyConfig]) -> tuple[str, float]:
        with launch(executable_path=ctx.executable_path, proxy=proxy, auto_install=False) as browser:
            page = browser.new_page()
            start = time.perf_counter()
            page.goto(endpoint, timeout=30000)
            elapsed = (time.perf_counter() - start) * 1000
            text = page.inner_text("body").strip()
        try:
            text = str(json.loads(text).get("ip", text))
        except (json.JSONDecodeError, AttributeError):
            pass
        ipaddress.ip_address(text)  # raises if the endpoint returned something unexpected
        return text, elapsed

    direct_ip, direct_ms = fetch(None)
    data: dict[str, Any] = {"endpoint": endpoint, "direct_ip": direct_ip, "direct_ms": round(direct_ms)}
    if ctx.proxy is None:
        return _r(PASS, f"public IP {direct_ip} (no proxy configured)", **data)
    proxied_ip, proxied_ms = fetch(ctx.proxy)
    data.update(proxy=ctx.proxy.server, proxied_ip=proxied_ip, proxied_ms=round(proxied_ms))
    if proxied_ip == direct_ip:
        return _r(FAIL, f"proxy did not change the public IP ({proxied_ip})", **data)
    return _r(PASS, f"through proxy: {proxied_ip} (direct: {direct_ip}); page load {proxied_ms:.0f} ms", **data)


def _probe_tcp(target: str, family: int) -> dict[str, Any]:
    host, _, port = target.rpartition(":")
    try:
        infos = socket.getaddrinfo(host, int(port), family, socket.SOCK_STREAM)
    except socket.gaierror as exc:
        return {"target": target, "ok": False, "error": f"no {('IPv4', 'IPv6')[family == socket.AF_INET6]} address: {exc}"}
    addr = infos[0][4]
    start = time.perf_counter()
    try:
        with socket.socket(family, socket.SOCK_STREAM) as sock:
            sock.settimeout(5)
            sock.connect(addr)
        return {"target": target, "ok": True, "address": addr[0], "connect_ms": round((time.perf_counter() - start) * 1000, 1)}
    except OSError as exc:
        return {"target": target, "ok": False, "address": addr[0], "error": str(exc)}


@timed("ip_connectivity", "IPv4 / IPv6 connectivity (direct)", external=True)
def check_ip_connectivity(ctx: CheckContext) -> CheckResult:
    v4 = _probe_tcp(ctx.config.diagnostics.ipv4_probe, socket.AF_INET)
    v6 = _probe_tcp(ctx.config.diagnostics.ipv6_probe, socket.AF_INET6)
    data = {"ipv4": v4, "ipv6": v6}
    if v4["ok"] and v6["ok"]:
        return _r(PASS, "IPv4 and IPv6 connectivity available", **data)
    if v4["ok"]:
        return _r(WARN, "IPv4 only (no IPv6 connectivity)", **data)
    if v6["ok"]:
        return _r(WARN, "IPv6 only (no IPv4 connectivity)", **data)
    return _r(FAIL, "no direct internet connectivity", **data)


@timed("tls", "TLS certificate validation", external=True)
def check_tls(ctx: CheckContext) -> CheckResult:
    target = ctx.config.diagnostics.ipv4_probe
    host, _, port = target.rpartition(":")
    context = ssl.create_default_context()
    with socket.create_connection((host, int(port)), timeout=10) as raw:
        try:
            with context.wrap_socket(raw, server_hostname=host) as tls:
                cert = tls.getpeercert() or {}
                version = tls.version()
        except ssl.SSLCertVerificationError as exc:
            return _r(FAIL, f"certificate for {host} failed verification: {exc.verify_message}", host=host)
    not_after = datetime.fromtimestamp(ssl.cert_time_to_seconds(str(cert["notAfter"])), tz=timezone.utc)
    days = (not_after - datetime.now(timezone.utc)).days
    issuer = {str(k): str(v) for rdn in cert.get("issuer", ()) for (k, v) in rdn}  # type: ignore[str-unpack]
    data = {"host": host, "tls_version": version, "issuer": issuer.get("organizationName"),
            "not_after": not_after.isoformat(), "days_remaining": days}
    if days < 7:
        return _r(WARN, f"certificate valid but expires in {days} days", **data)
    return _r(PASS, f"{host}: valid certificate ({version}, issuer {data['issuer']}, {days} days left)", **data)


LOCAL_CHECKS = [check_installation, check_launch, check_proxy_reachable, check_proxy_fail_closed,
                check_dns_delegation, check_background_requests, check_webrtc, check_context_isolation,
                check_profile_isolation, check_permissions]
EXTERNAL_CHECKS = [check_public_ip, check_ip_connectivity, check_tls]
ALL_CHECKS = LOCAL_CHECKS + EXTERNAL_CHECKS

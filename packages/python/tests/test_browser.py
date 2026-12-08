"""Tests that launch a real browser (marker: browser)."""

import json
import subprocess
import sys
import textwrap
import time

import psutil
import pytest

from enigmabrowser import (
    ConfigurationError,
    LaunchError,
    ProfileInUseError,
    ProfileStore,
    launch,
    launch_async,
    launch_persistent_context,
    launch_persistent_context_async,
    processes,
)
from enigmabrowser.diagnostics import DiagnosticSite, TestProxy, run_diagnostics

pytestmark = pytest.mark.browser


@pytest.fixture
def site():
    with DiagnosticSite() as s:
        yield s


def test_launch_basic_and_context_defaults(browser_exe, site):
    with launch(locale="fr-FR", timezone_id="Asia/Tokyo", viewport={"width": 1024, "height": 700}) as browser:
        page = browser.new_page()
        page.goto(site.url("/echo"))
        echo = json.loads(page.inner_text("body"))
        assert echo["headers"]["Accept-Language"].startswith("fr-FR")
        assert page.evaluate("Intl.DateTimeFormat().resolvedOptions().timeZone") == "Asia/Tokyo"
        assert page.viewport_size == {"width": 1024, "height": 700}
        override = browser.new_context(locale="en-GB").new_page()
        assert override.evaluate("navigator.language") == "en-GB"
        usage = browser.resource_usage()
        assert usage and usage["processes"] >= 2 and usage["rss_bytes"] > 0
        run_file = browser._plan.resources.run.path
        assert run_file.exists()
    assert not run_file.exists()
    assert not psutil.pid_exists(usage["pid"]) or psutil.Process(usage["pid"]).status() == psutil.STATUS_ZOMBIE


def test_close_is_idempotent(browser_exe):
    browser = launch()
    browser.close()
    browser.close()


def test_sandbox_cannot_be_disabled_silently(browser_exe):
    with pytest.raises(LaunchError):
        launch(chromium_sandbox=False)
    with pytest.raises(ConfigurationError):
        launch(args=["--disable-web-security"])


def test_http_proxy_with_auth(browser_exe):
    with TestProxy(username="u", password="secret") as proxy:
        with launch(proxy={"server": f"http://127.0.0.1:{proxy.port}", "username": "u", "password": "secret"}) as b:
            page = b.new_page()
            page.goto("http://auth-check.enigma-probe.test/")
            assert json.loads(page.inner_text("body"))["host"] == "auth-check.enigma-probe.test"
    assert any(r.host == "auth-check.enigma-probe.test" for r in proxy.requests)


def test_socks5_auth_via_bridge(browser_exe):
    with TestProxy(username="sockuser", password="sockpass") as proxy:
        with launch(proxy=f"socks5://sockuser:sockpass@127.0.0.1:{proxy.port}") as b:
            assert b._plan.resources.bridge is not None
            assert b._plan.playwright_proxy["server"].startswith("socks5://127.0.0.1:")
            assert "username" not in b._plan.playwright_proxy
            page = b.new_page()
            page.goto("http://bridged.enigma-probe.test/")
            assert "bridged.enigma-probe.test" in page.inner_text("body")
            bridge = b._plan.resources.bridge
        assert bridge._thread is None  # stopped on close
    req = [r for r in proxy.requests if r.host == "bridged.enigma-probe.test"][0]
    assert req.protocol == "socks5-domain" and req.authenticated


def test_no_background_requests(browser_exe):
    """Only the host the page asked for reaches the proxy: no component updates, network time
    queries, search preconnects or other browser-initiated traffic during an idle period."""
    with TestProxy() as proxy:
        with launch(proxy=f"http://127.0.0.1:{proxy.port}") as b:
            page = b.new_page()
            page.goto("http://idle.enigma-probe.test/")
            page.wait_for_timeout(6000)
    assert sorted({r.host for r in proxy.requests}) == ["idle.enigma-probe.test"]


def test_managed_profile_persists_and_applies_prefs(browser_exe, site):
    with ProfileStore() as store:
        proxy_rec = None
        prof = store.create_profile("persist", settings={"locale": "es-ES", "headless": True})
        udd = store.user_data_dir(prof)
    with launch_persistent_context(profile="persist") as ctx:
        assert ctx.profile.id == prof.id
        page = ctx.page()
        page.goto(site.url("/cookie/set?name=keep&value=me&persist=1"))
        assert page.evaluate("navigator.language") == "es-ES"
        assert processes.profile_in_use(prof.id)
        with pytest.raises(ProfileInUseError):
            launch_persistent_context(profile="persist")
    assert not processes.profile_in_use(prof.id)
    prefs = json.loads((udd / "Default" / "Preferences").read_text(encoding="utf-8"))
    assert prefs["profile"]["cookie_controls_mode"] == 1  # survived Chromium's own pref write-back
    assert prefs["webrtc"]["ip_handling_policy"] == "default_public_interface_only"
    with launch_persistent_context(profile="persist") as ctx:
        page = ctx.page()
        page.goto(site.url("/cookie/get"))
        assert "keep=me" in page.inner_text("body")
    with ProfileStore() as store:
        assert store.get_profile("persist").last_launched_at is not None
        assert proxy_rec is None


def test_temporary_profile_is_removed(browser_exe):
    ctx = launch_persistent_context()
    udd = ctx.user_data_dir
    assert udd.exists()
    ctx.close()
    assert not udd.exists()


async def test_async_api(browser_exe, site):
    async with await launch_async(timezone_id="America/New_York") as browser:
        page = await browser.new_page()
        await page.goto(site.url("/echo"))
        assert await page.evaluate("Intl.DateTimeFormat().resolvedOptions().timeZone") == "America/New_York"
    async with await launch_persistent_context_async() as ctx:
        page = await ctx.page()
        await page.goto(site.url("/echo"))
        assert "client" in await page.inner_text("body")


def test_orphan_cleanup_after_owner_killed(browser_exe, tmp_path):
    script = tmp_path / "owner.py"
    script.write_text(textwrap.dedent("""
        import sys, time
        from enigmabrowser import launch
        b = launch()
        print("ready", flush=True)
        time.sleep(600)
    """))
    owner = subprocess.Popen([sys.executable, str(script)], stdout=subprocess.PIPE, text=True)
    try:
        assert owner.stdout.readline().strip() == "ready"
        runs = processes.load_runs()
        # On Windows a venv python.exe is a launcher; the SDK runs in its child process.
        family = {owner.pid} | {p.pid for p in psutil.Process(owner.pid).children(recursive=True)}
        assert len(runs) == 1 and runs[0].owner_pid in family and runs[0].browser_pid
        browser_pid = runs[0].browser_pid
    finally:
        psutil.Process(runs[0].owner_pid).kill()  # simulate a crash: no cleanup code runs
        owner.wait(10)
    time.sleep(1)
    report = processes.cleanup_orphans()
    assert len(report) == 1 and report[0]["run_id"] == runs[0].run_id
    assert processes.load_runs() == []
    deadline = time.time() + 10
    while psutil.pid_exists(browser_pid) and time.time() < deadline:
        time.sleep(0.2)
    assert not psutil.pid_exists(browser_pid)


def test_local_diagnostics_all_pass(browser_exe):
    report = run_diagnostics(executable_path=browser_exe)
    statuses = {r.id: r.status for r in report.results}
    assert statuses.pop("installation") == "skip"  # custom executable
    assert statuses.pop("proxy_reachable") == "skip"  # no proxy
    assert "background_requests" in statuses
    assert set(statuses.values()) == {"pass"}, report.to_dict()


def test_webrtc_check_through_proxy_that_cannot_reach_loopback(browser_exe):
    # A real (remote) proxy cannot reach this machine's 127.0.0.1; the WebRTC check must not depend on it.
    with TestProxy(refuse_loopback=True) as proxy:
        report = run_diagnostics(executable_path=browser_exe, proxy=proxy.server(), only=["webrtc"])
    (result,) = report.results
    assert result.status == "pass", report.to_dict()
    assert result.data["policy"] == "disable_non_proxied_udp"


def test_cli_launch_status_and_graceful_stop(browser_exe):
    with ProfileStore() as store:
        store.create_profile("cli-run", settings={"headless": True})
    proc = subprocess.Popen([sys.executable, "-m", "enigmabrowser.cli", "profiles", "launch", "cli-run"],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        assert "Browser running" in proc.stdout.readline()
        import contextlib
        import io

        from enigmabrowser.cli import main

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            assert main(["profiles", "status", "--json"]) == 0
        status = json.loads(buf.getvalue())
        assert [s["name"] for s in status] == ["cli-run"] and status[0]["usage"]["rss_bytes"] > 0
        browser_pid = status[0]["browser_pid"]
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            assert main(["profiles", "stop", "cli-run", "--json"]) == 0
        assert json.loads(buf.getvalue()) == {"profile_id": status[0]["profile_id"], "action": "stopped", "graceful": True}
        assert proc.wait(20) == 0
        assert processes.load_runs() == []
        deadline = time.time() + 10
        while psutil.pid_exists(browser_pid) and time.time() < deadline:
            time.sleep(0.2)
        assert not psutil.pid_exists(browser_pid)
    finally:
        if proc.poll() is None:
            proc.kill()

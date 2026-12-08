"""Interactive windows started as a plain browser process (enigmabrowser.native) and the HTTP(S) proxy bridge."""

import json
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from enigmabrowser import ProfileInUseError, ProfileStore, processes
from enigmabrowser.bridge import Socks5Bridge, _connect_target
from enigmabrowser.diagnostics import TestProxy
from enigmabrowser.flags import build_native_args
from enigmabrowser.native import accept_languages, launch_native
from enigmabrowser.proxy import ProxyConfig

# ------------------------------------------------------------------ switches


def _switch(args, name):
    return [a for a in args if a.split("=", 1)[0] == name]


def test_native_args_keep_the_browser_quiet_without_automation():
    args = build_native_args(proxy=None, extra_args=["--disable-features=Foo", "--enable-features=Bar"])
    assert "--enable-automation" not in args and "--disable-field-trial-config" in args
    background = "OptimizationHints,NetworkTimeServiceQuerying,AimEnabled,PreconnectToSearch"
    assert _switch(args, "--disable-features") == [f"--disable-features=Foo,{background}"]
    assert _switch(args, "--enable-features") == ["--enable-features=Bar,SkipListAccountsWithoutGaiaCookies"]
    assert "--test-type" not in args  # nothing to hide without a proxy
    with_proxy = build_native_args(proxy=ProxyConfig("socks5", "127.0.0.1", 1080))
    assert _switch(with_proxy, "--host-resolver-rules") and "--test-type" in with_proxy
    assert len(with_proxy) == len(set(with_proxy))


def test_accept_languages():
    assert accept_languages("de-DE") == "de-DE,de"
    assert accept_languages("fr") == "fr"


# ------------------------------------------------------------------ HTTP(S) upstream bridge


def test_connect_target_from_socks_addresses():
    assert _connect_target(bytes([3, 11]) + b"example.org" + (443).to_bytes(2, "big")) == "example.org:443"
    assert _connect_target(bytes([1, 10, 0, 0, 1]) + (80).to_bytes(2, "big")) == "10.0.0.1:80"
    assert _connect_target(bytes([4]) + bytes(15) + b"\x01" + (8080).to_bytes(2, "big")) == "[::1]:8080"


class _Hello(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        body = b"hello through the tunnel"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def _socks_ipv4_get(bridge_port: int, port: int) -> bytes:
    with socket.create_connection(("127.0.0.1", bridge_port), timeout=10) as s:
        s.sendall(b"\x05\x01\x00")
        assert s.recv(2) == b"\x05\x00"
        s.sendall(bytes([5, 1, 0, 1, 127, 0, 0, 1]) + port.to_bytes(2, "big"))
        reply = s.recv(10)
        if reply[1] != 0:
            return reply
        s.sendall(b"GET / HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n")
        data = b""
        while chunk := s.recv(4096):
            data += chunk
        return data


@pytest.fixture
def web():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Hello)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_address[1]
    server.shutdown()


def test_bridge_tunnels_through_an_authenticated_http_proxy(web):
    with TestProxy(username="alice", password="p@ss:word") as upstream:
        with Socks5Bridge(ProxyConfig("http", "127.0.0.1", upstream.port, "alice", "p@ss:word")) as bridge:
            body = _socks_ipv4_get(bridge.port, web)
    assert body.endswith(b"hello through the tunnel")
    req = upstream.requests[0]
    assert (req.protocol, req.host, req.port, req.authenticated) == ("http-connect", "127.0.0.1", web, True)


def test_bridge_reports_rejected_http_proxy_credentials(web):
    with TestProxy(username="alice", password="right") as upstream:
        with Socks5Bridge(ProxyConfig("http", "127.0.0.1", upstream.port, "alice", "wrong")) as bridge:
            reply = _socks_ipv4_get(bridge.port, web)
    assert reply[:2] == b"\x05\x01" and upstream.requests == []


# ------------------------------------------------------------------ real browser


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.mark.browser
def test_native_window_is_a_plain_browser_and_quiet(browser_exe):
    """No automation client and no --enable-automation; the proxy credentials go through the bridge; an idle
    window contacts only the page's host."""
    from playwright.sync_api import sync_playwright

    port = _free_port()
    with TestProxy(username="u", password="pw") as proxy:
        browser = launch_native(url="http://idle.enigma-probe.test/", proxy=f"http://u:pw@127.0.0.1:{proxy.port}",
                                cdp_port=port)
        temp_dir = browser.user_data_dir
        try:
            assert "--enable-automation" not in browser.args and browser.running()
            assert processes.active_runs()[0].browser_pid == browser.pid
            time.sleep(8)
            with sync_playwright() as p:
                page = p.chromium.connect_over_cdp(f"http://127.0.0.1:{port}").contexts[0].pages[0]
                assert page.evaluate("navigator.webdriver") is False
        finally:
            assert browser.close() is True
    assert not browser.running() and processes.active_runs() == []
    assert not temp_dir.exists()
    assert {(r.protocol, r.host, r.authenticated) for r in proxy.requests} == {("http-connect", "idle.enigma-probe.test", True)}


@pytest.mark.browser
def test_native_profile_settings_and_single_use(browser_exe):
    with ProfileStore() as store:
        prof = store.create_profile("native", settings={"locale": "de-DE", "timezone_id": "America/New_York",
                                                        "permissions": ["geolocation"], "viewport": {"width": 900, "height": 700}})
        udd = store.user_data_dir(prof)
    browser = launch_native(profile="native", url="about:blank")
    try:
        assert "--lang=de-DE" in browser.args and "--window-size=900,700" in browser.args
        assert any("permission grants" in n for n in browser.notes)
        assert any("time zone" in n for n in browser.notes) == (sys.platform == "win32")
        assert processes.profile_in_use(prof.id)
        with pytest.raises(ProfileInUseError):
            launch_native(profile="native")
    finally:
        browser.close()
    assert not processes.profile_in_use(prof.id)
    prefs = json.loads((udd / "Default" / "Preferences").read_text(encoding="utf-8"))
    assert prefs["intl"]["accept_languages"] == "de-DE,de" and prefs["profile"]["cookie_controls_mode"] == 1


@pytest.mark.browser
def test_cli_launches_a_native_window_that_profiles_stop_closes(browser_exe):
    from enigmabrowser.cli import main

    with ProfileStore() as store:
        store.create_profile("cli-native")
    proc = subprocess.Popen([sys.executable, "-c", "import sys; from enigmabrowser.cli import main; sys.exit(main())",
                             "profiles", "launch", "cli-native", "--url", "about:blank"],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        deadline = time.monotonic() + 60
        while not processes.active_runs() and time.monotonic() < deadline and proc.poll() is None:
            time.sleep(0.25)
        runs = processes.active_runs()
        assert runs and runs[0].browser_pid, proc.stderr.read() if proc.poll() is not None else "no run record"
        assert main(["profiles", "stop", "cli-native", "--json"]) == 0
        out, err = proc.communicate(timeout=30)
    finally:
        if proc.poll() is None:
            proc.kill()
    assert proc.returncode == 0, err
    assert "Browser running (profile 'cli-native')" in out
    assert processes.active_runs() == []

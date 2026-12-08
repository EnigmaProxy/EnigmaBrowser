import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from enigmabrowser.bridge import Socks5Bridge
from enigmabrowser.diagnostics import TestProxy
from enigmabrowser.errors import ProviderAuthError, ProviderError, ProviderNotSupportedError, ProxyError
from enigmabrowser.providers import GatewayOptions, get_provider, parse_proxy_lines
from enigmabrowser.providers.enigmaproxy import EnigmaProxyProvider
from enigmabrowser.proxy import ProxyConfig

# ------------------------------------------------------------------ bridge


def _socks_get(port: int, host: str, cmd: int = 1) -> bytes:
    with socket.create_connection(("127.0.0.1", port), timeout=10) as s:
        s.sendall(b"\x05\x01\x00")
        assert s.recv(2) == b"\x05\x00"
        name = host.encode()
        s.sendall(bytes([5, cmd, 0, 3, len(name)]) + name + (80).to_bytes(2, "big"))
        reply = s.recv(10)
        if reply[1] != 0:
            return reply
        s.sendall(f"GET / HTTP/1.1\r\nHost: {host}\r\n\r\n".encode())
        data = b""
        while chunk := s.recv(4096):
            data += chunk
        return data


def test_bridge_relays_with_auth_and_remote_dns():
    with TestProxy(username="alice", password="p@ss:word") as upstream:
        cfg = ProxyConfig("socks5", "127.0.0.1", upstream.port, "alice", "p@ss:word")
        with Socks5Bridge(cfg) as bridge:
            body = _socks_get(bridge.port, "abc.enigma-probe.test")
        assert b'"host": "abc.enigma-probe.test"' in body
        req = upstream.requests[0]
        assert (req.protocol, req.host, req.authenticated) == ("socks5-domain", "abc.enigma-probe.test", True)


def test_bridge_reports_bad_credentials():
    with TestProxy(username="alice", password="right") as upstream:
        with Socks5Bridge(ProxyConfig("socks5", "127.0.0.1", upstream.port, "alice", "wrong")) as bridge:
            reply = _socks_get(bridge.port, "x.enigma-probe.test")
    assert reply[:2] == b"\x05\x01"
    assert upstream.requests == []


def test_bridge_refuses_udp_associate():
    with TestProxy(username="a", password="b") as upstream:
        with Socks5Bridge(ProxyConfig("socks5", "127.0.0.1", upstream.port, "a", "b")) as bridge:
            reply = _socks_get(bridge.port, "x.enigma-probe.test", cmd=3)
    assert reply[1] == 0x07


def test_bridge_accepts_socks_and_http_upstreams():
    for scheme in ("socks5", "http", "https"):
        assert Socks5Bridge(ProxyConfig(scheme, "h", 1)).upstream.scheme == scheme
    with pytest.raises(ProxyError):
        Socks5Bridge(ProxyConfig("http", "h", 1)).local_proxy  # not started


# ------------------------------------------------------- gateway builder


@pytest.fixture
def provider():
    return EnigmaProxyProvider(api_key="test")


def test_residential_targeting_format(provider):
    cfg = provider.build_proxy(GatewayOptions("residential", "USERNAME", "PW", country="us", region="Alaska",
                                              city="Juneau"))
    assert cfg.username == "USERNAME-country-US-region-alaska-city-juneau"
    assert (cfg.host, cfg.port, cfg.scheme) == ("presi.enigmaproxy.net", 5000, "http")


def test_residential_sticky_session(provider):
    cfg = provider.build_proxy(GatewayOptions("residential", "U", "P", country="US", session="a1b2c3d4e5f6",
                                              session_minutes=1))
    assert cfg.username == "U-country-US-sid-a1b2c3d4e5f6-ttl-1m"
    auto = provider.build_proxy(GatewayOptions("residential", "U", "P", session_minutes=30))
    sid = auto.username.split("-sid-")[1].split("-ttl-")[0]
    assert len(sid) == 12 and sid.isalnum()
    for value in ("auto", ""):
        named = provider.build_proxy(GatewayOptions("residential", "U", "P", session=value))
        sid = named.username.split("-sid-")[1]
        assert len(sid) == 12 and sid.isalnum()
    with pytest.raises(ProxyError):
        provider.build_proxy(GatewayOptions("residential", "U", "P", session_minutes=241))


def test_budget_residential_format(provider):
    cfg = provider.build_proxy(GatewayOptions("budget_residential", "USERNAME", "P", country="US",
                                              city="Clarksville", session="123456789"))
    assert cfg.username == "USERNAME_country-us_city-Clarksville_session-123456789"
    assert cfg.port == 1337
    with pytest.raises(ProxyError):
        provider.build_proxy(GatewayOptions("budget_residential", "U", "P", country="US", session="12"))


def test_isp_and_datacenter_sessions(provider):
    isp = provider.build_proxy(GatewayOptions("unlimited_isp", "USERNAME", "P", protocol="socks5",
                                              session="Ab12Cd34", session_minutes=300))
    assert isp.username == "USERNAME-session-Ab12Cd34-time-300"
    assert (isp.port, isp.scheme) == (31, "socks5")
    dc = provider.build_proxy(GatewayOptions("datacenter", "U", "P", protocol="socks5"))
    assert dc.port == 666 and dc.username == "U"
    with pytest.raises(ProxyError, match="country"):
        provider.build_proxy(GatewayOptions("datacenter", "U", "P", country="US"))


def test_assigned_products_and_validation(provider):
    for product in ("static_isp", "ipv6"):
        with pytest.raises(ProxyError, match="assigned"):
            provider.build_proxy(GatewayOptions(product, "U", "P"))
    with pytest.raises(ProxyError):
        provider.build_proxy(GatewayOptions("residential", "U", "P", country="U S"))
    with pytest.raises(ProxyError):
        provider.build_proxy(GatewayOptions("residential", "U", "P", city="x"))
    with pytest.raises(ProxyError):
        provider.build_proxy(GatewayOptions("nope", "U", "P"))
    keys = {p.key for p in provider.products()}
    assert keys == {"budget_residential", "residential", "unlimited_isp", "datacenter", "static_isp", "ipv6"}


# --------------------------------------------------------------- API client


class _ApiHandler(BaseHTTPRequestHandler):
    calls: list = []

    def log_message(self, *a):
        pass

    def _reply(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        type(self).calls.append({"method": self.command, "path": self.path,
                                 "auth": self.headers.get("Authorization"), "body": body})
        if self.headers.get("Authorization") != "Bearer good-key":
            self.send_response(401)
            self.end_headers()
            return
        # Shapes as returned by the live API (2026-12-05); values are placeholders.
        payload = {"/api/customer/packages": [{"id": "p1", "product": "isp", "created_at": "2026-01-01T00:00:00.000Z",
                                               "username": "pkguser", "password": "pkgpass"}],
                   "/api/customer/packages/p1": {
                       "packageId": "p1", "product": "isp", "planId": "plan", "subuserId": None, "username": "pkguser",
                       "createdAt": "2026-01-01T00:00:00.000Z", "usedBandwidth": 1, "remainingBandwidth": 3,
                       "inactive": False, "endDate": None, "startDate": None,
                       "proxyList": ["10.0.0.1:8000:ispuser:isppass"],
                       "connection": {"hostname": "gw.example", "port_http": 80, "port_socks": 1080,
                                      "format": "user:pass@ip:port"}},
                   "/api/customer/proxy": {"packageId": "p1", "product": "residential", "planId": "plan",
                                           "proxies": ["presi.enigmaproxy.net:5000:u1:p1", "presi.enigmaproxy.net:5000:u2:p2"]},
                   "/api/customer/residential/countries": [{"code": "US", "name": "United States"}],
                   "/api/customer/residential/states?country_code=US": [{"code": "new+york", "name": "new+york"}],
                   "/api/customer/residential/cities?country_code=US&state=new%2Byork": [
                       {"code": "buffalo", "name": "buffalo"}]}
        status = 200 if self.path in payload else 404
        reply = payload.get(self.path, {"error": "Package not found"})
        if self.command == "POST" and json.loads(body).get("packageId") == "bad-request":
            status, reply = 400, {"error": "Invalid request", "details": {"qty": ["Number must be less than or equal to 100"]}}
        data = json.dumps(reply).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST = _reply


@pytest.fixture
def api():
    _ApiHandler.calls = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), _ApiHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def test_api_requests_match_documentation(api):
    client = EnigmaProxyProvider(api_key="good-key", base_url=api)
    assert client.list_packages()[0]["id"] == "p1"
    assert client.get_package("p1")["packageId"] == "p1"
    payload = client.generate_proxies("p1", protocol="http", country="US", session=True, quantity=2)
    proxies = parse_proxy_lines(payload)
    assert [p.username for p in proxies] == ["u1", "u2"]
    post = _ApiHandler.calls[-1]
    assert post["method"] == "POST" and post["path"] == "/api/customer/proxy"
    assert json.loads(post["body"]) == {"packageId": "p1", "protocol": "http", "format": "host:port:username:password",
                                        "session": True, "qty": 2, "country": "us"}
    assert all(c["auth"] == "Bearer good-key" for c in _ApiHandler.calls)


def test_typed_api_views(api):
    from enigmabrowser.providers import GenerateOptions

    client = EnigmaProxyProvider(api_key="good-key", base_url=api)
    [summary] = client.packages()
    assert (summary.id, summary.product, summary.username, summary.detailed) == ("p1", "isp", "pkguser", False)
    assert "pkgpass" not in json.dumps(summary.to_dict()) and summary.to_dict(include_secrets=True)["password"] == "pkgpass"
    detail = client.package("p1")
    assert detail.active is True and detail.bandwidth_used_fraction == 0.25
    assert detail.connection is not None and detail.connection.port_socks == 1080
    assert [p.server for p in detail.proxies] == ["http://10.0.0.1:8000"]
    assert "isppass" not in json.dumps(detail.to_dict())
    generated = client.generate(GenerateOptions("p1", quantity=2, country="de", state="berlin", session=True,
                                                session_time=30, fast_mode=True))
    assert generated.product == "residential" and [p.password for p in generated.proxies] == ["p1", "p2"]
    assert json.loads(_ApiHandler.calls[-1]["body"]) == {
        "packageId": "p1", "protocol": "http", "format": "host:port:username:password", "qty": 2, "session": True,
        "country": "de", "state": "berlin", "sessionTime": 30, "fastMode": True}
    with pytest.raises(ProviderError, match="Package not found"):
        client.package("missing")
    with pytest.raises(ProviderError, match="qty: Number must be less than or equal to 100"):
        client.generate(GenerateOptions("bad-request"))
    calls = len(_ApiHandler.calls)
    with pytest.raises(ProviderError, match="quantity"):
        client.generate(GenerateOptions("p1", quantity=101))
    assert len(_ApiHandler.calls) == calls  # rejected before any request


def test_api_errors(api):
    with pytest.raises(ProviderAuthError):
        EnigmaProxyProvider(api_key="bad", base_url=api).list_packages()
    client = EnigmaProxyProvider(api_key="good-key", base_url=api)
    with pytest.raises(ProviderError):
        client.get_package("../../etc")
    with pytest.raises(ProviderNotSupportedError):
        client.get_balance()
    with pytest.raises(ProviderNotSupportedError):
        client.get_usage("p1")
    assert client.capabilities() == {"list_packages": True, "get_package": True, "generate_proxies": True,
                                     "locations": True, "get_balance": False, "get_usage": False}
    with pytest.raises(ProviderError):
        EnigmaProxyProvider(api_key="k", base_url="http://enigmaproxy.net")


def test_missing_api_key_has_guidance():
    with pytest.raises(ProviderAuthError) as info:
        EnigmaProxyProvider().list_packages()
    assert "customer-api" in (info.value.hint or "")


def test_mock_only_when_enabled(monkeypatch):
    assert not get_provider().is_mock
    monkeypatch.setenv("ENIGMABROWSER_PROVIDER_MOCK", "1")
    mock = get_provider()
    assert mock.is_mock and all(p["mock"] is True for p in mock.list_packages())
    assert mock.get_package("MOCKRESI")["mock"] is True


def test_parse_proxy_lines_is_conservative():
    assert parse_proxy_lines({"a": 1}) == []
    assert parse_proxy_lines(["not a proxy at all"]) == []
    assert len(parse_proxy_lines("h:1:u:p\nh:2:u:p\n")) == 2


def test_location_requests(api):
    from enigmabrowser.providers import enigmaproxy as ep

    ep._location_cache.clear()
    client = EnigmaProxyProvider(api_key="good-key", base_url=api)
    assert [c.code for c in client.countries("residential")] == ["US"]
    assert [s.label for s in client.states("residential", "us")] == ["New York"]
    assert [c.code for c in client.cities("residential", "us", "new+york")] == ["buffalo"]
    paths = [c["path"] for c in _ApiHandler.calls]
    assert paths == ["/api/customer/residential/countries", "/api/customer/residential/states?country_code=US",
                     "/api/customer/residential/cities?country_code=US&state=new%2Byork"]
    client.countries("residential")  # served from the cache
    assert len(_ApiHandler.calls) == 3
    EnigmaProxyProvider(api_key="other-key", base_url=api)  # a different key never reads another key's cache entry
    with pytest.raises(ProviderError, match="residential, budget_residential"):
        client.countries("isp")
    with pytest.raises(ProviderError, match="two-letter"):
        client.states("residential", "usa")
    with pytest.raises(ProviderError, match="no state targeting"):
        client.states("budget_residential", "us")
    assert len(_ApiHandler.calls) == 3  # invalid queries never reach the API

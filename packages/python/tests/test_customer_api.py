import json

import pytest

from enigmabrowser.cli import main
from enigmabrowser.errors import ProviderError
from enigmabrowser.providers import GenerateOptions, Package, formats, parse_proxy_line
from enigmabrowser.providers.customer_api import format_proxy_line, parse_generated

# Line shapes as returned by the live API for each requested format (values are placeholders).
LIVE_LINES = {
    "host:port:username:password": "gw.example:1337:user_country-us:secret",
    "username:password@host:port": "user_country-us:secret@gw.example:1337",
    "host:port@username:password": "gw.example:1337@user_country-us:secret",
    "username:password:host:port": "user_country-us:secret:gw.example:1337",
    "host:port:username:password:type": "gw.example:1337:user_country-us:secret:rotating",
}


def test_formats_come_from_the_spec():
    assert set(formats()) == set(LIVE_LINES)


@pytest.mark.parametrize("fmt", sorted(LIVE_LINES))
def test_parse_each_format(fmt):
    proxy = parse_proxy_line(LIVE_LINES[fmt], format=fmt)
    assert (proxy.scheme, proxy.host, proxy.port, proxy.username, proxy.password) == \
        ("http", "gw.example", 1337, "user_country-us", "secret")
    assert format_proxy_line(proxy, fmt) == LIVE_LINES[fmt]


def test_socks5_prefix_and_passwords_with_colons():
    proxy = parse_proxy_line("socks5://gw.example:1338:u:p", protocol="http")
    assert proxy.scheme == "socks5" and proxy.port == 1338
    assert parse_proxy_line("gw.example:1:u:pa:ss").password == "pa:ss"
    assert parse_proxy_line("u:pa@ss@gw.example:1", format="username:password@host:port").password == "pa@ss"
    with pytest.raises(ProviderError, match="does not match"):
        parse_proxy_line("garbage", format="host:port:username:password")
    with pytest.raises(ProviderError, match="does not match"):
        parse_proxy_line("gw.example:port:u:p")


def test_generate_options_validation():
    body = GenerateOptions("PKG", protocol="socks5", format="username:password@host:port", quantity=100,
                           country="US", city="new_york", lifetime="1h", http3=True).payload()
    assert body == {"packageId": "PKG", "protocol": "socks5", "format": "username:password@host:port", "qty": 100,
                    "session": False, "country": "us", "city": "new_york", "lifetime": "1h", "http3": True}
    for bad in (dict(protocol="https"), dict(format="host"), dict(quantity=0), dict(quantity=101),
                dict(quantity=True), dict(country="usa"), dict(city="a b"), dict(session_time=10),
                dict(session=True, session_time=0), dict(lifetime="1 h")):
        with pytest.raises(ProviderError):
            GenerateOptions("PKG", **bad).payload()


def test_package_parsing_is_defensive():
    pkg = Package.from_api({"packageId": "X", "inactive": None, "usedBandwidth": "lots", "proxyList": ["bad", 5],
                            "connection": "n/a"})
    assert pkg.active is None and pkg.used_bandwidth is None and pkg.connection is None
    assert pkg.unparsed_proxies == 2 and pkg.bandwidth_used_fraction is None
    assert Package.from_api({"packageId": "Y", "inactive": True}).active is False
    with pytest.raises(ProviderError):
        Package.from_api({"product": "isp"})
    with pytest.raises(ProviderError):
        parse_generated({"error": "x"}, GenerateOptions("X"))


def run(capsys, *argv):
    code = main(list(argv))
    out, err = capsys.readouterr()
    return code, out, err


@pytest.fixture
def mock_api(monkeypatch):
    monkeypatch.setenv("ENIGMABROWSER_PROVIDER_MOCK", "1")


def test_cli_packages_redacts_by_default(capsys, mock_api):
    code, out, err = run(capsys, "enigmaproxy", "packages")
    assert code == 0 and "MOCKRESI" in out and "mockpass" not in out and "mock provider" in err
    data = json.loads(run(capsys, "enigmaproxy", "packages", "--json")[1])
    assert data[0]["has_password"] is True and "password" not in data[0]
    data = json.loads(run(capsys, "enigmaproxy", "packages", "--json", "--show-credentials")[1])
    assert data[0]["password"] == "mockpass"
    code, out, _ = run(capsys, "enigmaproxy", "package", "MOCKISP1")
    assert code == 0 and "Assigned IPs (2):" in out and "mockpass" not in out and "127.0.0.1:9100" in out
    assert "SOCKS5 port:        9200" in out and "Bandwidth used:" not in out and "Gateway:" not in out
    code, out, _ = run(capsys, "enigmaproxy", "package", "MOCKRESN")
    assert code == 0 and "Bandwidth used:" in out and "Status:             active" in out
    code, _, err = run(capsys, "enigmaproxy", "package", "NOPE")
    assert code != 0 and "Package not found" in err


def test_cli_generate_and_save(capsys, mock_api, memory_keyring):
    code, out, err = run(capsys, "enigmaproxy", "generate", "--package", "MOCKRESN", "--qty", "2",
                         "--format", "username:password@host:port", "--country", "de", "--session-time", "10")
    assert code == 0 and out.count("***") == 2 and "mockpass" not in out
    code, out, _ = run(capsys, "enigmaproxy", "generate", "--package", "MOCKRESI", "--protocol", "socks5",
                       "--json", "--save", "eu")
    data = json.loads(out)
    assert data["saved"] == ["eu"] and data["proxies"][0].startswith("socks5://mockuser:***@")
    listed = json.loads(run(capsys, "proxy", "list", "--json")[1])
    assert [(p["name"], p["provider"], p["has_password"]) for p in listed] == [("eu", "enigmaproxy", True)]
    assert "mockpass" in memory_keyring.store.values()
    code, _, err = run(capsys, "enigmaproxy", "generate", "--package", "MOCKRESI", "--save", "eu")
    assert code != 0 and "already in use" in err
    code, _, err = run(capsys, "enigmaproxy", "generate", "--package", "MOCKRESI", "--qty", "101")
    assert code != 0 and "quantity" in err


def test_cli_formats(capsys):
    code, out, _ = run(capsys, "enigmaproxy", "formats")
    assert code == 0 and out.split("\n")[0] == "host:port:username:password"



def test_proxy_import_from_stdin(capsys, monkeypatch, memory_keyring):
    import io

    lines = "socks5://u1:p%3A1@gw.example:1338\nhttp://u2:p2@gw.example:1337\n\n"
    monkeypatch.setattr("sys.stdin", io.StringIO(lines))
    code, out, _ = run(capsys, "proxy", "import", "--prefix", "imp", "--stdin", "--provider", "enigmaproxy",
                       "--package", "PKG", "--product", "budget_residential", "--country", "us", "--json")
    assert code == 0 and json.loads(out) == {"saved": ["imp-1", "imp-2"], "profiles": []} and "p2" not in out
    listed = {p["name"]: p for p in json.loads(run(capsys, "proxy", "list", "--json")[1])}
    assert listed["imp-1"]["server"] == "socks5://gw.example:1338" and listed["imp-1"]["provider"] == "enigmaproxy"
    assert listed["imp-2"]["provider_meta"] == {"package_id": "PKG", "product": "budget_residential", "country": "us",
                                                "source": "import"}
    assert {"p:1", "p2"} <= set(memory_keyring.store.values())
    # names taken -> nothing saved; a bad line -> nothing saved
    monkeypatch.setattr("sys.stdin", io.StringIO("http://a:b@h.example:1\nhttp://c:d@h.example:2\n"))
    code, _, err = run(capsys, "proxy", "import", "--prefix", "imp", "--stdin")
    assert code == 6 and "already in use" in err
    monkeypatch.setattr("sys.stdin", io.StringIO("http://a:b@h.example:1\nnot a proxy\n"))
    code, _, err = run(capsys, "proxy", "import", "--prefix", "new", "--stdin")
    assert code == 6 and "line 2" in err
    assert len(json.loads(run(capsys, "proxy", "list", "--json")[1])) == 2


# ------------------------------------------------------------------ locations

def test_location_rules_follow_the_spec():
    from enigmabrowser.providers import check_targeting, location_product_for, location_products, targeting_for

    assert location_products() == ("residential", "budget_residential")
    assert location_product_for("residential_new") == "residential"
    assert location_product_for("budget_residential") == "budget_residential"
    # Packages whose product is literally "residential", and every other product, cannot choose a location.
    for product in ("residential", "premium_residential", "enterprise_residential", "isp", None):
        assert location_product_for(product) is None and not any(targeting_for(product).values())
        with pytest.raises(ProviderError, match="cannot choose a location"):
            check_targeting(product, GenerateOptions("X", country="us"))
        check_targeting(product, GenerateOptions("X"))  # no targeting asked: fine
    assert targeting_for("budget_residential") == {"country": True, "state": False, "city": True}
    with pytest.raises(ProviderError, match="state"):
        check_targeting("budget_residential", GenerateOptions("X", country="us", state="alabama"))
    check_targeting("residential_new", GenerateOptions("X", country="us", state="new+york", city="buffalo"))


def test_location_codes_from_the_live_lists_are_accepted():
    for code in ("new+york", "brake+(unterweser)", "burgdorf,+hanover", "reichenbach/vogtland", "ft.+pierce",
                 "BeverlyHills", "baden-wurttemberg"):
        assert GenerateOptions("X", country="us", city=code).payload()["city"] == code
    for bad in ("-x", "a:b", "a@b", "a b", "", "x" * 65):
        with pytest.raises(ProviderError):
            GenerateOptions("X", country="us", city=bad).payload()
    with pytest.raises(ProviderError, match="needs a country"):
        GenerateOptions("X", state="new+york").payload()


def test_location_labels_and_resolution():
    from enigmabrowser.providers.customer_api import Location, parse_locations, resolve_location

    locs = parse_locations([{"code": "new+york", "name": "new+york"}, {"code": "alexandercity", "name": "Alexander City"},
                            {"code": "DE", "name": "Germany"}, {"bad": 1}, {"code": "x"}])
    assert [loc.label for loc in locs] == ["New York", "Alexander City", "Germany", "X"]
    assert resolve_location("NEW YORK", locs, "state").code == "new+york"
    assert resolve_location("alexander city", locs, "city").code == "alexandercity"
    assert resolve_location("germany", locs, "country").code == "DE"
    with pytest.raises(ProviderError) as info:
        resolve_location("new yrok", locs, "state")
    assert "New York (new+york)" in (info.value.hint or "")
    with pytest.raises(ProviderError, match="no city"):
        resolve_location("x", [], "city")
    assert Location("BeverlyHills", "BeverlyHills").label == "BeverlyHills"


def test_cli_locations_and_targeting_checks(capsys, mock_api):
    code, out, _ = run(capsys, "enigmaproxy", "locations", "states", "--product", "residential", "--country", "us")
    assert code == 0 and "new+york" in out and "New York" in out
    data = json.loads(run(capsys, "enigmaproxy", "locations", "cities", "--package", "MOCKRESN", "--country", "us",
                          "--state", "new+york", "--json")[1])
    assert data == [{"code": "buffalo", "name": "buffalo", "label": "Buffalo"}]
    code, _, err = run(capsys, "enigmaproxy", "locations", "countries", "--package", "MOCKISP1")
    assert code != 0 and "cannot choose a location" in err
    code, _, err = run(capsys, "enigmaproxy", "locations", "cities", "--product", "budget_residential",
                       "--country", "us", "--state", "x")
    assert code != 0 and "no states" in err
    code, _, err = run(capsys, "enigmaproxy", "locations", "states", "--product", "residential", "--country", "usa")
    assert code != 0 and "two-letter" in err
    # generate: names become codes; unsupported targeting is refused before any proxy is generated
    code, out, _ = run(capsys, "enigmaproxy", "generate", "--package", "MOCKRESN", "--country", "united states",
                       "--state", "new york", "--city", "Buffalo", "--json")
    assert code == 0 and json.loads(out)["count"] == 1
    code, _, err = run(capsys, "enigmaproxy", "generate", "--package", "MOCKBUDG", "--country", "us", "--state", "x")
    assert code != 0 and "do not support state" in err
    code, _, err = run(capsys, "enigmaproxy", "generate", "--package", "MOCKRESI", "--country", "us")
    assert code != 0 and "cannot choose a location" in err
    code, _, err = run(capsys, "enigmaproxy", "generate", "--package", "MOCKBUDG", "--country", "us", "--city", "nowhere")
    assert code != 0 and "unknown city" in err
    code, _, _ = run(capsys, "enigmaproxy", "generate", "--package", "MOCKRESI", "--country", "us", "--no-location-check")
    assert code == 0


# ------------------------------------------------------------------ status and ISP (assigned IPs)

# Shapes of live package details (2026-12-06); values are placeholders.
LIVE_ISP = {"packageId": "ISP1", "product": "isp", "planId": "acct_x", "username": "user_1", "createdAt": "2026-12-01T12:27:59.213Z",
            "usedBandwidth": 0, "remainingBandwidth": 0, "inactive": False, "startDate": "2026-12-01T12:27:57.795Z",
            "endDate": "2026-12-31T12:27:56.000Z", "proxyList": ["203.0.113.8:61234:user_1:pw", "203.0.113.9:61234:user_1:pw"],
            "connection": {"hostname": "dc.example", "port_http": 61234, "port_socks": 62234, "format": "user:pw@ip:port"}}
LIVE_ENDED_ISP = {"packageId": "ISP0", "product": "isp", "username": "u", "usedBandwidth": None, "remainingBandwidth": None,
                  "inactive": None, "endDate": None, "startDate": None, "proxyList": [], "connection": None}


def test_package_status():
    from datetime import datetime, timezone

    now = datetime(2026, 12, 6, tzinfo=timezone.utc)
    assert Package.from_api(LIVE_ISP).status(now) == ("active", None)
    assert Package.from_api(LIVE_ISP).status(datetime(2027, 1, 1, tzinfo=timezone.utc)) == ("expired", "ended 2026-12-31")
    assert Package.from_api(LIVE_ENDED_ISP).status(now) == ("expired", "no IPs assigned")
    assert Package.from_api({**LIVE_ISP, "inactive": True}).status(now)[0] == "expired"
    resi = {"packageId": "R", "product": "residential_new", "usedBandwidth": 10, "remainingBandwidth": 0, "proxyList": []}
    assert Package.from_api(resi).status(now) == ("used_up", "no bandwidth left")
    assert Package.from_api({**resi, "remainingBandwidth": 0.5}).status(now) == ("active", None)
    # Missing values are not guessed: no bandwidth figure and no end date -> active
    assert Package.from_api({"packageId": "P", "product": "premium_residential"}).status(now) == ("active", None)
    assert Package.from_api({**resi, "endDate": "not a date"}).status(now)[0] == "used_up"
    summary = Package.from_api({"id": "S", "product": "isp"})
    assert summary.status()[0] == "unknown" and summary.to_dict()["status"] == "unknown"
    data = Package.from_api(LIVE_ISP).to_dict()
    assert data["assigned_ips"] is True and data["socks5_port"] == 62234 and "pw" not in json.dumps(data)


def test_assigned_proxies_of_isp_packages():
    pkg = Package.from_api(LIVE_ISP)
    http = pkg.assigned_proxies()
    assert [p.url() for p in http] == ["http://user_1:pw@203.0.113.8:61234", "http://user_1:pw@203.0.113.9:61234"]
    socks = pkg.assigned_proxies("socks5")
    assert [(p.scheme, p.host, p.port) for p in socks] == [("socks5", "203.0.113.8", 62234), ("socks5", "203.0.113.9", 62234)]
    # connection.hostname is never used for ISP
    assert all("dc.example" not in p.url() for p in http + socks)
    with pytest.raises(ProviderError, match="no IPs assigned"):
        Package.from_api(LIVE_ENDED_ISP).assigned_proxies()
    with pytest.raises(ProviderError, match="no SOCKS5 port"):
        Package.from_api({**LIVE_ISP, "connection": None}).assigned_proxies("socks5")
    with pytest.raises(ProviderError, match="no SOCKS5 port"):  # a line on another port: SOCKS5 port unknown for it
        Package.from_api({**LIVE_ISP, "proxyList": ["203.0.113.8:1000:u:p"]}).assigned_proxies("socks5")
    with pytest.raises(ProviderError, match="no assigned IPs"):
        Package.from_api({"packageId": "R", "product": "residential_new"}).assigned_proxies()


def test_generate_refuses_isp_packages():
    # The live API answers ISP packages with gateway lines that are not the package's IPs.
    payload = {"packageId": "ISP1", "product": "isp", "proxies": ["resi.example:12321:user_1:pw"]}
    with pytest.raises(ProviderError, match="ISP package") as exc:
        parse_generated(payload, GenerateOptions("ISP1"))
    assert "proxies --package" in (exc.value.hint or "")


def test_cli_isp_proxies_and_package_status(capsys, mock_api, memory_keyring):
    code, out, err = run(capsys, "enigmaproxy", "proxies", "--package", "MOCKISP1")
    assert code == 0 and out.splitlines() == ["http://mockisp:***@127.0.0.1:9100", "http://mockisp:***@127.0.0.2:9100"]
    data = json.loads(run(capsys, "enigmaproxy", "proxies", "--package", "MOCKISP1", "--protocol", "socks5",
                          "--json", "--show-passwords", "--save", "isp")[1])
    assert data["proxies"] == ["socks5://mockisp:mockpass@127.0.0.1:9200", "socks5://mockisp:mockpass@127.0.0.2:9200"]
    assert data["saved"] == ["isp-1", "isp-2"]
    code, _, err = run(capsys, "enigmaproxy", "proxies", "--package", "MOCKISPX")
    assert code != 0 and "no IPs assigned" in err
    code, _, err = run(capsys, "enigmaproxy", "proxies", "--package", "MOCKRESN")
    assert code != 0 and "no assigned IPs" in err
    code, _, err = run(capsys, "enigmaproxy", "generate", "--package", "MOCKISP1")
    assert code != 0 and "ISP package" in err

    listed = json.loads(run(capsys, "enigmaproxy", "packages", "--details", "--json")[1])
    states = {p["id"]: p["status"] for p in listed}
    assert states == {"MOCKRESI": "active", "MOCKISP1": "active", "MOCKRESN": "active", "MOCKBUDG": "active", "MOCKISPX": "expired"}
    assert "mockpass" not in json.dumps(listed)
    code, out, err = run(capsys, "enigmaproxy", "packages", "--active")
    assert code == 0 and "MOCKISPX" not in out and "MOCKISP1" in out and "1 expired or used-up package hidden" in err


def test_packages_detailed_keeps_entries_whose_details_fail(monkeypatch):
    from enigmabrowser.providers.mock import MockEnigmaProxyProvider

    provider = MockEnigmaProxyProvider()
    real = provider.get_package

    def flaky(package_id):
        if package_id == "MOCKBUDG":
            raise ProviderError("EnigmaProxy API error HTTP 500: boom")
        return real(package_id)

    monkeypatch.setattr(provider, "get_package", flaky)
    rows = provider.packages_detailed()
    assert [p.id for p, _ in rows] == ["MOCKRESI", "MOCKISP1", "MOCKRESN", "MOCKBUDG", "MOCKISPX"]
    failed = {p.id: (p.status()[0], e) for p, e in rows if e}
    assert failed == {"MOCKBUDG": ("unknown", "EnigmaProxy API error HTTP 500: boom")}

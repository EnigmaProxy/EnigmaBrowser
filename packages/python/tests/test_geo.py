"""Matching a profile's language and time zone to its proxy's exit location (enigmabrowser.geo)."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from enigmabrowser import ConfigurationError, LaunchError, ProfileStore, ProxyError
from enigmabrowser.config import load_config, save_config
from enigmabrowser.diagnostics import TestProxy
from enigmabrowser.geo import lookup_exit_location, matching_locale, matching_timezone, parse_location

US_ZONES = ["America/Chicago", "America/Denver", "America/Los_Angeles", "America/New_York", "America/Phoenix",
            "Pacific/Honolulu"]

# Shaped like freeipapi.com's response (field names as documented and as observed live on 2026-12-06).
ATLANTA = {"ipAddress": "203.0.113.7", "countryCode": "US", "countryName": "United States", "regionName": "Georgia",
           "cityName": "Atlanta", "latitude": 33.749, "longitude": -84.388, "timeZones": US_ZONES, "languages": ["en"]}
GERMANY = {"ipAddress": "198.51.100.9", "countryCode": "DE", "countryName": "Germany", "regionName": "Lower Saxony",
           "cityName": "Celle", "latitude": 52.62, "longitude": 10.08,
           "timeZones": ["Europe/Berlin", "Europe/Busingen"], "languages": ["de"]}


# ------------------------------------------------------------------ matching


def test_locale_is_first_language_and_country():
    assert matching_locale("DE", ["de"]) == "de-DE"
    assert matching_locale("CH", ["de", "fr", "it"]) == "de-CH"
    assert matching_locale("US", []) is None
    assert matching_locale("xx", ["en"]) is None


def test_time_zone_comes_from_the_coordinates_not_the_country_list():
    assert matching_timezone(US_ZONES, 47.61, -122.33) == "America/Los_Angeles"  # Seattle
    assert matching_timezone(US_ZONES, 32.80, -94.72) == "America/Chicago"  # east Texas
    # Germany lists two zones; the coordinates pick Berlin
    assert matching_timezone(["Europe/Berlin", "Europe/Busingen"], 52.62, 10.08) == "Europe/Berlin"


def test_time_zone_without_coordinates_only_for_single_zone_countries():
    assert matching_timezone(["Europe/Paris"]) == "Europe/Paris"
    assert matching_timezone(US_ZONES) is None
    # coordinates outside the country's zones (an inaccurate location) are not trusted
    assert matching_timezone(["Europe/Paris"], 40.71, -74.0) == "Europe/Paris"
    assert matching_timezone(US_ZONES, 48.85, 2.35) is None


def test_parse_location():
    loc = parse_location(ATLANTA)
    assert (loc.ip, loc.locale, loc.timezone_id, loc.notes) == ("203.0.113.7", "en-US", "America/New_York", [])
    assert loc.summary() == "Atlanta, Georgia, United States (exit IP 203.0.113.7)"
    vague = parse_location({**ATLANTA, "latitude": None, "longitude": None})
    assert vague.timezone_id is None and "time zones of United States" in vague.notes[0]
    for bad in ([], {"countryCode": "US"}, {"ipAddress": "1.2.3.4"}, {"ipAddress": "nope", "countryCode": "US"}):
        with pytest.raises(ProxyError):
            parse_location(bad)


def test_endpoint_must_be_https():
    from enigmabrowser.config import Config

    with pytest.raises(ConfigurationError):
        Config(geo_endpoint="http://example.com/json").validate()
    Config(geo_endpoint="https://example.com/json").validate()
    Config(geo_endpoint="http://127.0.0.1:8080/json").validate()  # loopback, for tests


# ------------------------------------------------------------------ lookup through a proxy


class _Geo(BaseHTTPRequestHandler):
    body = GERMANY

    def do_GET(self):  # noqa: N802
        data = json.dumps(self.body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


@pytest.fixture
def geo_endpoint():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Geo)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://localhost:{server.server_address[1]}/api/v1/json"
    server.shutdown()


@pytest.mark.parametrize("scheme", ["http", "socks5"])
def test_lookup_goes_through_the_proxy(geo_endpoint, scheme):
    with TestProxy(username="alice", password="p@ss:word") as upstream:
        loc = lookup_exit_location(f"{scheme}://alice:p%40ss%3Aword@127.0.0.1:{upstream.port}", endpoint=geo_endpoint)
    assert (loc.country_code, loc.locale, loc.timezone_id) == ("DE", "de-DE", "Europe/Berlin")
    [req] = upstream.requests
    # the host name is sent to the proxy unresolved, and the proxy authenticated the request
    assert req.host == "localhost" and req.authenticated
    assert req.protocol == ("http-connect" if scheme == "http" else "socks5-domain")


@pytest.mark.parametrize("scheme", ["http", "socks5"])
def test_lookup_reports_rejected_credentials(geo_endpoint, scheme):
    with TestProxy(username="alice", password="right") as upstream:
        with pytest.raises(ProxyError, match="rejected the credentials"):
            lookup_exit_location(f"{scheme}://alice:wrong@127.0.0.1:{upstream.port}", endpoint=geo_endpoint)
    assert upstream.requests == []


# ------------------------------------------------------------------ profiles


def _profile_with_proxy(name, proxy_port, **settings):
    with ProfileStore() as store:
        rec = store.add_proxy(f"{name}-proxy", f"http://u:pw@127.0.0.1:{proxy_port}")
        return store.create_profile(name, proxy_id=rec.id, settings={"match_proxy_location": True, **settings})


def _use_endpoint(url):
    cfg = load_config()
    cfg.geo_endpoint = url
    save_config(cfg)


def test_profile_fills_only_empty_settings(geo_endpoint):
    from enigmabrowser.launcher import _match_proxy_location, _persistent_inputs

    _use_endpoint(geo_endpoint)
    with TestProxy(username="u", password="pw") as upstream:
        _profile_with_proxy("geo", upstream.port, locale="fr-FR")
        inputs = _persistent_inputs(None, "geo", None, None, None, None, None, None, None, None, None, None, None)
        _match_proxy_location(inputs)
    assert inputs["locale"] == "fr-FR"  # the profile's own value wins
    assert inputs["timezone_id"] == "Europe/Berlin"
    assert inputs["location"].country_code == "DE" and len(upstream.requests) == 1


def test_matching_is_off_by_default_and_sends_nothing(geo_endpoint):
    from enigmabrowser.launcher import _match_proxy_location, _persistent_inputs

    _use_endpoint(geo_endpoint)
    with TestProxy(username="u", password="pw") as upstream:
        with ProfileStore() as store:
            rec = store.add_proxy("plain-proxy", f"http://u:pw@127.0.0.1:{upstream.port}")
            store.create_profile("plain", proxy_id=rec.id)
        inputs = _persistent_inputs(None, "plain", None, None, None, None, None, None, None, None, None, None, None)
        _match_proxy_location(inputs)
    assert inputs["location"] is None and inputs["locale"] is None and upstream.requests == []


def test_failed_lookup_stops_the_launch():
    from enigmabrowser.launcher import _match_proxy_location, _persistent_inputs

    with TestProxy(username="u", password="pw") as upstream:
        _profile_with_proxy("geo-down", upstream.port)
    _use_endpoint("http://127.0.0.1:9/api/v1/json")  # proxy is gone and nothing listens there
    inputs = _persistent_inputs(None, "geo-down", None, None, None, None, None, None, None, None, None, None, None)
    with pytest.raises(LaunchError, match="could not look up the proxy's location"):
        _match_proxy_location(inputs)
    with ProfileStore() as store:
        store.create_profile("geo-noproxy", settings={"match_proxy_location": True})
    inputs = _persistent_inputs(None, "geo-noproxy", None, None, None, None, None, None, None, None, None, None, None)
    with pytest.raises(LaunchError, match="has no proxy"):
        _match_proxy_location(inputs)


def test_cli_locate_and_profile_flag(geo_endpoint, capsys):
    from enigmabrowser.cli import main

    _use_endpoint(geo_endpoint)
    with TestProxy(username="u", password="pw") as upstream:
        assert main(["proxy", "locate", f"http://u:pw@127.0.0.1:{upstream.port}", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert (out["locale"], out["timezone_id"], out["ip"]) == ("de-DE", "Europe/Berlin", "198.51.100.9")
    assert main(["profiles", "create", "flagged", "--match-proxy-location", "on"]) == 0
    with ProfileStore() as store:
        assert store.get_profile("flagged").settings.match_proxy_location is True


@pytest.mark.browser
def test_native_window_uses_the_matched_language(browser_exe, geo_endpoint):
    from enigmabrowser.native import launch_native

    _use_endpoint(geo_endpoint)
    with TestProxy(username="u", password="pw") as upstream:
        _profile_with_proxy("geo-window", upstream.port)
        browser = launch_native(profile="geo-window", url="about:blank")
        try:
            assert "--lang=de-DE" in browser.args
            assert any("proxy exits in Celle, Lower Saxony, Germany" in n for n in browser.notes)
        finally:
            browser.close()

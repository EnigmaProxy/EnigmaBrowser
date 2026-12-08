import pytest

from enigmabrowser import ConfigurationError, ProxyError, parse_proxy
from enigmabrowser.config import Config, get_value, load_config, save_config, set_value
from enigmabrowser.flags import build_args, privacy_preferences, validate_user_args, write_preferences
from enigmabrowser.proxy import ProxyConfig
from enigmabrowser.settings import ProfileSettings


@pytest.mark.parametrize(
    "value, expected",
    [
        ("http://proxy.example.com:8080", ("http", "proxy.example.com", 8080, None, None)),
        ("socks5://u:p%40ss@1.2.3.4:1080", ("socks5", "1.2.3.4", 1080, "u", "p@ss")),
        ("socks5h://u:p@host:1", ("socks5", "host", 1, "u", "p")),
        ("https://[2001:db8::1]:443", ("https", "2001:db8::1", 443, None, None)),
        ("presi.enigmaproxy.net:5000:user-country-US:pa:ss", ("http", "presi.enigmaproxy.net", 5000, "user-country-US", "pa:ss")),
        ("host:3128", ("http", "host", 3128, None, None)),
        ("user:pw@host:3128", ("http", "host", 3128, "user", "pw")),
    ],
)
def test_parse_proxy_forms(value, expected):
    cfg = parse_proxy(value)
    assert (cfg.scheme, cfg.host, cfg.port, cfg.username, cfg.password) == expected


def test_parse_proxy_mapping_matches_playwright_shape():
    cfg = parse_proxy({"server": "http://proxy.example.com:8080", "username": "USERNAME", "password": "PASSWORD"})
    assert cfg.to_playwright() == {"server": "http://proxy.example.com:8080", "username": "USERNAME", "password": "PASSWORD"}


@pytest.mark.parametrize("bad", ["", "ftp://h:1", "http://h", "http://h:0", "http://h:70000", "h", "http://h:1/path",
                                 "http://bad host:1", "http://h:1?x=1"])
def test_parse_proxy_rejects_invalid(bad):
    with pytest.raises(ProxyError):
        parse_proxy(bad)


def test_password_never_in_repr():
    cfg = parse_proxy("http://user:secret@h:1")
    assert "secret" not in repr(cfg)
    assert "secret" not in cfg.redacted()
    assert cfg.url() == "http://user:secret@h:1"


def test_socks5_auth_requires_bridge():
    assert parse_proxy("socks5://u:p@h:1").requires_bridge
    assert not parse_proxy("socks5://h:1").requires_bridge
    assert not parse_proxy("http://u:p@h:1").requires_bridge


def test_build_args_with_proxy_blocks_local_dns_and_udp():
    args = build_args(proxy=ProxyConfig("http", "gw.example", 8080))
    assert "--force-webrtc-ip-handling-policy=disable_non_proxied_udp" in args
    rules = [a for a in args if a.startswith("--host-resolver-rules=")][0]
    assert rules.startswith("--host-resolver-rules=MAP * ~NOTFOUND")
    assert "EXCLUDE gw.example" in rules


def test_build_args_without_proxy():
    args = build_args(proxy=None)
    assert "--force-webrtc-ip-handling-policy=default_public_interface_only" in args
    assert not any(a.startswith("--host-resolver-rules") for a in args)
    with pytest.raises(ConfigurationError):
        build_args(proxy=None, block_local_dns=True)


@pytest.mark.parametrize("arg", ["--no-sandbox", "--disable-web-security", "--ignore-certificate-errors",
                                 "--remote-debugging-address=0.0.0.0", "--user-data-dir=x"])
def test_insecure_args_rejected(arg):
    with pytest.raises(ConfigurationError):
        validate_user_args([arg])


def test_insecure_args_allowed_with_opt_in():
    assert validate_user_args(["--no-sandbox"], allow_insecure=True) == ["--no-sandbox"]
    with pytest.raises(ConfigurationError):
        validate_user_args(["--user-data-dir=x"], allow_insecure=True)


def test_write_preferences_merges(tmp_path):
    pref = tmp_path / "Default" / "Preferences"
    pref.parent.mkdir(parents=True)
    pref.write_text('{"profile": {"name": "kept"}, "other": 1}')
    write_preferences(tmp_path, privacy_preferences(webrtc_policy="disable_non_proxied_udp"))
    import json

    data = json.loads(pref.read_text())
    assert data["profile"] == {"name": "kept", "cookie_controls_mode": 1}
    assert data["other"] == 1
    assert data["webrtc"]["ip_handling_policy"] == "disable_non_proxied_udp"


def test_config_roundtrip_and_validation(isolated_home):
    cfg = load_config()
    assert cfg.release_source == "chrome-for-testing"
    cfg = set_value(cfg, "diagnostics.stun_servers", "stun:a:1, stun:b:2")
    cfg = set_value(cfg, "auto_install", "false")
    save_config(cfg)
    again = load_config()
    assert get_value(again, "diagnostics.stun_servers") == ["stun:a:1", "stun:b:2"]
    assert again.auto_install is False
    with pytest.raises(ConfigurationError):
        set_value(again, "nope", "1")
    with pytest.raises(ConfigurationError):
        set_value(again, "release_source", "enigmabrowser")  # requires manifest settings
    (isolated_home / "config.json").write_text('{"bogus": true}')
    with pytest.raises(ConfigurationError):
        load_config()


@pytest.mark.parametrize("settings", [{"locale": "english"}, {"timezone_id": "Not A Zone"},
                                      {"viewport": {"width": 10, "height": 10}}, {"permissions": ["telepathy"]},
                                      {"webrtc_policy": "leak"}, {"args": ["--no-sandbox"]}, {"unknown": 1}])
def test_profile_settings_validation(settings):
    with pytest.raises(ConfigurationError):
        ProfileSettings.from_dict(settings)


def test_profile_settings_valid():
    s = ProfileSettings.from_dict({"locale": "pt-BR", "timezone_id": "America/Sao_Paulo",
                                   "viewport": {"width": 1366, "height": 768}, "permissions": ["geolocation"]})
    assert s.viewport == {"width": 1366, "height": 768}
    assert isinstance(Config().diagnostics.ip_endpoints, list)


def test_build_args_disables_background_traffic_and_merges_features():
    args = build_args(proxy=None)
    for switch in ("--disable-background-networking", "--disable-component-update", "--disable-sync"):
        assert switch in args
    merged = build_args(proxy=None, extra_args=["--disable-features=Translate"])
    assert merged[-1] == ("--disable-features=Translate,OptimizationHints,NetworkTimeServiceQuerying,"
                          "AimEnabled,PreconnectToSearch")

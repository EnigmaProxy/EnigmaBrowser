"""One profile per saved proxy: `--profiles` on `proxy import`, `enigmaproxy generate --save` and
`enigmaproxy proxies --save`."""

import io
import json

from enigmabrowser import ProfileStore
from enigmabrowser.cli import main

LINES = "gw.example.net:8000:user-a:pw-a\ngw.example.net:8000:user-b:pw-b\n"


def _import(monkeypatch, *flags, lines=LINES):
    monkeypatch.setattr("sys.stdin", io.StringIO(lines))
    return main(["proxy", "import", "--prefix", "de", "--stdin", "--provider", "enigmaproxy", *flags])


def test_import_creates_a_profile_per_proxy(monkeypatch, capsys):
    assert _import(monkeypatch, "--profiles", "--folder", "EnigmaProxy PKG00001", "--match-proxy-location",
                   "--json") == 0
    out = json.loads(capsys.readouterr().out)
    assert out == {"saved": ["de-1", "de-2"], "profiles": ["de-1", "de-2"]}
    with ProfileStore() as store:
        for name in ("de-1", "de-2"):
            prof, proxy = store.get_profile(name), store.get_proxy(name)
            assert prof.proxy_id == proxy.id and prof.folder == "EnigmaProxy PKG00001"
            assert prof.settings.match_proxy_location is True
        assert store.resolve_proxy("de-2").password == "pw-b"


def test_import_without_profiles_is_unchanged(monkeypatch, capsys):
    assert _import(monkeypatch, "--json") == 0
    assert json.loads(capsys.readouterr().out) == {"saved": ["de-1", "de-2"], "profiles": []}
    with ProfileStore() as store:
        assert store.list_profiles() == []


def test_taken_profile_name_saves_nothing(monkeypatch, memory_keyring):
    with ProfileStore() as store:
        store.create_profile("de-2")
    assert _import(monkeypatch, "--profiles") != 0
    with ProfileStore() as store:
        assert store.list_proxies() == [] and [p.name for p in store.list_profiles()] == ["de-2"]


def test_failure_part_way_removes_everything(monkeypatch, memory_keyring):
    from enigmabrowser.store import ProfileStore as Store

    real = Store.create_profile
    calls = {"n": 0}

    def flaky(self, name, **kwargs):
        calls["n"] += 1
        if calls["n"] == 2:
            raise OSError("disk full")
        return real(self, name, **kwargs)

    monkeypatch.setattr(Store, "create_profile", flaky)
    assert _import(monkeypatch, "--profiles") != 0  # the CLI reports the error and exits non-zero
    with ProfileStore() as store:
        assert store.list_proxies() == [] and store.list_profiles() == []
    assert memory_keyring.store == {}  # the saved passwords were deleted again


def test_profile_flags_need_profiles_and_save(monkeypatch):
    assert _import(monkeypatch, "--folder", "x") != 0
    monkeypatch.setenv("ENIGMABROWSER_PROVIDER_MOCK", "1")
    assert main(["enigmaproxy", "generate", "--package", "MOCKBUDG", "--profiles"]) != 0
    with ProfileStore() as store:
        assert store.list_proxies() == [] and store.list_profiles() == []


def test_generate_and_isp_proxies_create_profiles(monkeypatch, capsys):
    monkeypatch.setenv("ENIGMABROWSER_PROVIDER_MOCK", "1")
    assert main(["enigmaproxy", "generate", "--package", "MOCKBUDG", "--qty", "2", "--session", "--save", "budg",
                 "--profiles", "--match-proxy-location", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["profiles"] == ["budg-1", "budg-2"]
    assert main(["enigmaproxy", "proxies", "--package", "MOCKISP1", "--save", "isp", "--profiles", "--json"]) == 0
    isp = json.loads(capsys.readouterr().out)["profiles"]
    assert isp and all(name.startswith("isp") for name in isp)
    with ProfileStore() as store:
        names = {p.name: p for p in store.list_profiles()}
        assert names["budg-1"].settings.match_proxy_location is True
        assert names[isp[0]].settings.match_proxy_location is False
        assert all(p.proxy_id for p in names.values())


def test_rotating_generate_warns(monkeypatch, capsys):
    monkeypatch.setenv("ENIGMABROWSER_PROVIDER_MOCK", "1")
    assert main(["enigmaproxy", "generate", "--package", "MOCKBUDG", "--qty", "1", "--save", "rot", "--profiles"]) == 0
    assert "these proxies rotate" in capsys.readouterr().err

import pytest

from enigmabrowser import ProfileError, ProfileNotFoundError, ProfileStore, ProxyError
from enigmabrowser.errors import SecretStoreError
from enigmabrowser.secrets import get_secret, proxy_secret_key, set_secret


@pytest.fixture
def store(isolated_home):
    with ProfileStore() as s:
        yield s


def test_profile_crud(store):
    p = store.create_profile("Shop QA", folder="clients/acme", tags=["qa", "eu", "qa"],
                             settings={"locale": "de-DE", "timezone_id": "Europe/Berlin"})
    assert p.tags == ["qa", "eu"]
    assert store.user_data_dir(p).is_dir()
    assert store.get_profile("Shop QA").id == p.id
    assert store.get_profile(p.id).settings.locale == "de-DE"
    with pytest.raises(ProfileError):
        store.create_profile("Shop QA")
    updated = store.update_profile(p.id, name="Shop QA 2", settings={"viewport": {"width": 1280, "height": 720}})
    assert updated.name == "Shop QA 2"
    assert updated.settings.locale == "de-DE" and updated.settings.viewport == {"width": 1280, "height": 720}
    store.delete_profile("Shop QA 2")
    with pytest.raises(ProfileNotFoundError):
        store.get_profile(p.id)
    assert not store.profile_dir(p).exists()


def test_list_search_filter_sort(store):
    store.create_profile("beta", folder="a", tags=["x"])
    store.create_profile("Alpha", folder="b", tags=["y"], notes="100% match_me")
    store.create_profile("gamma", folder="a")
    assert [p.name for p in store.list_profiles()] == ["Alpha", "beta", "gamma"]
    assert [p.name for p in store.list_profiles(folder="a")] == ["beta", "gamma"]
    assert [p.name for p in store.list_profiles(tag="y")] == ["Alpha"]
    assert [p.name for p in store.list_profiles(search="match_me")] == ["Alpha"]
    assert [p.name for p in store.list_profiles(search="%")] == ["Alpha"]  # % is literal
    assert store.folders() == ["a", "b"]
    with pytest.raises(ProfileError):
        store.list_profiles(sort="nope")


@pytest.mark.parametrize("bad", ["", " ", "a/b", "x" * 65, "tab\tname"])
def test_invalid_names(store, bad):
    with pytest.raises(ProfileError):
        store.create_profile(bad)


def test_proxy_passwords_live_in_keyring(store, memory_keyring):
    rec = store.add_proxy("resi", "http://user:s3cret@presi.enigmaproxy.net:5000")
    assert rec.has_password
    row = store._conn.execute("SELECT * FROM proxies WHERE id = ?", (rec.id,)).fetchone()
    assert "s3cret" not in " ".join(str(v) for v in tuple(row))
    assert get_secret(proxy_secret_key(rec.id)) == "s3cret"
    assert store.resolve_proxy("resi").password == "s3cret"
    store.delete_proxy("resi")
    assert get_secret(proxy_secret_key(rec.id)) is None
    with pytest.raises(ProxyError):
        store.get_proxy("resi")


def test_missing_keyring_secret_is_an_error(store, memory_keyring):
    rec = store.add_proxy("p", "socks5://u:pw@h:1080")
    memory_keyring.store.clear()
    with pytest.raises(ProxyError, match="missing"):
        store.resolve_proxy(rec.id)


def test_profile_with_proxy_export_import(store):
    proxy = store.add_proxy("dc", "http://user:pw@dc.enigmaproxy.net:777", provider="enigmaproxy",
                            provider_meta={"product": "datacenter"})
    store.create_profile("p1", tags=["t"], proxy_id=proxy.id, settings={"locale": "fr-FR"})
    data = store.export_profile("p1")
    assert "pw" not in str(data["proxy"].values())
    assert data["proxy"]["username"] == "user"
    imported = store.import_profile(data, name="p1-copy")
    assert imported.settings.locale == "fr-FR" and imported.proxy_id == proxy.id
    with pytest.raises(ProfileError):
        store.import_profile({"format": "other"})


def test_duplicate_copies_data_without_locks(store):
    p = store.create_profile("src")
    udd = store.user_data_dir(p)
    (udd / "Default").mkdir()
    (udd / "Default" / "Cookies").write_bytes(b"cookie-db")
    (udd / "SingletonLock").write_text("lock")
    clone = store.duplicate_profile("src", "dst", copy_data=True)
    cdir = store.user_data_dir(clone)
    assert (cdir / "Default" / "Cookies").read_bytes() == b"cookie-db"
    assert not (cdir / "SingletonLock").exists()
    empty = store.duplicate_profile("src", "dst2")
    assert not (store.user_data_dir(empty) / "Default").exists()


def test_activity_log(store):
    store.create_profile("logged")
    entries = store.recent_activity()
    assert entries[0]["message"] == "created profile logged"


def test_secret_validation():
    with pytest.raises(SecretStoreError):
        set_secret("Bad Key!", "v")
    with pytest.raises(SecretStoreError):
        set_secret("ok", "")


def test_env_override_for_api_key(monkeypatch):
    monkeypatch.setenv("ENIGMAPROXY_API_KEY", "from-env")
    assert get_secret("provider:enigmaproxy:api_key") == "from-env"
    assert get_secret("provider:enigmaproxy:api_key", use_env=False) is None

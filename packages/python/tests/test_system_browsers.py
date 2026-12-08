"""Browsers installed on the computer (Chrome, Edge, Brave, ...) as an alternative to the managed runtime."""

import json
import sys

import pytest

from enigmabrowser import config as config_mod
from enigmabrowser import installer as install_mod
from enigmabrowser import paths, system_browsers
from enigmabrowser.cli import main
from enigmabrowser.errors import BrowserNotInstalledError


def _exe(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"MZ")
    return path


@pytest.fixture
def fake_pc(tmp_path, monkeypatch):
    """Edge in one place and Brave in another; detect() sees only these."""
    edge = _exe(tmp_path / "pf86" / "Microsoft" / "Edge" / "Application" / "msedge.exe")
    brave = _exe(tmp_path / "pf" / "BraveSoftware" / "Brave-Browser" / "Application" / "brave.exe")
    (edge.parent / "158.0.4370.61").mkdir()
    (edge.parent / "158.0.4370.45.deleting").mkdir()  # left behind by an update: not a version
    (edge.parent / "158.0.4370.9").mkdir()
    candidates = [("chrome", str(tmp_path / "missing" / "chrome.exe")), ("edge", str(edge)), ("brave", str(brave)),
                  ("edge", str(edge))]  # the same browser found twice (e.g. registry and folder) is listed once
    monkeypatch.setattr(system_browsers, "_candidates", lambda: candidates)
    return {"edge": edge, "brave": brave}


@pytest.fixture
def managed(tmp_path):
    """A managed Chrome for Testing runtime record, as `enigmabrowser install` writes it."""
    directory = paths.browsers_dir() / "chrome-for-testing-158.0.8127.107-win64"
    exe = _exe(directory / "chrome-win64" / "chrome.exe")
    record = {"source": "chrome-for-testing", "channel": "Stable", "version": "158.0.8127.107", "platform": "win64",
              "directory": str(directory), "executable": "chrome-win64/chrome.exe", "url": "https://example.invalid/x.zip",
              "archive_sha256": "0" * 64, "executable_sha256": "0" * 64, "installed_at": "2026-12-06T00:00:00+00:00"}
    (directory / install_mod.INSTALL_RECORD).write_text(json.dumps(record), encoding="utf-8")
    return exe


def test_detect_lists_each_installed_browser_once(fake_pc):
    found = {b.id: b for b in system_browsers.detect()}
    assert set(found) == {"edge", "brave"}
    assert found["edge"].name == "Microsoft Edge" and found["edge"].path == str(fake_pc["edge"])
    if sys.platform == "win32":
        assert found["edge"].version == "158.0.4370.61"  # highest version folder; the .deleting one is ignored
    assert any("usage-ping.brave.com" in n for n in found["brave"].notes)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows install folders")
def test_windows_locations_and_registry(tmp_path, monkeypatch):
    chrome = _exe(tmp_path / "local" / "Google" / "Chrome" / "Application" / "chrome.exe")
    beta = _exe(tmp_path / "custom" / "Google" / "Chrome Beta" / "Application" / "chrome.exe")
    other = _exe(tmp_path / "portable" / "vivaldi.exe")
    monkeypatch.setenv("ProgramFiles", str(tmp_path / "pf"))
    monkeypatch.setenv("ProgramFiles(x86)", str(tmp_path / "pf86"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setattr(system_browsers, "_windows_app_paths",
                        lambda: [("chrome", str(beta)), ("vivaldi", str(other)), ("chrome", str(chrome))])
    found = {b.id: b.path for b in system_browsers.detect()}
    assert found == {"chrome": str(chrome), "chrome-beta": str(beta), "vivaldi": str(other)}


def test_use_system_then_back_to_managed(fake_pc, managed, capsys, monkeypatch):
    monkeypatch.delenv(install_mod.EXECUTABLE_ENV, raising=False)
    assert main(["browsers", "use", "--system", "edge"]) == 0
    assert config_mod.load_config().executable_path == str(fake_pc["edge"])
    assert install_mod.resolve_executable() == fake_pc["edge"]
    capsys.readouterr()

    assert main(["browsers", "system", "--json"]) == 0
    listed = {b["id"]: b["in_use"] for b in json.loads(capsys.readouterr().out)}
    assert listed == {"edge": True, "brave": False}
    assert main(["version", "--json"]) == 0
    active = json.loads(capsys.readouterr().out)["active_browser"]
    assert active["kind"] == "system" and active["id"] == "edge" and active["source"] == "config"

    # Choosing a managed runtime clears the installed-browser choice.
    assert main(["browsers", "use", "158.0.8127.107"]) == 0
    assert config_mod.load_config().executable_path is None
    assert install_mod.resolve_executable() == managed
    capsys.readouterr()
    assert main(["version", "--json"]) == 0
    active = json.loads(capsys.readouterr().out)["active_browser"]
    assert active["kind"] == "managed" and active["name"] == "Chrome for Testing" and active["exists"]


def test_use_needs_exactly_one_choice_and_a_known_id(fake_pc, capsys):
    assert main(["browsers", "use"]) != 0
    assert main(["browsers", "use", "158", "--system", "edge"]) != 0
    with pytest.raises(BrowserNotInstalledError, match="chrome"):
        system_browsers.find("chrome")
    assert main(["browsers", "use", "--system", "chrome"]) != 0
    assert "installed: edge, brave" in capsys.readouterr().err
    assert config_mod.load_config().executable_path is None


def test_environment_variable_wins_and_is_reported(fake_pc, monkeypatch, capsys):
    monkeypatch.setenv(install_mod.EXECUTABLE_ENV, str(fake_pc["brave"]))
    assert main(["browsers", "use", "--system", "edge"]) == 0
    assert "takes precedence" in capsys.readouterr().err
    active = system_browsers.active_browser()
    assert active["source"] == "environment" and active["id"] == "brave"


def test_custom_path_and_missing_browser(tmp_path, monkeypatch, fake_pc):
    monkeypatch.delenv(install_mod.EXECUTABLE_ENV, raising=False)
    cfg = config_mod.load_config()
    cfg.executable_path = str(tmp_path / "gone" / "chrome.exe")
    config_mod.save_config(cfg)
    active = system_browsers.active_browser()
    assert active["kind"] == "custom" and active["exists"] is False


# ------------------------------------------------------------------ per-profile browser


def _inputs(name):
    from enigmabrowser import ProfileStore

    with ProfileStore() as store:
        return {"prof": store.get_profile(name)}


def test_profile_browser_setting_is_validated():
    from enigmabrowser import ProfileStore
    from enigmabrowser.errors import ConfigurationError

    with ProfileStore() as store:
        assert store.create_profile("a", settings={"browser": "edge"}).settings.browser == "edge"
        assert store.create_profile("b", settings={"browser": "chrome-for-testing"}).settings.browser
        with pytest.raises(ConfigurationError, match="unknown browser"):
            store.create_profile("c", settings={"browser": "firefox"})


def test_profile_browser_wins_over_the_defaults(fake_pc, managed, monkeypatch):
    from enigmabrowser import ProfileStore
    from enigmabrowser.launcher import _profile_executable

    with ProfileStore() as store:
        store.create_profile("on-edge", settings={"browser": "edge"})
        store.create_profile("on-cft", settings={"browser": "chrome-for-testing"})
        store.create_profile("default")
    cfg = config_mod.load_config()
    cfg.executable_path = str(fake_pc["brave"])  # app default: Brave
    config_mod.save_config(cfg)
    monkeypatch.setenv(install_mod.EXECUTABLE_ENV, str(fake_pc["brave"]))

    assert _profile_executable(_inputs("on-edge"), None, False) == str(fake_pc["edge"])
    assert _profile_executable(_inputs("on-cft"), None, False) == str(managed)
    assert _profile_executable(_inputs("default"), None, False) is None  # resolve_executable's usual order
    assert _profile_executable(_inputs("on-edge"), "C:/explicit/chrome.exe", False) == "C:/explicit/chrome.exe"
    assert _profile_executable({"prof": None}, None, False) is None


def test_missing_profile_browser_stops_the_launch(fake_pc):
    from enigmabrowser import ProfileStore, launch_persistent_context
    from enigmabrowser.launcher import _profile_executable

    with ProfileStore() as store:
        store.create_profile("on-chrome", settings={"browser": "chrome"})
        store.create_profile("on-cft", settings={"browser": "chrome-for-testing"})
    with pytest.raises(BrowserNotInstalledError, match="'on-chrome' runs in Google Chrome, which is not installed"):
        _profile_executable(_inputs("on-chrome"), None, False)
    with pytest.raises(BrowserNotInstalledError, match="Chrome for Testing"):
        _profile_executable(_inputs("on-cft"), None, False)  # no runtime and no auto-install
    with pytest.raises(BrowserNotInstalledError, match="Google Chrome"):
        launch_persistent_context(profile="on-chrome", auto_install=False)


def test_cli_sets_and_clears_the_profile_browser(capsys):
    from enigmabrowser import ProfileStore

    assert main(["profiles", "create", "p1", "--browser", "brave"]) == 0
    with ProfileStore() as store:
        assert store.get_profile("p1").settings.browser == "brave"
    assert main(["profiles", "update", "p1", "--browser", ""]) == 0
    with ProfileStore() as store:
        assert store.get_profile("p1").settings.browser is None
    assert main(["profiles", "create", "p2", "--browser", "opera"]) != 0


def test_brave_close_warning_is_off_unless_the_profile_chose(tmp_path):
    from pathlib import Path

    from enigmabrowser.flags import write_preferences
    from enigmabrowser.native import _has_pref, _is_brave

    assert _is_brave(Path("C:/x/brave.exe")) and _is_brave(Path("/Applications/Brave Browser.app/Contents/MacOS/Brave Browser"))
    assert not _is_brave(Path("C:/x/msedge.exe"))
    assert not _has_pref(tmp_path, "brave", "enable_window_closing_confirm")
    write_preferences(tmp_path, {"brave": {"enable_window_closing_confirm": True}})
    assert _has_pref(tmp_path, "brave", "enable_window_closing_confirm")

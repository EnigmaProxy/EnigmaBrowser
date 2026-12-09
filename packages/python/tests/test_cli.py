import io
import json

import pytest

from enigmabrowser import __version__
from enigmabrowser.cli import main


def run(capsys, *argv):
    code = main(list(argv))
    out, err = capsys.readouterr()
    return code, out, err


def test_version_json(capsys):
    code, out, _ = run(capsys, "version", "--json")
    data = json.loads(out)
    assert code == 0 and data["sdk"] == __version__ and data["browser"] is None


def test_version_reports_executable_override(capsys, monkeypatch, tmp_path):
    exe = str(tmp_path / "chrome.exe")
    monkeypatch.delenv("ENIGMABROWSER_EXECUTABLE_PATH", raising=False)
    assert json.loads(run(capsys, "version", "--json")[1])["executable_override"] is None
    assert run(capsys, "config", "set", "executable_path", exe)[0] == 0
    assert json.loads(run(capsys, "version", "--json")[1])["executable_override"] == exe
    monkeypatch.setenv("ENIGMABROWSER_EXECUTABLE_PATH", "from-env")
    assert json.loads(run(capsys, "version", "--json")[1])["executable_override"] == "from-env"


def test_config_commands(capsys):
    assert run(capsys, "config", "set", "log_level", "debug")[0] == 0
    code, out, _ = run(capsys, "config", "get", "log_level")
    assert out.strip() == "debug"
    code, _, err = run(capsys, "config", "set", "missing.key", "1")
    assert code == 2 and "unknown configuration key" in err


def test_secret_via_stdin(capsys, monkeypatch, memory_keyring):
    monkeypatch.setattr("sys.stdin", io.StringIO("api-key-value\n"))
    assert run(capsys, "config", "set-secret", "provider:enigmaproxy:api_key", "--stdin")[0] == 0
    assert "api-key-value" in memory_keyring.store.values()
    assert run(capsys, "config", "has-secret", "provider:enigmaproxy:api_key")[1].strip() == "present"


def test_profiles_lifecycle(capsys, tmp_path):
    assert run(capsys, "profiles", "create", "demo", "--folder", "team", "--tag", "a", "--locale", "en-GB",
               "--viewport", "1280x800")[0] == 0
    code, out, _ = run(capsys, "profiles", "list", "--json")
    items = json.loads(out)
    assert items[0]["name"] == "demo" and items[0]["running"] is False
    assert items[0]["settings"]["viewport"] == {"width": 1280, "height": 800}
    assert run(capsys, "profiles", "update", "demo", "--timezone", "Europe/London", "--name", "demo2")[0] == 0
    export = tmp_path / "p.json"
    assert run(capsys, "profiles", "export", "demo2", "-o", str(export))[0] == 0
    assert run(capsys, "profiles", "import", str(export), "--name", "demo3")[0] == 0
    code, out, _ = run(capsys, "profiles", "show", "demo3")
    assert json.loads(out)["settings"]["timezone_id"] == "Europe/London"
    assert run(capsys, "profiles", "delete", "demo3", "--yes")[0] == 0
    code, _, err = run(capsys, "profiles", "show", "demo3")
    assert code == 7 and "not found" in err
    code, _, err = run(capsys, "profiles", "create", "bad", "--permission", "telepathy")
    assert code == 2


def test_proxy_build_and_save(capsys, monkeypatch, memory_keyring):
    monkeypatch.setattr("sys.stdin", io.StringIO("gw-pass\n"))
    code, out, _ = run(capsys, "proxy", "build", "--product", "residential", "--username", "me", "--country", "de",
                       "--city", "berlin", "--password-stdin", "--save", "de-resi")
    assert code == 0 and "gw-pass" not in out
    code, out, _ = run(capsys, "proxy", "list", "--json")
    saved = json.loads(out)[0]
    assert saved["username"] == "me-country-DE-city-berlin" and saved["has_password"]
    assert "gw-pass" in memory_keyring.store.values()


def test_proxy_add_password_stdin_alone(capsys, monkeypatch, memory_keyring):
    monkeypatch.setattr("sys.stdin", io.StringIO("stdin-pass\n"))
    code, out, _ = run(capsys, "proxy", "add", "p1", "http://user@proxy.example.com:8080", "--password-stdin")
    assert code == 0 and "stored in OS credential store" in out and "stdin-pass" not in out
    assert "stdin-pass" in memory_keyring.store.values()
    monkeypatch.setattr("sys.stdin", io.StringIO("x\n"))
    code, _, err = run(capsys, "proxy", "add", "p2", "http://user:inline@proxy.example.com:8080", "--password-stdin")
    assert code == 6 and "already contains a password" in err
    code, _, err = run(capsys, "proxy", "add", "p3", "http://proxy.example.com:8080", "--password-stdin")
    assert code == 6 and "requires a username" in err


def test_proxy_test_hints_saved_name(capsys):
    code, _, err = run(capsys, "proxy", "test", "p1")
    assert code == 6 and "--saved p1" in err


def test_proxy_build_rejects_unsupported(capsys, monkeypatch):
    monkeypatch.setattr("sys.stdin", io.StringIO("pw\n"))
    code, _, err = run(capsys, "proxy", "build", "--product", "datacenter", "--username", "me", "--country", "us",
                       "--password-stdin")
    assert code == 6 and "country" in err


def test_enigmaproxy_products_and_missing_key(capsys):
    code, out, _ = run(capsys, "enigmaproxy", "products", "--json")
    assert code == 0 and {p["key"] for p in json.loads(out)} >= {"residential", "datacenter"}
    code, _, err = run(capsys, "enigmaproxy", "packages")
    assert code == 9 and "API key" in err


def test_browsers_list_empty_and_cleanup(capsys):
    assert run(capsys, "browsers", "list", "--json")[1].strip() == "[]"
    code, out, _ = run(capsys, "cleanup", "--json")
    assert code == 0 and json.loads(out) == []


def test_usage_error_exit_code():
    with pytest.raises(SystemExit) as exc:
        main(["profiles"])
    assert exc.value.code == 2


def test_rpc_mode(monkeypatch, capsys, memory_keyring):
    requests = [
        {"id": 1, "argv": ["version", "--json"]},
        {"id": 2, "argv": ["config", "set-secret", "provider:enigmaproxy:api_key", "--stdin"], "stdin": "k-123\n"},
        {"id": 3, "argv": ["profiles", "launch", "x"]},
        {"id": 4, "argv": ["profiles", "show", "missing"]},
        {"id": 5, "argv": ["nonsense"]},
    ]
    monkeypatch.setattr("sys.stdin", io.StringIO("\n".join(json.dumps(r) for r in requests) + "\n"))
    assert main(["rpc"]) == 0
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert lines[0]["id"] == 1 and lines[0]["code"] == 0 and json.loads(lines[0]["stdout"])["sdk"] == __version__
    assert lines[1]["code"] == 0 and "k-123" in memory_keyring.store.values()
    assert lines[2]["code"] == 2 and "not allowed" in lines[2]["stderr"]
    assert lines[3]["id"] == 4 and lines[3]["code"] == 7 and "not found" in lines[3]["stderr"]
    assert lines[4]["code"] == 2


def test_installation_check_skips_custom_executable(monkeypatch, tmp_path):
    from enigmabrowser.diagnostics import run_diagnostics

    exe = tmp_path / "chrome.exe"
    exe.write_bytes(b"")
    monkeypatch.setenv("ENIGMABROWSER_EXECUTABLE_PATH", str(exe))
    report = run_diagnostics(only=["installation"])
    assert [(r.id, r.status) for r in report.results] == [("installation", "skip")]
    monkeypatch.delenv("ENIGMABROWSER_EXECUTABLE_PATH")
    report = run_diagnostics(only=["installation"])
    assert report.results[0].status == "fail"  # nothing installed in the test home

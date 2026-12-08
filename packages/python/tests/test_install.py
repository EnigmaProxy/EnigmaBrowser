import base64
import hashlib
import json
import os
import threading
import zipfile
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from enigmabrowser import installer as install_mod
from enigmabrowser.config import Config
from enigmabrowser.errors import BrowserNotInstalledError, InstallError, IntegrityError
from enigmabrowser.platforms import platform_key


class _Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


@pytest.fixture
def file_server(tmp_path):
    root = tmp_path / "srv"
    root.mkdir()
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(_Quiet, directory=str(root)))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield root, f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def _make_release(root, base_url, *, key, tamper_archive=False, bad_signature=False):
    archive = root / "enigmabrowser.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("enigmabrowser/enigmabrowser.exe", b"MZ-not-really-a-browser")
        zf.writestr("enigmabrowser/resources/data.bin", b"x" * 100)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    manifest = {
        "schema": 1, "product": "EnigmaBrowser", "channel": "stable", "version": "158.0.0.1-eb1",
        "artifacts": [{"platform": platform_key(), "url": f"{base_url}/enigmabrowser.zip", "sha256": digest,
                       "size": archive.stat().st_size, "executable": "enigmabrowser/enigmabrowser.exe"}],
    }
    raw = json.dumps(manifest).encode()
    (root / "manifest.json").write_bytes(raw)
    signature = key.sign(raw if not bad_signature else raw + b" ")
    (root / "manifest.json.sig").write_text(base64.b64encode(signature).decode())
    if tamper_archive:
        with zipfile.ZipFile(archive, "a") as zf:
            zf.writestr("enigmabrowser/evil.dll", b"payload")
    public = key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return Config(release_source="enigmabrowser", manifest_url=f"{base_url}/manifest.json",
                  manifest_public_key=base64.b64encode(public).decode())


def test_signed_manifest_install(file_server):
    root, url = file_server
    cfg = _make_release(root, url, key=Ed25519PrivateKey.generate())
    inst = install_mod.install(config=cfg)
    assert inst.signature_verified
    assert inst.version == "158.0.0.1-eb1"
    assert inst.executable_path.read_bytes() == b"MZ-not-really-a-browser"
    assert install_mod.default_installation().key == inst.key
    install_mod.verify_installation(inst)
    # idempotent
    assert install_mod.install(config=cfg).installed_at == inst.installed_at
    # tamper detection
    inst.executable_path.write_bytes(b"modified")
    with pytest.raises(IntegrityError):
        install_mod.verify_installation(inst)
    install_mod.uninstall(inst.version)
    assert install_mod.installed() == []


def test_bad_signature_rejected(file_server):
    root, url = file_server
    cfg = _make_release(root, url, key=Ed25519PrivateKey.generate(), bad_signature=True)
    with pytest.raises(IntegrityError, match="signature"):
        install_mod.install(config=cfg)
    assert install_mod.installed() == []


def test_wrong_key_rejected(file_server):
    root, url = file_server
    cfg = _make_release(root, url, key=Ed25519PrivateKey.generate())
    other = Ed25519PrivateKey.generate().public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    cfg.manifest_public_key = base64.b64encode(other).decode()
    with pytest.raises(IntegrityError):
        install_mod.install(config=cfg)


def test_archive_hash_mismatch_rejected(file_server):
    root, url = file_server
    cfg = _make_release(root, url, key=Ed25519PrivateKey.generate(), tamper_archive=True)
    with pytest.raises(IntegrityError, match="SHA-256"):
        install_mod.install(config=cfg)
    assert not any(p.name.startswith(".staging") for p in install_mod.paths.browsers_dir().iterdir())


def test_insecure_urls_rejected():
    with pytest.raises(InstallError):
        install_mod._check_url("http://example.com/chrome.zip")
    install_mod._check_url("http://127.0.0.1:8000/x.zip")
    install_mod._check_url("https://example.com/x.zip")


def test_zip_slip_rejected(tmp_path):
    archive = tmp_path / "evil.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("../../escape.txt", b"x")
    with pytest.raises(IntegrityError):
        install_mod.safe_extract_zip(archive, tmp_path / "out")
    assert not (tmp_path / "escape.txt").exists()


@pytest.mark.skipif(os.name == "nt", reason="symlinks in archives are POSIX-only")
def test_zip_symlinks_preserved(tmp_path):
    import stat

    archive = tmp_path / "links.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("a/real.txt", b"data")
        info = zipfile.ZipInfo("a/link.txt")
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        zf.writestr(info, "real.txt")
        bad = zipfile.ZipInfo("a/bad")
        bad.external_attr = (stat.S_IFLNK | 0o777) << 16
        zf.writestr(bad, "../../etc/passwd")
    with pytest.raises(IntegrityError):
        install_mod.safe_extract_zip(archive, tmp_path / "out")


def test_resolve_executable_order(tmp_path, monkeypatch):
    exe = tmp_path / "chrome.exe"
    exe.write_bytes(b"x")
    assert install_mod.resolve_executable(str(exe)) == exe
    monkeypatch.setenv("ENIGMABROWSER_EXECUTABLE_PATH", str(exe))
    assert install_mod.resolve_executable() == exe
    monkeypatch.setenv("ENIGMABROWSER_EXECUTABLE_PATH", str(tmp_path / "missing"))
    with pytest.raises(BrowserNotInstalledError):
        install_mod.resolve_executable()
    monkeypatch.delenv("ENIGMABROWSER_EXECUTABLE_PATH")
    with pytest.raises(BrowserNotInstalledError):
        install_mod.resolve_executable(auto_install=False)


@pytest.mark.network
def test_chrome_for_testing_index_resolves():
    release, signed = install_mod.resolve_release(config=Config())
    assert release.url.startswith("https://") and not signed
    assert release.version.count(".") == 3

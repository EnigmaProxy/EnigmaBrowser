"""Tests for scripts/release/checksums.py (signed SHA256SUMS)."""

import base64
import importlib.util
from pathlib import Path

import pytest

pytest.importorskip("cryptography")
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # noqa: E402
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat, PublicFormat  # noqa: E402

spec = importlib.util.spec_from_file_location("checksums", Path(__file__).resolve().parent.parent / "scripts" / "release" / "checksums.py")
checksums = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checksums)


@pytest.fixture
def keypair():
    key = Ed25519PrivateKey.generate()
    priv = base64.b64encode(key.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())).decode()
    pub = base64.b64encode(key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode()
    return priv, pub


def test_sign_and_verify_roundtrip(tmp_path, keypair, monkeypatch):
    (tmp_path / "a.whl").write_bytes(b"wheel")
    (tmp_path / "b.tgz").write_bytes(b"tarball")
    monkeypatch.setenv("EB_TEST_KEY", keypair[0])
    checksums.main(["sign", str(tmp_path), "--key-env", "EB_TEST_KEY"])
    lines = (tmp_path / "SHA256SUMS").read_text().splitlines()
    assert [line.split("  ")[1] for line in lines] == ["a.whl", "b.tgz"]
    checksums.main(["verify", str(tmp_path), "--public-key", keypair[1]])


def test_verify_detects_tampering(tmp_path, keypair, monkeypatch):
    (tmp_path / "a.whl").write_bytes(b"wheel")
    monkeypatch.setenv("EB_TEST_KEY", keypair[0])
    checksums.main(["sign", str(tmp_path), "--key-env", "EB_TEST_KEY"])
    (tmp_path / "a.whl").write_bytes(b"evil")
    with pytest.raises(SystemExit, match="checksum mismatch"):
        checksums.main(["verify", str(tmp_path), "--public-key", keypair[1]])
    (tmp_path / "SHA256SUMS").write_text("0" * 64 + "  a.whl\n")
    with pytest.raises(SystemExit, match="SIGNATURE INVALID"):
        checksums.main(["verify", str(tmp_path), "--public-key", keypair[1]])


def test_sign_requires_key(tmp_path, monkeypatch):
    (tmp_path / "a.whl").write_bytes(b"x")
    monkeypatch.delenv("EB_RELEASE_SIGNING_KEY", raising=False)
    with pytest.raises(SystemExit, match="not set"):
        checksums.main(["sign", str(tmp_path)])

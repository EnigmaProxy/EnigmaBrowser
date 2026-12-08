"""Tests for the engine pipeline that do not need a Chromium checkout."""

from __future__ import annotations

import base64
import json
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import eb_engine  # noqa: E402

# Shape of chrome/app/theme/chromium/BRANDING in upstream Chromium (key=value lines).
BRANDING_FIXTURE = """COMPANY_FULLNAME=The Chromium Authors
COMPANY_SHORTNAME=The Chromium Authors
PRODUCT_FULLNAME=Chromium
PRODUCT_SHORTNAME=Chromium
PRODUCT_INSTALLER_FULLNAME=Chromium Installer
PRODUCT_INSTALLER_SHORTNAME=Chromium Installer
COPYRIGHT=Copyright @LASTCHANGE_YEAR@ The Chromium Authors. All rights reserved.
MAC_BUNDLE_ID=org.chromium.Chromium
MAC_CREATOR_CODE=Cr24
MAC_TEAM_ID=
"""


@pytest.fixture
def fake_src(tmp_path):
    src = tmp_path / "src"
    branding = src / "chrome" / "app" / "theme" / "chromium" / "BRANDING"
    branding.parent.mkdir(parents=True)
    branding.write_text(BRANDING_FIXTURE)
    return src


def test_series_is_consistent():
    items = eb_engine.load_series()
    assert [i.id for i in items] == ["branding/product-names"]


def test_branding_transform_applies_idempotently(fake_src):
    report = eb_engine.apply_series(fake_src, dry_run=True)
    assert report == [{"id": "branding/product-names", "status": "would-change",
                       "files": ["chrome/app/theme/chromium/BRANDING"]}]
    assert "Chromium Installer" in (fake_src / "chrome/app/theme/chromium/BRANDING").read_text()  # dry run
    report = eb_engine.apply_series(fake_src, dry_run=False)
    assert report[0]["status"] == "changed"
    text = (fake_src / "chrome/app/theme/chromium/BRANDING").read_text()
    assert "PRODUCT_FULLNAME=EnigmaBrowser\n" in text
    assert "MAC_CREATOR_CODE=Cr24\n" in text  # untouched keys preserved
    assert eb_engine.apply_series(fake_src, dry_run=False)[0]["status"] == "already-applied"


def test_transform_reports_upstream_format_change(fake_src):
    branding = fake_src / "chrome/app/theme/chromium/BRANDING"
    branding.write_text(BRANDING_FIXTURE.replace("MAC_BUNDLE_ID", "MAC_BUNDLE_IDENTIFIER"))
    report = eb_engine.apply_series(fake_src, dry_run=True)
    assert report[0]["status"] == "incompatible" and "MAC_BUNDLE_ID" in report[0]["error"]


def test_replace_transform_requires_exact_count(tmp_path):
    target = tmp_path / "a.txt"
    target.write_text("x = 1\nx = 1\n")
    spec = {"operations": [{"type": "replace", "path": "a.txt", "replacements": [{"old": "x = 1", "new": "x = 2"}]}]}
    with pytest.raises(eb_engine.EngineError, match="expected 1"):
        eb_engine.apply_transform(spec, tmp_path, dry_run=False)
    spec["operations"][0]["replacements"][0]["count"] = 2
    assert eb_engine.apply_transform(spec, tmp_path, dry_run=False) == ["a.txt"]
    assert eb_engine.apply_transform(spec, tmp_path, dry_run=False) == []  # idempotent


def test_gn_args_merge_and_render():
    release = eb_engine.merged_gn_args("win", "release")
    assert release["is_official_build"] == "true" and release["target_os"] == '"win"'
    assert release["is_chrome_branded"] == "false"
    debug = eb_engine.merged_gn_args("linux", "debug")
    assert debug["is_debug"] == "true" and debug["is_component_build"] == "true"
    rendered = eb_engine.render_gn_args(release)
    assert "proprietary_codecs = false\n" in rendered
    with pytest.raises(eb_engine.EngineError):
        eb_engine.parse_gn_args("if (x) { y = 1 }")


def test_files_cfg_selection_and_package(tmp_path):
    src = tmp_path / "src"
    cfg = src / "chrome" / "tools" / "build" / "win" / "FILES.cfg"
    cfg.parent.mkdir(parents=True)
    cfg.write_text("""# comment
FILES = [
  {'filename': 'chrome.exe', 'buildtype': ['dev', 'official']},
  {'filename': 'locales/*.pak', 'buildtype': ['dev', 'official']},
  {'filename': 'chrome.exe.pdb', 'buildtype': ['official'], 'archive': 'chrome-win32-syms.zip'},
  {'filename': 'arm_only.dll', 'arch': ['arm64'], 'buildtype': ['official']},
  {'filename': 'dev_only.dll', 'buildtype': ['dev']},
]
""")
    assert eb_engine.files_cfg_entries(src, "win", "x64") == ["chrome.exe", "locales/*.pak"]
    out = tmp_path / "out"
    (out / "locales").mkdir(parents=True)
    (out / "chrome.exe").write_bytes(b"exe")
    (out / "locales" / "en-US.pak").write_bytes(b"pak")
    (out / "dev_only.dll").write_bytes(b"dev")
    dest = eb_engine.package(out, src, "win", "x64", tmp_path / "dist" / "eb.zip", "enigmabrowser")
    names = sorted(zipfile.ZipFile(dest).namelist())
    assert names == ["enigmabrowser/chrome.exe", "enigmabrowser/initial_preferences", "enigmabrowser/locales/en-US.pak"]


def test_manifest_roundtrip_with_signature(tmp_path):
    cryptography = pytest.importorskip("cryptography")
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat, PublicFormat

    assert cryptography
    artifact = tmp_path / "eb.zip"
    artifact.write_bytes(b"zipdata")
    key = Ed25519PrivateKey.generate()
    priv = base64.b64encode(key.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())).decode()
    manifest = eb_engine.build_manifest("159.0.8154.59-eb1", "159.0.8154.59", "stable", [
        {"platform": "win64", "path": str(artifact), "url": "https://example.invalid/eb.zip", "executable": "eb/chrome.exe"}])
    raw = json.dumps(manifest).encode()
    signature = base64.b64decode(eb_engine.sign_bytes(raw, priv))
    key.public_key().verify(signature, raw)  # raises if invalid
    assert manifest["artifacts"][0]["size"] == 7 and len(manifest["artifacts"][0]["sha256"]) == 64
    assert key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)


def test_initial_preferences_is_valid_json():
    prefs = json.loads((eb_engine.CONFIGS / "initial_preferences.json").read_text())
    assert prefs["profile"]["cookie_controls_mode"] == 1


def test_version_tuple_orders_numerically():
    assert eb_engine.version_tuple("159.0.8154.59") > eb_engine.version_tuple("158.0.8127.107")
    assert eb_engine.version_tuple("159.0.10000.1") > eb_engine.version_tuple("159.0.9999.200")
    with pytest.raises(eb_engine.EngineError):
        eb_engine.version_tuple("159.0")


def test_upstream_check_reports_drift(monkeypatch, capsys):
    monkeypatch.setattr(eb_engine, "latest_upstream", lambda channel="Stable": {"win": "999.0.0.1", "linux": "1.0.0.0"})
    assert eb_engine.main(["upstream", "--check"]) == 3
    assert "win 999.0.0.1" in capsys.readouterr().err
    monkeypatch.setattr(eb_engine, "latest_upstream", lambda channel="Stable": {"win": "1.0.0.0"})
    assert eb_engine.main(["upstream", "--check"]) == 0

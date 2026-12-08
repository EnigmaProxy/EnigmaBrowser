"""Browser installation and version management.

Two release sources are supported:

``chrome-for-testing`` (default, development foundation)
    Upstream Chromium-based reference builds published by the Chrome team at
    https://googlechromelabs.github.io/chrome-for-testing/. These are NOT
    EnigmaBrowser engine builds. The upstream index does not publish checksums, so
    the archive and executable SHA-256 are recorded at install time and verified
    afterwards (trust-on-first-use, over HTTPS with certificate validation).

``enigmabrowser``
    Independently built EnigmaBrowser engine binaries described by a release
    manifest that is signed with Ed25519. The manifest signature is verified with
    the configured public key, and every archive is verified against the SHA-256
    in the signed manifest before extraction.

Network access happens only when an install/update is requested (explicitly or by
``auto_install`` on first launch). No background update checks exist.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Callable, Optional
from urllib.parse import urlsplit

from . import paths
from .config import Config, load_config
from .errors import BrowserNotInstalledError, ConfigurationError, InstallError, IntegrityError
from .log import get_logger
from .platforms import CFT_EXECUTABLES, platform_key

log = get_logger("install")

CFT_LAST_KNOWN_GOOD = "https://googlechromelabs.github.io/chrome-for-testing/last-known-good-versions-with-downloads.json"
CFT_KNOWN_GOOD = "https://googlechromelabs.github.io/chrome-for-testing/known-good-versions-with-downloads.json"
EXECUTABLE_ENV = "ENIGMABROWSER_EXECUTABLE_PATH"
USER_AGENT = "EnigmaBrowser-SDK (+https://enigmaproxy.net/?tracking=enigmabrowser)"
INSTALL_RECORD = "install.json"
DEFAULT_POINTER = "default.json"

ProgressCallback = Callable[[int, Optional[int]], None]


@dataclass(frozen=True)
class Release:
    source: str
    channel: str
    version: str
    platform: str
    url: str
    executable: str
    sha256: Optional[str] = None
    size: Optional[int] = None


@dataclass
class Installation:
    source: str
    channel: str
    version: str
    platform: str
    directory: str
    executable: str
    url: str
    archive_sha256: str
    executable_sha256: str
    installed_at: str
    signature_verified: bool = False

    @property
    def executable_path(self) -> Path:
        return Path(self.directory) / self.executable

    @property
    def key(self) -> str:
        return Path(self.directory).name

    def to_dict(self) -> dict:
        data = asdict(self)
        data["executable_path"] = str(self.executable_path)
        return data


# --------------------------------------------------------------------------- HTTP


def _check_url(url: str) -> None:
    """Allow HTTPS everywhere; plain HTTP only for loopback (local test servers)."""
    parts = urlsplit(url)
    if parts.scheme == "https":
        return
    if parts.scheme == "http" and parts.hostname in ("127.0.0.1", "localhost", "::1"):
        return
    raise InstallError(f"refusing to download over insecure URL {url!r}; HTTPS is required")


def _open(url: str, timeout: float = 60.0):
    _check_url(url)
    # Scheme restricted to https (or loopback http) by _check_url above.
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})  # noqa: S310
    try:
        return urllib.request.urlopen(request, timeout=timeout)  # noqa: S310 - scheme validated above
    except urllib.error.HTTPError as exc:
        raise InstallError(f"download failed: HTTP {exc.code} for {url}") from exc
    except (urllib.error.URLError, OSError) as exc:
        raise InstallError(f"download failed for {url}: {getattr(exc, 'reason', exc)}") from exc


def _fetch_bytes(url: str, limit: int = 64 * 1024 * 1024) -> bytes:
    with _open(url) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise InstallError(f"response from {url} exceeds {limit} bytes")
    return data


def _fetch_json(url: str) -> dict:
    try:
        return json.loads(_fetch_bytes(url).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise InstallError(f"invalid JSON from {url}: {exc}") from exc


def _download(url: str, dest: Path, progress: Optional[ProgressCallback]) -> str:
    digest = hashlib.sha256()
    with _open(url, timeout=120.0) as response, open(dest, "wb") as fh:
        total_header = response.headers.get("Content-Length")
        total = int(total_header) if total_header and total_header.isdigit() else None
        done = 0
        while True:
            chunk = response.read(1024 * 1024)
            if not chunk:
                break
            fh.write(chunk)
            digest.update(chunk)
            done += len(chunk)
            if progress:
                progress(done, total)
    if total is not None and done != total:
        raise InstallError(f"incomplete download from {url}: {done} of {total} bytes")
    return digest.hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


# ------------------------------------------------------------------ release lookup


def _cft_release(version: Optional[str], channel: str, plat: str) -> Release:
    if version:
        index = _fetch_json(CFT_KNOWN_GOOD)
        matches = [v for v in index.get("versions", []) if v.get("version") == version]
        if not matches:
            raise InstallError(f"Chrome for Testing version {version} not found", hint="run `enigmabrowser browsers available`")
        entry = matches[0]
    else:
        index = _fetch_json(CFT_LAST_KNOWN_GOOD)
        entry = index.get("channels", {}).get(channel)
        if not entry:
            raise InstallError(f"channel {channel!r} not present in Chrome for Testing index")
    downloads = entry.get("downloads", {}).get("chrome", [])
    for item in downloads:
        if item.get("platform") == plat:
            return Release(
                source="chrome-for-testing",
                channel=channel if not version else "pinned",
                version=entry["version"],
                platform=plat,
                url=item["url"],
                executable=CFT_EXECUTABLES[plat],
            )
    raise InstallError(f"no Chrome for Testing download for platform {plat} in version {entry.get('version')}")


def verify_manifest_signature(manifest: bytes, signature_b64: str, public_key_b64: str) -> None:
    """Verify an Ed25519 signature over the raw manifest bytes."""
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    except ImportError as exc:  # pragma: no cover - cryptography is a hard dependency
        raise IntegrityError("the 'cryptography' package is required to verify release signatures") from exc
    try:
        key = Ed25519PublicKey.from_public_bytes(base64.b64decode(public_key_b64, validate=True))
        signature = base64.b64decode(signature_b64.strip(), validate=True)
    except (ValueError, TypeError) as exc:
        raise IntegrityError(f"malformed release public key or signature: {exc}") from exc
    try:
        key.verify(signature, manifest)
    except InvalidSignature as exc:
        raise IntegrityError("release manifest signature is INVALID; refusing to install") from exc


def _safe_relpath(rel: str) -> str:
    pure = PurePosixPath(rel)
    if pure.is_absolute() or ".." in pure.parts or not rel:
        raise IntegrityError(f"unsafe path in release manifest: {rel!r}")
    return rel


def _enigma_release(config: Config, version: Optional[str], plat: str) -> tuple[Release, bool]:
    if not (config.manifest_url and config.manifest_public_key):
        raise ConfigurationError("manifest_url and manifest_public_key must be configured for the enigmabrowser source")
    raw = _fetch_bytes(config.manifest_url)
    signature = _fetch_bytes(config.manifest_url + ".sig").decode("ascii", "replace")
    verify_manifest_signature(raw, signature, config.manifest_public_key)
    manifest = json.loads(raw.decode("utf-8"))
    if manifest.get("schema") != 1 or manifest.get("product") != "EnigmaBrowser":
        raise IntegrityError("unexpected release manifest schema/product")
    if version and manifest.get("version") != version:
        raise InstallError(f"manifest offers version {manifest.get('version')}, not {version}")
    for artifact in manifest.get("artifacts", []):
        if artifact.get("platform") == plat:
            sha = str(artifact.get("sha256", "")).lower()
            if len(sha) != 64:
                raise IntegrityError("manifest artifact is missing a SHA-256 digest")
            return (
                Release(
                    source="enigmabrowser",
                    channel=str(manifest.get("channel", "stable")),
                    version=str(manifest["version"]),
                    platform=plat,
                    url=str(artifact["url"]),
                    executable=_safe_relpath(str(artifact["executable"])),
                    sha256=sha,
                    size=artifact.get("size"),
                ),
                True,
            )
    raise InstallError(f"release manifest has no artifact for platform {plat}")


def resolve_release(version: Optional[str] = None, *, channel: Optional[str] = None,
                    config: Optional[Config] = None) -> tuple[Release, bool]:
    """Look up the release to install. Returns ``(release, signature_verified)``."""
    config = config or load_config()
    plat = platform_key()
    if config.release_source == "enigmabrowser":
        return _enigma_release(config, version, plat)
    return _cft_release(version, channel or config.channel, plat), False


def available_versions(limit: int = 20) -> list[str]:
    index = _fetch_json(CFT_KNOWN_GOOD)
    plat = platform_key()
    versions = [v["version"] for v in index.get("versions", [])
                if any(d.get("platform") == plat for d in v.get("downloads", {}).get("chrome", []))]
    return versions[-limit:][::-1]


# --------------------------------------------------------------------- extraction


def safe_extract_zip(archive: Path, dest: Path) -> None:
    """Extract ``archive`` into ``dest`` rejecting path traversal and preserving
    POSIX modes and symlinks (required for macOS .app bundles)."""
    root = dest.resolve()
    with zipfile.ZipFile(archive) as zf:
        for info in zf.infolist():
            name = info.filename
            target = (root / name).resolve()
            if target != root and root not in target.parents:
                raise IntegrityError(f"archive entry escapes destination: {name!r}")
            mode = (info.external_attr >> 16) & 0xFFFF
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            if stat.S_ISLNK(mode):
                link = zf.read(info).decode("utf-8")
                resolved = (target.parent / link).resolve()
                if root not in resolved.parents and resolved != root:
                    raise IntegrityError(f"archive symlink escapes destination: {name!r} -> {link!r}")
                if os.name == "nt":
                    raise IntegrityError("archive contains symlinks, which are not supported on Windows")
                os.symlink(link, target)
                continue
            with zf.open(info) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out, 1024 * 1024)
            if os.name == "posix" and mode & 0o777:
                os.chmod(target, mode & 0o777)


def grant_sandbox_access(directory: Path) -> None:
    """Windows: let Chromium's AppContainer sandbox read the browser directory.

    Chromium's sandboxed utility processes (e.g. the network service) run in
    AppContainers and must be able to read the browser executable. Installers
    outside Program Files must grant read/execute to ALL APPLICATION PACKAGES
    (S-1-15-2-1) and ALL RESTRICTED APPLICATION PACKAGES (S-1-15-2-2); without it
    Chromium logs "Sandbox cannot access executable" and the service crashes.
    This only ADDS read access for sandboxed processes; it weakens nothing.
    """
    if sys.platform != "win32":
        return
    icacls = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "icacls.exe"
    result = subprocess.run(
        [str(icacls), str(directory), "/grant", "*S-1-15-2-1:(OI)(CI)(RX)", "*S-1-15-2-2:(OI)(CI)(RX)", "/T", "/Q"],
        capture_output=True, text=True, check=False,
    )
    if result.returncode != 0:
        raise InstallError(f"could not set sandbox ACLs on {directory}: {result.stderr.strip() or result.stdout.strip()}")


# --------------------------------------------------------------------- lock


class _InstallLock:
    def __init__(self, path: Path, timeout: float = 900.0, stale_after: float = 1800.0) -> None:
        self.path, self.timeout, self.stale_after = path, timeout, stale_after
        self._fd: Optional[int] = None

    def __enter__(self) -> _InstallLock:
        deadline = time.monotonic() + self.timeout
        while True:
            try:
                self._fd = os.open(str(self.path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(self._fd, str(os.getpid()).encode())
                return self
            except FileExistsError:
                try:
                    if time.time() - self.path.stat().st_mtime > self.stale_after:
                        log.warning("removing stale install lock %s", self.path)
                        self.path.unlink()
                        continue
                except FileNotFoundError:
                    continue
                if time.monotonic() > deadline:
                    raise InstallError(f"timed out waiting for another installation (lock: {self.path})") from None
                time.sleep(0.5)

    def __exit__(self, *exc: object) -> None:
        if self._fd is not None:
            os.close(self._fd)
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass


# ------------------------------------------------------------------ installation


def _record_path(directory: Path) -> Path:
    return directory / INSTALL_RECORD


def _load_record(directory: Path) -> Optional[Installation]:
    try:
        data = json.loads(_record_path(directory).read_text(encoding="utf-8"))
        data.pop("executable_path", None)
        data["directory"] = str(directory)
        return Installation(**data)
    except (OSError, json.JSONDecodeError, TypeError):
        return None


def installed() -> list[Installation]:
    root = paths.browsers_dir()
    if not root.is_dir():
        return []
    result = [rec for d in sorted(root.iterdir()) if d.is_dir() and not d.name.startswith(".")
              for rec in [_load_record(d)] if rec is not None]
    return sorted(result, key=lambda r: [int(p) if p.isdigit() else 0 for p in r.version.split(".")], reverse=True)


def default_installation() -> Optional[Installation]:
    pointer = paths.browsers_dir() / DEFAULT_POINTER
    all_installs = installed()
    if pointer.exists():
        try:
            key = json.loads(pointer.read_text(encoding="utf-8"))["key"]
            for inst in all_installs:
                if inst.key == key:
                    return inst
        except (OSError, KeyError, json.JSONDecodeError):
            log.warning("ignoring unreadable default pointer %s", pointer)
    return all_installs[0] if all_installs else None


def set_default(version_or_key: str) -> Installation:
    for inst in installed():
        if version_or_key in (inst.version, inst.key):
            pointer = paths.browsers_dir() / DEFAULT_POINTER
            pointer.write_text(json.dumps({"key": inst.key}), encoding="utf-8")
            return inst
    raise BrowserNotInstalledError(f"browser version {version_or_key!r} is not installed")


def install(version: Optional[str] = None, *, channel: Optional[str] = None, force: bool = False,
            progress: Optional[ProgressCallback] = None, config: Optional[Config] = None,
            make_default: bool = True) -> Installation:
    """Download, verify and install a browser build. Idempotent unless ``force``."""
    config = config or load_config()
    release, signed = resolve_release(version, channel=channel, config=config)
    root = paths.ensure_dir(paths.browsers_dir())
    key = f"{release.source}-{release.version}-{release.platform}"
    final_dir = root / key
    with _InstallLock(root / ".install.lock"):
        existing = _load_record(final_dir)
        if existing and not force and existing.executable_path.exists():
            log.info("browser %s already installed at %s", release.version, final_dir)
            if make_default:
                set_default(existing.key)
            return existing
        staging = Path(tempfile.mkdtemp(prefix=".staging-", dir=str(root)))
        try:
            archive = staging / "archive.zip"
            log.info("downloading %s %s (%s)", release.source, release.version, release.url)
            archive_sha = _download(release.url, archive, progress)
            if release.sha256 and archive_sha != release.sha256:
                raise IntegrityError(
                    f"archive SHA-256 mismatch: expected {release.sha256}, got {archive_sha}",
                    details={"url": release.url},
                )
            if release.size is not None and archive.stat().st_size != release.size:
                raise IntegrityError("archive size does not match the signed manifest")
            content = staging / "content"
            content.mkdir()
            safe_extract_zip(archive, content)
            archive.unlink()
            exe = content / release.executable
            if not exe.is_file():
                raise InstallError(f"browser executable not found in archive at {release.executable}")
            grant_sandbox_access(content)
            record = Installation(
                source=release.source, channel=release.channel, version=release.version,
                platform=release.platform, directory=str(final_dir), executable=release.executable,
                url=release.url, archive_sha256=archive_sha, executable_sha256=sha256_file(exe),
                installed_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                signature_verified=signed,
            )
            if final_dir.exists():
                shutil.rmtree(final_dir)
            os.replace(content, final_dir)
            _record_path(final_dir).write_text(json.dumps(record.to_dict(), indent=2), encoding="utf-8")
        finally:
            shutil.rmtree(staging, ignore_errors=True)
    if make_default:
        set_default(record.key)
    log.info("installed browser %s at %s", record.version, final_dir)
    return record


def verify_installation(inst: Installation) -> None:
    """Re-hash the executable and compare with the install record."""
    exe = inst.executable_path
    if not exe.is_file():
        raise IntegrityError(f"browser executable missing: {exe}")
    actual = sha256_file(exe)
    if actual != inst.executable_sha256:
        raise IntegrityError(
            f"browser executable was modified since installation ({exe})",
            hint="reinstall with `enigmabrowser install --force`",
            details={"expected": inst.executable_sha256, "actual": actual},
        )


def uninstall(version_or_key: str) -> Installation:
    for inst in installed():
        if version_or_key in (inst.version, inst.key):
            shutil.rmtree(inst.directory)
            pointer = paths.browsers_dir() / DEFAULT_POINTER
            if pointer.exists():
                try:
                    if json.loads(pointer.read_text(encoding="utf-8")).get("key") == inst.key:
                        pointer.unlink()
                except (OSError, json.JSONDecodeError):
                    pointer.unlink()
            return inst
    raise BrowserNotInstalledError(f"browser version {version_or_key!r} is not installed")


def resolve_executable(executable_path: Optional[str] = None, *, auto_install: Optional[bool] = None,
                       config: Optional[Config] = None) -> Path:
    """Locate the browser executable.

    Order: explicit argument > ``ENIGMABROWSER_EXECUTABLE_PATH`` > config
    ``executable_path`` > default managed installation > automatic install.
    """
    config = config or load_config()
    for candidate in (executable_path, os.environ.get(EXECUTABLE_ENV), config.executable_path):
        if candidate:
            path = Path(candidate).expanduser()
            if not path.is_file():
                raise BrowserNotInstalledError(f"browser executable not found: {path}")
            return path
    inst = default_installation()
    if inst and inst.executable_path.is_file():
        return inst.executable_path
    should_install = config.auto_install if auto_install is None else auto_install
    if not should_install:
        raise BrowserNotInstalledError("no browser installed", hint="run `enigmabrowser install`")
    log.warning("no browser installed; installing automatically (disable with auto_install=False)")
    return install(config=config).executable_path

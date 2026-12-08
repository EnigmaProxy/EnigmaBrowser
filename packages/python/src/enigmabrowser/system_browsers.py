"""Chromium-based browsers already installed on this computer (Google Chrome, Microsoft Edge, Brave, ...).

Any of them can run profiles instead of the managed Chrome for Testing runtime: choosing one stores its path in the
config key ``executable_path`` (see :func:`.installer.resolve_executable`). Detection only looks at the vendors' usual
install locations (and, on Windows, the "App Paths" registry keys their installers write); it starts no process on
Windows and macOS. On Linux the version is read with ``<browser> --version``.

Profiles always use their own user-data directory, so the person's everyday browser profile (history, passwords,
extensions, sign-ins) is never opened or changed. Firefox and Safari are not Chromium-based and are not supported.
"""

from __future__ import annotations

import os
import plistlib
import re
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Optional

from .config import Config, load_config
from .log import get_logger

log = get_logger("system-browsers")

_VERSION_DIR = re.compile(r"^\d+(\.\d+){3}$")
_VERSION_TEXT = re.compile(r"(\d+(?:\.\d+){1,3})")

# The managed runtime, as a profile's ``browser`` setting.
MANAGED_ID = "chrome-for-testing"

# id -> display name
NAMES = {
    "chrome": "Google Chrome", "chrome-beta": "Google Chrome Beta", "chrome-dev": "Google Chrome Dev",
    "chrome-canary": "Google Chrome Canary", "edge": "Microsoft Edge", "edge-beta": "Microsoft Edge Beta",
    "edge-dev": "Microsoft Edge Dev", "edge-canary": "Microsoft Edge Canary", "brave": "Brave",
    "brave-beta": "Brave Beta", "brave-nightly": "Brave Nightly", "chromium": "Chromium", "vivaldi": "Vivaldi",
}

# Install locations relative to %ProgramFiles%, %ProgramFiles(x86)% and %LOCALAPPDATA%.
_WINDOWS = (
    ("chrome", r"Google\Chrome\Application\chrome.exe"),
    ("chrome-beta", r"Google\Chrome Beta\Application\chrome.exe"),
    ("chrome-dev", r"Google\Chrome Dev\Application\chrome.exe"),
    ("chrome-canary", r"Google\Chrome SxS\Application\chrome.exe"),
    ("edge", r"Microsoft\Edge\Application\msedge.exe"),
    ("edge-beta", r"Microsoft\Edge Beta\Application\msedge.exe"),
    ("edge-dev", r"Microsoft\Edge Dev\Application\msedge.exe"),
    ("edge-canary", r"Microsoft\Edge SxS\Application\msedge.exe"),
    ("brave", r"BraveSoftware\Brave-Browser\Application\brave.exe"),
    ("brave-beta", r"BraveSoftware\Brave-Browser-Beta\Application\brave.exe"),
    ("brave-nightly", r"BraveSoftware\Brave-Browser-Nightly\Application\brave.exe"),
    ("chromium", r"Chromium\Application\chrome.exe"),
    ("vivaldi", r"Vivaldi\Application\vivaldi.exe"),
)
# "App Paths" registry entries (installs in other folders), and the id to give a path no known location matches.
_WINDOWS_APP_PATHS = (("chrome.exe", "chrome"), ("msedge.exe", "edge"), ("brave.exe", "brave"),
                      ("vivaldi.exe", "vivaldi"))

# Bundles in /Applications and ~/Applications: (id, bundle, executable inside Contents/MacOS).
_MACOS = (
    ("chrome", "Google Chrome.app", "Google Chrome"),
    ("chrome-beta", "Google Chrome Beta.app", "Google Chrome Beta"),
    ("chrome-dev", "Google Chrome Dev.app", "Google Chrome Dev"),
    ("chrome-canary", "Google Chrome Canary.app", "Google Chrome Canary"),
    ("edge", "Microsoft Edge.app", "Microsoft Edge"),
    ("edge-beta", "Microsoft Edge Beta.app", "Microsoft Edge Beta"),
    ("edge-dev", "Microsoft Edge Dev.app", "Microsoft Edge Dev"),
    ("edge-canary", "Microsoft Edge Canary.app", "Microsoft Edge Canary"),
    ("brave", "Brave Browser.app", "Brave Browser"),
    ("brave-beta", "Brave Browser Beta.app", "Brave Browser Beta"),
    ("brave-nightly", "Brave Browser Nightly.app", "Brave Browser Nightly"),
    ("chromium", "Chromium.app", "Chromium"),
    ("vivaldi", "Vivaldi.app", "Vivaldi"),
)

_LINUX = (
    ("chrome", "/opt/google/chrome/chrome"),
    ("chrome-beta", "/opt/google/chrome-beta/chrome"),
    ("chrome-dev", "/opt/google/chrome-unstable/chrome"),
    ("edge", "/opt/microsoft/msedge/msedge"),
    ("edge-beta", "/opt/microsoft/msedge-beta/msedge"),
    ("edge-dev", "/opt/microsoft/msedge-dev/msedge"),
    ("brave", "/opt/brave.com/brave/brave"),
    ("brave-beta", "/opt/brave.com/brave-beta/brave"),
    ("brave-nightly", "/opt/brave.com/brave-nightly/brave"),
    ("chromium", "/usr/lib/chromium/chromium"),
    ("chromium", "/usr/bin/chromium"),
    ("chromium", "/usr/bin/chromium-browser"),
    ("vivaldi", "/opt/vivaldi/vivaldi"),
)


@dataclass
class SystemBrowser:
    id: str
    name: str
    path: str
    version: Optional[str] = None
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# What the idle-traffic test (tests/test_browser.py::test_no_background_requests) saw each browser contact on its own
# through the profile's proxy, measured on Windows 10 on 2026-12-06 (Edge 158.0.4370.61, Brave 158.1.100.62).
# Chrome for Testing contacts nothing in the same test.
_MEASURED = {
    "edge": "an idle window contacted Microsoft services on its own (SmartScreen, edge.microsoft.com, www.bing.com)",
    "brave": "an idle window contacted usage-ping.brave.com on its own",
}


def _vendor_notes(browser_id: str) -> list[str]:
    vendor = browser_id.split("-", 1)[0]
    notes = []
    if vendor in _MEASURED:
        notes.append(f"In our test, {_MEASURED[vendor]}, through the profile's proxy")
    elif vendor != "chromium":
        notes.append("Not measured yet: Diagnostics shows whether it contacts other hosts on its own")
    if vendor == "brave":
        notes.append("Brave Shields stay on: they block ads and trackers and vary some fingerprint values")
    return notes


def _same_path(a: str, b: str) -> bool:
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def _windows_version(exe: Path) -> Optional[str]:
    """Chromium installers put the versioned files in a folder named after the version next to the executable
    (a pending update can leave a second, newer one, so the highest wins)."""
    try:
        found = [d.name for d in exe.parent.iterdir() if d.is_dir() and _VERSION_DIR.match(d.name)]
    except OSError:
        return None
    return max(found, key=lambda v: [int(p) for p in v.split(".")]) if found else None


def _macos_version(exe: Path) -> Optional[str]:
    try:
        with open(exe.parents[1] / "Info.plist", "rb") as fh:
            value = plistlib.load(fh).get("CFBundleShortVersionString")
    except (OSError, plistlib.InvalidFileException, IndexError):
        return None
    return str(value) if value else None


def _linux_version(exe: Path) -> Optional[str]:
    try:
        out = subprocess.run([str(exe), "--version"], capture_output=True, text=True, timeout=10,  # noqa: S603
                             stdin=subprocess.DEVNULL).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    match = _VERSION_TEXT.search(out)
    return match.group(1) if match else None


def _windows_app_paths() -> list[tuple[str, str]]:
    if sys.platform != "win32":  # also tells type checkers that winreg exists below
        return []
    import winreg

    found = []
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for exe_name, default_id in _WINDOWS_APP_PATHS:
            try:
                with winreg.OpenKey(hive, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe_name}") as key:
                    value, _ = winreg.QueryValueEx(key, "")
            except OSError:
                continue
            if isinstance(value, str) and value.strip():
                found.append((default_id, os.path.expandvars(value.strip().strip('"'))))
    return found


def _candidates() -> list[tuple[str, str]]:
    if sys.platform == "win32":
        bases = [os.environ.get(v) for v in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA")]
        known = [(bid, os.path.join(base, rel)) for base in bases if base for bid, rel in _WINDOWS]
        extra = []
        for default_id, path in _windows_app_paths():
            # A registry path in a known location keeps that location's id (Chrome Beta stays chrome-beta).
            match = next((bid for bid, rel in _WINDOWS if path.lower().endswith(rel.lower())), default_id)
            extra.append((match, path))
        return known + extra
    if sys.platform == "darwin":
        roots = ["/Applications", str(Path.home() / "Applications")]
        return [(bid, os.path.join(root, bundle, "Contents", "MacOS", exe)) for root in roots
                for bid, bundle, exe in _MACOS]
    return list(_LINUX)


def detect() -> list[SystemBrowser]:
    """Chromium-based browsers installed on this computer, one per id (the first location found wins)."""
    result: list[SystemBrowser] = []
    for browser_id, raw in _candidates():
        path = Path(raw)
        if any(b.id == browser_id or _same_path(b.path, raw) for b in result) or not path.is_file():
            continue
        if sys.platform == "win32":
            version = _windows_version(path)
        elif sys.platform == "darwin":
            version = _macos_version(path)
        else:
            version = _linux_version(path)
        result.append(SystemBrowser(browser_id, NAMES[browser_id], str(path), version, _vendor_notes(browser_id)))
    return result


def find(browser_id: str) -> SystemBrowser:
    from .errors import BrowserNotInstalledError

    for browser in detect():
        if browser.id == browser_id:
            return browser
    known = ", ".join(b.id for b in detect()) or "none found"
    raise BrowserNotInstalledError(f"no installed browser {browser_id!r} was found on this computer",
                                   hint=f"installed: {known}")


def browser_label(browser_id: str) -> str:
    return "Chrome for Testing" if browser_id == MANAGED_ID else NAMES.get(browser_id, browser_id)


def resolve(browser_id: str, *, auto_install: Optional[bool] = None, config: Optional[Config] = None) -> Path:
    """The executable for a profile's ``browser`` setting: the managed runtime (installed on demand like a normal
    launch) or an installed browser. Raises BrowserNotInstalledError if it is not on this computer."""
    from .errors import BrowserNotInstalledError
    from .installer import default_installation, install

    if browser_id != MANAGED_ID:
        return Path(find(browser_id).path)
    inst = default_installation()
    if inst is not None and inst.executable_path.is_file():
        return inst.executable_path
    config = config or load_config()
    if not (config.auto_install if auto_install is None else auto_install):
        raise BrowserNotInstalledError("Chrome for Testing is not installed", hint="run `enigmabrowser install`")
    log.warning("no browser installed; installing automatically (disable with auto_install=False)")
    return install(config=config).executable_path


def active_browser(config: Optional[Config] = None) -> Optional[dict[str, Any]]:
    """Which browser launches use, in :func:`.installer.resolve_executable` order, without installing anything.

    ``kind`` is ``system`` (an installed browser listed by :func:`detect`), ``custom`` (any other path),
    or ``managed`` (the default Chrome for Testing / engine runtime)."""
    from .installer import EXECUTABLE_ENV, default_installation

    config = config or load_config()
    env = os.environ.get(EXECUTABLE_ENV)
    override = env or config.executable_path
    if override:
        info: dict[str, Any] = {"kind": "custom", "source": "environment" if env else "config", "path": override,
                                "exists": Path(override).expanduser().is_file(), "id": None, "name": None,
                                "version": None}
        match = next((b for b in detect() if _same_path(b.path, str(Path(override).expanduser()))), None)
        if match is not None:
            info.update(kind="system", id=match.id, name=match.name, version=match.version)
        return info
    inst = default_installation()
    if inst is None:
        return None
    name = "EnigmaBrowser engine" if inst.source == "enigmabrowser" else "Chrome for Testing"
    return {"kind": "managed", "source": "default", "path": str(inst.executable_path),
            "exists": inst.executable_path.is_file(), "id": None, "name": name, "version": inst.version}

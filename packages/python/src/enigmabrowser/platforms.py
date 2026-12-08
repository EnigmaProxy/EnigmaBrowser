"""Platform detection and per-platform browser layout."""

from __future__ import annotations

import platform
import sys

from .errors import UnsupportedPlatformError

# Executable location inside a Chrome for Testing archive, per platform key.
CFT_EXECUTABLES = {
    "win64": "chrome-win64/chrome.exe",
    "win32": "chrome-win32/chrome.exe",
    "linux64": "chrome-linux64/chrome",
    "mac-x64": "chrome-mac-x64/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing",
    "mac-arm64": "chrome-mac-arm64/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing",
}


def platform_key() -> str:
    """Return the release platform key for the running system.

    Keys match Chrome for Testing and EnigmaBrowser release manifests.
    """
    machine = platform.machine().lower()
    if sys.platform == "win32":
        # No native Windows-on-ARM build is published; x64 runs under emulation.
        if machine in ("amd64", "x86_64", "arm64", "aarch64"):
            return "win64"
        return "win32"
    if sys.platform == "darwin":
        return "mac-arm64" if machine in ("arm64", "aarch64") else "mac-x64"
    if sys.platform.startswith("linux"):
        if machine in ("x86_64", "amd64"):
            return "linux64"
        raise UnsupportedPlatformError(
            f"no prebuilt browser is published for linux/{machine}",
            hint="install a distribution Chromium and set ENIGMABROWSER_EXECUTABLE_PATH or `enigmabrowser config set executable_path`",
        )
    raise UnsupportedPlatformError(f"unsupported operating system {sys.platform!r}")

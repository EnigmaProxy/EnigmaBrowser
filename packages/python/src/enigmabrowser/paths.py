"""On-disk layout shared by the SDKs, the CLI and the Desktop Manager.

See ``docs/reference/runtime-layout.md``. The layout is part of the public contract:
changing it requires a migration.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "EnigmaBrowser"
HOME_ENV = "ENIGMABROWSER_HOME"


def home() -> Path:
    """Return the EnigmaBrowser data directory (not created)."""
    override = os.environ.get(HOME_ENV)
    if override:
        return Path(override).expanduser().resolve()
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / APP_NAME
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "enigmabrowser"


def ensure_dir(path: Path, *, private: bool = True) -> Path:
    """Create ``path`` (and parents). On POSIX, restrict it to the current user."""
    path.mkdir(parents=True, exist_ok=True)
    if private and os.name == "posix":
        try:
            os.chmod(path, 0o700)
        except OSError:
            pass
    return path


def ensure_home() -> Path:
    return ensure_dir(home())


def browsers_dir() -> Path:
    return home() / "browsers"


def profiles_dir() -> Path:
    return home() / "profiles"


def runs_dir() -> Path:
    return home() / "runs"


def temp_profiles_dir() -> Path:
    return home() / "tmp-profiles"


def database_path() -> Path:
    return home() / "enigmabrowser.db"


def config_path() -> Path:
    return home() / "config.json"

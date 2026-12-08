"""User configuration stored in ``<home>/config.json``.

The file contains no secrets. Unknown keys are rejected so typos surface early.
"""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any, Optional

from . import paths
from .errors import ConfigurationError

RELEASE_SOURCES = ("chrome-for-testing", "enigmabrowser")
CHANNELS = ("Stable", "Beta", "Dev", "Canary")


@dataclass
class DiagnosticsConfig:
    # Endpoints queried ONLY when the user runs external diagnostics explicitly.
    ip_endpoints: list[str] = field(default_factory=lambda: ["https://api.ipify.org?format=json"])
    ipv4_probe: str = "api.ipify.org:443"
    ipv6_probe: str = "api6.ipify.org:443"
    # Empty by default: no STUN traffic unless the user opts in.
    stun_servers: list[str] = field(default_factory=list)


@dataclass
class Config:
    release_source: str = "chrome-for-testing"
    channel: str = "Stable"
    # Signed EnigmaBrowser release manifest (used when release_source == "enigmabrowser").
    manifest_url: Optional[str] = None
    manifest_public_key: Optional[str] = None
    executable_path: Optional[str] = None
    auto_install: bool = True
    log_level: str = "warning"
    # GeoIP endpoint for profiles with match_proxy_location (see geo.py). Queried only through the profile's proxy,
    # only when a profile with that setting is launched.
    geo_endpoint: str = "https://free.freeipapi.com/api/v1/json"
    diagnostics: DiagnosticsConfig = field(default_factory=DiagnosticsConfig)

    def validate(self) -> None:
        if self.release_source not in RELEASE_SOURCES:
            raise ConfigurationError(f"release_source must be one of {RELEASE_SOURCES}, got {self.release_source!r}")
        if self.channel not in CHANNELS:
            raise ConfigurationError(f"channel must be one of {CHANNELS}, got {self.channel!r}")
        if self.release_source == "enigmabrowser" and not (self.manifest_url and self.manifest_public_key):
            raise ConfigurationError(
                "release_source 'enigmabrowser' requires manifest_url and manifest_public_key",
                hint="enigmabrowser config set manifest_url <url>; enigmabrowser config set manifest_public_key <base64>",
            )
        if self.log_level not in ("debug", "info", "warning", "error", "critical"):
            raise ConfigurationError(f"invalid log_level {self.log_level!r}")
        from .geo import validate_geo_endpoint

        validate_geo_endpoint(self.geo_endpoint)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _from_dict(data: dict[str, Any]) -> Config:
    known = {f.name for f in fields(Config)}
    unknown = set(data) - known
    if unknown:
        raise ConfigurationError(f"unknown configuration keys: {sorted(unknown)}")
    diag_raw = data.get("diagnostics") or {}
    diag_known = {f.name for f in fields(DiagnosticsConfig)}
    if set(diag_raw) - diag_known:
        raise ConfigurationError(f"unknown diagnostics keys: {sorted(set(diag_raw) - diag_known)}")
    cfg = Config(**{k: v for k, v in data.items() if k != "diagnostics"}, diagnostics=DiagnosticsConfig(**diag_raw))
    cfg.validate()
    return cfg


def load_config(path: Optional[Path] = None) -> Config:
    path = path or paths.config_path()
    if not path.exists():
        return Config()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigurationError(f"cannot read configuration file {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigurationError(f"configuration file {path} must contain a JSON object")
    return _from_dict(data)


def save_config(config: Config, path: Optional[Path] = None) -> Path:
    config.validate()
    path = path or paths.config_path()
    paths.ensure_dir(path.parent)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".config-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(config.to_dict(), fh, indent=2)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    return path


def _coerce(current: Any, raw: str) -> Any:
    if isinstance(current, bool):
        if raw.lower() in ("1", "true", "yes", "on"):
            return True
        if raw.lower() in ("0", "false", "no", "off"):
            return False
        raise ConfigurationError(f"expected a boolean, got {raw!r}")
    if isinstance(current, list):
        return [item.strip() for item in raw.split(",") if item.strip()]
    if raw.lower() in ("", "null", "none"):
        return None
    return raw


def set_value(config: Config, key: str, raw: str) -> Config:
    """Set a dotted key (``diagnostics.stun_servers``) from a CLI string value."""
    data = config.to_dict()
    parts = key.split(".")
    target = data
    for part in parts[:-1]:
        if part not in target or not isinstance(target[part], dict):
            raise ConfigurationError(f"unknown configuration key {key!r}")
        target = target[part]
    if parts[-1] not in target:
        raise ConfigurationError(f"unknown configuration key {key!r}")
    target[parts[-1]] = _coerce(target[parts[-1]], raw)
    return _from_dict(data)


def get_value(config: Config, key: str) -> Any:
    target: Any = config.to_dict()
    for part in key.split("."):
        if not isinstance(target, dict) or part not in target:
            raise ConfigurationError(f"unknown configuration key {key!r}")
        target = target[part]
    return target

"""Validated browser/profile settings shared by launch APIs and the profile store."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field, fields
from typing import Any, Optional

from .errors import ConfigurationError
from .flags import WEBRTC_POLICIES, validate_user_args

_LOCALE_RE = re.compile(r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*$")
_TZ_RE = re.compile(r"^(UTC|GMT|[A-Za-z]+(?:/[A-Za-z0-9_+\-]+){1,2})$")

# Permission names accepted by Playwright's BrowserContext.grant_permissions.
KNOWN_PERMISSIONS = frozenset({
    "geolocation", "midi", "midi-sysex", "notifications", "camera", "microphone",
    "background-sync", "ambient-light-sensor", "accelerometer", "gyroscope", "magnetometer",
    "accessibility-events", "clipboard-read", "clipboard-write", "payment-handler",
    "storage-access", "local-fonts",
})


def validate_locale(value: Optional[str]) -> Optional[str]:
    if value is not None and not _LOCALE_RE.match(value):
        raise ConfigurationError(f"invalid locale {value!r}; expected a BCP 47 tag such as 'en-US'")
    return value


def validate_timezone(value: Optional[str]) -> Optional[str]:
    if value is not None and not _TZ_RE.match(value):
        raise ConfigurationError(f"invalid timezone {value!r}; expected an IANA name such as 'Europe/Berlin'")
    return value


def validate_viewport(value: Optional[dict[str, Any]]) -> Optional[dict[str, int]]:
    if value is None:
        return None
    try:
        width, height = int(value["width"]), int(value["height"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ConfigurationError("viewport must be {'width': int, 'height': int}") from exc
    if not (200 <= width <= 10000 and 200 <= height <= 10000):
        raise ConfigurationError("viewport dimensions must be between 200 and 10000 pixels")
    return {"width": width, "height": height}


def validate_permissions(values: Optional[list[str]]) -> list[str]:
    values = list(values or [])
    unknown = sorted(set(values) - KNOWN_PERMISSIONS)
    if unknown:
        raise ConfigurationError(f"unknown permissions {unknown}; known: {sorted(KNOWN_PERMISSIONS)}")
    return values


def validate_browser(value: Optional[str]) -> Optional[str]:
    from .system_browsers import MANAGED_ID, NAMES

    if value is not None and value != MANAGED_ID and value not in NAMES:
        raise ConfigurationError(f"unknown browser {value!r}; use {MANAGED_ID} or one of {sorted(NAMES)}")
    return value


@dataclass
class ProfileSettings:
    headless: bool = False
    locale: Optional[str] = None
    timezone_id: Optional[str] = None
    viewport: Optional[dict[str, int]] = None
    webrtc_policy: str = "auto"
    block_third_party_cookies: bool = True
    do_not_track: bool = True
    permissions: list[str] = field(default_factory=list)
    args: list[str] = field(default_factory=list)
    start_url: Optional[str] = None
    # Before each launch, look up the proxy's exit location (one request through the proxy) and fill an empty
    # locale and time zone to match it. See geo.py.
    match_proxy_location: bool = False
    # Which browser runs this profile: None = the app's default (``browsers use``), "chrome-for-testing" = the
    # managed runtime, or the id of a browser installed on the computer (see system_browsers.NAMES).
    browser: Optional[str] = None

    def validate(self) -> ProfileSettings:
        validate_locale(self.locale)
        validate_timezone(self.timezone_id)
        self.viewport = validate_viewport(self.viewport)
        self.permissions = validate_permissions(self.permissions)
        if self.webrtc_policy != "auto" and self.webrtc_policy not in WEBRTC_POLICIES:
            raise ConfigurationError(f"invalid webrtc_policy {self.webrtc_policy!r}")
        self.args = validate_user_args(self.args)
        if self.start_url is not None and not re.match(r"^(https?|about|chrome)://|^about:", self.start_url):
            raise ConfigurationError("start_url must be an http(s) URL")
        validate_browser(self.browser)
        return self

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Optional[dict[str, Any]]) -> ProfileSettings:
        data = dict(data or {})
        known = {f.name for f in fields(cls)}
        unknown = set(data) - known
        if unknown:
            raise ConfigurationError(f"unknown profile settings: {sorted(unknown)}")
        return cls(**data).validate()

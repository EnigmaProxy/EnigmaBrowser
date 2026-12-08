"""Structured exception hierarchy for EnigmaBrowser.

Every exception carries a stable machine-readable ``code`` and a CLI ``exit_code``
so callers (scripts, the CLI, the Desktop Manager) can branch on failures without
parsing messages.
"""

from __future__ import annotations

from typing import Any, Optional


class EnigmaBrowserError(Exception):
    """Base class for all EnigmaBrowser errors."""

    code = "enigmabrowser_error"
    exit_code = 1

    def __init__(self, message: str, *, hint: Optional[str] = None, details: Optional[dict[str, Any]] = None) -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint
        self.details = details or {}

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.hint:
            data["hint"] = self.hint
        if self.details:
            data["details"] = self.details
        return data

    def __str__(self) -> str:
        return f"{self.message} (hint: {self.hint})" if self.hint else self.message


class ConfigurationError(EnigmaBrowserError):
    code = "configuration_error"
    exit_code = 2


class InstallError(EnigmaBrowserError):
    code = "install_error"
    exit_code = 3


class BrowserNotInstalledError(InstallError):
    code = "browser_not_installed"


class UnsupportedPlatformError(InstallError):
    code = "unsupported_platform"


class IntegrityError(EnigmaBrowserError):
    code = "integrity_error"
    exit_code = 4


class LaunchError(EnigmaBrowserError):
    code = "launch_error"
    exit_code = 5


class ProxyError(EnigmaBrowserError):
    code = "proxy_error"
    exit_code = 6


class ProfileError(EnigmaBrowserError):
    code = "profile_error"
    exit_code = 7


class ProfileNotFoundError(ProfileError):
    code = "profile_not_found"


class ProfileInUseError(ProfileError):
    code = "profile_in_use"


class SecretStoreError(EnigmaBrowserError):
    code = "secret_store_error"
    exit_code = 8


class ProviderError(EnigmaBrowserError):
    code = "provider_error"
    exit_code = 9


class ProviderAuthError(ProviderError):
    code = "provider_auth_error"


class ProviderNotSupportedError(ProviderError):
    code = "provider_not_supported"


class DiagnosticsError(EnigmaBrowserError):
    code = "diagnostics_error"
    exit_code = 10

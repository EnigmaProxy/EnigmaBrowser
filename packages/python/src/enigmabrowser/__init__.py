"""EnigmaBrowser by EnigmaProxy — privacy-focused Chromium automation.

https://enigmaproxy.net/?tracking=enigmabrowser
"""

from __future__ import annotations

__version__ = "0.1.0"

from .errors import (  # noqa: E402
    BrowserNotInstalledError,
    ConfigurationError,
    EnigmaBrowserError,
    InstallError,
    IntegrityError,
    LaunchError,
    ProfileError,
    ProfileInUseError,
    ProfileNotFoundError,
    ProviderError,
    ProxyError,
    SecretStoreError,
)
from .geo import ExitLocation, lookup_exit_location  # noqa: E402
from .installer import install, installed, resolve_executable  # noqa: E402
from .launcher import (  # noqa: E402
    AsyncBrowser,
    AsyncPersistentContext,
    Browser,
    PersistentContext,
    launch,
    launch_async,
    launch_persistent_context,
    launch_persistent_context_async,
)
from .log import configure_logging  # noqa: E402
from .native import NativeBrowser, launch_native  # noqa: E402
from .proxy import ProxyConfig, parse_proxy  # noqa: E402
from .settings import ProfileSettings  # noqa: E402
from .store import Profile, ProfileStore  # noqa: E402

__all__ = [
    "__version__",
    "launch", "launch_async", "launch_persistent_context", "launch_persistent_context_async",
    "launch_native", "NativeBrowser", "lookup_exit_location", "ExitLocation",
    "Browser", "AsyncBrowser", "PersistentContext", "AsyncPersistentContext",
    "install", "installed", "resolve_executable",
    "ProxyConfig", "parse_proxy", "Profile", "ProfileSettings", "ProfileStore", "configure_logging",
    "EnigmaBrowserError", "ConfigurationError", "InstallError", "BrowserNotInstalledError", "IntegrityError",
    "LaunchError", "ProxyError", "ProfileError", "ProfileNotFoundError", "ProfileInUseError",
    "SecretStoreError", "ProviderError",
]

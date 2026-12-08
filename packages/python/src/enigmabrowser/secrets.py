"""Secret storage backed by the operating system credential store.

Windows Credential Manager, macOS Keychain and the freedesktop Secret Service are
used through the ``keyring`` package. There is deliberately NO plaintext fallback:
if no secure backend is available, operations fail with :class:`SecretStoreError`.

Each secret is stored under its own service name ``EnigmaBrowser:<key>`` with the
account ``enigmabrowser``; the Desktop Manager uses the same convention (see
``docs/reference/runtime-layout.md``).
"""

from __future__ import annotations

import os
import re
from typing import Optional

from .errors import SecretStoreError

SERVICE_PREFIX = "EnigmaBrowser"
ACCOUNT = "enigmabrowser"
_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9_.:\-]{0,127}$")

# Environment variables that may supply secrets in headless/CI environments.
ENV_OVERRIDES = {"provider:enigmaproxy:api_key": "ENIGMAPROXY_API_KEY"}


def _service(key: str) -> str:
    if not _KEY_RE.match(key):
        raise SecretStoreError(f"invalid secret key {key!r}")
    return f"{SERVICE_PREFIX}:{key}"


def _keyring():
    try:
        import keyring
        from keyring.errors import KeyringError, NoKeyringError
    except ImportError as exc:  # pragma: no cover - keyring is a hard dependency
        raise SecretStoreError("the 'keyring' package is required for credential storage") from exc
    backend = keyring.get_keyring()
    if type(backend).__module__ == "keyring.backends.fail":
        raise SecretStoreError(
            "no secure OS credential store is available",
            hint="install/unlock a Secret Service provider (e.g. gnome-keyring) or supply secrets via environment variables",
        )
    if type(backend).__module__.startswith(("keyrings.alt", "keyring.backends.null")):
        raise SecretStoreError(f"insecure keyring backend {type(backend).__module__} is not allowed")
    return keyring, (KeyringError, NoKeyringError)


def set_secret(key: str, value: str) -> None:
    if not value:
        raise SecretStoreError("refusing to store an empty secret")
    keyring, errors = _keyring()
    try:
        keyring.set_password(_service(key), ACCOUNT, value)
    except errors as exc:
        raise SecretStoreError(f"could not store secret {key!r}: {exc}") from exc


def get_secret(key: str, *, use_env: bool = True) -> Optional[str]:
    env_name = ENV_OVERRIDES.get(key)
    if use_env and env_name and os.environ.get(env_name):
        return os.environ[env_name]
    keyring, errors = _keyring()
    try:
        return keyring.get_password(_service(key), ACCOUNT)
    except errors as exc:
        raise SecretStoreError(f"could not read secret {key!r}: {exc}") from exc


def delete_secret(key: str) -> bool:
    keyring, errors = _keyring()
    try:
        from keyring.errors import PasswordDeleteError
    except ImportError:  # pragma: no cover
        PasswordDeleteError = Exception  # type: ignore[misc,assignment]
    try:
        keyring.delete_password(_service(key), ACCOUNT)
        return True
    except PasswordDeleteError:
        return False
    except errors as exc:
        raise SecretStoreError(f"could not delete secret {key!r}: {exc}") from exc


def proxy_secret_key(proxy_id: str) -> str:
    return f"proxy:{proxy_id}"

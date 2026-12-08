from __future__ import annotations

import os
from pathlib import Path

import keyring
import pytest
from keyring.backend import KeyringBackend

from enigmabrowser import installer as install_mod


class MemoryKeyring(KeyringBackend):
    """Test-only credential backend (never used outside the test suite)."""

    priority = 1  # type: ignore[assignment]

    def __init__(self) -> None:
        super().__init__()
        self.store: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, username: str):
        return self.store.get((service, username))

    def set_password(self, service: str, username: str, password: str) -> None:
        self.store[(service, username)] = password

    def delete_password(self, service: str, username: str) -> None:
        from keyring.errors import PasswordDeleteError

        if (service, username) not in self.store:
            raise PasswordDeleteError("not found")
        del self.store[(service, username)]


def _find_browser() -> str | None:
    explicit = os.environ.get("ENIGMABROWSER_TEST_EXECUTABLE")
    if explicit and Path(explicit).is_file():
        return explicit
    inst = install_mod.default_installation()
    return str(inst.executable_path) if inst and inst.executable_path.is_file() else None


BROWSER = _find_browser()  # resolved against the developer's ENIGMABROWSER_HOME before isolation


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    """Every test gets its own EnigmaBrowser home and an in-memory keyring."""
    home = tmp_path / "home"
    monkeypatch.setenv("ENIGMABROWSER_HOME", str(home))
    monkeypatch.delenv("ENIGMABROWSER_EXECUTABLE_PATH", raising=False)
    monkeypatch.delenv("ENIGMAPROXY_API_KEY", raising=False)
    monkeypatch.delenv("ENIGMABROWSER_PROVIDER_MOCK", raising=False)
    backend = MemoryKeyring()
    previous = keyring.get_keyring()
    keyring.set_keyring(backend)
    yield home
    keyring.set_keyring(previous)


@pytest.fixture
def memory_keyring() -> MemoryKeyring:
    backend = keyring.get_keyring()
    assert isinstance(backend, MemoryKeyring)
    return backend


@pytest.fixture
def browser_exe(monkeypatch) -> str:
    if BROWSER is None:
        pytest.skip("no browser installed (run `enigmabrowser install` or set ENIGMABROWSER_TEST_EXECUTABLE)")
    monkeypatch.setenv("ENIGMABROWSER_EXECUTABLE_PATH", BROWSER)
    return BROWSER

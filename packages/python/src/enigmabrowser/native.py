"""Interactive browser windows started as a plain browser process.

``launch_persistent_context`` drives the browser through Playwright. That is what automation needs, but it also
makes the window an automated browser: Chromium runs with ``--enable-automation`` (``navigator.webdriver`` is
true and an infobar says the browser is controlled by software), an automation client stays attached to every
page, and the viewport and screen are emulated at a fixed size. Anti-bot checks such as Cloudflare Turnstile
treat that as a bot, so a person using the window cannot get past them (checked on 2026-12-06: Turnstile gave
no token under Playwright and passed at once in a plain browser process).

:func:`launch_native` starts the same browser executable the way a user would, with nothing attached: the
same privacy switches (:func:`.flags.build_native_args`), the profile's data directory and preferences, and
the proxy. Chromium cannot take proxy credentials on its command line, so a proxy with a username is reached
through the local bridge (:class:`.bridge.Socks5Bridge`), which keeps the credentials in this process.

What a plain process cannot apply is reported in :attr:`NativeBrowser.notes` instead of being dropped silently:
the time zone on Windows (Chromium uses the system time zone there; ``TZ`` is honoured on Linux and macOS) and
permission grants (the browser asks, as it normally does).
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Optional, Union

import psutil

from . import processes
from .bridge import Socks5Bridge
from .errors import ConfigurationError, LaunchError
from .flags import build_native_args, privacy_preferences, resolve_webrtc_policy, write_preferences
from .installer import resolve_executable
from .log import get_logger
from .proxy import ProxyConfig, ProxyLike, parse_proxy
from .settings import validate_locale, validate_timezone, validate_viewport

if TYPE_CHECKING:  # pragma: no cover
    from .store import Profile, ProfileStore

log = get_logger("native")

_URL_RE = re.compile(r"^(https?://|about:|chrome://)", re.IGNORECASE)
# A browser that exits this soon after starting handed its window to a browser already using the same
# profile directory (Chromium's single-instance behaviour), or failed to start.
_HANDOFF_SECONDS = 3.0


def _is_brave(executable: Path) -> bool:
    return executable.name.lower() in ("brave.exe", "brave", "brave browser")


def _has_pref(user_data_dir: Path, section: str, key: str) -> bool:
    """Whether the profile's Preferences already set ``section.key`` (so the person's own choice is kept)."""
    import json

    try:
        data = json.loads((user_data_dir / "Default" / "Preferences").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(data, dict) and isinstance(data.get(section), dict) and key in data[section]


def _stop_relaunched(user_data_dir: Path) -> None:
    """After the started process exited early: stop a browser that it may have restarted for this profile
    directory, so no window is left running without a run record."""
    switch = f"--user-data-dir={user_data_dir}"
    for proc in psutil.process_iter(["cmdline"]):
        try:
            cmdline = proc.info["cmdline"] or []
        except psutil.Error:
            continue
        if switch in cmdline and not any(a.startswith("--type=") for a in cmdline):
            log.warning("stopping browser %s restarted for %s", proc.pid, user_data_dir)
            processes._kill_tree(proc)


class NativeBrowser:
    """A browser process started by :func:`launch_native`. ``close()`` releases everything it uses."""

    def __init__(self, process: subprocess.Popen, *, executable: Path, user_data_dir: Path,
                 profile: Optional[Profile], proxy: Optional[ProxyConfig], args: list[str], notes: list[str],
                 bridge: Optional[Socks5Bridge], run: Optional[processes.RunRecord], temp_dir: Optional[Path]) -> None:
        self.process = process
        self.executable = executable
        self.user_data_dir = user_data_dir
        self.profile = profile
        self.proxy = proxy
        self.args = args
        self.notes = notes
        self._bridge = bridge
        self._run = run
        self._temp_dir = temp_dir
        self._closed = False

    @property
    def pid(self) -> int:
        return self.process.pid

    @property
    def run(self) -> Optional[processes.RunRecord]:
        return self._run

    def running(self) -> bool:
        return self.process.poll() is None

    def wait(self, timeout: Optional[float] = None) -> Optional[int]:
        """Wait for the browser to exit; returns its exit code, or None on timeout."""
        try:
            return self.process.wait(timeout)
        except subprocess.TimeoutExpired:
            return None

    def close(self, timeout: float = 10.0) -> bool:
        """Close the browser like closing its window (so the profile is saved), forcing it after ``timeout``.

        Returns True if it closed gracefully or had already exited. Idempotent."""
        graceful = True
        if self.running():
            graceful = _close_gracefully(self.process, timeout)
        self._release()
        return graceful

    def _release(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._bridge is not None:
            self._bridge.stop()
        if self._run is not None:
            self._run.remove()
        if self._temp_dir is not None:
            from .launcher import _rmtree_retry

            _rmtree_retry(self._temp_dir)

    def __enter__(self) -> NativeBrowser:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def __repr__(self) -> str:
        return f"<NativeBrowser pid={self.pid} running={self.running()} proxy={self.proxy.redacted() if self.proxy else None}>"


def _close_gracefully(proc: subprocess.Popen, timeout: float) -> bool:
    try:
        if sys.platform == "win32":
            # Without /F, taskkill posts WM_CLOSE to the browser's windows: the same as closing them.
            subprocess.run(["taskkill", "/PID", str(proc.pid)], capture_output=True, timeout=10, check=False)  # noqa: S603,S607
        else:
            proc.terminate()  # Chromium handles SIGTERM like a normal quit
    except (OSError, subprocess.SubprocessError) as exc:
        log.debug("graceful close request failed: %s", exc)
    try:
        proc.wait(timeout)
        return True
    except subprocess.TimeoutExpired:
        pass
    try:
        root = psutil.Process(proc.pid)
        victims = [root, *root.children(recursive=True)]
    except psutil.Error:
        victims = []
    for victim in victims:
        try:
            victim.kill()
        except psutil.Error:
            pass
    try:
        proc.wait(5)
    except subprocess.TimeoutExpired:
        log.warning("browser process %s did not exit after being killed", proc.pid)
    return False


def accept_languages(locale: str) -> str:
    """``de-DE`` -> ``de-DE,de`` (what Chrome itself stores after choosing a language with a region)."""
    base = locale.split("-", 1)[0]
    return locale if base == locale else f"{locale},{base}"


def launch_native(*, profile: Optional[str] = None, user_data_dir: Optional[Union[str, Path]] = None,
                  store: Optional[ProfileStore] = None, proxy: Optional[ProxyLike] = None, url: Optional[str] = None,
                  args: Optional[list[str]] = None, locale: Optional[str] = None, timezone_id: Optional[str] = None,
                  viewport: Optional[dict[str, int]] = None, webrtc_policy: Optional[str] = None,
                  block_local_dns: Optional[bool] = None, block_third_party_cookies: Optional[bool] = None,
                  do_not_track: Optional[bool] = None, cdp_port: Optional[int] = None,
                  executable_path: Optional[str] = None, auto_install: Optional[bool] = None,
                  allow_insecure_args: bool = False) -> NativeBrowser:
    """Open an interactive browser window as a plain browser process (no automation client attached).

    Profile selection works like :func:`.launcher.launch_persistent_context`: ``profile="name"``, a
    ``user_data_dir``, or neither for a temporary profile deleted on close. ``url`` defaults to the profile's
    start URL. ``viewport`` sets the window size. ``cdp_port`` exposes DevTools on 127.0.0.1 for your own tools.
    """
    from .launcher import _match_proxy_location, _persistent_inputs, _profile_executable, _rmtree_retry

    inputs = _persistent_inputs(user_data_dir, profile, store, proxy, False, locale, timezone_id, viewport,
                                None, webrtc_policy, args, block_third_party_cookies, do_not_track)
    temp_dir: Optional[Path] = inputs["temp_dir"]
    bridge: Optional[Socks5Bridge] = None
    process: Optional[subprocess.Popen] = None
    try:
        prof = inputs["prof"]
        notes: list[str] = []
        _match_proxy_location(inputs)
        if inputs["location"] is not None:
            where = inputs["location"]
            notes.append(f"proxy exits in {where.summary()}; language {inputs['locale'] or 'unchanged'}, "
                         f"time zone {inputs['timezone_id'] or 'unchanged'}")
            notes.extend(where.notes)
        locale = validate_locale(inputs["locale"])
        timezone_id = validate_timezone(inputs["timezone_id"])
        size = validate_viewport(inputs["viewport"])
        start_url = url or (prof.settings.start_url if prof else None)
        if start_url is not None and not _URL_RE.match(start_url):
            raise ConfigurationError(f"cannot open {start_url!r}: use an http(s), about: or chrome:// URL")
        if cdp_port is not None and not 1024 <= cdp_port <= 65535:
            raise ConfigurationError("cdp_port must be between 1024 and 65535")
        if prof is not None and prof.settings.permissions:
            notes.append("permission grants are not applied to interactive windows; the browser asks for them as usual")

        executable = resolve_executable(_profile_executable(inputs, executable_path, auto_install),
                                        auto_install=auto_install)
        upstream = parse_proxy(inputs["proxy"]) if inputs["proxy"] else None
        effective = upstream
        if upstream is not None and upstream.has_auth:
            bridge = Socks5Bridge(upstream).start()
            effective = bridge.local_proxy
            if upstream.bypass:
                effective = ProxyConfig(effective.scheme, effective.host, effective.port, bypass=upstream.bypass)
        policy = resolve_webrtc_policy(inputs["webrtc_policy"], effective)
        browser_args = build_native_args(proxy=effective, webrtc_policy=policy, block_local_dns=block_local_dns,
                                         extra_args=inputs["args"] or (), allow_insecure_args=allow_insecure_args)
        if effective is not None:
            browser_args.append(f"--proxy-server={effective.server}")
            if effective.bypass:
                browser_args.append(f"--proxy-bypass-list={effective.bypass}")
        prefs = privacy_preferences(block_third_party_cookies=inputs["block_third_party_cookies"],
                                    do_not_track=inputs["do_not_track"], webrtc_policy=policy)
        if _is_brave(executable) and not _has_pref(inputs["udd"], "brave", "enable_window_closing_confirm"):
            # Brave asks "close N tabs?" when a window with several tabs is closed, which blocks a graceful stop from
            # the app (it then had to be forced after the timeout). Off unless the profile chose otherwise
            # (measured with Brave 158 on Windows, 2026-12-06; Chrome and Edge do not ask by default).
            prefs["brave"] = {"enable_window_closing_confirm": False}
        if locale:
            browser_args.append(f"--lang={locale}")
            prefs["intl"] = {"accept_languages": accept_languages(locale), "selected_languages": accept_languages(locale)}
        if size:
            browser_args.append(f"--window-size={size['width']},{size['height']}")
        if cdp_port is not None:
            browser_args.append(f"--remote-debugging-port={cdp_port}")
        if executable.name.lower() == "msedge.exe":
            # Microsoft Edge otherwise restarts itself once at startup: the first process starts a second one with
            # this switch and exits with code 0, which would look like a window that closed at once (measured with
            # Edge 158 on Windows, 2026-12-06).
            browser_args.append("--edge-skip-compat-layer-relaunch")
        env = dict(os.environ)
        if timezone_id:
            if sys.platform == "win32":
                notes.append(f"time zone {timezone_id} is not applied: on Windows the browser uses the system time zone "
                             "(automation mode emulates it)")
            else:
                env["TZ"] = timezone_id
        udd: Path = inputs["udd"]
        write_preferences(udd, prefs)
        argv = [str(executable), *browser_args, f"--user-data-dir={udd}"]
        if start_url:
            argv.append(start_url)

        process = subprocess.Popen(argv, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,  # noqa: S603
                                   stderr=subprocess.DEVNULL)
        try:
            code = process.wait(_HANDOFF_SECONDS)
        except subprocess.TimeoutExpired:
            code = None
        if code is not None:
            _stop_relaunched(udd)
            raise LaunchError(
                f"the browser exited at once (code {code})",
                hint="this profile directory is probably open in another browser window already; close it and retry")
        run = processes.start_run(executable, profile_id=prof.id if prof else None, user_data_dir=udd,
                                  headless=False, browser_pid=process.pid)
    except BaseException:
        if process is not None and process.poll() is None:
            _close_gracefully(process, 5)
        if bridge is not None:
            bridge.stop()
        if temp_dir is not None:
            _rmtree_retry(temp_dir)
        raise
    log.info("opened %s natively (proxy=%s)", executable, upstream.redacted() if upstream else None)
    return NativeBrowser(process, executable=executable, user_data_dir=udd, profile=prof, proxy=upstream,
                         args=browser_args, notes=notes, bridge=bridge, run=run, temp_dir=temp_dir)

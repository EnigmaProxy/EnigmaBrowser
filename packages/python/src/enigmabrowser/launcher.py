"""Browser launch APIs (synchronous and asynchronous).

The returned wrappers expose the underlying Playwright objects
(``.playwright_browser`` / ``.context``) for full Playwright interoperability and
delegate unknown attributes to them. They also own the resources EnigmaBrowser
adds — the Playwright driver, the SOCKS5 bridge, the run record and temporary
profile directories — and release all of them on ``close()``.
"""

from __future__ import annotations

import asyncio
import atexit
import shutil
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Optional, Union

from . import paths, processes
from .bridge import Socks5Bridge
from .errors import BrowserNotInstalledError, EnigmaBrowserError, LaunchError, ProfileInUseError
from .flags import build_args, privacy_preferences, resolve_webrtc_policy, write_preferences
from .installer import resolve_executable
from .log import get_logger
from .proxy import ProxyConfig, ProxyLike, parse_proxy
from .settings import validate_locale, validate_permissions, validate_timezone, validate_viewport

if TYPE_CHECKING:  # pragma: no cover
    from playwright.async_api import Browser as PWAsyncBrowser
    from playwright.async_api import BrowserContext as PWAsyncContext
    from playwright.async_api import Page as PWAsyncPage
    from playwright.sync_api import Browser as PWBrowser
    from playwright.sync_api import BrowserContext as PWContext
    from playwright.sync_api import Page as PWPage

    from .store import ProfileStore

log = get_logger("launcher")

_open_resources: set[_Resources] = set()
_open_lock = threading.Lock()


@dataclass(eq=False)
class _Resources:
    """Everything EnigmaBrowser allocates for one launch, released exactly once."""

    bridge: Optional[Socks5Bridge] = None
    run: Optional[processes.RunRecord] = None
    temp_dir: Optional[Path] = None
    closed: bool = False
    extra: dict[str, Any] = field(default_factory=dict)

    def register(self) -> None:
        with _open_lock:
            _open_resources.add(self)

    def release(self) -> None:
        if self.closed:
            return
        self.closed = True
        with _open_lock:
            _open_resources.discard(self)
        if self.bridge is not None:
            self.bridge.stop()
        if self.run is not None:
            self.run.remove()
        if self.temp_dir is not None:
            _rmtree_retry(self.temp_dir)


def _rmtree_retry(path: Path, attempts: int = 10) -> None:
    # On Windows the browser may hold file handles for a moment after exit.
    for _ in range(attempts):
        try:
            shutil.rmtree(path)
            return
        except FileNotFoundError:
            return
        except OSError:
            time.sleep(0.3)
    log.warning("could not remove temporary profile directory %s", path)


@atexit.register
def _release_all() -> None:
    with _open_lock:
        pending = list(_open_resources)
    for res in pending:
        try:
            res.release()
        except Exception:  # noqa: S110  # pragma: no cover - best effort at interpreter exit
            pass


@dataclass
class LaunchPlan:
    executable: Path
    args: list[str]
    proxy: Optional[ProxyConfig]
    playwright_proxy: Optional[dict[str, str]]
    webrtc_policy: str
    context_options: dict[str, Any]
    resources: _Resources


def plan_launch(*, proxy: Optional[ProxyLike] = None, executable_path: Optional[str] = None,
                args: Optional[list[str]] = None, webrtc_policy: str = "auto",
                block_local_dns: Optional[bool] = None, auto_install: Optional[bool] = None,
                allow_insecure_args: bool = False, locale: Optional[str] = None,
                timezone_id: Optional[str] = None, viewport: Optional[dict[str, int]] = None,
                permissions: Optional[list[str]] = None) -> LaunchPlan:
    """Resolve everything needed to start a browser. Starts the SOCKS5 bridge if needed."""
    context_options: dict[str, Any] = {}
    if validate_locale(locale):
        context_options["locale"] = locale
    if validate_timezone(timezone_id):
        context_options["timezone_id"] = timezone_id
    if viewport is not None:
        context_options["viewport"] = validate_viewport(viewport)
    if permissions:
        context_options["permissions"] = validate_permissions(permissions)

    upstream = parse_proxy(proxy) if proxy else None
    executable = resolve_executable(executable_path, auto_install=auto_install)
    resources = _Resources()
    effective = upstream
    if upstream is not None and upstream.requires_bridge:
        resources.bridge = Socks5Bridge(upstream).start()
        effective = resources.bridge.local_proxy
        if upstream.bypass:
            effective = ProxyConfig(effective.scheme, effective.host, effective.port, bypass=upstream.bypass)
    try:
        policy = resolve_webrtc_policy(webrtc_policy, effective)
        browser_args = build_args(proxy=effective, webrtc_policy=policy, block_local_dns=block_local_dns,
                                  extra_args=args or (), allow_insecure_args=allow_insecure_args)
    except BaseException:
        resources.release()
        raise
    return LaunchPlan(executable=executable, args=browser_args, proxy=upstream,
                      playwright_proxy=effective.to_playwright() if effective else None,
                      webrtc_policy=policy, context_options=context_options, resources=resources)


def _launch_error(exc: BaseException, plan: LaunchPlan) -> LaunchError:
    message = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
    return LaunchError(f"failed to launch browser: {message}", details={"executable": str(plan.executable)})


def _resolve_profile(profile: Union[str, None], store: Optional[ProfileStore]):
    from .store import ProfileStore

    own_store = store is None
    store = store or ProfileStore()
    try:
        prof = store.get_profile(profile)  # type: ignore[arg-type]
        if processes.profile_in_use(prof.id):
            raise ProfileInUseError(f"profile {prof.name!r} is already running")
        proxy = store.resolve_proxy(prof.proxy_id) if prof.proxy_id else None
        udd = store.user_data_dir(prof)
        paths.ensure_dir(udd)
        store.mark_launched(prof.id)
        store.log("info", "launch", f"launched profile {prof.name}", prof.id)
        return prof, proxy, udd
    finally:
        if own_store:
            store.close()


def _profile_executable(inputs: dict[str, Any], executable_path: Optional[str],
                        auto_install: Optional[bool]) -> Optional[str]:
    """The profile's own ``browser`` setting, if it has one. An explicit ``executable_path`` still wins; the
    profile's choice wins over ENIGMABROWSER_EXECUTABLE_PATH and the config default. A browser that is not
    installed stops the launch instead of quietly using another one."""
    prof = inputs["prof"]
    if executable_path or prof is None or not prof.settings.browser:
        return executable_path
    from .system_browsers import browser_label, resolve

    try:
        return str(resolve(prof.settings.browser, auto_install=auto_install))
    except BrowserNotInstalledError as exc:
        raise BrowserNotInstalledError(
            f"profile {prof.name!r} runs in {browser_label(prof.settings.browser)}, which is not installed on this "
            "computer", hint="install it, or choose another browser for the profile") from exc


def _match_proxy_location(inputs: dict[str, Any]) -> None:
    """For a profile with ``match_proxy_location``: fill an empty locale and time zone from the proxy's exit
    location (one request through the proxy, see geo.py). A failed lookup stops the launch instead of starting a
    browser whose settings do not match its IP."""
    prof = inputs["prof"]
    inputs["location"] = None
    if prof is None or not prof.settings.match_proxy_location:
        return
    if inputs["proxy"] is None:
        raise LaunchError(f"profile {prof.name!r} matches its proxy's location but has no proxy",
                          hint="assign a proxy, or turn off match_proxy_location")
    if inputs["locale"] and inputs["timezone_id"]:
        return  # both set explicitly; nothing to fill
    from .geo import lookup_exit_location

    try:
        location = lookup_exit_location(inputs["proxy"])
    except EnigmaBrowserError as exc:
        raise LaunchError(f"could not look up the proxy's location for profile {prof.name!r}: {exc.message}",
                          hint="check the proxy, or turn off match_proxy_location and set the locale and "
                               "time zone yourself") from exc
    inputs["location"] = location
    inputs["locale"] = inputs["locale"] or location.locale
    inputs["timezone_id"] = inputs["timezone_id"] or location.timezone_id
    log.info("profile %s: proxy exits in %s; locale=%s timezone=%s", prof.name, location.summary(),
             inputs["locale"], inputs["timezone_id"])


def _persistent_inputs(user_data_dir, profile, store, proxy, headless, locale, timezone_id, viewport,
                       permissions, webrtc_policy, args, block_third_party_cookies, do_not_track):
    """Merge profile settings with explicit arguments (explicit wins)."""
    prof = None
    temp_dir = None
    if profile is not None:
        if user_data_dir is not None:
            raise LaunchError("pass either profile or user_data_dir, not both")
        prof, profile_proxy, udd = _resolve_profile(profile, store)
        s = prof.settings
        proxy = proxy if proxy is not None else profile_proxy
        headless = s.headless if headless is None else headless
        locale = locale or s.locale
        timezone_id = timezone_id or s.timezone_id
        viewport = viewport or s.viewport
        permissions = permissions if permissions is not None else s.permissions
        webrtc_policy = webrtc_policy or s.webrtc_policy
        args = list(s.args) + list(args or [])
        block_third_party_cookies = s.block_third_party_cookies if block_third_party_cookies is None else block_third_party_cookies
        do_not_track = s.do_not_track if do_not_track is None else do_not_track
    elif user_data_dir is not None:
        udd = Path(user_data_dir).expanduser().resolve()
        udd.mkdir(parents=True, exist_ok=True)
    else:
        paths.ensure_dir(paths.temp_profiles_dir())
        udd = temp_dir = Path(tempfile.mkdtemp(prefix="profile-", dir=str(paths.temp_profiles_dir())))
    return dict(
        prof=prof, temp_dir=temp_dir, udd=udd, proxy=proxy,
        headless=True if headless is None else headless, locale=locale, timezone_id=timezone_id,
        viewport=viewport, permissions=permissions, webrtc_policy=webrtc_policy or "auto", args=args,
        block_third_party_cookies=True if block_third_party_cookies is None else block_third_party_cookies,
        do_not_track=True if do_not_track is None else do_not_track,
    )


# ============================================================== synchronous API


class Browser:
    """A launched browser (wraps :class:`playwright.sync_api.Browser`)."""

    def __init__(self, playwright: Any, browser: PWBrowser, plan: LaunchPlan) -> None:
        self._playwright = playwright
        self._browser = browser
        self._plan = plan
        self._defaults = dict(plan.context_options)
        plan.resources.register()

    @property
    def playwright_browser(self) -> PWBrowser:
        return self._browser

    @property
    def playwright(self) -> Any:
        return self._playwright

    @property
    def proxy(self) -> Optional[ProxyConfig]:
        return self._plan.proxy

    @property
    def executable_path(self) -> Path:
        return self._plan.executable

    @property
    def version(self) -> str:
        return self._browser.version

    @property
    def contexts(self) -> list[PWContext]:
        return self._browser.contexts

    def is_connected(self) -> bool:
        return self._browser.is_connected()

    def new_context(self, **options: Any) -> PWContext:
        """Create an isolated context (separate cookies, storage and cache)."""
        return self._browser.new_context(**{**self._defaults, **options})

    def new_page(self, **options: Any) -> PWPage:
        return self._browser.new_page(**{**self._defaults, **options})

    def resource_usage(self) -> Optional[dict[str, Any]]:
        run = self._plan.resources.run
        if run is None or run.browser_pid is None:
            return None
        return processes.process_tree_usage(run.browser_pid, run.browser_create_time)

    def close(self) -> None:
        if self._plan.resources.closed:
            return
        try:
            try:
                self._browser.close()
            except Exception as exc:  # browser may already be gone (crash/kill)
                log.debug("browser.close() failed: %s", exc)
            try:
                self._playwright.stop()
            except Exception as exc:
                log.debug("playwright.stop() failed: %s", exc)
        finally:
            self._plan.resources.release()

    def __enter__(self) -> Browser:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._browser, name)

    def __repr__(self) -> str:
        proxy = self._plan.proxy.redacted() if self._plan.proxy else None
        return f"<enigmabrowser.Browser executable={str(self._plan.executable)!r} proxy={proxy!r}>"


class PersistentContext:
    """A browser running a persistent profile (wraps ``playwright.sync_api.BrowserContext``)."""

    def __init__(self, playwright: Any, context: PWContext, plan: LaunchPlan, user_data_dir: Path,
                 profile: Any = None) -> None:
        self._playwright = playwright
        self._context = context
        self._plan = plan
        self.user_data_dir = user_data_dir
        self.profile = profile
        plan.resources.register()

    @property
    def context(self) -> PWContext:
        return self._context

    @property
    def pages(self) -> list[PWPage]:
        return self._context.pages

    @property
    def proxy(self) -> Optional[ProxyConfig]:
        return self._plan.proxy

    def new_page(self) -> PWPage:
        return self._context.new_page()

    def page(self) -> PWPage:
        """Return the first open page, creating one if necessary."""
        return self._context.pages[0] if self._context.pages else self._context.new_page()

    def resource_usage(self) -> Optional[dict[str, Any]]:
        run = self._plan.resources.run
        if run is None or run.browser_pid is None:
            return None
        return processes.process_tree_usage(run.browser_pid, run.browser_create_time)

    def wait_for_close(self) -> None:
        """Block until the user closes the browser window."""
        self._context.wait_for_event("close", timeout=0)

    def close(self) -> None:
        if self._plan.resources.closed:
            return
        try:
            try:
                self._context.close()
            except Exception as exc:
                log.debug("context.close() failed: %s", exc)
            try:
                self._playwright.stop()
            except Exception as exc:
                log.debug("playwright.stop() failed: %s", exc)
        finally:
            self._plan.resources.release()

    def __enter__(self) -> PersistentContext:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._context, name)


def _start_sync_playwright():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:  # pragma: no cover - hard dependency
        raise LaunchError("the 'playwright' package is required") from exc
    try:
        return sync_playwright().start()
    except Exception as exc:
        raise LaunchError(f"could not start the Playwright driver: {exc}",
                          hint="the synchronous API cannot run inside an asyncio event loop; use launch_async") from exc


def launch(*, headless: bool = True, proxy: Optional[ProxyLike] = None, executable_path: Optional[str] = None,
           args: Optional[list[str]] = None, locale: Optional[str] = None, timezone_id: Optional[str] = None,
           viewport: Optional[dict[str, int]] = None, permissions: Optional[list[str]] = None,
           webrtc_policy: str = "auto", block_local_dns: Optional[bool] = None,
           auto_install: Optional[bool] = None, timeout: float = 30_000, allow_insecure_args: bool = False,
           **playwright_options: Any) -> Browser:
    """Launch a browser with an ephemeral profile.

    ``locale``, ``timezone_id``, ``viewport`` and ``permissions`` become defaults for
    every context created through :meth:`Browser.new_context` / :meth:`Browser.new_page`.
    Additional keyword arguments are forwarded to Playwright's ``chromium.launch``.
    """
    if "chromium_sandbox" in playwright_options and not playwright_options["chromium_sandbox"] and not allow_insecure_args:
        raise LaunchError("disabling the Chromium sandbox requires allow_insecure_args=True")
    plan = plan_launch(proxy=proxy, executable_path=executable_path, args=args, webrtc_policy=webrtc_policy,
                       block_local_dns=block_local_dns, auto_install=auto_install,
                       allow_insecure_args=allow_insecure_args, locale=locale, timezone_id=timezone_id,
                       viewport=viewport, permissions=permissions)
    pw = None
    try:
        pw = _start_sync_playwright()
        known = processes.current_browser_pids(plan.executable)
        browser = pw.chromium.launch(
            executable_path=str(plan.executable), headless=headless, args=plan.args,
            proxy=plan.playwright_proxy, timeout=timeout,
            **{"chromium_sandbox": True, **playwright_options},
        )
    except EnigmaBrowserError:
        if pw is not None:
            pw.stop()
        plan.resources.release()
        raise
    except Exception as exc:
        if pw is not None:
            pw.stop()
        plan.resources.release()
        raise _launch_error(exc, plan) from exc
    plan.resources.run = processes.start_run(plan.executable, headless=headless, known_pids=known)
    log.info("launched %s (proxy=%s)", plan.executable, plan.proxy.redacted() if plan.proxy else None)
    return Browser(pw, browser, plan)


def launch_persistent_context(user_data_dir: Optional[Union[str, Path]] = None, *, profile: Optional[str] = None,
                              store: Optional[ProfileStore] = None, headless: Optional[bool] = None,
                              proxy: Optional[ProxyLike] = None, executable_path: Optional[str] = None,
                              args: Optional[list[str]] = None, locale: Optional[str] = None,
                              timezone_id: Optional[str] = None, viewport: Optional[dict[str, int]] = None,
                              permissions: Optional[list[str]] = None, webrtc_policy: Optional[str] = None,
                              block_local_dns: Optional[bool] = None,
                              block_third_party_cookies: Optional[bool] = None,
                              do_not_track: Optional[bool] = None, auto_install: Optional[bool] = None,
                              timeout: float = 30_000, allow_insecure_args: bool = False,
                              **playwright_options: Any) -> PersistentContext:
    """Launch a browser with a persistent profile.

    * ``profile="name"`` uses a managed profile from the profile store (settings,
      saved proxy and data directory).
    * ``user_data_dir=...`` uses an arbitrary directory.
    * Neither: a temporary profile that is deleted on close.
    """
    inputs = _persistent_inputs(user_data_dir, profile, store, proxy, headless, locale, timezone_id, viewport,
                                permissions, webrtc_policy, args, block_third_party_cookies, do_not_track)
    try:
        _match_proxy_location(inputs)
        plan = plan_launch(proxy=inputs["proxy"], executable_path=_profile_executable(inputs, executable_path, auto_install),
                           args=inputs["args"],
                           webrtc_policy=inputs["webrtc_policy"], block_local_dns=block_local_dns,
                           auto_install=auto_install, allow_insecure_args=allow_insecure_args,
                           locale=inputs["locale"], timezone_id=inputs["timezone_id"],
                           viewport=inputs["viewport"], permissions=inputs["permissions"])
    except BaseException:
        if inputs["temp_dir"]:
            _rmtree_retry(inputs["temp_dir"])
        raise
    plan.resources.temp_dir = inputs["temp_dir"]
    udd: Path = inputs["udd"]
    write_preferences(udd, privacy_preferences(block_third_party_cookies=inputs["block_third_party_cookies"],
                                               do_not_track=inputs["do_not_track"],
                                               webrtc_policy=plan.webrtc_policy))
    pw = None
    try:
        pw = _start_sync_playwright()
        known = processes.current_browser_pids(plan.executable)
        context = pw.chromium.launch_persistent_context(
            str(udd), executable_path=str(plan.executable), headless=inputs["headless"], args=plan.args,
            proxy=plan.playwright_proxy, timeout=timeout,
            **{"chromium_sandbox": True, **plan.context_options, **playwright_options},
        )
    except Exception as exc:
        if pw is not None:
            pw.stop()
        plan.resources.release()
        if isinstance(exc, EnigmaBrowserError):
            raise
        raise _launch_error(exc, plan) from exc
    prof = inputs["prof"]
    plan.resources.run = processes.start_run(plan.executable, profile_id=prof.id if prof else None,
                                             user_data_dir=udd, headless=inputs["headless"], known_pids=known)
    return PersistentContext(pw, context, plan, udd, prof)


# ============================================================= asynchronous API


class AsyncBrowser:
    """Asynchronous counterpart of :class:`Browser`."""

    def __init__(self, playwright: Any, browser: PWAsyncBrowser, plan: LaunchPlan) -> None:
        self._playwright = playwright
        self._browser = browser
        self._plan = plan
        self._defaults = dict(plan.context_options)
        plan.resources.register()

    @property
    def playwright_browser(self) -> PWAsyncBrowser:
        return self._browser

    @property
    def playwright(self) -> Any:
        return self._playwright

    @property
    def proxy(self) -> Optional[ProxyConfig]:
        return self._plan.proxy

    @property
    def version(self) -> str:
        return self._browser.version

    @property
    def contexts(self) -> list[PWAsyncContext]:
        return self._browser.contexts

    def is_connected(self) -> bool:
        return self._browser.is_connected()

    async def new_context(self, **options: Any) -> PWAsyncContext:
        return await self._browser.new_context(**{**self._defaults, **options})

    async def new_page(self, **options: Any) -> PWAsyncPage:
        return await self._browser.new_page(**{**self._defaults, **options})

    def resource_usage(self) -> Optional[dict[str, Any]]:
        run = self._plan.resources.run
        if run is None or run.browser_pid is None:
            return None
        return processes.process_tree_usage(run.browser_pid, run.browser_create_time)

    async def close(self) -> None:
        if self._plan.resources.closed:
            return
        try:
            try:
                await self._browser.close()
            except Exception as exc:
                log.debug("browser.close() failed: %s", exc)
            try:
                await self._playwright.stop()
            except Exception as exc:
                log.debug("playwright.stop() failed: %s", exc)
        finally:
            self._plan.resources.release()

    async def __aenter__(self) -> AsyncBrowser:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.close()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._browser, name)


class AsyncPersistentContext:
    """Asynchronous counterpart of :class:`PersistentContext`."""

    def __init__(self, playwright: Any, context: PWAsyncContext, plan: LaunchPlan, user_data_dir: Path,
                 profile: Any = None) -> None:
        self._playwright = playwright
        self._context = context
        self._plan = plan
        self.user_data_dir = user_data_dir
        self.profile = profile
        plan.resources.register()

    @property
    def context(self) -> PWAsyncContext:
        return self._context

    @property
    def pages(self) -> list[PWAsyncPage]:
        return self._context.pages

    async def new_page(self) -> PWAsyncPage:
        return await self._context.new_page()

    async def page(self) -> PWAsyncPage:
        return self._context.pages[0] if self._context.pages else await self._context.new_page()

    def resource_usage(self) -> Optional[dict[str, Any]]:
        run = self._plan.resources.run
        if run is None or run.browser_pid is None:
            return None
        return processes.process_tree_usage(run.browser_pid, run.browser_create_time)

    async def close(self) -> None:
        if self._plan.resources.closed:
            return
        try:
            try:
                await self._context.close()
            except Exception as exc:
                log.debug("context.close() failed: %s", exc)
            try:
                await self._playwright.stop()
            except Exception as exc:
                log.debug("playwright.stop() failed: %s", exc)
        finally:
            self._plan.resources.release()

    async def __aenter__(self) -> AsyncPersistentContext:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.close()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._context, name)


async def _start_async_playwright():
    from playwright.async_api import async_playwright

    try:
        return await async_playwright().start()
    except Exception as exc:
        raise LaunchError(f"could not start the Playwright driver: {exc}") from exc


async def launch_async(*, headless: bool = True, proxy: Optional[ProxyLike] = None,
                       executable_path: Optional[str] = None, args: Optional[list[str]] = None,
                       locale: Optional[str] = None, timezone_id: Optional[str] = None,
                       viewport: Optional[dict[str, int]] = None, permissions: Optional[list[str]] = None,
                       webrtc_policy: str = "auto", block_local_dns: Optional[bool] = None,
                       auto_install: Optional[bool] = None, timeout: float = 30_000,
                       allow_insecure_args: bool = False, **playwright_options: Any) -> AsyncBrowser:
    """Asynchronous :func:`launch`. Note: a first-run browser download blocks the loop."""
    if "chromium_sandbox" in playwright_options and not playwright_options["chromium_sandbox"] and not allow_insecure_args:
        raise LaunchError("disabling the Chromium sandbox requires allow_insecure_args=True")
    plan = plan_launch(proxy=proxy, executable_path=executable_path, args=args, webrtc_policy=webrtc_policy,
                       block_local_dns=block_local_dns, auto_install=auto_install,
                       allow_insecure_args=allow_insecure_args, locale=locale, timezone_id=timezone_id,
                       viewport=viewport, permissions=permissions)
    pw = None
    try:
        pw = await _start_async_playwright()
        known = processes.current_browser_pids(plan.executable)
        browser = await pw.chromium.launch(
            executable_path=str(plan.executable), headless=headless, args=plan.args,
            proxy=plan.playwright_proxy, timeout=timeout,
            **{"chromium_sandbox": True, **playwright_options},
        )
    except Exception as exc:
        if pw is not None:
            await pw.stop()
        plan.resources.release()
        if isinstance(exc, EnigmaBrowserError):
            raise
        raise _launch_error(exc, plan) from exc
    plan.resources.run = processes.start_run(plan.executable, headless=headless, known_pids=known)
    return AsyncBrowser(pw, browser, plan)


async def launch_persistent_context_async(
        user_data_dir: Optional[Union[str, Path]] = None, *, profile: Optional[str] = None,
        store: Optional[ProfileStore] = None, headless: Optional[bool] = None,
        proxy: Optional[ProxyLike] = None, executable_path: Optional[str] = None,
        args: Optional[list[str]] = None, locale: Optional[str] = None, timezone_id: Optional[str] = None,
        viewport: Optional[dict[str, int]] = None, permissions: Optional[list[str]] = None,
        webrtc_policy: Optional[str] = None, block_local_dns: Optional[bool] = None,
        block_third_party_cookies: Optional[bool] = None, do_not_track: Optional[bool] = None,
        auto_install: Optional[bool] = None, timeout: float = 30_000, allow_insecure_args: bool = False,
        **playwright_options: Any) -> AsyncPersistentContext:
    """Asynchronous :func:`launch_persistent_context`."""
    inputs = _persistent_inputs(user_data_dir, profile, store, proxy, headless, locale, timezone_id, viewport,
                                permissions, webrtc_policy, args, block_third_party_cookies, do_not_track)
    try:
        await asyncio.to_thread(_match_proxy_location, inputs)
        plan = plan_launch(proxy=inputs["proxy"], executable_path=_profile_executable(inputs, executable_path, auto_install),
                           args=inputs["args"],
                           webrtc_policy=inputs["webrtc_policy"], block_local_dns=block_local_dns,
                           auto_install=auto_install, allow_insecure_args=allow_insecure_args,
                           locale=inputs["locale"], timezone_id=inputs["timezone_id"],
                           viewport=inputs["viewport"], permissions=inputs["permissions"])
    except BaseException:
        if inputs["temp_dir"]:
            _rmtree_retry(inputs["temp_dir"])
        raise
    plan.resources.temp_dir = inputs["temp_dir"]
    udd: Path = inputs["udd"]
    write_preferences(udd, privacy_preferences(block_third_party_cookies=inputs["block_third_party_cookies"],
                                               do_not_track=inputs["do_not_track"],
                                               webrtc_policy=plan.webrtc_policy))
    pw = None
    try:
        pw = await _start_async_playwright()
        known = processes.current_browser_pids(plan.executable)
        context = await pw.chromium.launch_persistent_context(
            str(udd), executable_path=str(plan.executable), headless=inputs["headless"], args=plan.args,
            proxy=plan.playwright_proxy, timeout=timeout,
            **{"chromium_sandbox": True, **plan.context_options, **playwright_options},
        )
    except Exception as exc:
        if pw is not None:
            await pw.stop()
        plan.resources.release()
        if isinstance(exc, EnigmaBrowserError):
            raise
        raise _launch_error(exc, plan) from exc
    prof = inputs["prof"]
    plan.resources.run = processes.start_run(plan.executable, profile_id=prof.id if prof else None,
                                             user_data_dir=udd, headless=inputs["headless"], known_pids=known)
    return AsyncPersistentContext(pw, context, plan, udd, prof)

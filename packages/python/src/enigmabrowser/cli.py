"""``enigmabrowser`` command-line interface.

Exit codes: 0 success, 1 unexpected error, 2 usage/configuration error, 3 install,
4 integrity, 5 launch, 6 proxy, 7 profile, 8 credential store, 9 provider,
10 diagnostics reported failures, 130 interrupted.
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import signal
import sys
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

from . import __version__, paths, processes, secrets
from . import config as config_mod
from . import installer as install_mod
from .errors import ConfigurationError, EnigmaBrowserError, ProfileError, ProviderError, ProxyError
from .log import configure_logging

REFERRAL = "https://enigmaproxy.net/?tracking=enigmabrowser"


# ----------------------------------------------------------------- output utils


def _print_json(data: Any) -> None:
    print(json.dumps(data, indent=2, default=str))


def _table(rows: list[list[str]], headers: list[str]) -> None:
    if not rows:
        print("(none)")
        return
    widths = [max(len(str(x)) for x in col) for col in zip(headers, *rows, strict=True)]
    print("  ".join(h.upper().ljust(w) for h, w in zip(headers, widths, strict=True)))
    for row in rows:
        print("  ".join(str(c).ljust(w) for c, w in zip(row, widths, strict=True)))


def _fmt_bytes(value: Optional[int]) -> str:
    if value is None:
        return "-"
    for unit in ("B", "KiB", "MiB", "GiB"):
        if value < 1024:
            return f"{value:.0f} {unit}"
        value //= 1024
    return f"{value} TiB"


def _progress() -> Callable[[int, Optional[int]], None]:
    state = {"last": -1}

    def report(done: int, total: Optional[int]) -> None:
        if not sys.stderr.isatty():
            return
        if total:
            pct = int(done * 100 / total)
            if pct != state["last"]:
                state["last"] = pct
                sys.stderr.write(f"\rdownloading… {pct:3d}% ({_fmt_bytes(done)} / {_fmt_bytes(total)})")
        else:
            sys.stderr.write(f"\rdownloading… {_fmt_bytes(done)}")
        sys.stderr.flush()

    return report


def _read_secret(prompt: str, from_stdin: bool) -> str:
    if from_stdin or not sys.stdin.isatty():
        value = sys.stdin.readline().rstrip("\r\n")
    else:
        value = getpass.getpass(prompt)
    if not value:
        raise ConfigurationError("no value provided")
    return value


def _store():
    from .store import ProfileStore

    return ProfileStore()


# ------------------------------------------------------------------- commands


def cmd_install(args: argparse.Namespace) -> int:
    inst = install_mod.install(args.version, channel=args.channel, force=args.force, progress=_progress())
    if sys.stderr.isatty():
        sys.stderr.write("\n")
    if args.json:
        _print_json(inst.to_dict())
    else:
        print(f"Installed {inst.source} {inst.version} ({inst.platform})")
        print(f"  executable: {inst.executable_path}")
        print(f"  archive sha256: {inst.archive_sha256}")
        if inst.source == "chrome-for-testing":
            print("  note: upstream Chrome for Testing reference build (not an EnigmaBrowser engine build)")
    return 0


def cmd_update(args: argparse.Namespace) -> int:
    previous = install_mod.default_installation()
    inst = install_mod.install(progress=_progress())
    if sys.stderr.isatty():
        sys.stderr.write("\n")
    removed = []
    if args.prune:
        for other in install_mod.installed():
            if other.key != inst.key:
                install_mod.uninstall(other.key)
                removed.append(other.version)
    changed = previous is None or previous.key != inst.key
    if args.json:
        _print_json({"version": inst.version, "updated": changed, "removed": removed})
    else:
        print(f"{'Updated to' if changed else 'Already up to date:'} {inst.version}")
        for version in removed:
            print(f"  removed {version}")
    return 0


def cmd_version(args: argparse.Namespace) -> int:
    from . import system_browsers

    inst = install_mod.default_installation()
    active = system_browsers.active_browser()
    data = {"sdk": __version__, "home": str(paths.home()),
            "browser": inst.to_dict() if inst else None,
            # Same precedence as resolve_executable(): the environment variable, then the config key.
            "executable_override": os.environ.get(install_mod.EXECUTABLE_ENV) or config_mod.load_config().executable_path,
            "active_browser": active}
    try:
        from importlib.metadata import PackageNotFoundError, version

        data["playwright"] = version("playwright")
    except PackageNotFoundError:
        data["playwright"] = None
    if args.json:
        _print_json(data)
    else:
        print(f"EnigmaBrowser SDK {__version__} (Playwright {data['playwright']})")
        print(f"home: {data['home']}")
        if active and active["kind"] != "managed":
            label = f"{active['name']} {active['version'] or ''}".rstrip() if active["name"] else "custom executable"
            print(f"browser: {label} at {active['path']} (from {active['source']})")
        elif inst:
            print(f"browser: {inst.source} {inst.version} ({inst.platform}) at {inst.executable_path}")
        else:
            print("browser: not installed (run `enigmabrowser install`)")
        print(f"EnigmaProxy: {REFERRAL}")
    return 0


def cmd_browsers(args: argparse.Namespace) -> int:
    if args.action == "list":
        default = install_mod.default_installation()
        items = install_mod.installed()
        if args.json:
            _print_json([dict(i.to_dict(), default=bool(default and i.key == default.key)) for i in items])
        else:
            _table([[("*" if default and i.key == default.key else ""), i.version, i.source, i.platform,
                     i.installed_at] for i in items], ["", "version", "source", "platform", "installed"])
    elif args.action == "available":
        versions = install_mod.available_versions(args.limit)
        _print_json(versions) if args.json else print("\n".join(versions))
    elif args.action == "system":
        from . import system_browsers

        active = system_browsers.active_browser()
        found = [dict(b.to_dict(), in_use=bool(active and active["kind"] == "system" and active["id"] == b.id))
                 for b in system_browsers.detect()]
        if args.json:
            _print_json(found)
        elif not found:
            print("no Chromium-based browser found in the usual install locations")
        else:
            _table([[("*" if b["in_use"] else ""), b["id"], b["name"], b["version"] or "?", b["path"]] for b in found],
                   ["", "id", "name", "version", "path"])
    elif args.action == "use":
        _use_browser(args)
    elif args.action == "uninstall":
        inst = install_mod.uninstall(args.version)
        print(f"removed {inst.version}")
    elif args.action == "path":
        print(install_mod.resolve_executable(auto_install=False))
    return 0


def _use_browser(args: argparse.Namespace) -> None:
    """``browsers use VERSION`` (a managed runtime) or ``browsers use --system ID`` (a browser installed on this
    computer). The choice is the config key ``executable_path``: set for an installed browser, cleared for a managed
    runtime, so the two never disagree."""
    from . import system_browsers

    if bool(args.version) == bool(args.system):
        raise ConfigurationError("give a managed VERSION or --system ID", hint="see `enigmabrowser browsers system`")
    config = config_mod.load_config()
    if args.system:
        browser = system_browsers.find(args.system)
        config.executable_path = browser.path
        config_mod.save_config(config)
        print(f"profiles now launch with {browser.name} {browser.version or ''}".rstrip() + f" ({browser.path})")
        for note in browser.notes:
            print(f"note: {note}", file=sys.stderr)
    else:
        inst = install_mod.set_default(args.version)
        if config.executable_path:
            config.executable_path = None
            config_mod.save_config(config)
        print(f"default browser: {inst.version}")
    if os.environ.get(install_mod.EXECUTABLE_ENV):
        print(f"warning: {install_mod.EXECUTABLE_ENV} is set and takes precedence over this choice", file=sys.stderr)


def _status_symbol(status: str) -> str:
    return {"pass": "PASS", "fail": "FAIL", "warn": "WARN", "skip": "SKIP", "error": "ERR "}[status]


def _resolve_cli_proxy(args: argparse.Namespace):
    if getattr(args, "proxy", None):
        return args.proxy
    if getattr(args, "saved_proxy", None):
        with _store() as store:
            return store.resolve_proxy(args.saved_proxy)
    if getattr(args, "profile", None):
        with _store() as store:
            prof = store.get_profile(args.profile)
            return store.resolve_proxy(prof.proxy_id) if prof.proxy_id else None
    return None


def cmd_doctor(args: argparse.Namespace) -> int:
    from .diagnostics import run_diagnostics

    proxy = _resolve_cli_proxy(args)

    def show(result) -> None:
        if not args.json:
            print(f"[{_status_symbol(result.status)}] {result.title}: {result.summary} ({result.duration_ms} ms)")

    if not args.json:
        print(f"EnigmaBrowser doctor — local test environment{' + external endpoints' if args.external else ''}")
    report = run_diagnostics(proxy=proxy, external=args.external, only=args.check or None, on_result=show)
    if args.json:
        _print_json(report.to_dict())
    elif not args.external:
        print("External checks (public IP, IPv4/IPv6, TLS) were not run; add --external to contact third-party endpoints.")
    return 0 if report.ok else 10


def cmd_cleanup(args: argparse.Namespace) -> int:
    report = processes.cleanup_orphans(dry_run=args.dry_run)
    if args.json:
        _print_json(report)
    elif not report:
        print("no orphaned browsers or stale run records")
    else:
        for entry in report:
            print(f"{entry['action']}: run {entry['run_id'][:8]} browser pid {entry['browser_pid']} "
                  f"({entry['terminated_processes']} processes)")
    return 0


def _profile_headless(name: Optional[str]) -> bool:
    if name is None:
        return False
    with _store() as store:
        return store.get_profile(name).settings.headless


def cmd_launch(args: argparse.Namespace) -> int:
    headless = args.headless if args.headless is not None else _profile_headless(args.profile)
    if not headless and not getattr(args, "automation", False):
        return _launch_native_window(args)
    from .launcher import launch_persistent_context

    extra = []
    if args.cdp_port is not None:
        if not 1024 <= args.cdp_port <= 65535:
            raise ConfigurationError("--cdp-port must be between 1024 and 65535")
        extra.append(f"--remote-debugging-port={args.cdp_port}")
    ctx = launch_persistent_context(profile=args.profile, proxy=args.proxy, headless=args.headless,
                                    args=extra, user_data_dir=args.user_data_dir)
    try:
        page = ctx.page()
        start_url = args.url or (ctx.profile.settings.start_url if ctx.profile else None)
        if start_url:
            page.goto(start_url)
        label = f"profile {ctx.profile.name!r}" if ctx.profile else f"user data dir {ctx.user_data_dir}"
        print(f"Browser running ({label}). Close the window or press Ctrl+C to stop.", flush=True)
        if args.cdp_port is not None:
            print(f"CDP endpoint: http://127.0.0.1:{args.cdp_port} (loopback only; any local process can control the browser)", flush=True)
        signal.signal(signal.SIGINT, signal.default_int_handler)
        _wait_until_closed_or_stopped(ctx)
    except KeyboardInterrupt:
        pass
    finally:
        ctx.close()
    return 0


def _launch_native_window(args: argparse.Namespace) -> int:
    """An interactive window as a plain browser process: no automation client, so sites see a normal browser."""
    from .native import launch_native

    browser = launch_native(profile=args.profile, user_data_dir=args.user_data_dir, proxy=args.proxy, url=args.url,
                            cdp_port=args.cdp_port)
    try:
        for note in browser.notes:
            print(f"note: {note}", file=sys.stderr, flush=True)
        label = f"profile {browser.profile.name!r}" if browser.profile else f"user data dir {browser.user_data_dir}"
        print(f"Browser running ({label}). Close the window or press Ctrl+C to stop.", flush=True)
        if args.cdp_port is not None:
            print(f"CDP endpoint: http://127.0.0.1:{args.cdp_port} (loopback only; any local process can control the browser)", flush=True)
        signal.signal(signal.SIGINT, signal.default_int_handler)
        run = browser.run
        while browser.wait(0.5) is None:
            if run is not None and run.stop_path.exists():
                break
    except KeyboardInterrupt:
        pass
    finally:
        browser.close()
    return 0


def _wait_until_closed_or_stopped(ctx) -> None:
    """Block until the user closes the browser or a stop is requested (``profiles stop``)."""
    from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

    run = ctx._plan.resources.run
    while True:
        if run is not None and run.stop_path.exists():
            return
        try:
            ctx.context.wait_for_event("close", timeout=500)
            return
        except PlaywrightTimeoutError:
            continue


def _settings_from_args(args: argparse.Namespace) -> dict[str, Any]:
    settings: dict[str, Any] = {}
    if args.locale is not None:
        settings["locale"] = args.locale or None
    if args.timezone is not None:
        settings["timezone_id"] = args.timezone or None
    if args.viewport is not None:
        if args.viewport == "":
            settings["viewport"] = None
        else:
            try:
                w, h = args.viewport.lower().split("x")
                settings["viewport"] = {"width": int(w), "height": int(h)}
            except ValueError as exc:
                raise ConfigurationError("--viewport must look like 1366x768") from exc
    if args.webrtc_policy is not None:
        settings["webrtc_policy"] = args.webrtc_policy
    if args.permission is not None:
        settings["permissions"] = args.permission
    elif getattr(args, "no_permissions", False):
        settings["permissions"] = []
    if args.headless is not None:
        settings["headless"] = args.headless
    if args.start_url is not None:
        settings["start_url"] = args.start_url or None
    if args.third_party_cookies is not None:
        settings["block_third_party_cookies"] = args.third_party_cookies == "block"
    if args.match_proxy_location is not None:
        settings["match_proxy_location"] = args.match_proxy_location == "on"
    if args.browser is not None:
        settings["browser"] = args.browser or None
    return settings


def _profile_row(p, store, running: set[str]) -> list[str]:
    proxy = store.get_proxy(p.proxy_id).name if p.proxy_id else "-"
    return [p.name, "running" if p.id in running else "stopped", p.folder or "-", ",".join(p.tags) or "-",
            proxy, (p.last_launched_at or "never")[:19]]


def cmd_profiles(args: argparse.Namespace) -> int:
    with _store() as store:
        action = args.action
        if action == "list":
            profiles = store.list_profiles(search=args.search, folder=args.folder, tag=args.tag, sort=args.sort)
            running = {r.profile_id for r in processes.active_runs() if r.profile_id}
            if args.json:
                _print_json([dict(p.to_dict(), running=p.id in running) for p in profiles])
            else:
                _table([_profile_row(p, store, running) for p in profiles],
                       ["name", "status", "folder", "tags", "proxy", "last launched"])
        elif action == "create":
            proxy_id = store.get_proxy(args.proxy).id if args.proxy else None
            prof = store.create_profile(args.name, folder=args.folder or "", tags=args.tag or [], notes=args.notes or "",
                                        proxy_id=proxy_id, settings=_settings_from_args(args))
            _print_json(prof.to_dict()) if args.json else print(f"created profile {prof.name} ({prof.id})")
        elif action == "show":
            prof = store.get_profile(args.name)
            data = prof.to_dict()
            data["user_data_dir"] = str(store.user_data_dir(prof))
            data["running"] = processes.profile_in_use(prof.id)
            _print_json(data)
        elif action == "update":
            changes: dict[str, Any] = {}
            if args.new_name:
                changes["name"] = args.new_name
            if args.folder is not None:
                changes["folder"] = args.folder
            if args.tag is not None:
                changes["tags"] = args.tag
            elif args.no_tags:
                changes["tags"] = []
            if args.notes is not None:
                changes["notes"] = args.notes
            if args.proxy is not None:
                changes["proxy_id"] = store.get_proxy(args.proxy).id if args.proxy else None
            settings = _settings_from_args(args)
            if settings:
                changes["settings"] = settings
            if not changes:
                raise ConfigurationError("nothing to update")
            prof = store.update_profile(args.name, **changes)
            _print_json(prof.to_dict()) if args.json else print(f"updated profile {prof.name}")
        elif action == "duplicate":
            prof = store.duplicate_profile(args.name, args.new_name, copy_data=args.copy_data)
            print(f"created {prof.name} from {args.name}{' (with browsing data)' if args.copy_data else ''}")
        elif action == "delete":
            if not args.yes:
                if not sys.stdin.isatty():
                    raise ConfigurationError("refusing to delete without --yes in non-interactive mode")
                answer = input(f"Delete profile {args.name!r}{'' if args.keep_data else ' and ALL its browsing data'}? [y/N] ")
                if answer.strip().lower() not in ("y", "yes"):
                    print("aborted")
                    return 1
            prof = store.delete_profile(args.name, delete_data=not args.keep_data)
            print(f"deleted profile {prof.name}")
        elif action == "export":
            data = store.export_profile(args.name)
            text = json.dumps(data, indent=2)
            if args.output:
                Path(args.output).write_text(text, encoding="utf-8")
                print(f"exported {args.name} to {args.output} (configuration only; no cookies or secrets)")
            else:
                print(text)
        elif action == "import":
            raw = sys.stdin.read() if args.file == "-" else Path(args.file).read_text(encoding="utf-8")
            try:
                data = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise ConfigurationError(f"not a valid profile export: {exc}") from None
            prof = store.import_profile(data, name=args.name)
            print(f"imported profile {prof.name} ({prof.id})")
            if data.get("proxy") and data["proxy"].get("username"):
                print("note: proxy passwords are never exported; set it with `enigmabrowser proxy add` if required")
        elif action == "status":
            sessions: list[dict[str, Any]] = []
            for run in processes.active_runs():
                if not run.profile_id:
                    continue
                try:
                    prof = store.get_profile(run.profile_id)
                except EnigmaBrowserError:
                    continue
                sessions.append({"profile_id": prof.id, "name": prof.name, "run_id": run.run_id,
                                "started_at": run.started_at, "headless": run.headless, "owner_pid": run.owner_pid,
                                "browser_pid": run.browser_pid,
                                "usage": processes.process_tree_usage(run.browser_pid, run.browser_create_time)
                                if run.browser_pid else None})
            if args.json:
                _print_json(sessions)
            else:
                _table([[r["name"], r["browser_pid"] or "-", _fmt_bytes((r["usage"] or {}).get("rss_bytes")),
                         (r["usage"] or {}).get("processes", "-"), r["started_at"][:19]] for r in sessions],
                       ["profile", "browser pid", "memory", "processes", "started"])
        elif action == "stop":
            prof = store.get_profile(args.name)
            result = processes.request_stop(prof.id, timeout=args.timeout)
            if result["action"] == "stopped":
                store.log("info", "launch", f"stopped profile {prof.name}"
                          f"{'' if result.get('graceful') else ' (forced)'}", prof.id)
            _print_json(result) if args.json else print(f"{prof.name}: {result['action'].replace('_', ' ')}")
            return 0
        elif action == "launch":
            launch_args = argparse.Namespace(profile=args.name, proxy=None, headless=args.headless,
                                             url=args.url, cdp_port=args.cdp_port, user_data_dir=None,
                                             automation=args.automation)
            store.close()
            return cmd_launch(launch_args)
    return 0


def cmd_proxy(args: argparse.Namespace) -> int:
    from .proxy import parse_proxy

    action = args.action
    if action == "test":
        from .diagnostics import run_diagnostics

        if args.proxy and not args.saved_proxy and ":" not in args.proxy:
            raise ProxyError(f"{args.proxy!r} is not a proxy URL; to test a saved proxy use --saved {args.proxy}")
        proxy = _resolve_cli_proxy(args)
        if proxy is None:
            raise ProxyError("give a proxy URL or --saved NAME")
        checks = ["proxy_reachable", "webrtc"] + ([] if args.no_external else ["public_ip"])

        def show(result) -> None:
            if not args.json:
                print(f"[{_status_symbol(result.status)}] {result.title}: {result.summary}")

        report = run_diagnostics(proxy=proxy, external=not args.no_external, only=checks, on_result=show)
        if args.json:
            _print_json(report.to_dict())
        return 0 if report.ok else 10
    if action == "locate":
        from .geo import lookup_exit_location

        proxy = _resolve_cli_proxy(args)
        if proxy is None:
            raise ProxyError("give a proxy URL or --saved NAME")
        loc = lookup_exit_location(proxy)
        if args.json:
            _print_json(loc.to_dict())
            return 0
        print(f"Exit IP:     {loc.ip}")
        print(f"Location:    {', '.join(p for p in (loc.city, loc.region, loc.country) if p) or '-'} ({loc.country_code})")
        print(f"Language:    {loc.locale or '-'}")
        print(f"Time zone:   {loc.timezone_id or '-'}")
        for note in loc.notes:
            print(f"note: {note}", file=sys.stderr)
        return 0
    if action == "import":
        # One proxy per line (URL or host:port:user:pass), read from stdin so passwords never appear in argv.
        lines = [ln.strip() for ln in sys.stdin.read().splitlines() if ln.strip()]
        if len(lines) > 1000:
            raise ProxyError("at most 1000 proxies per import")
        parsed = []
        for number, line in enumerate(lines, 1):
            try:
                parsed.append(parse_proxy(line))
            except ProxyError as exc:
                raise ProxyError(f"line {number} is not a proxy: {exc.message}") from None
        meta = {k: v for k, v in (("package_id", args.package), ("product", args.product), ("country", args.country),
                                  ("session", args.session or None), ("source", "import")) if v}
        profiles = _profile_options(args)
        saved = _save_proxies(args.prefix, parsed, provider=args.provider, meta=meta, profiles=profiles)
        created = saved if profiles is not None else []
        if args.json:
            _print_json({"saved": saved, "profiles": created})
        else:
            print(f"saved {len(saved)} prox{'y' if len(saved) == 1 else 'ies'}: {', '.join(saved)}")
            if created:
                print(f"created {len(created)} profile{'' if len(created) == 1 else 's'} with the same names")
        return 0
    with _store() as store:
        if action == "list":
            items = store.list_proxies()
            if args.json:
                _print_json([p.to_dict() for p in items])
            else:
                _table([[p.name, p.server, p.username or "-", "yes" if p.has_password else "no", p.provider or "-"]
                        for p in items], ["name", "server", "username", "password", "provider"])
        elif action == "add":
            cfg = parse_proxy(args.url)
            if args.ask_password or args.password_stdin:  # either flag means: read the password, not from argv
                from dataclasses import replace

                flag = "--password-stdin" if args.password_stdin else "--ask-password"
                if cfg.username is None:
                    raise ProxyError(f"{flag} requires a username in the proxy URL")
                if cfg.password:
                    raise ProxyError(f"the proxy URL already contains a password; remove it or drop {flag}")
                cfg = replace(cfg, password=_read_secret("Proxy password: ", args.password_stdin))
            rec = store.add_proxy(args.name, cfg)
            print(f"saved proxy {rec.name} ({rec.server}); password {'stored in OS credential store' if rec.has_password else 'not set'}")
        elif action == "remove":
            rec = store.delete_proxy(args.name)
            print(f"removed proxy {rec.name}")
        elif action == "build":
            password = _read_secret("EnigmaProxy gateway password: ", args.password_stdin)
            cfg = _build_gateway(args, password)
            if args.save:
                rec = store.add_proxy(args.save, cfg, provider="enigmaproxy", provider_meta={
                    "product": args.product, "country": args.country, "region": args.region, "city": args.city})
                print(f"saved proxy {rec.name} ({cfg.redacted()})")
            else:
                print(cfg.redacted())
                print("(password hidden; use --save NAME to store it in the OS credential store)")
    return 0


def _build_gateway(args: argparse.Namespace, password: str):
    """Build an EnigmaProxy gateway proxy; ``--session auto`` generates a documented-format id."""
    from .providers import GatewayOptions, get_provider

    opts = GatewayOptions(product=args.product, username=args.username, password=password, protocol=args.protocol,
                          country=args.country, region=args.region, city=args.city, session=args.session,
                          session_minutes=args.session_minutes)
    return get_provider().build_proxy(opts)


def _package_rows(packages) -> list[list[str]]:
    return [[p.id, p.product or "-", (p.created_at or "-")[:10], p.username or "-"] for p in packages]


def _print_package(package) -> None:
    def show(label: str, value: object) -> None:
        print(f"{label + ':':<20}{'-' if value is None or value == '' else value}")

    state, reason = package.status()
    show("Package", package.id)
    show("Product", package.product)
    show("Plan", package.plan_id)
    show("Status", state.replace("_", " ") + (f" ({reason})" if reason else ""))
    show("Created", package.created_at)
    show("Start", package.start_date)
    show("End", package.end_date)
    show("Username", package.username)
    if package.assigned_ips:
        # ISP: fixed IPs, reached directly; connection.hostname is not where they are served.
        show("SOCKS5 port", package.socks5_port)
    else:
        # The API does not state the bandwidth unit, so the numbers are shown as returned.
        show("Bandwidth used", package.used_bandwidth)
        show("Bandwidth left", package.remaining_bandwidth)
        if package.connection:
            c = package.connection
            show("Gateway", c.hostname)
            show("HTTP port", c.port_http)
            show("SOCKS5 port", c.port_socks)
    if package.proxies:
        print(f"{'Assigned IPs' if package.assigned_ips else 'Proxies'} ({len(package.proxies)}):")
        for proxy in package.proxies:
            print(f"  {proxy.redacted()}")
    if package.unparsed_proxies:
        print(f"({package.unparsed_proxies} proxy entries could not be parsed; see --json --show-credentials)")


def _save_proxies(prefix: str, proxies: list, *, provider: Optional[str] = None,
                  meta: Optional[dict] = None, profiles: Optional[dict] = None) -> list[str]:
    """Save proxies as PREFIX (one) or PREFIX-1..N. Passwords go to the OS credential store.

    With ``profiles`` ({"folder": str, "match_proxy_location": bool}), also create one profile per proxy, with the
    same name and that proxy. All names are checked first; if anything fails part-way, everything this call
    created is removed again."""
    if not proxies:
        raise ProxyError("no proxies to save")
    names = [prefix] if len(proxies) == 1 else [f"{prefix}-{i}" for i in range(1, len(proxies) + 1)]
    with _store() as store:
        taken = {p.name for p in store.list_proxies()} & set(names)
        if taken:
            raise ProxyError(f"saved proxy names already in use: {', '.join(sorted(taken))}",
                             hint="choose another prefix or remove those proxies")
        if profiles is not None:
            taken = {p.name for p in store.list_profiles()} & set(names)
            if taken:
                raise ProfileError(f"profile names already in use: {', '.join(sorted(taken))}",
                                   hint="choose another prefix or rename those profiles")
        saved: list[str] = []
        created: list[str] = []
        try:
            for name, proxy in zip(names, proxies, strict=True):
                rec = store.add_proxy(name, proxy, provider=provider, provider_meta=meta)
                saved.append(name)
                if profiles is not None:
                    store.create_profile(name, folder=profiles.get("folder") or "", proxy_id=rec.id,
                                         settings={"match_proxy_location": bool(profiles.get("match_proxy_location"))})
                    created.append(name)
        except Exception:
            for name in created:
                store.delete_profile(name)
            for name in saved:
                store.delete_proxy(name)
            raise
    return saved


def _profile_options(args: argparse.Namespace) -> Optional[dict]:
    """``--profiles [--folder F] [--match-proxy-location]`` -> options for :func:`_save_proxies`."""
    if not getattr(args, "profiles", False):
        if getattr(args, "folder", None) or getattr(args, "match_proxy_location", False):
            raise ConfigurationError("--folder and --match-proxy-location need --profiles")
        return None
    if hasattr(args, "save") and not args.save:
        raise ConfigurationError("--profiles needs --save PREFIX (the profiles get the proxies' names)")
    return {"folder": (args.folder or "").strip(), "match_proxy_location": bool(args.match_proxy_location)}


def _save_generated(prefix: str, generated, options, profiles: Optional[dict] = None) -> list[str]:
    meta = {"package_id": generated.package_id, "product": generated.product, "protocol": options.protocol,
            "country": options.country, "state": options.state, "city": options.city,
            "session": options.session, "source": "customer_api"}
    return _save_proxies(prefix, list(generated.proxies), provider="enigmaproxy", meta=meta, profiles=profiles)


def _resolve_targeting(provider, package_id: str, country: Optional[str], state: Optional[str],
                       city: Optional[str]) -> tuple[Optional[str], Optional[str], Optional[str]]:
    """Check the package can target these locations and turn names into the API's codes.

    Only Residential and Budget Residential packages can choose a location; others ignore it, so asking is an error."""
    from .providers import GenerateOptions, check_targeting, location_product_for
    from .providers.customer_api import resolve_location

    package = provider.package(package_id)
    check_targeting(package.product, GenerateOptions(package_id, country=country, state=state, city=city))
    product = location_product_for(package.product)
    assert product is not None  # check_targeting raised otherwise
    if not country:
        raise ProviderError("state/city targeting needs --country")
    country = resolve_location(country, provider.countries(product), "country").code
    if state:
        state = resolve_location(state, provider.states(product, country), "state").code
    if city:
        city = resolve_location(city, provider.cities(product, country, state), "city").code
    return country, state, city


def cmd_provider(args: argparse.Namespace) -> int:
    from .providers import GenerateOptions, get_provider

    provider = get_provider()
    if provider.is_mock:
        print("WARNING: development mock provider active (ENIGMABROWSER_PROVIDER_MOCK=1); data is NOT real", file=sys.stderr)
    action = args.action
    if action == "products":
        items = provider.products()
        if args.json:
            _print_json([p.to_dict() for p in items])
        else:
            _table([[p.key, p.label, p.host or "assigned", ",".join(f"{k}:{v}" for k, v in p.ports.items()) or "assigned",
                     ",".join(k for k, v in p.supports.items() if v) or "-"] for p in items],
                   ["key", "product", "host", "ports", "targeting"])
            print(f"\nEnigmaProxy: {REFERRAL}")
    elif action == "capabilities":
        _print_json(provider.capabilities())
    elif action == "formats":
        from .providers import formats

        for fmt in formats():
            print(fmt)
    elif action == "locations":
        product = args.product
        if args.package:
            from .providers import location_product_for

            pkg = provider.package(args.package)
            product = location_product_for(pkg.product)
            if product is None:
                raise ProviderError(f"package {pkg.id} ({pkg.product}) cannot choose a location",
                                    hint="locations exist for Residential and Budget Residential packages only")
        if not product:
            raise ProviderError("give --product residential|budget_residential or --package ID")
        locs = provider.locations(args.kind, product, country=args.country, state=args.state)
        if args.search:
            needle = args.search.casefold()
            locs = [loc for loc in locs if needle in loc.code.casefold() or needle in loc.label.casefold()]
        if args.json:
            _print_json([loc.to_dict() for loc in locs])
        else:
            _table([[loc.code, loc.label] for loc in locs], ["code", "name"])
            print(f"\n{len(locs)} {args.kind}", file=sys.stderr)
    elif action == "packages":
        if args.details or args.active:
            rows = provider.packages_detailed()
            hidden = 0
            if args.active:
                kept = [(p, e) for p, e in rows if p.status()[0] not in ("expired", "used_up")]
                hidden = len(rows) - len(kept)
                rows = kept
            if args.json:
                out = []
                for pkg, err in rows:
                    item = pkg.to_dict(include_secrets=args.show_credentials)
                    if err:
                        item["details_error"] = err
                    out.append(item)
                _print_json(out)
            else:
                def status_cell(pkg, err) -> str:
                    state, reason = pkg.status()
                    return f"details failed: {err}" if err else state.replace("_", " ") + (f" ({reason})" if reason else "")
                _table([[p.id, p.product or "-", status_cell(p, e), (p.end_date or "-")[:10], p.username or "-"] for p, e in rows],
                       ["id", "product", "status", "ends", "username"])
            if hidden:
                sys.stdout.flush()
                print(f"\n{hidden} expired or used-up package{'s' if hidden != 1 else ''} hidden (drop --active to see them)",
                      file=sys.stderr)
        else:
            packages = provider.packages()
            if args.json:
                _print_json([p.to_dict(include_secrets=args.show_credentials) for p in packages])
            else:
                _table(_package_rows(packages), ["id", "product", "created", "username"])
    elif action == "package":
        package = provider.package(args.package_id)
        if args.json:
            _print_json(package.to_dict(include_secrets=args.show_credentials))
        else:
            _print_package(package)
    elif action == "proxies":
        generated = provider.assigned_proxies(args.package, args.protocol)
        meta = {"package_id": generated.package_id, "product": generated.product, "protocol": args.protocol,
                "source": "customer_api", "assigned_ips": True}
        profiles = _profile_options(args)
        saved = _save_proxies(args.save, list(generated.proxies), provider="enigmaproxy", meta=meta,
                              profiles=profiles) if args.save else []
        _print_proxies(generated, saved, args, profiles=profiles is not None)
    elif action == "generate":
        country, state, city = args.country, args.state, args.city
        if (country or state or city) and not args.no_location_check:
            country, state, city = _resolve_targeting(provider, args.package, country, state, city)
        options = GenerateOptions(
            package_id=args.package, protocol=args.protocol, format=args.format, quantity=args.qty,
            country=country, state=state, city=city, session=args.session or args.session_time is not None,
            session_time=args.session_time, lifetime=args.lifetime, fast_mode=args.fast_mode, http3=args.http3)
        options.payload()  # validate before saving anything or calling the API
        profiles = _profile_options(args)
        generated = provider.generate(options)
        saved = _save_generated(args.save, generated, options, profiles) if args.save else []
        if profiles is not None and not options.session and not args.json:
            print("note: these proxies rotate, so each launch of a profile can get a different IP; "
                  "use --session for profiles that keep their IP", file=sys.stderr)
        _print_proxies(generated, saved, args, profiles=profiles is not None)
    return 0


def _print_proxies(generated, saved: list[str], args: argparse.Namespace, *, profiles: bool = False) -> None:
    if args.json:
        data = generated.to_dict(include_secrets=args.show_passwords)
        data["saved"] = saved
        data["profiles"] = saved if profiles else []
        _print_json(data)
        return
    for proxy in generated.proxies:
        print(proxy.url() if args.show_passwords else proxy.redacted())
    if saved:
        print(f"saved {len(saved)} prox{'y' if len(saved) == 1 else 'ies'}: {', '.join(saved)} "
              "(passwords in the OS credential store)", file=sys.stderr)
    elif not args.show_passwords:
        print("(passwords hidden; use --save PREFIX to store them, or --show-passwords)", file=sys.stderr)


def cmd_config(args: argparse.Namespace) -> int:
    action = args.action
    if action == "path":
        print(paths.config_path())
        return 0
    if action in ("set-secret", "delete-secret", "has-secret"):
        if action == "set-secret":
            secrets.set_secret(args.key, _read_secret(f"Value for {args.key}: ", args.stdin))
            print(f"stored {args.key} in the OS credential store")
        elif action == "delete-secret":
            print("deleted" if secrets.delete_secret(args.key) else "not found")
        else:
            print("present" if secrets.get_secret(args.key, use_env=False) else "absent")
        return 0
    cfg = config_mod.load_config()
    if action == "list":
        _print_json(cfg.to_dict())
    elif action == "get":
        value = config_mod.get_value(cfg, args.key)
        _print_json(value) if isinstance(value, (dict, list)) else print(value)
    elif action == "set":
        cfg = config_mod.set_value(cfg, args.key, args.value)
        config_mod.save_config(cfg)
        print(f"{args.key} updated")
    elif action == "reset":
        config_mod.save_config(config_mod.Config())
        print("configuration reset to defaults")
    return 0


def cmd_activity(args: argparse.Namespace) -> int:
    with _store() as store:
        rows = store.recent_activity(args.limit)
    if args.json:
        _print_json(rows)
    else:
        _table([[r["ts"][:19], r["level"], r["category"], r["source"], r["message"]] for r in rows],
               ["time", "level", "category", "source", "message"])
    return 0


# ------------------------------------------------------------------ parser


def _add_settings_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--locale", help="BCP 47 locale, e.g. en-US ('' to clear)")
    p.add_argument("--timezone", help="IANA timezone, e.g. Europe/Berlin ('' to clear)")
    p.add_argument("--viewport", help="WIDTHxHEIGHT, e.g. 1366x768 ('' to clear)")
    p.add_argument("--webrtc-policy", choices=["auto", "default", "default_public_and_private_interfaces",
                                               "default_public_interface_only", "disable_non_proxied_udp"])
    p.add_argument("--permission", action="append", help="grant a permission (repeatable), e.g. geolocation")
    p.add_argument("--headless", dest="headless", action="store_true", default=None, help="run headless by default")
    p.add_argument("--headed", dest="headless", action="store_false", help="run with a window by default")
    p.add_argument("--start-url", help="page opened by `profiles launch`")
    p.add_argument("--third-party-cookies", choices=["block", "allow"])
    p.add_argument("--match-proxy-location", choices=["on", "off"],
                   help="before each launch, look up the proxy's exit location (one request through the proxy) "
                        "and fill an empty locale and time zone to match it")
    p.add_argument("--browser", metavar="ID",
                   help="browser this profile runs in: chrome-for-testing, or an id from `browsers system` such as "
                        "edge or brave ('' = the default set with `browsers use`)")


def _add_profile_flags(p: argparse.ArgumentParser) -> None:
    p.add_argument("--profiles", action="store_true",
                   help="also create one profile per saved proxy, with the same name and that proxy")
    p.add_argument("--folder", help="folder for the profiles (with --profiles)")
    p.add_argument("--match-proxy-location", action="store_true",
                   help="turn on match_proxy_location for the profiles (with --profiles)")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="enigmabrowser",
                                     description="EnigmaBrowser by EnigmaProxy — privacy-focused Chromium automation.",
                                     epilog=f"Proxies: {REFERRAL}")
    parser.add_argument("--version", action="version", version=f"enigmabrowser {__version__}")
    parser.add_argument("--log-level", choices=["debug", "info", "warning", "error"], help="log to stderr")
    sub = parser.add_subparsers(dest="command", metavar="COMMAND", required=True)

    p = sub.add_parser("install", help="download and install the browser")
    p.add_argument("--version", dest="version", help="exact browser version (default: latest of channel)")
    p.add_argument("--channel", choices=list(config_mod.CHANNELS))
    p.add_argument("--force", action="store_true", help="reinstall even if present")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_install)

    p = sub.add_parser("update", help="install the latest browser and make it the default")
    p.add_argument("--prune", action="store_true", help="remove other installed versions")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_update)

    p = sub.add_parser("version", help="show SDK and browser versions")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_version)

    p = sub.add_parser("browsers", help="manage installed browser versions")
    bsub = p.add_subparsers(dest="action", required=True)
    b = bsub.add_parser("list")
    b.add_argument("--json", action="store_true")
    b = bsub.add_parser("available", help="versions available for download")
    b.add_argument("--limit", type=int, default=20)
    b.add_argument("--json", action="store_true")
    b = bsub.add_parser("system", help="Chromium-based browsers installed on this computer (Chrome, Edge, Brave, ...)")
    b.add_argument("--json", action="store_true")
    b = bsub.add_parser("use", help="launch profiles with a managed VERSION or an installed browser (--system ID)")
    b.add_argument("version", nargs="?")
    b.add_argument("--system", metavar="ID", help="an id from `browsers system`, e.g. chrome, edge, brave")
    b = bsub.add_parser("uninstall")
    b.add_argument("version")
    bsub.add_parser("path", help="print the executable path")
    p.set_defaults(func=cmd_browsers)

    p = sub.add_parser("doctor", help="run privacy, isolation and network diagnostics")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--proxy", help="proxy URL to test with")
    g.add_argument("--saved-proxy", help="saved proxy name")
    g.add_argument("--profile", help="use the proxy of this profile")
    p.add_argument("--external", action="store_true", help="also contact third-party endpoints (public IP, TLS, IPv6)")
    p.add_argument("--check", action="append", help="run only this check (repeatable)")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_doctor)

    p = sub.add_parser("cleanup", help="terminate orphaned browsers left by crashed SDK processes")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_cleanup)

    p = sub.add_parser("launch", help="launch an interactive browser")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--profile", help="managed profile name")
    g.add_argument("--user-data-dir", help="arbitrary profile directory")
    p.add_argument("--proxy", help="proxy URL (overrides the profile proxy)")
    p.add_argument("--headless", action="store_true", default=None)
    p.add_argument("--url", help="page to open")
    p.add_argument("--cdp-port", type=int, help="expose Chrome DevTools Protocol on 127.0.0.1:PORT (for Puppeteer)")
    p.add_argument("--automation", action="store_true",
                   help="drive the window through Playwright (emulates time zone and permissions; sites can tell it is automated)")
    p.set_defaults(func=cmd_launch)

    p = sub.add_parser("profiles", help="manage browser profiles")
    psub = p.add_subparsers(dest="action", required=True)
    q = psub.add_parser("list")
    q.add_argument("--search")
    q.add_argument("--folder")
    q.add_argument("--tag")
    q.add_argument("--sort", default="name", choices=["name", "created", "updated", "last_launched"])
    q.add_argument("--json", action="store_true")
    q = psub.add_parser("create")
    q.add_argument("name")
    q.add_argument("--folder")
    q.add_argument("--tag", action="append")
    q.add_argument("--notes")
    q.add_argument("--proxy", help="saved proxy name or id")
    q.add_argument("--json", action="store_true")
    _add_settings_args(q)
    q = psub.add_parser("show")
    q.add_argument("name")
    q = psub.add_parser("update")
    q.add_argument("name")
    q.add_argument("--name", dest="new_name", help="rename")
    q.add_argument("--folder")
    q.add_argument("--tag", action="append", help="replace tags (repeatable)")
    q.add_argument("--no-tags", action="store_true", help="remove all tags")
    q.add_argument("--no-permissions", action="store_true", help="revoke all pre-granted permissions")
    q.add_argument("--notes")
    q.add_argument("--proxy", help="saved proxy name/id ('' to detach)")
    q.add_argument("--json", action="store_true")
    _add_settings_args(q)
    q = psub.add_parser("duplicate")
    q.add_argument("name")
    q.add_argument("new_name")
    q.add_argument("--copy-data", action="store_true", help="also copy cookies and other browsing data")
    q = psub.add_parser("delete")
    q.add_argument("name")
    q.add_argument("--keep-data", action="store_true")
    q.add_argument("--yes", action="store_true")
    q = psub.add_parser("export")
    q.add_argument("name")
    q.add_argument("-o", "--output")
    q = psub.add_parser("import")
    q.add_argument("file", help="exported profile JSON ('-' reads standard input)")
    q.add_argument("--name")
    q = psub.add_parser("status", help="running profiles with resource usage")
    q.add_argument("--json", action="store_true")
    q = psub.add_parser("stop", help="gracefully stop a running profile")
    q.add_argument("name")
    q.add_argument("--timeout", type=float, default=15.0)
    q.add_argument("--json", action="store_true")
    q = psub.add_parser("launch")
    q.add_argument("name")
    q.add_argument("--headless", action="store_true", default=None)
    q.add_argument("--url")
    q.add_argument("--cdp-port", type=int)
    q.add_argument("--automation", action="store_true", help="drive the window through Playwright (see `launch --help`)")
    p.set_defaults(func=cmd_profiles)

    p = sub.add_parser("proxy", help="test, save and build proxies")
    xsub = p.add_subparsers(dest="action", required=True)
    q = xsub.add_parser("test", help="test a proxy through the browser")
    q.add_argument("proxy", nargs="?")
    q.add_argument("--saved", dest="saved_proxy")
    q.add_argument("--no-external", action="store_true", help="skip the public IP lookup")
    q.add_argument("--json", action="store_true")
    q = xsub.add_parser("locate", help="look up a proxy's exit location and the matching language and time zone")
    q.add_argument("proxy", nargs="?")
    q.add_argument("--saved", dest="saved_proxy")
    q.add_argument("--json", action="store_true")
    q = xsub.add_parser("list")
    q.add_argument("--json", action="store_true")
    q = xsub.add_parser("add")
    q.add_argument("name")
    q.add_argument("url", help="scheme://user@host:port or host:port:user:pass (prefer --ask-password)")
    q.add_argument("--ask-password", action="store_true")
    q.add_argument("--password-stdin", action="store_true")
    q = xsub.add_parser("remove")
    q.add_argument("name")
    q = xsub.add_parser("build", help="build an EnigmaProxy gateway proxy with targeting")
    q.add_argument("--product", required=True, choices=["budget_residential", "residential", "unlimited_isp", "datacenter"])
    q.add_argument("--username", required=True)
    q.add_argument("--protocol", default="http", choices=["http", "socks5"])
    q.add_argument("--country")
    q.add_argument("--region")
    q.add_argument("--city")
    q.add_argument("--session", help="sticky session id, or 'auto' to generate one")
    q.add_argument("--session-minutes", type=int)
    q.add_argument("--password-stdin", action="store_true")
    q.add_argument("--save", metavar="NAME", help="save as a named proxy")
    q = xsub.add_parser("import", help="save proxies read from stdin, one per line, as PREFIX or PREFIX-1..N")
    q.add_argument("--prefix", required=True)
    q.add_argument("--stdin", action="store_true", required=True, help="read the proxy lines from stdin (required)")
    q.add_argument("--provider", choices=["enigmaproxy"], help="mark the proxies as coming from a provider")
    q.add_argument("--package", help="provider package id (stored as metadata)")
    q.add_argument("--product", help="provider product (stored as metadata)")
    q.add_argument("--country", help="country targeting (stored as metadata)")
    q.add_argument("--session", action="store_true", help="the proxies are sticky sessions (stored as metadata)")
    _add_profile_flags(q)
    q.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_proxy)

    p = sub.add_parser("enigmaproxy", help="EnigmaProxy products and Customer API")
    esub = p.add_subparsers(dest="action", required=True)
    q = esub.add_parser("products", help="gateway products (offline)")
    q.add_argument("--json", action="store_true")
    esub.add_parser("capabilities", help="which Customer API operations are implemented")
    esub.add_parser("formats", help="proxy line formats the API can generate")
    q = esub.add_parser("locations", help="countries, states and cities Residential and Budget Residential can target")
    q.add_argument("kind", choices=["countries", "states", "cities"])
    q.add_argument("--product", choices=["residential", "budget_residential"])
    q.add_argument("--package", help="use this package's product instead of --product")
    q.add_argument("--country", help="two-letter code (states and cities)")
    q.add_argument("--state", help="narrow cities to a state (Residential)")
    q.add_argument("--search", help="only entries whose code or name contains this text")
    q.add_argument("--json", action="store_true")
    q = esub.add_parser("packages", help="list your packages")
    q.add_argument("--details", action="store_true",
                   help="also load each package's details: status (active, expired, used up), end date, assigned IPs")
    q.add_argument("--active", action="store_true", help="hide expired and used-up packages (implies --details)")
    q.add_argument("--json", action="store_true")
    q.add_argument("--show-credentials", action="store_true", help="include package passwords in --json output")
    q = esub.add_parser("package", help="show one package")
    q.add_argument("package_id")
    q.add_argument("--json", action="store_true")
    q.add_argument("--show-credentials", action="store_true", help="include proxy passwords in --json output")
    q = esub.add_parser("proxies", help="the fixed IPs of an ISP package, as proxies")
    q.add_argument("--package", required=True)
    q.add_argument("--protocol", default="http", choices=["http", "socks5"],
                   help="socks5 uses the same IPs on the SOCKS5 port the API reports")
    q.add_argument("--save", metavar="PREFIX", help="save as proxies PREFIX (one) or PREFIX-1..N")
    _add_profile_flags(q)
    q.add_argument("--show-passwords", action="store_true")
    q.add_argument("--json", action="store_true")
    q = esub.add_parser("generate", help="generate proxies from a package (not ISP: see `proxies`)")
    q.add_argument("--package", required=True)
    q.add_argument("--protocol", default="http", choices=["http", "socks5"])
    q.add_argument("--format", default="host:port:username:password", metavar="FORMAT",
                   help="line format requested from the API (see `enigmaproxy formats`)")
    q.add_argument("--qty", type=int, default=1, help="1-100")
    q.add_argument("--country", help="country code or name (Residential and Budget Residential packages only)")
    q.add_argument("--state", help="state code or name (Residential only)")
    q.add_argument("--city", help="city code or name")
    q.add_argument("--no-location-check", action="store_true",
                   help="send country/state/city as given, without checking the package and the location lists")
    q.add_argument("--session", action="store_true", help="sticky sessions instead of rotating")
    q.add_argument("--session-time", type=int, metavar="MINUTES", help="sticky session length (implies --session)")
    q.add_argument("--lifetime", help="passed to the API as is; its effect is not documented")
    q.add_argument("--fast-mode", action="store_true")
    q.add_argument("--http3", action="store_true", help="passed to the API; its effect is not documented")
    q.add_argument("--save", metavar="PREFIX", help="save as proxies PREFIX (one) or PREFIX-1..N")
    _add_profile_flags(q)
    q.add_argument("--show-passwords", action="store_true")
    q.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_provider)

    p = sub.add_parser("config", help="view and change configuration")
    csub = p.add_subparsers(dest="action", required=True)
    csub.add_parser("path")
    csub.add_parser("list")
    csub.add_parser("reset")
    q = csub.add_parser("get")
    q.add_argument("key")
    q = csub.add_parser("set")
    q.add_argument("key")
    q.add_argument("value")
    q = csub.add_parser("set-secret", help="store a secret in the OS credential store (read from prompt/stdin)")
    q.add_argument("key", help="e.g. provider:enigmaproxy:api_key")
    q.add_argument("--stdin", action="store_true")
    q = csub.add_parser("delete-secret")
    q.add_argument("key")
    q = csub.add_parser("has-secret")
    q.add_argument("key")
    p.set_defaults(func=cmd_config)

    p = sub.add_parser("rpc", help="serve commands as JSON lines on stdin/stdout (Desktop Manager)")
    p.set_defaults(func=cmd_rpc)

    p = sub.add_parser("activity", help="show the activity log")
    p.add_argument("--limit", type=int, default=50)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_activity)
    return parser


def cmd_rpc(args: argparse.Namespace) -> int:
    """Serve CLI commands as JSON lines over stdin/stdout (used by the Desktop Manager).

    Request:  {"id": 1, "argv": ["profiles", "list", "--json"], "stdin": "optional secret"}
    Response: {"id": 1, "code": 0, "stdout": "...", "stderr": "..."}
    Long-running commands (launch) are rejected; start them as separate processes.
    """
    import contextlib
    import io

    real_stdout = sys.stdout
    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            request = json.loads(line)
            argv = request["argv"]
            if not isinstance(argv, list) or not all(isinstance(a, str) for a in argv) or not argv:
                raise ValueError("argv must be a non-empty list of strings")
            if argv[0] in ("launch", "rpc") or argv[:2] == ["profiles", "launch"]:
                raise ValueError(f"command {argv[0]!r} is not allowed over rpc")
        except (ValueError, KeyError, TypeError) as exc:
            real_stdout.write(json.dumps({"id": None, "code": 2, "stdout": "", "stderr": f"bad request: {exc}"}) + "\n")
            real_stdout.flush()
            continue
        out, err = io.StringIO(), io.StringIO()
        saved_stdin = sys.stdin
        sys.stdin = io.StringIO(str(request.get("stdin") or ""))
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                try:
                    code = main(argv)
                except SystemExit as exc:  # argparse usage errors
                    code = exc.code if isinstance(exc.code, int) else 2
                except Exception as exc:  # report, keep serving
                    print(f"error: {type(exc).__name__}: {exc}", file=sys.stderr)
                    code = 1
        finally:
            sys.stdin = saved_stdin
        real_stdout.write(json.dumps({"id": request.get("id"), "code": code, "stdout": out.getvalue(),
                                      "stderr": err.getvalue()}) + "\n")
        real_stdout.flush()
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    level = args.log_level or os.environ.get("ENIGMABROWSER_LOG_LEVEL")
    if level:
        configure_logging(level)
    try:
        return int(args.func(args) or 0)
    except EnigmaBrowserError as exc:
        print(f"error: {exc.message}", file=sys.stderr)
        if exc.hint:
            print(f"hint: {exc.hint}", file=sys.stderr)
        return exc.exit_code
    except KeyboardInterrupt:
        return 130
    except (ValueError, OSError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())

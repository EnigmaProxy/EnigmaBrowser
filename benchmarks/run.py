"""Reproducible EnigmaBrowser benchmarks.

    python benchmarks/run.py [--iterations 10] [--output FILE] [--executable PATH]

Measures, on this machine, with a real browser:

* launch latency: EnigmaBrowser ``launch()`` vs. plain Playwright with the same executable, and a persistent context;
* navigation latency: direct, and through a loopback HTTP proxy, SOCKS5 proxy, and authenticated SOCKS5 proxy (which
  goes through EnigmaBrowser's local bridge). The proxy answers the probe host itself, so the numbers show the
  client-side proxy path, not network latency;
* memory: process count, summed RSS and summed USS (private memory) of the browser process tree with 1 and 5 pages.

Nothing leaves the machine: pages come from loopback servers. Results are written as JSON (default
``benchmarks/results/<timestamp>.local.json``, git-ignored) and summarised as a Markdown table on stdout.
Every number is a measurement from this run; the script never fills in values it could not measure.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import statistics
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

import enigmabrowser
import psutil
from enigmabrowser import launch, launch_persistent_context, resolve_executable
from enigmabrowser.diagnostics import DiagnosticSite, TestProxy
from enigmabrowser.diagnostics.servers import PROBE_SUFFIX
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent


def stats(samples: list[float]) -> dict[str, Any]:
    ordered = sorted(samples)
    p90 = ordered[min(len(ordered) - 1, round(0.9 * (len(ordered) - 1)))]
    return {
        "n": len(samples), "median": round(statistics.median(samples), 1), "mean": round(statistics.mean(samples), 1),
        "p90": round(p90, 1), "min": round(ordered[0], 1), "max": round(ordered[-1], 1),
        "stdev": round(statistics.stdev(samples), 1) if len(samples) > 1 else 0.0,
    }


def timed(fn: Callable[[], Any]) -> float:
    start = time.perf_counter()
    fn()
    return (time.perf_counter() - start) * 1000


def repeat(name: str, iterations: int, warmup: int, run_once: Callable[[], float]) -> dict[str, Any]:
    for _ in range(warmup):
        run_once()
    samples = [run_once() for _ in range(iterations)]
    print(f"  {name}: median {statistics.median(samples):.1f} ms", file=sys.stderr, flush=True)
    return stats(samples)


def tree_memory(pid: int) -> dict[str, Any]:
    root = psutil.Process(pid)
    procs = [root, *root.children(recursive=True)]
    rss = uss = count = 0
    for proc in procs:
        try:
            info = proc.memory_full_info()
        except psutil.Error:
            continue
        rss += info.rss
        uss += info.uss
        count += 1
    return {"processes": count, "rss_mib": round(rss / 2**20, 1), "uss_mib": round(uss / 2**20, 1)}


def bench_launch(exe: str, iterations: int, warmup: int, site: DiagnosticSite) -> dict[str, Any]:
    url = site.url("/probe.html")

    def enigma() -> float:
        start = time.perf_counter()
        with launch(executable_path=exe, auto_install=False) as browser:
            browser.new_page().goto(url)
            elapsed = (time.perf_counter() - start) * 1000
        return elapsed

    def plain() -> float:
        # Timed from before the Playwright driver starts, like launch(), which starts its own driver.
        start = time.perf_counter()
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=exe, chromium_sandbox=True)
            browser.new_page().goto(url)
            elapsed = (time.perf_counter() - start) * 1000
            browser.close()
        return elapsed

    def persistent() -> float:
        with tempfile.TemporaryDirectory(prefix="eb-bench-") as tmp:
            start = time.perf_counter()
            with launch_persistent_context(Path(tmp) / "profile", executable_path=exe, auto_install=False) as ctx:
                ctx.page().goto(url)
                elapsed = (time.perf_counter() - start) * 1000
        return elapsed

    return {
        "enigmabrowser_launch_to_first_page_ms": repeat("launch (EnigmaBrowser)", iterations, warmup, enigma),
        "plain_playwright_launch_to_first_page_ms": repeat("launch (plain Playwright)", iterations, warmup, plain),
        "persistent_context_launch_to_first_page_ms": repeat("launch (persistent context)", iterations, warmup,
                                                             persistent),
    }


def bench_navigation(exe: str, iterations: int, warmup: int, site: DiagnosticSite) -> dict[str, Any]:
    results: dict[str, Any] = {}
    with launch(executable_path=exe, auto_install=False) as browser:
        page = browser.new_page()
        url = site.url("/probe.html")
        results["direct_ms"] = repeat("navigate (direct)", iterations, warmup, lambda: timed(lambda: page.goto(url)))
    variants = (("http_proxy_ms", "http", None), ("socks5_proxy_ms", "socks5", None),
                ("socks5_auth_bridge_ms", "socks5", ("bench", "bench-password")))
    for key, scheme, auth in variants:
        user, password = auth or (None, None)
        with TestProxy(username=user, password=password) as proxy:
            creds = f"{user}:{password}@" if user else ""
            with launch(executable_path=exe, proxy=f"{scheme}://{creds}127.0.0.1:{proxy.port}",
                        auto_install=False) as browser:
                # A fresh hostname per navigation, so no connection or DNS caching hides the proxy path.
                def navigate(page: Any = browser.new_page(), counter: Any = iter(range(10**6))) -> float:
                    return timed(lambda: page.goto(f"http://n{next(counter)}{PROBE_SUFFIX}/"))

                results[key] = repeat(f"navigate ({key[:-3]})", iterations, warmup, navigate)
    return results


def bench_memory(exe: str, site: DiagnosticSite, samples: int) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for pages in (1, 5):
        runs = []
        for _ in range(samples):
            with launch(executable_path=exe, auto_install=False) as browser:
                for _ in range(pages):
                    browser.new_context().new_page().goto(site.url("/probe.html"))
                time.sleep(1.0)  # let child processes settle
                run = browser._plan.resources.run
                assert run is not None and run.browser_pid is not None
                runs.append(tree_memory(run.browser_pid))
        out[f"{pages}_page"] = {
            "processes_median": statistics.median(r["processes"] for r in runs),
            "rss_mib": stats([r["rss_mib"] for r in runs]),
            "uss_mib": stats([r["uss_mib"] for r in runs]),
        }
        print(f"  memory ({pages} page): USS median {out[f'{pages}_page']['uss_mib']['median']} MiB",
              file=sys.stderr, flush=True)
    return out


def environment(exe: str) -> dict[str, Any]:
    from importlib.metadata import version

    with launch(executable_path=exe, auto_install=False) as browser:
        browser_version = browser.version
    return {
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "os": platform.platform(), "machine": platform.machine(), "processor": platform.processor(),
        "cpu_count_logical": psutil.cpu_count(), "cpu_count_physical": psutil.cpu_count(logical=False),
        "memory_gib": round(psutil.virtual_memory().total / 2**30, 1),
        "python": platform.python_version(), "enigmabrowser": enigmabrowser.__version__,
        "playwright": version("playwright"), "browser": browser_version, "headless": True,
    }


def markdown(report: dict[str, Any]) -> str:
    lines = ["| Measurement | Median | p90 | Min | Max | n |", "| --- | --- | --- | --- | --- | --- |"]

    def row(label: str, s: dict[str, Any], unit: str) -> None:
        lines.append(f"| {label} | {s['median']} {unit} | {s['p90']} {unit} | {s['min']} {unit} | "
                     f"{s['max']} {unit} | {s['n']} |")

    launch_r, nav, mem = report["launch"], report["navigation"], report["memory"]
    row("Launch to first page, EnigmaBrowser `launch()`", launch_r["enigmabrowser_launch_to_first_page_ms"], "ms")
    row("Launch to first page, plain Playwright (same executable)", launch_r["plain_playwright_launch_to_first_page_ms"], "ms")
    row("Launch to first page, persistent context", launch_r["persistent_context_launch_to_first_page_ms"], "ms")
    row("Navigation, direct (loopback page)", nav["direct_ms"], "ms")
    row("Navigation via HTTP proxy (loopback)", nav["http_proxy_ms"], "ms")
    row("Navigation via SOCKS5 proxy (loopback)", nav["socks5_proxy_ms"], "ms")
    row("Navigation via authenticated SOCKS5 (local bridge)", nav["socks5_auth_bridge_ms"], "ms")
    for key, label in (("1_page", "1 page"), ("5_page", "5 pages in 5 contexts")):
        m = mem[key]
        row(f"Memory, {label}: USS sum ({m['processes_median']:g} processes)", m["uss_mib"], "MiB")
        row(f"Memory, {label}: RSS sum", m["rss_mib"], "MiB")
    return "\n".join(lines)


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--iterations", type=int, default=10)
    parser.add_argument("--warmup", type=int, default=1)
    parser.add_argument("--memory-samples", type=int, default=3)
    parser.add_argument("--executable", help="browser executable (default: installed runtime)")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    if args.iterations < 2:
        parser.error("--iterations must be at least 2")
    exe = str(args.executable or os.environ.get("ENIGMABROWSER_EXECUTABLE_PATH") or resolve_executable(auto_install=False))
    print(f"benchmarking {exe}", file=sys.stderr)
    report: dict[str, Any] = {"environment": environment(exe),
                              "settings": {"iterations": args.iterations, "warmup": args.warmup,
                                           "memory_samples": args.memory_samples}}
    with DiagnosticSite() as site:
        report["launch"] = bench_launch(exe, args.iterations, args.warmup, site)
        report["navigation"] = bench_navigation(exe, args.iterations * 3, args.warmup, site)
        report["memory"] = bench_memory(exe, site, args.memory_samples)
    output = args.output or ROOT / "results" / f"{datetime.now().strftime('%Y%m%d-%H%M%S')}.local.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report["environment"], indent=2))
    print()
    print(markdown(report))
    print(f"\nwrote {output}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())

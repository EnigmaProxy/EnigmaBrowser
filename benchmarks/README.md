# Benchmarks

`benchmarks/run.py` measures EnigmaBrowser on the machine it runs on, against a real browser and loopback servers
only. No page or request leaves the machine. Every number below comes from an actual run; the raw output is
committed in [`results/`](results).

```bash
pip install -e packages/python
python benchmarks/run.py                       # 10 iterations (30 for navigation), 3 memory samples
python benchmarks/run.py --iterations 20 --executable /path/to/chrome
```

Results go to `benchmarks/results/<timestamp>.local.json` (git-ignored) unless you pass `--output`. A Markdown
summary is printed.

## What is measured

| Measurement | Method |
| --- | --- |
| Launch to first page | Wall time from the launch call until a page from a loopback site has loaded: `launch()`, plain Playwright (`chromium.launch` with the same executable, driver start-up included), and `launch_persistent_context()` with a fresh profile. Headless. One warm-up run is discarded. |
| Navigation | `page.goto()` wall time to a loopback page directly, and through a loopback HTTP proxy, SOCKS5 proxy, and authenticated SOCKS5 proxy (EnigmaBrowser's local bridge). The proxy answers a fresh hostname every time, so connection and DNS caches cannot hide the proxy path. This measures client-side overhead, not network latency. |
| Memory | After loading 1 page, or 5 pages in 5 contexts, and waiting 1 s: the browser process tree's process count, summed USS (private memory, the best estimate of actual use), and summed RSS (overcounts shared pages). Measured with `psutil`. |

## Reference run

| | |
| --- | --- |
| Date | 2026-12-04 |
| Machine | AMD64 processor (Family 25 Model 33), 12 cores / 24 threads, 128 GiB RAM |
| OS | Windows 10 Pro 19045 |
| Software | EnigmaBrowser 0.1.0, Python 3.10.6, Playwright 1.65.3, Chrome for Testing 158.0.8127.107 (headless) |
| Raw data | [`results/2026-12-04-windows-x64-cft158.json`](results/2026-12-04-windows-x64-cft158.json) |

| Measurement | Median | p90 | Min | Max | n |
| --- | --- | --- | --- | --- | --- |
| Launch to first page, EnigmaBrowser `launch()` | 553.0 ms | 605.5 ms | 517.3 ms | 613.4 ms | 10 |
| Launch to first page, plain Playwright (same executable) | 530.6 ms | 543.9 ms | 483.5 ms | 571.8 ms | 10 |
| Launch to first page, persistent context | 546.6 ms | 574.1 ms | 525.7 ms | 584.7 ms | 10 |
| Navigation, direct (loopback page) | 10.4 ms | 57.6 ms | 8.8 ms | 94.9 ms | 30 |
| Navigation via HTTP proxy (loopback) | 10.6 ms | 29.0 ms | 8.7 ms | 73.5 ms | 30 |
| Navigation via SOCKS5 proxy (loopback) | 10.1 ms | 30.4 ms | 8.1 ms | 81.7 ms | 30 |
| Navigation via authenticated SOCKS5 (local bridge) | 10.6 ms | 26.3 ms | 8.9 ms | 66.6 ms | 30 |
| Memory, 1 page: USS sum (9 processes) | 98.8 MiB | 99.5 MiB | 97.8 MiB | 99.5 MiB | 3 |
| Memory, 1 page: RSS sum | 391.0 MiB | 394.3 MiB | 378.9 MiB | 394.3 MiB | 3 |
| Memory, 5 pages in 5 contexts: USS sum (16 processes) | 254.7 MiB | 255.0 MiB | 254.2 MiB | 255.0 MiB | 3 |
| Memory, 5 pages in 5 contexts: RSS sum | 889.4 MiB | 891.0 MiB | 888.2 MiB | 891.0 MiB | 3 |

Reading the numbers:

* **`launch()` costs about 20–40 ms more than plain Playwright** (medians 553.0 vs 530.6 ms in this run). The extra
  time goes to locating the browser's main process for the run record, used by `profiles status`, `stop` and crash
  cleanup.
* **The proxy path adds no measurable client-side latency**, the SOCKS5 authentication bridge included. All medians
  are within about 0.5 ms of each other, which is below the run-to-run noise. Real proxy latency depends on the
  proxy and the network, and these numbers do not include it.
* **Memory:** one headless page uses about 99 MiB of private memory across 9 processes. Each additional isolated
  context with a page adds about 39 MiB (USS).

### Performance fix found by this benchmark

The first fair comparison measured a 127 ms launch overhead: median 650.3 ms for `launch()` vs 523.1 ms for plain
Playwright. Profiling attributed about 100 ms of it to finding the browser's main process. On Windows, each
`psutil` `ppid()` call snapshots the whole process table (about 15 ms), and this happened roughly 8 times per launch.
The main process is now identified by its command line, since Chromium's helper processes carry `--type=…`. After the
fix, the same comparison measured 564.7 vs 525.6 ms, and persistent-context launches went from 751.9 ms to 559.2 ms.

## Caveats

* Results depend heavily on the machine, OS, antivirus and power settings. Compare runs from the same machine only.
* Headless only; headed launches also create a window.
* The memory numbers cover simple pages. Real sites use far more memory.
* Only Windows has been measured so far. Linux and macOS runs are open items in
  [PROJECT_STATUS.md](../PROJECT_STATUS.md).

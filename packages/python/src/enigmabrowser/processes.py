"""Process tracking, resource usage and orphan cleanup.

Each launch writes a run record to ``<home>/runs/<run-id>.json`` describing the
owning SDK process and the browser's main process. A run is *stale* when its
owning process no longer exists; stale browsers are orphans and can be terminated
with :func:`cleanup_orphans` (``enigmabrowser cleanup``).

Process identity is checked with (pid, create_time) to avoid acting on a reused PID.
"""

from __future__ import annotations

import json
import os
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import psutil

from . import paths
from .log import get_logger

log = get_logger("processes")


@dataclass
class RunRecord:
    run_id: str
    owner_pid: int
    owner_create_time: float
    executable: str
    started_at: str
    profile_id: Optional[str] = None
    user_data_dir: Optional[str] = None
    browser_pid: Optional[int] = None
    browser_create_time: Optional[float] = None
    headless: Optional[bool] = None

    @property
    def path(self) -> Path:
        return paths.runs_dir() / f"{self.run_id}.json"

    def save(self) -> None:
        paths.ensure_dir(paths.runs_dir())
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self)), encoding="utf-8")
        os.replace(tmp, self.path)

    @property
    def stop_path(self) -> Path:
        return paths.runs_dir() / f"{self.run_id}.stop"

    def remove(self) -> None:
        for path in (self.path, self.stop_path):
            try:
                path.unlink()
            except FileNotFoundError:
                pass


def _same_process(pid: Optional[int], create_time: Optional[float]) -> Optional[psutil.Process]:
    if not pid:
        return None
    try:
        proc = psutil.Process(pid)
        if create_time is not None and abs(proc.create_time() - create_time) > 1.0:
            return None
        return proc if proc.is_running() and proc.status() != psutil.STATUS_ZOMBIE else None
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return None


def _same_file(a: str, b: Path) -> bool:
    try:
        return os.path.samefile(a, b)
    except OSError:
        return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def browser_main_processes(executable: Path, *, root_pid: Optional[int] = None) -> list[psutil.Process]:
    """Main browser processes (not renderers/helpers) descended from ``root_pid``, newest first."""
    try:
        root = psutil.Process(root_pid or os.getpid())
        candidates = []
        for child in root.children(recursive=True):
            try:
                if _same_file(child.exe(), executable):
                    candidates.append(child)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
    except psutil.Error:
        return []
    candidate_pids = {c.pid for c in candidates}
    mains = []
    for proc in candidates:
        try:
            # Chromium's helper processes (renderer, GPU, utility, crashpad) carry --type=…; the main
            # process does not. This avoids ppid(), which scans the whole process table on Windows.
            is_main = not any(arg.startswith("--type=") for arg in proc.cmdline())
        except psutil.AccessDenied:
            try:
                is_main = proc.ppid() not in candidate_pids
            except psutil.Error:
                continue
        except psutil.Error:
            continue
        if is_main:
            mains.append(proc)
    # The newest main process belongs to the most recent launch.
    mains.sort(key=lambda p: p.create_time(), reverse=True)
    return mains


def find_browser_process(executable: Path, *, exclude: Optional[set[int]] = None) -> Optional[psutil.Process]:
    for proc in browser_main_processes(executable):
        if not exclude or proc.pid not in exclude:
            return proc
    return None


def start_run(executable: Path, *, profile_id: Optional[str] = None, user_data_dir: Optional[Path] = None,
              headless: Optional[bool] = None, known_pids: Optional[set[int]] = None,
              browser_pid: Optional[int] = None) -> RunRecord:
    """Record a launch. ``browser_pid`` is given when this process started the browser itself (native windows);
    otherwise the new browser process is found among those not in ``known_pids``."""
    me = psutil.Process()
    record = RunRecord(
        run_id=uuid.uuid4().hex, owner_pid=me.pid, owner_create_time=me.create_time(), executable=str(executable),
        started_at=datetime.now(timezone.utc).isoformat(timespec="seconds"), profile_id=profile_id,
        user_data_dir=str(user_data_dir) if user_data_dir else None, headless=headless,
    )
    browser = _same_process(browser_pid, None) if browser_pid is not None else find_browser_process(executable, exclude=known_pids)
    if browser is not None:
        record.browser_pid = browser.pid
        record.browser_create_time = browser.create_time()
    record.save()
    return record


def current_browser_pids(executable: Path) -> set[int]:
    return {p.pid for p in browser_main_processes(executable)}


def load_runs() -> list[RunRecord]:
    directory = paths.runs_dir()
    if not directory.is_dir():
        return []
    records = []
    for file in directory.glob("*.json"):
        try:
            records.append(RunRecord(**json.loads(file.read_text(encoding="utf-8"))))
        except (OSError, json.JSONDecodeError, TypeError):
            log.warning("ignoring unreadable run record %s", file)
    return records


def is_active(record: RunRecord) -> bool:
    return _same_process(record.owner_pid, record.owner_create_time) is not None


def active_runs() -> list[RunRecord]:
    return [r for r in load_runs() if is_active(r)]


def profile_in_use(profile_id: str) -> bool:
    return any(r.profile_id == profile_id for r in active_runs())


def process_tree_usage(pid: int, create_time: Optional[float] = None) -> Optional[dict[str, Any]]:
    """Aggregate memory/CPU of a browser process and all of its children."""
    root = _same_process(pid, create_time)
    if root is None:
        return None
    procs = [root]
    try:
        procs += root.children(recursive=True)
    except psutil.Error:
        pass
    rss = 0
    cpu = 0.0
    count = 0
    for proc in procs:
        try:
            with proc.oneshot():
                rss += proc.memory_info().rss
                times = proc.cpu_times()
                cpu += times.user + times.system
                count += 1
        except psutil.Error:
            continue
    return {"pid": pid, "processes": count, "rss_bytes": rss, "cpu_seconds": round(cpu, 3)}


def _kill_tree(proc: psutil.Process) -> int:
    victims = [proc]
    try:
        victims += proc.children(recursive=True)
    except psutil.Error:
        pass
    for victim in victims:
        try:
            victim.terminate()
        except psutil.Error:
            pass
    _gone, alive = psutil.wait_procs(victims, timeout=5)
    for victim in alive:
        try:
            victim.kill()
        except psutil.Error:
            pass
    return len(victims)


def request_stop(profile_id: str, *, timeout: float = 15.0) -> dict[str, Any]:
    """Ask the process running ``profile_id`` to close the browser gracefully.

    The owning process polls for ``<run-id>.stop`` (see ``enigmabrowser launch``).
    If it does not exit within ``timeout`` seconds, the browser and owner process
    trees are terminated.
    """
    import time

    runs = [r for r in active_runs() if r.profile_id == profile_id]
    if not runs:
        return {"profile_id": profile_id, "action": "not_running"}
    for run in runs:
        run.stop_path.write_text("stop", encoding="utf-8")
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not any(is_active(r) and r.path.exists() for r in runs):
            return {"profile_id": profile_id, "action": "stopped", "graceful": True}
        time.sleep(0.25)
    killed = 0
    for run in runs:
        for pid, ctime in ((run.browser_pid, run.browser_create_time), (run.owner_pid, run.owner_create_time)):
            proc = _same_process(pid, ctime)
            if proc is not None:
                killed += _kill_tree(proc)
        run.remove()
    return {"profile_id": profile_id, "action": "stopped", "graceful": False, "terminated_processes": killed}


def cleanup_orphans(*, dry_run: bool = False) -> list[dict[str, Any]]:
    """Terminate browsers whose owning SDK process has exited and drop stale records."""
    report = []
    for record in load_runs():
        if is_active(record):
            continue
        entry: dict[str, Any] = {"run_id": record.run_id, "profile_id": record.profile_id,
                                 "browser_pid": record.browser_pid, "terminated_processes": 0}
        browser = _same_process(record.browser_pid, record.browser_create_time)
        if browser is not None:
            entry["action"] = "would_terminate" if dry_run else "terminated"
            if not dry_run:
                entry["terminated_processes"] = _kill_tree(browser)
        else:
            entry["action"] = "stale_record"
        if not dry_run:
            record.remove()
        report.append(entry)
    return report

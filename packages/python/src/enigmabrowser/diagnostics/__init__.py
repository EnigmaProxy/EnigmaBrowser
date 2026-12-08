"""Privacy and network diagnostics (``enigmabrowser doctor``)."""

from __future__ import annotations

import platform
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Optional

from .. import __version__
from ..config import Config, load_config
from ..proxy import ProxyLike, parse_proxy
from .checks import ALL_CHECKS, ERROR, EXTERNAL_CHECKS, FAIL, CheckContext, CheckResult
from .servers import DiagnosticSite, TestProxy


@dataclass
class DiagnosticsReport:
    started_at: str
    environment: dict[str, Any]
    results: list[CheckResult] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not any(r.status in (FAIL, ERROR) for r in self.results)

    def to_dict(self) -> dict[str, Any]:
        return {"started_at": self.started_at, "environment": self.environment, "ok": self.ok,
                "results": [r.to_dict() for r in self.results]}


def check_ids(external: bool = True) -> list[str]:
    return [c.check_id for c in ALL_CHECKS if external or not c.external]


def run_diagnostics(*, proxy: Optional[ProxyLike] = None, external: bool = False, only: Optional[list[str]] = None,
                    executable_path: Optional[str] = None, config: Optional[Config] = None,
                    on_result: Optional[Callable[[CheckResult], None]] = None) -> DiagnosticsReport:
    """Run diagnostics. External checks contact third-party endpoints and need ``external=True``."""
    config = config or load_config()
    proxy_cfg = parse_proxy(proxy) if proxy else None
    report = DiagnosticsReport(
        started_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        environment={"sdk_version": __version__, "python": sys.version.split()[0],
                     "platform": platform.platform(), "proxy": proxy_cfg.redacted() if proxy_cfg else None,
                     "external_checks": external},
    )
    selected = [c for c in ALL_CHECKS
                if (only is None or c.check_id in only) and (external or c not in EXTERNAL_CHECKS)]
    unknown = set(only or []) - {c.check_id for c in ALL_CHECKS}
    if unknown:
        raise ValueError(f"unknown checks: {sorted(unknown)}")
    with DiagnosticSite() as site:
        ctx = CheckContext(config=config, proxy=proxy_cfg, site=site, executable_path=executable_path)
        for check in selected:
            result = check(ctx)
            report.results.append(result)
            if on_result:
                on_result(result)
    return report


__all__ = ["run_diagnostics", "DiagnosticsReport", "CheckResult", "DiagnosticSite", "TestProxy", "check_ids"]

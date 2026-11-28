import sys
from dataclasses import asdict, dataclass
from typing import Any

from nexus.config import DEFAULT_CONFIG, DoctorThresholds
from nexus.core.models import SystemSnapshot


@dataclass(frozen=True)
class CheckResult:
    name: str
    status: str
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def run_checks(
    snapshot: SystemSnapshot,
    *,
    thresholds: DoctorThresholds | None = None,
) -> list[CheckResult]:
    config = thresholds or DEFAULT_CONFIG.doctor
    checks: list[CheckResult] = []
    checks.append(CheckResult(
        "platform",
        "ok" if snapshot.platform in {"Linux", "Windows"} else "warn",
        f"Detected {snapshot.platform} / {snapshot.kernel}",
    ))
    checks.append(CheckResult(
        "python",
        "ok" if sys.version_info >= (3, 11) else "warn",
        f"Python {snapshot.python_version}",
    ))
    checks.append(CheckResult(
        "cpu",
        "warn" if snapshot.cpu.load_percent >= config.cpu_warn_percent else "ok",
        f"CPU load {snapshot.cpu.load_percent:.1f}% across {snapshot.cpu.logical_cores} logical cores",
    ))
    checks.append(CheckResult(
        "memory",
        "warn" if snapshot.memory.used_percent >= config.memory_warn_percent else "ok",
        f"Memory usage {snapshot.memory.used_percent:.1f}%",
    ))
    checks.append(CheckResult(
        "disk",
        "warn" if snapshot.disk.used_percent >= config.disk_warn_percent else "ok",
        f"Root filesystem usage {snapshot.disk.used_percent:.1f}%",
    ))
    checks.append(CheckResult(
        "network",
        "ok" if snapshot.network else "warn",
        f"Detected {len(snapshot.network)} network interface(s)",
    ))
    return checks


def checks_to_dict(checks: list[CheckResult]) -> list[dict[str, Any]]:
    return [check.to_dict() for check in checks]


def overall_status(checks: list[CheckResult]) -> str:
    statuses = {check.status for check in checks}
    if "warn" in statuses:
        return "warn"
    return "healthy"

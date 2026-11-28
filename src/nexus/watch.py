"""Live read-only terminal dashboard for NEXUS."""

from __future__ import annotations

import os
import sys
import time
from datetime import datetime
from typing import Any

from nexus.config import load_config
from nexus.diagnostics.engine import diagnose_system
from nexus.diagnostics.incidents import build_incidents
from nexus.doctor import overall_status, run_checks
from nexus.observability.forecast import build_forecasts
from nexus.observability.history import read_observations
from nexus.packages.generic import inspect_updates
from nexus.platform import detect_package_backend
from nexus.sensors.processes import ProcessSample, collect_processes, format_percent
from nexus.sensors.system import SensorError, collect_snapshot
from nexus.services.backend import ServiceInspectionError
from nexus.services.inspection import inspect_services

RESET = "\033[0m"
BOLD = "\033[1m"
DIM = "\033[2m"
GREEN = "\033[32m"
YELLOW = "\033[33m"
RED = "\033[31m"
CYAN = "\033[36m"


def _glyphs() -> dict[str, str]:
    """Pick frame glyphs the active console encoding can actually render."""
    encoding = (getattr(sys.stdout, "encoding", "") or "").lower()
    if "utf" in encoding:
        return {"fill": "█", "empty": "░", "line": "─", "dot": "·", "dash": "—"}
    return {"fill": "#", "empty": ".", "line": "-", "dot": "+", "dash": "-"}


def _bar(percent: float, glyphs: dict[str, str], width: int = 20) -> str:
    filled = max(0, min(width, int(round(percent / 100 * width))))
    return glyphs["fill"] * filled + glyphs["empty"] * (width - filled)


def _collect_frame() -> dict[str, Any]:
    """Collect one dashboard frame, tolerating subsystem failures."""
    frame: dict[str, Any] = {"errors": []}

    try:
        frame["snapshot"] = collect_snapshot()
    except SensorError as exc:
        frame["snapshot"] = None
        frame["errors"].append(f"telemetry unavailable: {exc}")

    services = None
    try:
        services = inspect_services()
    except ServiceInspectionError as exc:
        frame["errors"].append(f"service inspection unavailable: {exc}")
    frame["services"] = services

    update_count = None
    try:
        update_count = len(inspect_updates())
        backend = detect_package_backend()
        frame["package_manager"] = backend.name if backend else "unknown"
    except (OSError, RuntimeError) as exc:
        frame["errors"].append(f"package inspection unavailable: {exc}")
    frame["update_count"] = update_count

    processes: list[ProcessSample] = []
    try:
        processes = collect_processes()
    except (OSError, RuntimeError) as exc:
        frame["errors"].append(f"process inspection unavailable: {exc}")
    frame["processes"] = processes

    snapshot = frame["snapshot"]
    if snapshot is not None:
        observations = read_observations()
        findings = diagnose_system(
            snapshot,
            services=services,
            update_count=update_count,
            observations=observations,
        )
        checks = run_checks(snapshot)
        frame["checks"] = checks
        frame["health"] = overall_status(checks)
        frame["warnings"] = sum(1 for finding in findings if finding.severity in {"warning", "critical"})
        frame["findings"] = findings
        frame["incidents"] = build_incidents(findings)
        frame["forecasts"] = [
            forecast
            for forecast in build_forecasts(observations, load_config())
            if forecast.days_remaining is not None
        ]
    else:
        frame["checks"] = []
        frame["health"] = "unavailable"
        frame["warnings"] = 0
        frame["findings"] = []
        frame["incidents"] = []
        frame["forecasts"] = []
    return frame


def render_frame(frame: dict[str, Any]) -> str:
    """Render one watch frame as plain ANSI text."""
    glyphs = _glyphs()
    lines: list[str] = []
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    snapshot = frame["snapshot"]
    hostname = snapshot.hostname if snapshot else "unavailable"
    kernel = snapshot.kernel if snapshot else "n/a"
    lines.append(f"{BOLD}{CYAN}NEXUS watch{RESET} {glyphs['dash']} {hostname} {glyphs['dash']} {kernel}{DIM}   {now}{RESET}")
    lines.append(glyphs["line"] * 72)

    if snapshot is not None:
        cpu = snapshot.cpu.load_percent
        memory = snapshot.memory.used_percent
        disk = snapshot.disk.used_percent
        lines.append(
            f" CPU  {cpu:5.1f}% {_bar(cpu, glyphs)}   MEM {memory:5.1f}% {_bar(memory, glyphs)}   "
            f"DISK {disk:5.1f}% {_bar(disk, glyphs)}"
        )
        lines.append(
            f" Cores {snapshot.cpu.logical_cores} {glyphs['dot']} interfaces {len(snapshot.network)} {glyphs['dot']} "
            f"Python {snapshot.python_version}"
        )
    else:
        lines.append(f" {RED}telemetry unavailable on this host{RESET}")

    health = frame["health"]
    health_color = GREEN if health == "healthy" else YELLOW
    warnings = frame["warnings"]
    warning_text = f"{YELLOW}warnings: {warnings}{RESET}" if warnings else f"{GREEN}warnings: 0{RESET}"
    lines.append(
        f" HEALTH {health_color}{health.upper()}{RESET} {glyphs['dot']} checks {len(frame['checks'])} {glyphs['dot']} "
        f"findings {len(frame['findings'])} {glyphs['dot']} incidents {len(frame['incidents'])} {glyphs['dot']} {warning_text}"
    )

    forecasts = frame.get("forecasts") or []
    if forecasts:
        summary = f" {glyphs['dot']} ".join(
            f"{forecast.metric} in ~{forecast.days_remaining}d" for forecast in forecasts
        )
        lines.append(f" FORECAST {YELLOW}{summary}{RESET}")

    processes: list[ProcessSample] = frame["processes"]
    if processes:
        cpu_known = [sample for sample in processes if sample.cpu_percent is not None]
        if cpu_known:
            top_cpu = f" {glyphs['dot']} ".join(
                f"{sample.command} {format_percent(sample.cpu_percent)}" for sample in cpu_known[:3]
            )
            lines.append(f" TOP CPU  {top_cpu}")
        by_memory = sorted(processes, key=lambda sample: sample.memory_percent, reverse=True)[:3]
        top_mem = f" {glyphs['dot']} ".join(
            f"{sample.command} {sample.memory_percent:.1f}%" for sample in by_memory
        )
        lines.append(f" TOP MEM  {top_mem}")

    services = frame["services"]
    if services is not None:
        failed = [service.unit for service in services if service.active_state == "failed"]
        failed_text = ", ".join(failed[:3]) if failed else "none"
        failed_color = RED if failed else GREEN
        lines.append(f" SERVICES {len(services)} total {glyphs['dot']} {failed_color}failed: {failed_text}{RESET}")
    else:
        lines.append(" SERVICES unavailable")

    update_count = frame["update_count"]
    if update_count is not None:
        updates_text = f"{YELLOW}{update_count} update(s){RESET}" if update_count else f"{GREEN}up to date{RESET}"
        lines.append(f" PACKAGES {updates_text} ({frame.get('package_manager', 'unknown')})")
    else:
        lines.append(" PACKAGES unavailable")

    for error in frame["errors"]:
        lines.append(f" {RED}! {error}{RESET}")

    lines.append(glyphs["line"] * 72)
    lines.append(f"{DIM} read-only frame {glyphs['dot']} Ctrl+C to exit{RESET}")
    return "\n".join(lines)


def run_watch(interval: float = 2.0, once: bool = False) -> int:
    """Render the dashboard in a loop until interrupted; never mutates the system."""
    if os.name == "nt":
        os.system("")  # enable ANSI escape processing on legacy Windows consoles
    delay = max(1.0, float(interval))
    try:
        while True:
            frame = _collect_frame()
            print("\033[2J\033[H", end="")
            print(render_frame(frame))
            if once:
                return 0
            time.sleep(delay)
    except KeyboardInterrupt:
        return 0

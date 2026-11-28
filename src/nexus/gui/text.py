"""Headless text builders for the NEXUS GUI.

The GUI's human-readable views are built here, deliberately free of Qt
imports, so the presentation logic can be tested without a display.
"""

from __future__ import annotations

from nexus.doctor import overall_status, run_checks
from nexus.packages.generic import inspect_updates
from nexus.scheduler.audit import read_entries
from nexus.scheduler.store import ScheduleStore
from nexus.sensors.system import collect_snapshot
from nexus.services.inspection import inspect_services


def services_text() -> str:
    services = inspect_services()
    if not services:
        return "No native services were returned."
    lines = [f"{len(services)} services discovered", ""]
    for service in services:
        marker = "FAILED" if service.active_state == "failed" else service.active_state.upper()
        lines.append(f"{marker:8}  {service.unit}")
    return "\n".join(lines)


def packages_text() -> str:
    updates = inspect_updates()
    if not updates:
        return "No package updates were reported by the detected manager."
    lines = [f"{len(updates)} package update(s) available", ""]
    for update in updates:
        lines.append(f"{update.name}  {update.current_version} -> {update.available_version}")
    return "\n".join(lines)


def doctor_text() -> str:
    snapshot = collect_snapshot()
    checks = run_checks(snapshot)
    status = overall_status(checks)
    lines = [f"Overall status: {status.upper()}", ""]
    for check in checks:
        lines.append(f"[{check.status.upper():4}] {check.name}: {check.detail}")
    return "\n".join(lines)


def scheduler_text() -> str:
    jobs = ScheduleStore().load()
    if not jobs:
        return "No scheduled jobs configured."
    rows = [f"{len(jobs)} scheduled job(s)", ""]
    for job in jobs:
        state = "enabled" if job.enabled else "disabled"
        last = job.last_run or "never"
        rows.append(f"{job.name}  |  {job.action}  |  every {job.interval_seconds}s  |  {state}  |  last: {last}")
    return "\n".join(rows)


def history_text() -> str:
    entries = read_entries(limit=50)
    if not entries:
        return "No scheduler audit entries found."
    return "\n".join(
        f"{entry.timestamp}  [{'OK' if entry.success else 'FAIL'}]  {entry.job}  |  {entry.action}  |  {entry.message}"
        for entry in entries
    )

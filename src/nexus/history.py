"""Unified, read-only audit history across NEXUS subsystems."""

from __future__ import annotations

from pathlib import Path

from nexus.scheduler.audit import DEFAULT_AUDIT_PATH, read_entries
from nexus.services.audit import DEFAULT_SERVICE_AUDIT_DB as DEFAULT_SERVICE_AUDIT_PATH
from nexus.services.audit import read_audit_entries


def collect_history(
    limit: int,
    source: str = "all",
    *,
    service_path: Path | None = None,
    scheduler_path: Path | None = None,
) -> list[dict]:
    """Merge service-action and scheduler audit streams chronologically.

    Read-only: the function never writes audit state; it only merges what the
    action engines have already recorded.
    """
    if limit < 1:
        raise ValueError("limit must be at least 1")

    service_entries: list = []
    scheduler_entries: list = []
    if source in ("all", "service"):
        service_entries = read_audit_entries(service_path or DEFAULT_SERVICE_AUDIT_PATH, limit=limit)
    if source in ("all", "scheduler"):
        scheduler_entries = read_entries(scheduler_path or DEFAULT_AUDIT_PATH, limit=limit)

    entries: list[dict] = []
    for entry in service_entries:
        entries.append(
            {
                "source": "service",
                "timestamp": entry.timestamp,
                "action": entry.action,
                "target": entry.service,
                "risk": entry.risk,
                "result": entry.result,
                "executed": entry.executed,
                "confirmed": entry.confirmed,
                "return_code": entry.return_code,
            }
        )
    for entry in scheduler_entries:
        entries.append(
            {
                "source": "scheduler",
                "timestamp": entry.timestamp,
                "job": entry.job,
                "action": entry.action,
                "success": entry.success,
                "message": entry.message,
            }
        )
    entries.sort(key=lambda item: item["timestamp"])
    if source == "all":
        entries = entries[-limit:]
    return entries

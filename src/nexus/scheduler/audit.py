from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from nexus.storage import ensure_migrated, is_sqlite_path, open_connection

DEFAULT_AUDIT_PATH = Path(".nexus/scheduler-audit.db")
_TABLE = "scheduler_audit (id INTEGER PRIMARY KEY, payload TEXT NOT NULL)"


@dataclass(frozen=True)
class SchedulerAuditEntry:
    timestamp: str
    job: str
    action: str
    success: bool
    message: str


def write_entry(entry: SchedulerAuditEntry, path: Path = DEFAULT_AUDIT_PATH) -> None:
    if is_sqlite_path(path):
        ensure_migrated(path, "scheduler_audit")
        with open_connection(path) as connection:
            connection.execute(f"CREATE TABLE IF NOT EXISTS {_TABLE}")
            connection.execute(
                "INSERT INTO scheduler_audit (payload) VALUES (?)",
                (json.dumps(asdict(entry), sort_keys=True),),
            )
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(asdict(entry), sort_keys=True) + "\n")


def new_entry(*, job: str, action: str, success: bool, message: str, timestamp: datetime | None = None) -> SchedulerAuditEntry:
    current = timestamp or datetime.now(UTC)
    return SchedulerAuditEntry(
        timestamp=current.isoformat(),
        job=job,
        action=action,
        success=success,
        message=message,
    )


def read_entries(path: Path = DEFAULT_AUDIT_PATH, *, limit: int = 20) -> list[SchedulerAuditEntry]:
    if limit < 1:
        raise ValueError("limit must be at least 1")
    if is_sqlite_path(path):
        if not path.exists():
            return []
        ensure_migrated(path, "scheduler_audit")
        with open_connection(path) as connection:
            connection.execute(f"CREATE TABLE IF NOT EXISTS {_TABLE}")
            rows = connection.execute(
                "SELECT payload FROM scheduler_audit ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        entries: list[SchedulerAuditEntry] = []
        for (payload,) in reversed(rows):
            try:
                entries.append(SchedulerAuditEntry(**json.loads(payload)))
            except (ValueError, TypeError):
                # Tolerate corrupt rows instead of losing the audit history.
                continue
        return entries
    if not path.exists():
        return []
    entries: list[SchedulerAuditEntry] = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                try:
                    entries.append(SchedulerAuditEntry(**json.loads(line)))
                except (ValueError, TypeError):
                    # Tolerate partially written or corrupt lines instead of losing the audit history.
                    continue
    return entries[-limit:]

import json
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from nexus.storage import ensure_migrated, is_sqlite_path, open_connection

DEFAULT_SERVICE_AUDIT_DB = Path(".nexus/audit.db")
_TABLE = "service_audit (id INTEGER PRIMARY KEY, payload TEXT NOT NULL)"


@dataclass(frozen=True)
class AuditEntry:
    """A durable record of a planned or attempted service action."""

    timestamp: str
    service: str
    action: str
    risk: str
    confirmed: bool
    executed: bool
    result: str
    return_code: int | None = None


def write_audit_entry(entry: AuditEntry, path: Path = DEFAULT_SERVICE_AUDIT_DB) -> None:
    """Append one audit entry, creating parent directories as needed."""
    if is_sqlite_path(path):
        ensure_migrated(path, "service_audit")
        with open_connection(path) as connection:
            connection.execute(f"CREATE TABLE IF NOT EXISTS {_TABLE}")
            connection.execute(
                "INSERT INTO service_audit (payload) VALUES (?)",
                (json.dumps(asdict(entry), sort_keys=True),),
            )
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(asdict(entry), sort_keys=True) + "\n")


def read_audit_entries(path: Path = DEFAULT_SERVICE_AUDIT_DB, *, limit: int = 20) -> list[AuditEntry]:
    """Read the most recent audit entries from the audit store."""
    if limit < 1:
        raise ValueError("limit must be at least 1")
    if is_sqlite_path(path):
        if not path.exists():
            return []
        ensure_migrated(path, "service_audit")
        with open_connection(path) as connection:
            connection.execute(f"CREATE TABLE IF NOT EXISTS {_TABLE}")
            rows = connection.execute(
                "SELECT payload FROM service_audit ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        entries: list[AuditEntry] = []
        for (payload,) in reversed(rows):
            try:
                entries.append(AuditEntry(**json.loads(payload)))
            except (ValueError, TypeError):
                # Tolerate corrupt rows instead of losing the audit history.
                continue
        return entries
    if not path.exists():
        return []

    entries = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            try:
                entries.append(AuditEntry(**json.loads(line)))
            except (ValueError, TypeError):
                # Tolerate partially written or corrupt lines instead of losing the audit history.
                continue

    return entries[-limit:]


def new_audit_entry(
    *,
    service: str,
    action: str,
    risk: str,
    confirmed: bool,
    executed: bool,
    result: str,
    return_code: int | None = None,
) -> AuditEntry:
    """Create a timestamped audit entry using UTC."""
    return AuditEntry(
        timestamp=datetime.now(UTC).isoformat(),
        service=service,
        action=action,
        risk=risk,
        confirmed=confirmed,
        executed=executed,
        result=result,
        return_code=return_code,
    )

"""Persistent incident lifecycle: open → acknowledged → resolved.

Incident IDs are deterministic, so lifecycle state is keyed by ID in a local
SQLite store. Managing an incident never touches the system; it only records
the operator's decision next to the evidence.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from nexus.storage import open_connection

DEFAULT_INCIDENTS_DB = Path(".nexus/incidents.db")
VALID_STATUSES = ("open", "acknowledged", "resolved")

_TABLE = (
    "incident_state ("
    "incident_id TEXT PRIMARY KEY, "
    "status TEXT NOT NULL, "
    "updated_at TEXT NOT NULL, "
    "note TEXT NOT NULL DEFAULT '')"
)


@dataclass(frozen=True)
class IncidentState:
    incident_id: str
    status: str
    updated_at: str
    note: str


def set_status(
    incident_id: str,
    status: str,
    *,
    note: str = "",
    path: Path = DEFAULT_INCIDENTS_DB,
) -> IncidentState:
    """Create or update the lifecycle status of one incident."""
    if not incident_id.strip():
        raise ValueError("incident id must not be empty")
    if status not in VALID_STATUSES:
        raise ValueError(f"invalid incident status: {status}")
    updated_at = datetime.now(UTC).isoformat()
    with open_connection(path) as connection:
        connection.execute(f"CREATE TABLE IF NOT EXISTS {_TABLE}")
        connection.execute(
            "INSERT INTO incident_state (incident_id, status, updated_at, note) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(incident_id) DO UPDATE SET "
            "status=excluded.status, updated_at=excluded.updated_at, note=excluded.note",
            (incident_id, status, updated_at, note),
        )
    return IncidentState(incident_id=incident_id, status=status, updated_at=updated_at, note=note)


def read_states(path: Path = DEFAULT_INCIDENTS_DB) -> dict[str, IncidentState]:
    """Read all recorded incident lifecycle states, keyed by incident id."""
    if not path.exists():
        return {}
    with open_connection(path) as connection:
        connection.execute(f"CREATE TABLE IF NOT EXISTS {_TABLE}")
        rows = connection.execute(
            "SELECT incident_id, status, updated_at, note FROM incident_state"
        ).fetchall()
    return {
        incident_id: IncidentState(
            incident_id=incident_id,
            status=status,
            updated_at=updated_at,
            note=note,
        )
        for incident_id, status, updated_at, note in rows
    }


__all__ = [
    "DEFAULT_INCIDENTS_DB",
    "IncidentState",
    "VALID_STATUSES",
    "read_states",
    "set_status",
]

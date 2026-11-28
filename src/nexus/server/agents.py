"""Server-side agent registry: accepts and stores remote agent telemetry reports."""

from __future__ import annotations

import json
from pathlib import Path

from nexus.storage import open_connection

DEFAULT_AGENTS_DB = Path(".nexus/agents.db")
_TABLE = "agent_reports (id INTEGER PRIMARY KEY, agent_id TEXT NOT NULL, timestamp TEXT NOT NULL, payload TEXT NOT NULL)"
_LATEST = "agent_latest (agent_id TEXT PRIMARY KEY, timestamp TEXT NOT NULL, payload TEXT NOT NULL)"


def store_report(payload: dict, path: Path = DEFAULT_AGENTS_DB) -> bool:
    """Store one agent telemetry report."""
    agent_id = payload.get("agent_id")
    timestamp = payload.get("timestamp")
    if not agent_id or not timestamp:
        return False
    body = json.dumps(payload, sort_keys=True)
    with open_connection(path) as connection:
        connection.execute(f"CREATE TABLE IF NOT EXISTS {_TABLE}")
        connection.execute(f"CREATE TABLE IF NOT EXISTS {_LATEST}")
        connection.execute(
            "INSERT INTO agent_reports (agent_id, timestamp, payload) VALUES (?, ?, ?)",
            (agent_id, timestamp, body),
        )
        connection.execute(
            "INSERT INTO agent_latest (agent_id, timestamp, payload) VALUES (?, ?, ?) "
            "ON CONFLICT(agent_id) DO UPDATE SET timestamp=excluded.timestamp, payload=excluded.payload",
            (agent_id, timestamp, body),
        )
    return True


def list_agents(path: Path = DEFAULT_AGENTS_DB) -> list[dict]:
    """List the latest report for every known agent."""
    if not path.exists():
        return []
    with open_connection(path) as connection:
        connection.execute(f"CREATE TABLE IF NOT EXISTS {_LATEST}")
        rows = connection.execute(
            "SELECT agent_id, timestamp, payload FROM agent_latest ORDER BY agent_id"
        ).fetchall()
    return [
        {"agent_id": agent_id, "timestamp": timestamp, "report": json.loads(payload)}
        for agent_id, timestamp, payload in rows
    ]

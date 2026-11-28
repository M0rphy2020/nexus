from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from nexus.core.models import SystemSnapshot
from nexus.storage import is_sqlite_path, open_connection

DEFAULT_PATH = Path(".nexus/observations.jsonl")
DEFAULT_DB = Path(".nexus/observations.db")

_TABLE = "observations (id INTEGER PRIMARY KEY, timestamp TEXT NOT NULL, payload TEXT NOT NULL)"


def _ensure_migrated(path: Path) -> int:
    """Import the sibling legacy JSONL file into the observations store, once."""
    legacy = path.with_suffix(".jsonl")
    if path.exists() and legacy.exists():
        # Both stores exist: the database is authoritative, leave the legacy file alone.
        return 0
    if not legacy.exists():
        return 0
    imported = 0
    with open_connection(path) as connection:
        connection.execute(f"CREATE TABLE IF NOT EXISTS {_TABLE}")
        for line in legacy.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                payload = json.loads(line)
                timestamp = payload["timestamp"]
                snapshot = payload["snapshot"]
            except (ValueError, KeyError, TypeError):
                continue
            connection.execute(
                "INSERT INTO observations (timestamp, payload) VALUES (?, ?)",
                (timestamp, json.dumps(snapshot, sort_keys=True)),
            )
            imported += 1
    legacy.rename(legacy.with_name(legacy.name + ".migrated"))
    return imported


@dataclass(frozen=True)
class Observation:
    timestamp: str
    snapshot: dict[str, Any]

    @classmethod
    def from_snapshot(cls, snapshot: SystemSnapshot) -> Observation:
        return cls(
            timestamp=datetime.now(UTC).isoformat(),
            snapshot=snapshot.to_dict(),
        )

    def to_dict(self) -> dict[str, Any]:
        return {"timestamp": self.timestamp, "snapshot": self.snapshot}


def append_observation(snapshot: SystemSnapshot, path: Path = DEFAULT_DB) -> Observation:
    observation = Observation.from_snapshot(snapshot)
    if is_sqlite_path(path):
        _ensure_migrated(path)
        with open_connection(path) as connection:
            connection.execute(f"CREATE TABLE IF NOT EXISTS {_TABLE}")
            connection.execute(
                "INSERT INTO observations (timestamp, payload) VALUES (?, ?)",
                (observation.timestamp, json.dumps(observation.snapshot, sort_keys=True)),
            )
        return observation
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(observation.to_dict(), sort_keys=True) + "\n")
    return observation


def read_observations(path: Path = DEFAULT_DB, limit: int = 100) -> list[Observation]:
    if limit < 1:
        return []
    if is_sqlite_path(path):
        if not path.exists():
            return []
        _ensure_migrated(path)
        with open_connection(path) as connection:
            connection.execute(f"CREATE TABLE IF NOT EXISTS {_TABLE}")
            rows = connection.execute(
                "SELECT timestamp, payload FROM observations ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        entries: list[Observation] = []
        for timestamp, payload in reversed(rows):
            try:
                entries.append(Observation(timestamp=timestamp, snapshot=json.loads(payload)))
            except (ValueError, TypeError):
                # Tolerate corrupt rows instead of losing the whole history.
                continue
        return entries
    if not path.exists():
        return []

    entries = []
    for line in path.read_text(encoding="utf-8").splitlines()[-limit:]:
        if not line.strip():
            continue
        try:
            payload = json.loads(line)
            entries.append(Observation(timestamp=payload["timestamp"], snapshot=payload["snapshot"]))
        except (ValueError, KeyError, TypeError):
            # Tolerate partially written or corrupt lines instead of losing the whole history.
            continue
    return entries


def prune_observations(path: Path = DEFAULT_DB, *, keep: int = 500, dry_run: bool = False) -> tuple[int, int]:
    """Keep only the newest observations.

    Returns (kept, removed). Pruning only touches local NEXUS history;
    it never reads or changes system state beyond the telemetry store itself.
    """
    if keep < 1:
        raise ValueError("keep must be at least 1")
    if is_sqlite_path(path):
        if not path.exists():
            return 0, 0
        _ensure_migrated(path)
        with open_connection(path) as connection:
            connection.execute(f"CREATE TABLE IF NOT EXISTS {_TABLE}")
            total = connection.execute("SELECT COUNT(*) FROM observations").fetchone()[0]
            removed = max(0, total - keep)
            if removed == 0 or dry_run:
                return total - removed, removed
            connection.execute(
                "DELETE FROM observations WHERE id NOT IN "
                "(SELECT id FROM observations ORDER BY id DESC LIMIT ?)",
                (keep,),
            )
        return keep, removed
    if not path.exists():
        return 0, 0

    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    removed = max(0, len(lines) - keep)
    if removed == 0 or dry_run:
        return len(lines) - removed, removed

    kept_lines = lines[-keep:]
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text("\n".join(kept_lines) + "\n", encoding="utf-8")
    os.replace(temporary, path)
    return len(kept_lines), removed


def _delta(current: float, previous: float) -> float:
    return round(current - previous, 2)


def analyze_observations(observations: list[Observation]) -> dict[str, Any]:
    if not observations:
        return {"observations": 0, "baseline_available": False}

    current = observations[-1].snapshot
    result: dict[str, Any] = {
        "observations": len(observations),
        "baseline_available": len(observations) >= 2,
        "current": {
            "timestamp": observations[-1].timestamp,
            "cpu_load_percent": current["cpu"]["load_percent"],
            "memory_used_percent": current["memory"]["used_percent"],
            "disk_used_percent": current["disk"]["used_percent"],
        },
    }

    if len(observations) < 2:
        return result

    previous = observations[-2].snapshot
    result["delta"] = {
        "cpu_load_percent": _delta(current["cpu"]["load_percent"], previous["cpu"]["load_percent"]),
        "memory_used_percent": _delta(current["memory"]["used_percent"], previous["memory"]["used_percent"]),
        "disk_used_percent": _delta(current["disk"]["used_percent"], previous["disk"]["used_percent"]),
    }

    current_interfaces = {item["name"]: item for item in current["network"]}
    previous_interfaces = {item["name"]: item for item in previous["network"]}
    traffic: dict[str, dict[str, int]] = {}
    for name in sorted(current_interfaces.keys() & previous_interfaces.keys()):
        current_interface = current_interfaces[name]
        previous_interface = previous_interfaces[name]
        traffic[name] = {
            "rx_bytes_delta": max(0, current_interface["rx_bytes"] - previous_interface["rx_bytes"]),
            "tx_bytes_delta": max(0, current_interface["tx_bytes"] - previous_interface["tx_bytes"]),
        }
    result["network_delta"] = traffic
    return result

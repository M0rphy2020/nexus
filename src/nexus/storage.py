"""SQLite-backed local storage shared by telemetry, audit, and incident stores.

Storage format is selected by file suffix: ``.jsonl`` paths keep the
historical JSON Lines behavior (tests and explicit callers rely on it),
while ``.db``/``.sqlite`` paths use SQLite with WAL journaling. The default
store paths moved to SQLite, and legacy JSONL files are imported exactly
once on first use and renamed to ``*.jsonl.migrated`` so no history is lost.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

SQLITE_SUFFIXES = {".db", ".sqlite", ".sqlite3"}
MIGRATED_SUFFIX = ".migrated"


def is_sqlite_path(path: Path) -> bool:
    return path.suffix.lower() in SQLITE_SUFFIXES


@contextmanager
def open_connection(path: Path) -> Iterator[sqlite3.Connection]:
    """Open a WAL-mode SQLite connection that always commits and closes."""
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=10)
    try:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA synchronous=NORMAL")
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def connect(path: Path) -> sqlite3.Connection:
    """Legacy helper: returns an open connection; the caller must close it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=10)
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA synchronous=NORMAL")
    return connection


def create_table(connection: sqlite3.Connection, table: str, columns: str) -> None:
    connection.execute(f"CREATE TABLE IF NOT EXISTS {table} ({columns})")
    connection.commit()


def migrate_jsonl(jsonl_path: Path, db_path: Path, table: str) -> int:
    """Import a legacy JSONL file into a SQLite table, once.

    Each line is stored as a JSON payload row. After a successful import the
    legacy file is renamed to ``<name>.jsonl.migrated`` so the migration never
    runs twice and the original data stays inspectable on disk.
    """
    if not jsonl_path.exists():
        return 0
    imported = 0
    with open_connection(db_path) as connection:
        connection.execute(f"CREATE TABLE IF NOT EXISTS {table} (id INTEGER PRIMARY KEY, payload TEXT NOT NULL)")
        for line in jsonl_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                payload = json.loads(line)
            except ValueError:
                continue
            connection.execute(
                f"INSERT INTO {table} (payload) VALUES (?)",
                (json.dumps(payload, sort_keys=True),),
            )
            imported += 1
    jsonl_path.rename(jsonl_path.with_name(jsonl_path.name + MIGRATED_SUFFIX))
    return imported


def ensure_migrated(db_path: Path, table: str) -> None:
    """Migrate the sibling legacy JSONL file, if one exists, into db_path."""
    legacy = db_path.with_suffix(".jsonl")
    if db_path.exists() and legacy.exists():
        # Both stores exist: the database is authoritative, leave the legacy file alone.
        return
    if legacy.exists():
        migrate_jsonl(legacy, db_path, table)


__all__ = [
    "MIGRATED_SUFFIX",
    "SQLITE_SUFFIXES",
    "connect",
    "create_table",
    "ensure_migrated",
    "is_sqlite_path",
    "migrate_jsonl",
]

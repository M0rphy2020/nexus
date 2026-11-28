from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from nexus.observability.history import _ensure_migrated, append_observation, prune_observations, read_observations
from nexus.scheduler.audit import new_entry, read_entries, write_entry
from nexus.services.audit import new_audit_entry, read_audit_entries, write_audit_entry
from nexus.storage import is_sqlite_path


def _observation_snapshot(cpu: float) -> dict:
    return {
        "hostname": "h",
        "platform": "Linux",
        "kernel": "k",
        "python_version": "3.12",
        "cpu": {"load_percent": cpu, "logical_cores": 1},
        "memory": {"total_bytes": 1, "available_bytes": 1, "used_percent": 10.0},
        "disk": {"path": "/", "total_bytes": 1, "free_bytes": 1, "used_percent": 20.0},
        "network": (),
    }


class _FakeSnapshot:
    def __init__(self, cpu: float) -> None:
        self._payload = _observation_snapshot(cpu)

    def to_dict(self) -> dict:
        return self._payload


class SqliteStorageTests(unittest.TestCase):
    def test_observations_round_trip_in_sqlite(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "observations.db"
            append_observation(_FakeSnapshot(1.0), path)
            append_observation(_FakeSnapshot(2.0), path)
            append_observation(_FakeSnapshot(3.0), path)
            entries = read_observations(path)
            self.assertEqual(len(entries), 3)
            self.assertEqual(entries[0].snapshot["cpu"]["load_percent"], 1.0)
            self.assertEqual(entries[-1].snapshot["cpu"]["load_percent"], 3.0)

    def test_observation_limit_keeps_newest_rows(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "observations.db"
            for cpu in (1.0, 2.0, 3.0, 4.0):
                append_observation(_FakeSnapshot(cpu), path)
            entries = read_observations(path, limit=2)
            self.assertEqual([entry.snapshot["cpu"]["load_percent"] for entry in entries], [3.0, 4.0])

    def test_observation_prune_in_sqlite(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "observations.db"
            for cpu in (1.0, 2.0, 3.0, 4.0, 5.0):
                append_observation(_FakeSnapshot(cpu), path)
            kept, removed = prune_observations(path, keep=2)
            self.assertEqual((kept, removed), (2, 3))
            entries = read_observations(path)
            self.assertEqual([entry.snapshot["cpu"]["load_percent"] for entry in entries], [4.0, 5.0])
            dry = prune_observations(path, keep=1, dry_run=True)
            self.assertEqual(dry, (1, 1))
            self.assertEqual(len(read_observations(path)), 2)

    def test_jsonl_migrates_into_sqlite_exactly_once(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            jsonl = root / "store.jsonl"
            db = root / "store.db"
            lines = [json.dumps({"timestamp": f"2026-09-16T12:0{index}:00+00:00", "snapshot": _observation_snapshot(float(index))}) for index in (1, 2)]
            lines.append("corrupt-line")
            jsonl.write_text("\n".join(lines) + "\n", encoding="utf-8")
            _ensure_migrated(db)
            self.assertTrue(db.exists())
            self.assertFalse(jsonl.exists())
            self.assertTrue((root / "store.jsonl.migrated").exists())
            entries = read_observations(db)
            self.assertEqual(len(entries), 2)

    def test_service_audit_round_trip_in_sqlite(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "audit.db"
            write_audit_entry(new_audit_entry(service="a.service", action="restart", risk="medium", confirmed=True, executed=True, result="success", return_code=0), path)
            write_audit_entry(new_audit_entry(service="b.service", action="stop", risk="high", confirmed=True, executed=True, result="failed", return_code=1), path)
            entries = read_audit_entries(path)
            self.assertEqual([entry.service for entry in entries], ["a.service", "b.service"])
            limited = read_audit_entries(path, limit=1)
            self.assertEqual(limited[0].service, "b.service")

    def test_scheduler_audit_round_trip_in_sqlite(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "scheduler.db"
            write_entry(new_entry(job="first", action="doctor", success=True, message="ok"), path)
            write_entry(new_entry(job="second", action="packages", success=False, message="boom"), path)
            entries = read_entries(path)
            self.assertEqual([entry.job for entry in entries], ["first", "second"])
            self.assertEqual(read_entries(path, limit=1)[0].job, "second")

    def test_suffix_detection(self) -> None:
        self.assertTrue(is_sqlite_path(Path("x.db")))
        self.assertTrue(is_sqlite_path(Path("X.SQLite")))
        self.assertFalse(is_sqlite_path(Path("x.jsonl")))


if __name__ == "__main__":
    unittest.main()

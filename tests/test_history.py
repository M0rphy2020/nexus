from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from nexus.history import collect_history
from nexus.scheduler.audit import SchedulerAuditEntry, write_entry
from nexus.services.audit import AuditEntry, write_audit_entry


class UnifiedHistoryTests(unittest.TestCase):
    def _service_entry(self, timestamp: str) -> AuditEntry:
        return AuditEntry(
            timestamp=timestamp,
            service="example.service",
            action="restart",
            risk="medium",
            confirmed=True,
            executed=True,
            result="success",
            return_code=0,
        )

    def _scheduler_entry(self, timestamp: str) -> SchedulerAuditEntry:
        return SchedulerAuditEntry(
            timestamp=timestamp,
            job="doctor",
            action="doctor",
            success=True,
            message="System health: healthy",
        )

    def test_history_merges_streams_chronologically(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            service_path = root / "audit.jsonl"
            scheduler_path = root / "scheduler-audit.jsonl"
            write_audit_entry(self._service_entry("2026-09-16T12:00:02+00:00"), service_path)
            write_entry(self._scheduler_entry("2026-09-16T12:00:01+00:00"), scheduler_path)
            write_entry(self._scheduler_entry("2026-09-16T12:00:03+00:00"), scheduler_path)

            entries = collect_history(10, service_path=service_path, scheduler_path=scheduler_path)

        self.assertEqual([entry["source"] for entry in entries], ["scheduler", "service", "scheduler"])
        self.assertEqual(entries[0]["job"], "doctor")
        self.assertEqual(entries[1]["target"], "example.service")

    def test_history_limit_keeps_newest_of_merged_view(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            service_path = root / "audit.jsonl"
            scheduler_path = root / "scheduler-audit.jsonl"
            write_audit_entry(self._service_entry("2026-09-16T12:00:01+00:00"), service_path)
            write_audit_entry(self._service_entry("2026-09-16T12:00:02+00:00"), service_path)
            write_entry(self._scheduler_entry("2026-09-16T12:00:03+00:00"), scheduler_path)
            write_entry(self._scheduler_entry("2026-09-16T12:00:04+00:00"), scheduler_path)

            entries = collect_history(2, service_path=service_path, scheduler_path=scheduler_path)

        self.assertEqual([entry["source"] for entry in entries], ["scheduler", "scheduler"])

    def test_history_source_filter_skips_other_stream(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            service_path = root / "audit.jsonl"
            scheduler_path = root / "scheduler-audit.jsonl"
            write_audit_entry(self._service_entry("2026-09-16T12:00:01+00:00"), service_path)
            write_entry(self._scheduler_entry("2026-09-16T12:00:02+00:00"), scheduler_path)

            scheduler_only = collect_history(10, "scheduler", service_path=service_path, scheduler_path=scheduler_path)
            service_only = collect_history(10, "service", service_path=service_path, scheduler_path=scheduler_path)

        self.assertEqual([entry["source"] for entry in scheduler_only], ["scheduler"])
        self.assertEqual([entry["source"] for entry in service_only], ["service"])

    def test_history_requires_positive_limit(self) -> None:
        with self.assertRaises(ValueError):
            collect_history(0)


if __name__ == "__main__":
    unittest.main()

from __future__ import annotations

import contextlib
import json
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from nexus.config import DEFAULT_CONFIG
from nexus.core.models import CpuSnapshot, DiskSnapshot, MemorySnapshot, SystemSnapshot
from nexus.observability.history import Observation
from nexus.packages.pacman import PackageManagerError, PackageUpdate
from nexus.scheduler.audit import read_entries
from nexus.scheduler.commands import _run_action
from nexus.scheduler.engine import Scheduler
from nexus.scheduler.models import ScheduledJob
from nexus.scheduler.store import ScheduleStore, ScheduleStoreError


class SchedulerTests(unittest.TestCase):
    def test_job_is_due_without_previous_run(self):
        job = ScheduledJob("doctor", "doctor", 60)
        self.assertTrue(job.due(datetime.now(UTC)))

    def test_job_waits_until_interval_has_elapsed(self):
        now = datetime(2026, 9, 16, 12, 0, tzinfo=UTC)
        job = ScheduledJob("doctor", "doctor", 60, last_run=now.isoformat())
        self.assertFalse(job.due(now + timedelta(seconds=59)))
        self.assertTrue(job.due(now + timedelta(seconds=60)))

    def test_store_round_trip(self):
        with tempfile.TemporaryDirectory() as directory:
            store = ScheduleStore(Path(directory) / "schedules.json")
            job = ScheduledJob("report", "report", 300, notify=False)
            store.add(job)
            self.assertEqual(store.load(), [job])
            self.assertTrue(store.remove("report"))
            self.assertEqual(store.load(), [])

    def test_scheduled_packages_action_reports_update_count(self):
        update = PackageUpdate("linux", "6.1-1", "6.1-2", "core")
        with patch("nexus.scheduler.commands.inspect_updates", return_value=[update]):
            success, message = _run_action("packages")
        self.assertTrue(success)
        self.assertIn("1 update(s)", message)

    def test_scheduled_packages_action_reports_failure(self):
        with patch("nexus.scheduler.commands.inspect_updates", side_effect=PackageManagerError("backend missing")):
            success, message = _run_action("packages")
        self.assertFalse(success)
        self.assertIn("Package inspection failed", message)

    def _observe_patches(self, observations):
        snapshot = SystemSnapshot(
            hostname="nexus-host",
            platform="Windows",
            kernel="11",
            python_version="3.14",
            cpu=CpuSnapshot(10.0, 8),
            memory=MemorySnapshot(100, 60, 40.0),
            disk=DiskSnapshot("C:\\", 100, 50, 50.0),
            network=(),
        )
        recorded = Observation(timestamp="2026-09-16T12:00:00+00:00", snapshot={})
        return [
            patch("nexus.scheduler.commands.collect_snapshot", return_value=snapshot),
            patch("nexus.scheduler.commands.append_observation", return_value=recorded),
            patch("nexus.scheduler.commands.read_observations", return_value=observations),
            patch("nexus.scheduler.commands.load_config", return_value=DEFAULT_CONFIG),
        ]

    def test_scheduled_observe_action_reports_forecast(self):
        observations = [
            Observation(
                timestamp=(datetime(2026, 9, 16, 12, 0, tzinfo=UTC) - timedelta(days=9 - index)).isoformat(),
                snapshot={"cpu": {"load_percent": 10.0}, "memory": {"used_percent": 50.0}, "disk": {"used_percent": 60.0 + index}},
            )
            for index in range(10)
        ]
        with contextlib.ExitStack() as stack:
            for patcher in self._observe_patches(observations):
                stack.enter_context(patcher)
            success, message = _run_action("observe")
        self.assertTrue(success)
        self.assertIn("Observed at", message)
        self.assertIn("reaches 85% in ~16d", message)

    def test_scheduled_observe_action_reports_no_trend(self):
        observations = [
            Observation(
                timestamp=(datetime(2026, 9, 16, 12, 0, tzinfo=UTC) - timedelta(days=9 - index)).isoformat(),
                snapshot={"cpu": {"load_percent": 10.0}, "memory": {"used_percent": 50.0}, "disk": {"used_percent": 60.0}},
            )
            for index in range(10)
        ]
        with contextlib.ExitStack() as stack:
            for patcher in self._observe_patches(observations):
                stack.enter_context(patcher)
            success, message = _run_action("observe")
        self.assertTrue(success)
        self.assertIn("no credible capacity trend yet", message)

    def test_corrupt_schedules_file_raises_clear_error(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "schedules.json"
            path.write_text("{not valid json", encoding="utf-8")
            with self.assertRaises(ScheduleStoreError):
                ScheduleStore(path).load()

    def test_malformed_job_entry_is_skipped(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "schedules.json"
            path.write_text(
                json.dumps(
                    {
                        "version": 1,
                        "jobs": [
                            {"name": "broken"},
                            {"name": "ok", "action": "doctor", "interval_seconds": 60},
                        ],
                    }
                ),
                encoding="utf-8",
            )
            jobs = ScheduleStore(path).load()
            self.assertEqual([job.name for job in jobs], ["ok"])

    def test_save_is_atomic_and_leaves_no_temporary_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "schedules.json"
            store = ScheduleStore(path)
            store.add(ScheduledJob("doctor", "doctor", 60))
            self.assertFalse(path.with_name(path.name + ".tmp").exists())
            self.assertEqual([job.name for job in store.load()], ["doctor"])

    def test_one_failing_job_does_not_block_others(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            store = ScheduleStore(root / "schedules.json")
            audit_path = root / "audit.jsonl"
            store.add(ScheduledJob("packages", "packages", 60))
            store.add(ScheduledJob("doctor", "doctor", 60))

            def runner(action):
                if action == "packages":
                    raise RuntimeError("boom")
                return True, "System health: healthy"

            scheduler = Scheduler(
                store=store,
                action_runner=runner,
                notifier=lambda title, message: True,
                audit_path=audit_path,
            )
            results = scheduler.run_due(datetime(2026, 9, 16, 12, 0, tzinfo=UTC))

            self.assertEqual(len(results), 2)
            statuses = {job.name: success for job, success, _ in results}
            self.assertEqual(statuses, {"packages": False, "doctor": True})
            messages = {job.name: message for job, _, message in results}
            self.assertIn("action runner failed", messages["packages"])
            entries = read_entries(audit_path)
            self.assertEqual(len(entries), 2)
            self.assertTrue(any(not entry.success for entry in entries))

    def test_scheduler_runs_due_job_notifies_and_audits(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            store = ScheduleStore(root / "schedules.json")
            audit_path = root / "scheduler-audit.jsonl"
            store.add(ScheduledJob("doctor", "doctor", 60, notify=True))
            calls = []
            notices = []

            scheduler = Scheduler(
                store=store,
                action_runner=lambda action: (calls.append(action) or (True, "Doctor check completed")),
                notifier=lambda title, message: notices.append((title, message)) or True,
                audit_path=audit_path,
            )
            now = datetime(2026, 9, 16, 12, 0, tzinfo=UTC)
            results = scheduler.run_due(now)

            self.assertEqual(calls, ["doctor"])
            self.assertEqual(len(results), 1)
            self.assertEqual(notices, [("NEXUS: doctor", "Doctor check completed")])
            self.assertFalse(store.load()[0].due(now))
            entries = read_entries(audit_path)
            self.assertEqual(len(entries), 1)
            self.assertEqual(entries[0].job, "doctor")
            self.assertTrue(entries[0].success)


if __name__ == "__main__":
    unittest.main()

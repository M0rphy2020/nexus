from __future__ import annotations

import unittest
from unittest.mock import patch

from nexus.gui.text import doctor_text, history_text, packages_text, scheduler_text, services_text
from nexus.scheduler.audit import SchedulerAuditEntry
from nexus.scheduler.models import ScheduledJob
from nexus.services.systemd import ServiceSnapshot


class GuiTextBuilderTests(unittest.TestCase):
    """Headless tests for the GUI presentation logic; no Qt or display required."""

    def test_services_text_marks_failed_units(self):
        services = [
            ServiceSnapshot("ok.service", "loaded", "active", "running", "Ok", "enabled"),
            ServiceSnapshot("bad.service", "loaded", "failed", "failed", "Bad", "disabled"),
        ]
        with patch("nexus.gui.text.inspect_services", return_value=services):
            rendered = services_text()
        self.assertIn("2 services discovered", rendered)
        self.assertIn("FAILED    bad.service", rendered)
        self.assertIn("ACTIVE    ok.service", rendered)

    def test_packages_text_lists_updates(self):
        from nexus.packages.pacman import PackageUpdate

        updates = [PackageUpdate("linux", "6.1-1", "6.1-2", "core")]
        with patch("nexus.gui.text.inspect_updates", return_value=updates):
            rendered = packages_text()
        self.assertIn("1 package update(s) available", rendered)
        self.assertIn("linux  6.1-1 -> 6.1-2", rendered)

    def test_doctor_text_reports_status(self):
        from nexus.core.models import CpuSnapshot, DiskSnapshot, MemorySnapshot, NetworkInterface, SystemSnapshot

        snapshot = SystemSnapshot(
            hostname="h",
            platform="Linux",
            kernel="k",
            python_version="3.12",
            cpu=CpuSnapshot(10.0, 8),
            memory=MemorySnapshot(100, 60, 40.0),
            disk=DiskSnapshot("/", 100, 50, 50.0),
            network=(NetworkInterface("lo", 0, 0),),
        )
        with patch("nexus.gui.text.collect_snapshot", return_value=snapshot):
            rendered = doctor_text()
        self.assertIn("Overall status: HEALTHY", rendered)
        self.assertIn("[OK  ] platform:", rendered)

    def test_scheduler_text_lists_jobs(self):
        jobs = [ScheduledJob("doctor", "doctor", 60)]
        with patch("nexus.gui.text.ScheduleStore.load", return_value=jobs):
            rendered = scheduler_text()
        self.assertIn("1 scheduled job(s)", rendered)
        self.assertIn("doctor  |  doctor  |  every 60s", rendered)

    def test_history_text_renders_audit_entries(self):
        entries = [
            SchedulerAuditEntry(timestamp="2026-09-16T12:00:00+00:00", job="doctor", action="doctor", success=True, message="ok"),
        ]
        with patch("nexus.gui.text.read_entries", return_value=entries):
            rendered = history_text()
        self.assertIn("[OK]", rendered)
        self.assertIn("doctor  |  doctor  |  ok", rendered)


if __name__ == "__main__":
    unittest.main()

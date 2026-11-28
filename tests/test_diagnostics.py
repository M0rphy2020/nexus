import unittest
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from nexus.core.models import CpuSnapshot, DiskSnapshot, MemorySnapshot, NetworkInterface, SystemSnapshot
from nexus.diagnostics.engine import DiagnosticFinding, collect_diagnostics, diagnose_system, requires_process_evidence
from nexus.observability.history import Observation
from nexus.services.systemd import ServiceSnapshot, SystemdError


class DiagnosticEngineTests(unittest.TestCase):
    def make_snapshot(self, memory=42.0, disk=55.0, network=True):
        return SystemSnapshot(
            hostname="test-host",
            platform="Linux",
            kernel="test-kernel",
            python_version="3.13.0",
            cpu=CpuSnapshot(load_percent=10.0, logical_cores=8),
            memory=MemorySnapshot(total_bytes=100, available_bytes=58, used_percent=memory),
            disk=DiskSnapshot(path="/", total_bytes=100, free_bytes=45, used_percent=disk),
            network=[NetworkInterface(name="eth0", rx_bytes=10, tx_bytes=20)] if network else [],
        )

    def test_healthy_snapshot_has_no_findings_without_optional_evidence(self):
        findings = diagnose_system(self.make_snapshot())
        self.assertEqual(findings, [])

    def test_resource_findings_are_structured(self):
        findings = diagnose_system(self.make_snapshot(memory=92.0, disk=88.0))
        self.assertEqual([finding.id for finding in findings], ["disk-pressure", "memory-pressure"])
        self.assertTrue(all(finding.severity == "warning" for finding in findings))

    def test_failed_service_is_reported(self):
        service = ServiceSnapshot(
            unit="example.service",
            load_state="loaded",
            active_state="failed",
            sub_state="failed",
            description="Example service",
            enabled_state="enabled",
        )
        findings = diagnose_system(self.make_snapshot(), services=[service])
        self.assertEqual(findings[0].id, "failed-service:example.service")
        self.assertIn("example.service", findings[0].evidence)

    def test_package_updates_are_informational_but_confirmation_gated(self):
        findings = diagnose_system(self.make_snapshot(), update_count=12)
        self.assertEqual(findings[0].id, "package-updates-available")
        self.assertEqual(findings[0].severity, "info")
        self.assertTrue(findings[0].requires_confirmation)

    def make_observations(self, memory=50.0, disk=50.0, cpu=20.0, count=3):
        return [
            Observation(
                timestamp="2026-09-16T12:00:00+00:00",
                snapshot={
                    "cpu": {"load_percent": cpu},
                    "memory": {"used_percent": memory},
                    "disk": {"used_percent": disk},
                },
            )
            for _ in range(count)
        ]

    def test_persistent_memory_trend_becomes_a_finding(self):
        findings = diagnose_system(self.make_snapshot(memory=42.0), observations=self.make_observations(memory=93.0))
        self.assertEqual([finding.id for finding in findings], ["memory-pressure-trend"])
        self.assertEqual(findings[0].severity, "warning")
        self.assertEqual(findings[0].category, "resource")
        self.assertFalse(findings[0].requires_confirmation)

    def test_short_history_adds_no_trend_findings(self):
        findings = diagnose_system(self.make_snapshot(), observations=self.make_observations(memory=95.0, count=2))
        self.assertEqual(findings, [])

    def test_isolated_spike_is_not_a_trend_finding(self):
        observations = [
            self.make_observations(memory=50.0)[0],
            self.make_observations(memory=96.0)[0],
            self.make_observations(memory=55.0)[0],
        ]
        self.assertEqual(diagnose_system(self.make_snapshot(), observations=observations), [])

    def test_collect_diagnostics_includes_trend_findings(self):
        with patch("nexus.diagnostics.engine.inspect_services", side_effect=SystemdError("unavailable")):
            findings, errors = collect_diagnostics(self.make_snapshot(), self.make_observations(disk=90.0))
        self.assertEqual([finding.id for finding in findings], ["disk-pressure-trend"])
        self.assertEqual(len(errors), 1)
        self.assertIn("service inspection unavailable", errors[0])

    def test_process_evidence_is_requested_for_memory_and_cpu_findings(self):
        memory = DiagnosticFinding("memory-pressure", "resource", "warning", "t", "e", "r")
        memory_trend = DiagnosticFinding("memory-pressure-trend", "resource", "warning", "t", "e", "r")
        cpu_trend = DiagnosticFinding("cpu-load-trend", "resource", "info", "t", "e", "r")
        packages = DiagnosticFinding("package-updates-available", "packages", "info", "t", "e", "r")
        self.assertTrue(requires_process_evidence([memory]))
        self.assertTrue(requires_process_evidence([memory_trend]))
        self.assertTrue(requires_process_evidence([cpu_trend]))
        self.assertFalse(requires_process_evidence([packages]))
        self.assertFalse(requires_process_evidence([]))

    def _forecast_observation(self, days_ago: float, disk: float) -> Observation:
        return Observation(
            timestamp=(datetime(2026, 11, 28, 12, 0, tzinfo=UTC) - timedelta(days=days_ago)).isoformat(),
            snapshot={
                "cpu": {"load_percent": 10.0},
                "memory": {"used_percent": 50.0},
                "disk": {"used_percent": disk},
            },
        )

    def test_disk_forecast_becomes_a_finding(self):
        observations = [
            self._forecast_observation(days_ago=9 - index, disk=60.0 + 1.0 * index)
            for index in range(10)
        ]
        findings = diagnose_system(self.make_snapshot(), observations=observations)
        forecast = next(finding for finding in findings if finding.id == "disk-capacity-forecast")
        self.assertEqual(forecast.severity, "warning")
        self.assertEqual(forecast.category, "storage")
        self.assertIn("16 day", forecast.evidence)
        self.assertFalse(forecast.requires_confirmation)

    def test_flat_history_produces_no_forecast_finding(self):
        observations = [self._forecast_observation(days_ago=9 - index, disk=60.0) for index in range(10)]
        findings = diagnose_system(self.make_snapshot(), observations=observations)
        self.assertFalse(any(finding.id == "disk-capacity-forecast" for finding in findings))


if __name__ == "__main__":
    unittest.main()

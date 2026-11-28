import contextlib
import io
import json
import os
import unittest
from unittest.mock import patch

from nexus import __version__
from nexus.cli import (
    _inspect_packages,
    _print_automation,
    _print_diagnose,
    _print_doctor,
    _print_history,
    _print_incident,
    _print_service_action,
    _print_services,
    _print_status,
    _print_top,
    build_parser,
    main,
)
from nexus.core.models import CpuSnapshot, DiskSnapshot, MemorySnapshot, NetworkInterface, SystemSnapshot
from nexus.diagnostics.engine import DiagnosticFinding
from nexus.diagnostics.incidents import Incident
from nexus.diagnostics.remediation import RemediationStep
from nexus.observability.history import Observation
from nexus.packages.pacman import PackageManagerError, PackageUpdate
from nexus.platform import PackageBackend
from nexus.sensors.processes import ProcessInspectionError, ProcessSample
from nexus.sensors.system import SensorError
from nexus.services.systemd import ServiceSnapshot, SystemdError

PACMAN_BACKEND = PackageBackend("pacman", "pacman", ("pacman", "-Qu"), ("pacman", "-Syu"))


class StatusCliTests(unittest.TestCase):
    def _snapshot(self):
        return SystemSnapshot(
            hostname="nexus-host",
            platform="Linux",
            kernel="6.17.1-cachyos",
            python_version="3.13.7",
            cpu=CpuSnapshot(load_percent=12.5, logical_cores=16),
            memory=MemorySnapshot(total_bytes=160000, available_bytes=90000, used_percent=43.75),
            disk=DiskSnapshot(path="/", total_bytes=1000000, free_bytes=400000, used_percent=60.0),
            network=(NetworkInterface(name="enp0s3", rx_bytes=1234, tx_bytes=5678),),
        )

    def test_status_json_output_is_machine_readable(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            _print_status(self._snapshot(), json_output=True)

        payload = json.loads(output.getvalue())
        self.assertEqual(payload["platform"], "Linux")
        self.assertEqual(payload["kernel"], "6.17.1-cachyos")
        self.assertEqual(payload["hostname"], "nexus-host")
        self.assertEqual(payload["cpu"]["logical_cores"], 16)
        self.assertEqual(payload["memory"]["used_percent"], 43.75)
        self.assertEqual(payload["disk"]["path"], "/")
        self.assertEqual(payload["network"][0]["name"], "enp0s3")
        self.assertTrue(payload["read_only"])

    def test_status_parser_accepts_json_flag(self):
        args = build_parser().parse_args(["status", "--json"])
        self.assertEqual(args.command, "status")
        self.assertTrue(args.json)


class DoctorCliTests(unittest.TestCase):
    def _snapshot(self, memory=43.75, disk=60.0, network=True, cpu=12.5):
        return SystemSnapshot(
            hostname="nexus-host",
            platform="Linux",
            kernel="6.17.1-cachyos",
            python_version="3.13.7",
            cpu=CpuSnapshot(load_percent=cpu, logical_cores=16),
            memory=MemorySnapshot(total_bytes=160000, available_bytes=90000, used_percent=memory),
            disk=DiskSnapshot(path="/", total_bytes=1000000, free_bytes=400000, used_percent=disk),
            network=(NetworkInterface(name="enp0s3", rx_bytes=1234, tx_bytes=5678),) if network else (),
        )

    def test_doctor_json_output_is_machine_readable(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = _print_doctor(self._snapshot(), json_output=True)

        payload = json.loads(output.getvalue())
        self.assertEqual(code, 0)
        self.assertEqual(payload["status"], "healthy")
        self.assertEqual(len(payload["checks"]), 6)
        self.assertTrue(payload["read_only"])
        self.assertEqual(payload["checks"][0]["name"], "platform")
        self.assertEqual(payload["checks"][2]["status"], "ok")

    def test_doctor_json_output_reports_cpu_warning(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = _print_doctor(self._snapshot(cpu=95.0), json_output=True)

        payload = json.loads(output.getvalue())
        self.assertEqual(code, 1)
        cpu_check = next(check for check in payload["checks"] if check["name"] == "cpu")
        self.assertEqual(cpu_check["status"], "warn")

    def test_doctor_json_output_reports_warning(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = _print_doctor(self._snapshot(memory=95.0), json_output=True)

        payload = json.loads(output.getvalue())
        self.assertEqual(code, 1)
        self.assertEqual(payload["status"], "warn")
        memory_check = next(check for check in payload["checks"] if check["name"] == "memory")
        self.assertEqual(memory_check["status"], "warn")

    def test_doctor_parser_accepts_json_flag(self):
        args = build_parser().parse_args(["doctor", "--json"])
        self.assertEqual(args.command, "doctor")
        self.assertTrue(args.json)


class DiagnoseCliTests(unittest.TestCase):
    def _snapshot(self):
        return SystemSnapshot(
            hostname="nexus-host",
            platform="Linux",
            kernel="6.17.1-cachyos",
            python_version="3.13.7",
            cpu=CpuSnapshot(load_percent=12.5, logical_cores=16),
            memory=MemorySnapshot(total_bytes=160000, available_bytes=90000, used_percent=43.75),
            disk=DiskSnapshot(path="/", total_bytes=1000000, free_bytes=400000, used_percent=60.0),
            network=(NetworkInterface(name="enp0s3", rx_bytes=1234, tx_bytes=5678),),
        )

    def _finding(self, severity="warning"):
        return DiagnosticFinding(
            id="memory-pressure",
            category="resource",
            severity=severity,
            title="Memory pressure is persistent",
            evidence="Memory usage exceeded 90% in the latest observations.",
            recommendation="Review memory-heavy processes before taking action.",
            requires_confirmation=False,
        )

    def test_diagnose_parser_accepts_json_flag(self):
        args = build_parser().parse_args(["diagnose", "--json"])
        self.assertEqual(args.command, "diagnose")
        self.assertTrue(args.json)

    def test_diagnose_json_is_read_only_and_structured(self):
        finding = self._finding()
        incident = Incident(
            id="incident:resource:memory-pressure",
            severity="warning",
            category="resource",
            title="Memory pressure is persistent",
            findings=(finding.id,),
            evidence=(finding.evidence,),
            summary="1 related resource finding(s) require review.",
        )
        step = RemediationStep(
            action="Inspect memory-heavy processes",
            reason=finding.evidence,
            risk="low",
            command="ps -eo pid,comm,%mem,%cpu --sort=-%mem | head",
            requires_confirmation=False,
        )
        output = io.StringIO()
        with patch("nexus.cli.collect_diagnostics", return_value=([finding], [])), patch(
            "nexus.cli.build_incidents", return_value=[incident]
        ), patch("nexus.cli.build_remediation_plan", return_value=[step]), patch(
            "nexus.cli.read_observations", return_value=[]
        ), patch("nexus.cli.collect_processes", return_value=[]), contextlib.redirect_stdout(output):
            code = _print_diagnose(self._snapshot(), json_output=True)

        payload = json.loads(output.getvalue())
        self.assertEqual(code, 1)
        self.assertEqual(payload["finding_count"], 1)
        self.assertEqual(payload["incident_count"], 1)
        self.assertEqual(payload["findings"][0]["id"], "memory-pressure")
        self.assertEqual(payload["remediation_steps"][0]["action"], "Inspect memory-heavy processes")
        self.assertEqual(payload["process_evidence"]["by_cpu"], [])
        self.assertTrue(payload["read_only"])

    def test_diagnose_healthy_system_has_zero_exit_code(self):
        output = io.StringIO()
        with patch("nexus.cli.collect_diagnostics", return_value=([], [])), patch(
            "nexus.cli.build_incidents", return_value=[]
        ), patch("nexus.cli.build_remediation_plan", return_value=[]), patch(
            "nexus.cli.read_observations", return_value=[]
        ), contextlib.redirect_stdout(output):
            code = _print_diagnose(self._snapshot(), json_output=False)

        self.assertEqual(code, 0)
        self.assertIn("System signals look normal", output.getvalue())

    def test_diagnose_includes_persisted_trend_findings(self):
        observations = [
            Observation(
                timestamp="2026-09-16T12:00:00+00:00",
                snapshot={
                    "cpu": {"load_percent": 10.0},
                    "memory": {"used_percent": 93.0},
                    "disk": {"used_percent": 40.0},
                },
            )
            for _ in range(3)
        ]
        output = io.StringIO()
        with patch("nexus.cli.read_observations", return_value=observations), patch(
            "nexus.diagnostics.engine.inspect_services", side_effect=SystemdError("systemctl unavailable")
        ), patch("nexus.diagnostics.engine.inspect_updates", return_value=[]), patch(
            "nexus.cli.collect_processes", return_value=[ProcessSample(1234, "firefox", 12.5, 4.2)]
        ), contextlib.redirect_stdout(output):
            code = _print_diagnose(self._snapshot(), json_output=True)

        payload = json.loads(output.getvalue())
        self.assertEqual(code, 1)
        self.assertEqual(payload["observations_analyzed"], 3)
        self.assertEqual(payload["findings"][0]["id"], "memory-pressure-trend")
        self.assertEqual(payload["process_evidence"]["by_cpu"][0]["pid"], 1234)
        self.assertTrue(payload["collection_errors"])


class PackageCliTests(unittest.TestCase):
    def test_packages_json_output_is_machine_readable(self):
        updates = [
            PackageUpdate(
                name="linux",
                current_version="6.17-1",
                available_version="6.17-2",
                repository="core",
            )
        ]
        output = io.StringIO()
        with patch("nexus.cli.detect_package_backend", return_value=PACMAN_BACKEND), patch(
            "nexus.cli.inspect_updates", return_value=updates
        ):
            with contextlib.redirect_stdout(output):
                code, returned = _inspect_packages(json_output=True)

        payload = json.loads(output.getvalue())
        self.assertEqual(code, 0)
        self.assertEqual(returned, updates)
        self.assertEqual(payload["package_manager"], "pacman")
        self.assertEqual(payload["count"], 1)
        self.assertTrue(payload["read_only"])
        self.assertEqual(payload["updates"][0]["repository"], "core")
        self.assertEqual(payload["updates"][0]["name"], "linux")

    def test_packages_json_output_handles_no_updates(self):
        output = io.StringIO()
        with patch("nexus.cli.detect_package_backend", return_value=PACMAN_BACKEND), patch(
            "nexus.cli.inspect_updates", return_value=[]
        ):
            with contextlib.redirect_stdout(output):
                code, returned = _inspect_packages(json_output=True)

        payload = json.loads(output.getvalue())
        self.assertEqual(code, 0)
        self.assertEqual(returned, [])
        self.assertEqual(payload["updates"], [])
        self.assertEqual(payload["count"], 0)
        self.assertTrue(payload["read_only"])

    def test_packages_parser_accepts_json_flag(self):
        args = build_parser().parse_args(["packages", "--json"])
        self.assertEqual(args.command, "packages")
        self.assertTrue(args.json)
        self.assertIsNone(args.package_action)

    def test_packages_json_reports_missing_backend(self):
        output = io.StringIO()
        with patch("nexus.cli.detect_package_backend", return_value=None):
            with contextlib.redirect_stdout(output):
                code, returned = _inspect_packages(json_output=True)

        payload = json.loads(output.getvalue())
        self.assertEqual(code, 1)
        self.assertEqual(returned, [])
        self.assertEqual(payload["package_manager"], "unknown")
        self.assertEqual(payload["count"], 0)
        self.assertTrue(payload["read_only"])
        self.assertIn("no supported native package manager", payload["error"])

    def test_packages_json_reports_backend_error(self):
        output = io.StringIO()
        with patch("nexus.cli.detect_package_backend", return_value=PACMAN_BACKEND), patch(
            "nexus.cli.inspect_updates", side_effect=PackageManagerError("database error")
        ):
            with contextlib.redirect_stdout(output):
                code, returned = _inspect_packages(json_output=True)

        payload = json.loads(output.getvalue())
        self.assertEqual(code, 1)
        self.assertEqual(returned, [])
        self.assertEqual(payload["package_manager"], "pacman")
        self.assertEqual(payload["error"], "database error")


class ServiceCliTests(unittest.TestCase):
    def _service(self, unit="NetworkManager.service", active="active", enabled="enabled"):
        return ServiceSnapshot(
            unit=unit,
            load_state="loaded",
            active_state=active,
            sub_state="running" if active == "active" else active,
            description="Test service",
            enabled_state=enabled,
        )

    def test_services_json_output_is_machine_readable(self):
        services = [
            self._service(),
            self._service("example.service", active="failed", enabled="disabled"),
        ]
        output = io.StringIO()
        with patch("nexus.cli.inspect_services", return_value=services):
            with contextlib.redirect_stdout(output):
                code = _print_services(json_output=True)

        payload = json.loads(output.getvalue())
        self.assertEqual(code, 0)
        expected_manager = "windows" if os.name == "nt" else "systemd"
        self.assertEqual(payload["service_manager"], expected_manager)
        self.assertEqual(payload["count"], 2)
        self.assertTrue(payload["read_only"])
        self.assertEqual(payload["summary"]["running"], 1)
        self.assertEqual(payload["summary"]["failed"], 1)
        self.assertEqual(payload["summary"]["enabled"], 1)
        self.assertEqual(payload["services"][0]["unit"], "NetworkManager.service")

    def test_services_json_output_handles_inspection_failure(self):
        output = io.StringIO()
        with patch("nexus.cli.inspect_services", side_effect=SystemdError("systemctl unavailable")):
            with contextlib.redirect_stdout(output):
                code = _print_services(json_output=True)

        payload = json.loads(output.getvalue())
        self.assertEqual(code, 1)
        expected_manager = "windows" if os.name == "nt" else "systemd"
        self.assertEqual(payload["service_manager"], expected_manager)
        self.assertEqual(payload["services"], [])
        self.assertEqual(payload["count"], 0)
        self.assertTrue(payload["read_only"])
        self.assertEqual(payload["error"], "systemctl unavailable")

    def test_services_parser_accepts_json_flag(self):
        args = build_parser().parse_args(["services", "--json"])
        self.assertEqual(args.command, "services")
        self.assertTrue(args.json)


class TopCliTests(unittest.TestCase):
    def _samples(self):
        # collect_processes() returns CPU-descending order; keep the fixture sorted the same way.
        return [
            ProcessSample(1234, "firefox", 12.5, 4.2),
            ProcessSample(7, "zoom", 5.0, 30.0),
            ProcessSample(1, "systemd", 0.0, 0.1),
        ]

    def test_top_json_lists_cpu_and_memory_views(self):
        output = io.StringIO()
        with patch("nexus.cli.collect_processes", return_value=self._samples()), contextlib.redirect_stdout(output):
            code = _print_top(2, json_output=True)

        payload = json.loads(output.getvalue())
        self.assertEqual(code, 0)
        self.assertEqual(payload["count"], 3)
        self.assertEqual([item["command"] for item in payload["by_cpu"]], ["firefox", "zoom"])
        self.assertEqual([item["command"] for item in payload["by_memory"]], ["zoom", "firefox"])
        self.assertTrue(payload["read_only"])

    def test_top_text_renders_process_tables(self):
        output = io.StringIO()
        with patch("nexus.cli.collect_processes", return_value=self._samples()), contextlib.redirect_stdout(output):
            code = _print_top(2, json_output=False)

        self.assertEqual(code, 0)
        self.assertIn("firefox", output.getvalue())
        self.assertIn("Top 2 by memory", output.getvalue())

    def test_top_reports_inspection_failure(self):
        output = io.StringIO()
        with patch(
            "nexus.cli.collect_processes", side_effect=ProcessInspectionError("unable to run ps: missing")
        ), contextlib.redirect_stdout(output):
            code = _print_top(10, json_output=True)

        payload = json.loads(output.getvalue())
        self.assertEqual(code, 1)
        self.assertEqual(payload["count"], 0)
        self.assertIn("missing", payload["error"])

    def test_top_parser_accepts_flags(self):
        args = build_parser().parse_args(["top", "--json", "--limit", "5"])
        self.assertEqual(args.command, "top")
        self.assertTrue(args.json)
        self.assertEqual(args.limit, 5)


class HistoryCliTests(unittest.TestCase):
    def _entries(self):
        return [
            {
                "source": "scheduler",
                "timestamp": "2026-09-16T12:00:00+00:00",
                "job": "doctor",
                "action": "doctor",
                "success": True,
                "message": "System health: healthy",
            },
            {
                "source": "service",
                "timestamp": "2026-09-16T12:00:01+00:00",
                "action": "restart",
                "target": "example.service",
                "risk": "medium",
                "result": "success",
                "executed": True,
                "confirmed": True,
                "return_code": 0,
            },
        ]

    def test_history_json_renders_merged_entries(self):
        output = io.StringIO()
        with patch("nexus.cli.collect_history", return_value=self._entries()), contextlib.redirect_stdout(output):
            code = _print_history(20, json_output=True)

        payload = json.loads(output.getvalue())
        self.assertEqual(code, 0)
        self.assertEqual(payload["count"], 2)
        self.assertEqual([entry["source"] for entry in payload["entries"]], ["scheduler", "service"])
        self.assertTrue(payload["read_only"])

    def test_history_text_renders_both_sources(self):
        output = io.StringIO()
        with patch("nexus.cli.collect_history", return_value=self._entries()), contextlib.redirect_stdout(output):
            code = _print_history(20, json_output=False)

        self.assertEqual(code, 0)
        rendered = output.getvalue()
        self.assertIn("[OK] scheduler doctor", rendered)
        self.assertIn("[service] restart | example.service", rendered)

    def test_history_text_reports_missing_entries(self):
        output = io.StringIO()
        with patch("nexus.cli.collect_history", return_value=[]), contextlib.redirect_stdout(output):
            code = _print_history(20, json_output=False)

        self.assertEqual(code, 0)
        self.assertIn("No audit entries found.", output.getvalue())

    def test_history_source_filter_is_forwarded(self):
        with patch("nexus.cli.collect_history", return_value=[]) as history:
            with contextlib.redirect_stdout(io.StringIO()):
                _print_history(5, json_output=False, source="scheduler")
        history.assert_called_once_with(5, "scheduler")

    def test_history_parser_accepts_flags(self):
        args = build_parser().parse_args(["history", "--json", "--source", "scheduler"])
        self.assertEqual(args.command, "history")
        self.assertTrue(args.json)
        self.assertEqual(args.source, "scheduler")


class ServeWatchParserTests(unittest.TestCase):
    def test_watch_parser_accepts_flags(self):
        args = build_parser().parse_args(["watch", "--once", "--interval", "5"])
        self.assertEqual(args.command, "watch")
        self.assertTrue(args.once)
        self.assertEqual(args.interval, 5.0)

    def test_serve_parser_accepts_flags(self):
        args = build_parser().parse_args(["serve", "--port", "9000", "--token", "abc"])
        self.assertEqual(args.command, "serve")
        self.assertEqual(args.host, "127.0.0.1")
        self.assertEqual(args.port, 9000)
        self.assertEqual(args.token, "abc")

    def test_incident_parser_accepts_actions(self):
        args = build_parser().parse_args(["incident", "ack", "incident:storage:disk-capacity-forecast", "--note", "seen"])
        self.assertEqual(args.command, "incident")
        self.assertEqual(args.action, "ack")
        self.assertEqual(args.incident_id, "incident:storage:disk-capacity-forecast")
        self.assertEqual(args.note, "seen")

    def test_incident_requires_id_for_status_changes(self):
        output = io.StringIO()
        with patch("nexus.cli.read_states", return_value={}), contextlib.redirect_stdout(output):
            code = _print_incident("ack", None, "")
        self.assertEqual(code, 2)
        self.assertIn("Incident id is required", output.getvalue())

    def test_incident_updates_lifecycle(self):
        from nexus.diagnostics.lifecycle import IncidentState

        output = io.StringIO()
        with patch(
            "nexus.cli.set_status",
            return_value=IncidentState("incident:x", "acknowledged", "2026-09-16T12:00:00+00:00", "checked"),
        ) as setter, contextlib.redirect_stdout(output):
            code = _print_incident("ack", "incident:x", "checked")
        self.assertEqual(code, 0)
        setter.assert_called_once_with("incident:x", "acknowledged", note="checked")
        self.assertIn("incident:x is now acknowledged", output.getvalue())

    def test_incident_list_renders_states(self):
        from nexus.diagnostics.lifecycle import IncidentState

        states = {
            "incident:a": IncidentState("incident:a", "acknowledged", "2026-09-16T12:00:00+00:00", "seen"),
            "incident:b": IncidentState("incident:b", "resolved", "2026-09-16T13:00:00+00:00", ""),
        }
        output = io.StringIO()
        with patch("nexus.cli.read_states", return_value=states), contextlib.redirect_stdout(output):
            code = _print_incident("list", None, "")
        self.assertEqual(code, 0)
        self.assertIn("ACKNOWLEDGED", output.getvalue())
        self.assertIn("incident:b", output.getvalue())

    def test_service_action_reports_missing_backend_cleanly(self):
        output = io.StringIO()
        with patch(
            "nexus.cli.plan_service_action",
            side_effect=RuntimeError("no supported Linux service manager was detected"),
        ), contextlib.redirect_stdout(output):
            code = _print_service_action("example.service", "restart", True, False)
        self.assertEqual(code, 1)
        self.assertIn("Service action planning failed", output.getvalue())


class VersionCliTests(unittest.TestCase):
    def test_version_flag_reports_package_version(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            with self.assertRaises(SystemExit) as context:
                build_parser().parse_args(["--version"])

        self.assertEqual(context.exception.code, 0)
        self.assertIn(__version__, output.getvalue())


class AutomationCliTests(unittest.TestCase):
    def _snapshot(self, disk=60.0):
        return SystemSnapshot(
            hostname="nexus-host",
            platform="Linux",
            kernel="6.17.1-cachyos",
            python_version="3.13.7",
            cpu=CpuSnapshot(load_percent=12.5, logical_cores=16),
            memory=MemorySnapshot(total_bytes=160000, available_bytes=90000, used_percent=43.75),
            disk=DiskSnapshot(path="/", total_bytes=1000000, free_bytes=400000, used_percent=disk),
            network=(NetworkInterface(name="enp0s3", rx_bytes=1234, tx_bytes=5678),),
        )

    def test_automation_json_lists_rules_and_proposals(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            _print_automation(self._snapshot(disk=90.0), json_output=True)

        payload = json.loads(output.getvalue())
        self.assertTrue(payload["read_only"])
        triggered = {item["rule"]: item["triggered"] for item in payload["rules"]}
        self.assertTrue(triggered["disk-pressure"])
        self.assertEqual(len(payload["proposals"]), 1)
        self.assertEqual(payload["proposals"][0]["action_id"], "cleanup-analysis")
        self.assertTrue(payload["proposals"][0]["requires_confirmation"])

    def test_automation_json_is_quiet_for_healthy_snapshot(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            _print_automation(self._snapshot(), json_output=True)

        payload = json.loads(output.getvalue())
        self.assertTrue(all(not item["triggered"] for item in payload["rules"]))
        self.assertEqual(payload["proposals"], [])

    def test_automation_parser_accepts_json_flag(self):
        args = build_parser().parse_args(["automate", "--json"])
        self.assertEqual(args.command, "automate")
        self.assertTrue(args.json)


class PlatformGuardCliTests(unittest.TestCase):
    def test_missing_linux_telemetry_fails_with_clean_message(self):
        output = io.StringIO()
        with patch("sys.argv", ["nexus", "status"]), patch(
            "nexus.cli.collect_snapshot", side_effect=SensorError("Linux telemetry is unavailable")
        ), contextlib.redirect_stdout(output):
            code = main()

        self.assertEqual(code, 2)
        self.assertIn("nexus: Linux telemetry is unavailable", output.getvalue())


if __name__ == "__main__":
    unittest.main()

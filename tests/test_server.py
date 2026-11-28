from __future__ import annotations

import contextlib
import http.client
import json
import threading
import unittest
from contextlib import ExitStack
from unittest.mock import Mock, patch

from nexus import __version__
from nexus.core.models import CpuSnapshot, DiskSnapshot, MemorySnapshot, NetworkInterface, SystemSnapshot
from nexus.diagnostics.engine import DiagnosticFinding
from nexus.observability.forecast import MetricForecast
from nexus.sensors.processes import ProcessSample
from nexus.sensors.system import SensorError
from nexus.server.app import build_server
from nexus.services.systemd import SystemdError


def _snapshot() -> SystemSnapshot:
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


class ServerApiTests(unittest.TestCase):
    @contextlib.contextmanager
    def _server(self, *, interval: float = 30.0, token: str | None = None):
        server = build_server("127.0.0.1", 0, interval=interval, token=token)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=10)

    def _patched_collectors(self):
        return [
            patch("nexus.server.state.collect_snapshot", return_value=_snapshot()),
            patch("nexus.server.state.inspect_services", side_effect=SystemdError("systemctl unavailable")),
            patch("nexus.server.state.inspect_updates", return_value=[]),
            patch("nexus.server.state.detect_package_backend", return_value=None),
            patch("nexus.server.state.collect_processes", return_value=[ProcessSample(1234, "firefox", 12.5, 4.2)]),
            patch("nexus.server.state.read_observations", return_value=[]),
            patch("nexus.server.state.collect_diagnostics", return_value=([], [])),
            patch("nexus.server.state.build_forecasts", return_value=[]),
        ]

    def _get(self, connection, path):
        connection.request("GET", path)
        response = connection.getresponse()
        return response, json.loads(response.read())

    def test_health_endpoint_reports_version(self):
        with self._server() as connection:
            response, payload = self._get(connection, "/api/health")
        self.assertEqual(response.status, 200)
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["version"], __version__)
        self.assertTrue(payload["read_only"])

    def test_root_serves_embedded_dashboard(self):
        with self._server() as connection:
            connection.request("GET", "/")
            response = connection.getresponse()
            body = response.read().decode("utf-8")
        self.assertEqual(response.status, 200)
        self.assertIn("NEXUS", body)
        self.assertIn("text/html", response.headers["Content-Type"])

    def test_status_endpoint_returns_snapshot(self):
        stack = ExitStack()
        for patcher in self._patched_collectors():
            stack.enter_context(patcher)
        try:
            with self._server() as connection:
                response, payload = self._get(connection, "/api/status")
        finally:
            stack.close()
        self.assertEqual(response.status, 200)
        self.assertEqual(payload["hostname"], "nexus-host")
        self.assertEqual(payload["cpu"]["load_percent"], 12.5)
        self.assertTrue(payload["read_only"])

    def test_diagnose_endpoint_includes_findings_and_evidence(self):
        finding = DiagnosticFinding(
            id="memory-pressure",
            category="resource",
            severity="warning",
            title="Memory pressure is elevated",
            evidence="Memory usage 95.0%",
            recommendation="Inspect memory-heavy processes.",
        )
        stack = ExitStack()
        for patcher in self._patched_collectors():
            stack.enter_context(patcher)
        stack.enter_context(patch("nexus.server.state.collect_diagnostics", return_value=([finding], [])))
        try:
            with self._server() as connection:
                response, payload = self._get(connection, "/api/diagnose")
        finally:
            stack.close()
        self.assertEqual(response.status, 200)
        self.assertEqual(payload["finding_count"], 1)
        self.assertEqual(payload["findings"][0]["id"], "memory-pressure")
        self.assertEqual(payload["process_evidence"]["by_cpu"][0]["pid"], 1234)
        self.assertTrue(payload["read_only"])

    def test_services_endpoint_reports_inspection_error(self):
        stack = ExitStack()
        for patcher in self._patched_collectors():
            stack.enter_context(patcher)
        try:
            with self._server() as connection:
                response, payload = self._get(connection, "/api/services")
        finally:
            stack.close()
        self.assertEqual(response.status, 200)
        self.assertEqual(payload["count"], 0)
        self.assertIn("systemctl unavailable", payload["error"])
        self.assertTrue(payload["read_only"])

    def test_top_endpoint_applies_limit(self):
        stack = ExitStack()
        for patcher in self._patched_collectors():
            stack.enter_context(patcher)
        try:
            with self._server() as connection:
                response, payload = self._get(connection, "/api/top?limit=1")
        finally:
            stack.close()
        self.assertEqual(response.status, 200)
        self.assertEqual(len(payload["by_cpu"]), 1)
        self.assertEqual(len(payload["by_memory"]), 1)
        self.assertEqual(payload["by_cpu"][0]["command"], "firefox")

    def test_history_endpoint_serves_merged_entries(self):
        entries = [
            {
                "source": "scheduler",
                "timestamp": "2026-09-16T12:00:00+00:00",
                "job": "doctor",
                "action": "doctor",
                "success": True,
                "message": "System health: healthy",
            }
        ]
        with patch("nexus.server.app.collect_history", return_value=entries) as history:
            with self._server() as connection:
                response, payload = self._get(connection, "/api/history?limit=5")
        self.assertEqual(response.status, 200)
        self.assertEqual(payload["count"], 1)
        self.assertEqual(payload["entries"][0]["source"], "scheduler")
        history.assert_called_once_with(5, "all")

    def test_sensor_failure_maps_to_service_unavailable(self):
        with patch("nexus.server.state.collect_snapshot", side_effect=SensorError("no /proc")):
            with self._server() as connection:
                response, payload = self._get(connection, "/api/status")
        self.assertEqual(response.status, 503)
        self.assertIn("no /proc", payload["error"])

    def test_observations_endpoint_includes_forecasts(self):
        forecast = MetricForecast(
            metric="disk_used_percent",
            threshold=85.0,
            days_remaining=12,
            slope_per_day=0.5,
            r_squared=0.93,
            samples=9,
        )
        stack = ExitStack()
        for patcher in self._patched_collectors():
            stack.enter_context(patcher)
        stack.enter_context(patch("nexus.server.state.build_forecasts", return_value=[forecast]))
        try:
            with self._server() as connection:
                response, payload = self._get(connection, "/api/observations?limit=5")
        finally:
            stack.close()
        self.assertEqual(response.status, 200)
        self.assertEqual(payload["count"], 0)
        self.assertEqual(payload["forecasts"][0]["days_remaining"], 12)
        self.assertEqual(payload["forecasts"][0]["r_squared"], 0.93)

    def test_collector_runs_once_per_ttl_window(self):
        collector = Mock(return_value=_snapshot())
        with patch("nexus.server.state.collect_snapshot", collector):
            with self._server(interval=30.0) as connection:
                for _ in range(3):
                    response, _ = self._get(connection, "/api/status")
                    self.assertEqual(response.status, 200)
        self.assertEqual(collector.call_count, 1)

    def test_mutations_are_rejected(self):
        with self._server() as connection:
            for method in ("POST", "PUT", "DELETE", "PATCH"):
                connection.request(method, "/api/status")
                response = connection.getresponse()
                payload = json.loads(response.read())
                self.assertEqual(response.status, 405)
                self.assertIn("read-only", payload["error"])

    def test_unknown_endpoint_returns_json_404(self):
        with self._server() as connection:
            response, payload = self._get(connection, "/api/does-not-exist")
        self.assertEqual(response.status, 404)
        self.assertIn("unknown endpoint", payload["error"])

    def test_token_is_enforced_for_every_request(self):
        with self._server(token="s3cret") as connection:
            response, _ = self._get(connection, "/api/health")
            self.assertEqual(response.status, 401)
            response, _ = self._get(connection, "/api/health?token=s3cret")
            self.assertEqual(response.status, 200)
            connection.request("GET", "/api/health", headers={"Authorization": "Bearer s3cret"})
            response = connection.getresponse()
            response.read()
            self.assertEqual(response.status, 200)


if __name__ == "__main__":
    unittest.main()

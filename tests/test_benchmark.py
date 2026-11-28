"""Performance regression tests for the NEXUS web console.

Asserts that every endpoint responds within a budget so a future
optimization or regression is caught immediately.
"""

from __future__ import annotations

import contextlib
import http.client
import threading
import time
import unittest
from unittest.mock import patch

from nexus.server.app import build_server


class _FakeSnapshot:
    def to_dict(self):
        return {
            "cpu": {"load_percent": 42.5, "logical_cores": 8},
            "memory": {"used_percent": 60.0, "total_bytes": 1000, "available_bytes": 400},
            "disk": {"used_percent": 70.0, "total_bytes": 2000, "free_bytes": 600},
            "network": [{"name": "eth0"}],
        }


class PerformanceBenchmarkTests(unittest.TestCase):
    """Benchmarks: every endpoint must respond within its budget."""

    BUDGET_MS = 100  # generous for CI runners

    def _with_server(self, func):
        patches = [
            patch("nexus.server.state.collect_snapshot", return_value=_FakeSnapshot()),
            patch("nexus.server.state.inspect_services", side_effect=RuntimeError("skip")),
            patch("nexus.server.state.inspect_updates", return_value=[]),
            patch("nexus.server.state.detect_package_backend", return_value=None),
            patch("nexus.server.state.read_observations", return_value=[]),
            patch("nexus.server.state.collect_diagnostics", return_value=([], [])),
            patch("nexus.server.state.collect_processes", return_value=[]),
            patch("nexus.server.state.build_forecasts", return_value=[]),
        ]
        with contextlib.ExitStack() as stack:
            for p in patches:
                stack.enter_context(p)
            server = build_server("127.0.0.1", 0, interval=30)
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                func(port)
            finally:
                server.shutdown()
                server.server_close()

    def _measure(self, port: int, path: str) -> tuple[float, int]:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        start = time.monotonic()
        conn.request("GET", path)
        response = conn.getresponse()
        response.read()
        elapsed_ms = (time.monotonic() - start) * 1000
        conn.close()
        return elapsed_ms, response.status

    def test_health_endpoint_responds_fast(self):
        def check(port: int) -> None:
            elapsed, status = self._measure(port, "/api/health")
            self.assertEqual(status, 200)
            self.assertLess(elapsed, self.BUDGET_MS, f"/api/health took {elapsed:.0f}ms")

        self._with_server(check)

    def test_status_endpoint_responds_fast(self):
        def check(port: int) -> None:
            elapsed, status = self._measure(port, "/api/status")
            self.assertEqual(status, 200)
            self.assertLess(elapsed, self.BUDGET_MS, f"/api/status took {elapsed:.0f}ms")

        self._with_server(check)

    def test_metrics_endpoint_responds_fast(self):
        def check(port: int) -> None:
            elapsed, status = self._measure(port, "/metrics")
            self.assertEqual(status, 200)
            self.assertLess(elapsed, self.BUDGET_MS, f"/metrics took {elapsed:.0f}ms")

        self._with_server(check)

    def test_dashboard_responds_fast(self):
        def check(port: int) -> None:
            elapsed, status = self._measure(port, "/")
            self.assertEqual(status, 200)
            self.assertLess(elapsed, self.BUDGET_MS, f"/ took {elapsed:.0f}ms")

        self._with_server(check)

    def test_cache_makes_second_call_faster(self):
        """Within the TTL, the second status call must not re-collect."""
        collector_calls: list[int] = []

        def counting_collector():
            collector_calls.append(1)
            return _FakeSnapshot()

        def check(port: int) -> None:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            for _ in range(3):
                conn.request("GET", "/api/status")
                conn.getresponse().read()
            conn.close()

        patches = [
            patch("nexus.server.state.collect_snapshot", side_effect=counting_collector),
            patch("nexus.server.state.inspect_services", side_effect=RuntimeError("skip")),
            patch("nexus.server.state.inspect_updates", return_value=[]),
            patch("nexus.server.state.detect_package_backend", return_value=None),
            patch("nexus.server.state.read_observations", return_value=[]),
            patch("nexus.server.state.collect_diagnostics", return_value=([], [])),
            patch("nexus.server.state.collect_processes", return_value=[]),
            patch("nexus.server.state.build_forecasts", return_value=[]),
        ]
        with contextlib.ExitStack() as stack:
            for p in patches:
                stack.enter_context(p)
            server = build_server("127.0.0.1", 0, interval=30)
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                check(port)
            finally:
                server.shutdown()
                server.server_close()

        # Three requests within the 30s TTL should trigger exactly one collection.
        self.assertEqual(len(collector_calls), 1, f"Expected 1 collector call, got {len(collector_calls)}")


if __name__ == "__main__":
    unittest.main()

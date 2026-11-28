from __future__ import annotations

import http.client
import unittest
from unittest.mock import patch

from nexus.server.app import build_server


def _mock_payloads():
    return {
        "status": {"cpu": {"load_percent": 42.5, "logical_cores": 8}, "memory": {"used_percent": 60.0, "total_bytes": 1000, "available_bytes": 400}, "disk": {"used_percent": 70.0, "total_bytes": 2000, "free_bytes": 600}, "network": [{"name": "eth0"}]},
        "services": {"count": 50, "summary": {"running": 40, "failed": 2}},
        "packages": {"count": 5},
        "diagnose": {"finding_count": 3},
        "observations": {"observations": [{"timestamp": "t", "snapshot": {}}]},
    }


class MetricsEndpointTests(unittest.TestCase):
    def test_prometheus_metrics_renders_gauges(self):
        patches = [
            patch("nexus.server.state.collect_snapshot", return_value=_FakeSnapshot()),
            patch("nexus.server.state.inspect_services", return_value=[]),
            patch("nexus.server.state.inspect_updates", return_value=[]),
            patch("nexus.server.state.detect_package_backend", return_value=None),
            patch("nexus.server.state.read_observations", return_value=[]),
            patch("nexus.server.state.collect_diagnostics", return_value=([], [])),
        ]
        import contextlib
        import threading

        with contextlib.ExitStack() as stack:
            for p in patches:
                stack.enter_context(p)
            server = build_server("127.0.0.1", 0, interval=30)
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                conn.request("GET", "/metrics")
                response = conn.getresponse()
                body = response.read().decode("utf-8")
            finally:
                server.shutdown()
                server.server_close()

        self.assertEqual(response.status, 200)
        self.assertIn("text/plain", response.headers["Content-Type"])
        self.assertIn("# HELP nexus_up", body)
        self.assertIn("nexus_up 1", body)
        self.assertIn("# TYPE nexus_cpu_load_percent gauge", body)
        self.assertIn("nexus_findings_total", body)
        self.assertIn("nexus_observations_stored", body)


class _FakeSnapshot:
    def to_dict(self):
        return _mock_payloads()["status"]


if __name__ == "__main__":
    unittest.main()

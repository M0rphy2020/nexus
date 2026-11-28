from __future__ import annotations

import http.client
import json
import threading
import unittest
from unittest.mock import patch

from nexus.agent.collector import AgentReport, collect_report
from nexus.agent.reporter import Reporter
from nexus.server.app import build_server


def _mock_report(agent_id: str = "agent-1") -> dict:
    return {
        "agent_id": agent_id,
        "hostname": "remote-host",
        "platform": "Linux",
        "kernel": "6.12.0",
        "python_version": "3.13.0",
        "timestamp": "2026-11-28T12:00:00+00:00",
        "snapshot": {
            "cpu": {"load_percent": 42.5, "logical_cores": 8},
            "memory": {"used_percent": 60.0, "total_bytes": 16000, "available_bytes": 6400},
            "disk": {"used_percent": 70.0, "total_bytes": 500000, "free_bytes": 150000},
            "network": [{"name": "eth0", "rx_bytes": 100, "tx_bytes": 200}],
        },
        "labels": {"env": "prod", "rack": "r1"},
    }


class _FakeSnapshot:
    def __init__(self):
        self.hostname = "test-host"
        self.platform = "Linux"
        self.kernel = "test-kernel"
        self.python_version = "3.13.0"

    def to_dict(self):
        return {
            "cpu": {"load_percent": 10.0, "logical_cores": 4},
            "memory": {"used_percent": 50.0, "total_bytes": 8000, "available_bytes": 4000},
            "disk": {"used_percent": 60.0, "total_bytes": 100000, "free_bytes": 40000},
            "network": [{"name": "lo", "rx_bytes": 0, "tx_bytes": 0}],
        }


class AgentCollectorTests(unittest.TestCase):
    def test_collect_report_produces_structured_payload(self) -> None:
        with patch("nexus.agent.collector.collect_snapshot", return_value=_FakeSnapshot()):
            report = collect_report("my-agent", {"env": "test"})
        self.assertEqual(report.agent_id, "my-agent")
        self.assertEqual(report.hostname, "test-host")
        self.assertEqual(report.platform, "Linux")
        self.assertEqual(report.labels, {"env": "test"})
        self.assertIn("cpu", report.snapshot)
        payload = json.loads(report.to_json())
        self.assertEqual(payload["agent_id"], "my-agent")


class AgentReporterTests(unittest.TestCase):
    def test_reporter_sends_to_server(self) -> None:

        reporter = Reporter("http://127.0.0.1:19999", "test-agent")
        with patch("nexus.agent.collector.collect_snapshot", return_value=_FakeSnapshot()):
            report = collect_report("test-agent")
        sent: list[bytes] = []

        def mock_urlopen(request, timeout=None):
            sent.append(request.data)
            class FakeResponse:
                status = 200
            return FakeResponse()

        with patch("urllib.request.urlopen", side_effect=mock_urlopen):
            result = reporter.send(report)
        self.assertTrue(result)
        self.assertEqual(len(sent), 1)
        payload = json.loads(sent[0])
        self.assertEqual(payload["agent_id"], "test-agent")

    def test_invalid_server_url_rejected(self) -> None:
        with self.assertRaises(ValueError):
            Reporter("ftp://bad.example.com", "agent")

    def test_failed_send_returns_false(self) -> None:
        import urllib.error

        reporter = Reporter("http://127.0.0.1:1", "agent")
        report = AgentReport(
            agent_id="agent", hostname="h", platform="p", kernel="k",
            python_version="3.13", timestamp="2026-01-01T00:00:00+00:00", snapshot={},
        )
        with patch("urllib.request.urlopen", side_effect=urllib.error.URLError("refused")):
            result = reporter.send(report)
        self.assertFalse(result)


class AgentServerEndpointTests(unittest.TestCase):
    def test_server_accepts_agent_report(self) -> None:
        server = build_server("127.0.0.1", 0, interval=30)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            body = json.dumps(_mock_report())
            conn.request("POST", "/api/report", body=body, headers={"Content-Type": "application/json"})
            response = conn.getresponse()
            result = json.loads(response.read())
            self.assertEqual(response.status, 200)
            self.assertEqual(result["status"], "accepted")

            conn.request("GET", "/api/agents")
            response = conn.getresponse()
            agents = json.loads(response.read())
            self.assertEqual(response.status, 200)
            self.assertGreater(agents["agents"][0]["report"]["agent_id"], "")
        finally:
            server.shutdown()
            server.server_close()

    def test_server_rejects_invalid_report(self) -> None:
        server = build_server("127.0.0.1", 0, interval=30)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("POST", "/api/report", body="not json", headers={"Content-Type": "application/json"})
            response = conn.getresponse()
            self.assertEqual(response.status, 400)
        finally:
            server.shutdown()
            server.server_close()

    def test_server_rejects_other_post(self) -> None:
        server = build_server("127.0.0.1", 0, interval=30)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("POST", "/api/status", body="{}", headers={"Content-Type": "application/json"})
            response = conn.getresponse()
            self.assertEqual(response.status, 405)
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()

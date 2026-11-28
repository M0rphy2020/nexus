from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from nexus.observability.forecast import MetricForecast
from nexus.server.alerting import load_webhooks, send_forecast_alert


class WebhookAlertingTests(unittest.TestCase):
    def _forecast(self):
        return MetricForecast(
            metric="disk_used_percent",
            threshold=85.0,
            days_remaining=16,
            slope_per_day=1.0,
            r_squared=0.98,
            samples=10,
        )

    def test_alert_payload_is_structured_json(self):
        captured: list[tuple[str, bytes]] = []

        def capture(url, body, headers):
            captured.append((url, body))

        result = send_forecast_alert(
            self._forecast(), "https://hooks.example.com/alert", hostname="test-host", runner=capture
        )
        self.assertTrue(result)
        url, body = captured[0]
        self.assertEqual(url, "https://hooks.example.com/alert")
        payload = json.loads(body)
        self.assertEqual(payload["source"], "nexus")
        self.assertEqual(payload["type"], "capacity_forecast")
        self.assertEqual(payload["metric"], "disk_used_percent")
        self.assertEqual(payload["days_remaining"], 16)
        self.assertEqual(payload["hostname"], "test-host")
        self.assertIn("reaches 85% in about 16 day", payload["message"])

    def test_failed_webhook_returns_false(self):
        def failing(url, body, headers):
            raise OSError("connection refused")

        result = send_forecast_alert(
            self._forecast(), "https://bad.example.com", runner=failing
        )
        self.assertFalse(result)

    def test_load_webhooks_reads_json_config(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "webhooks.json"
            path.write_text(
                json.dumps({"webhooks": ["https://hooks.example.com/a", "https://hooks.example.com/b"]}),
                encoding="utf-8",
            )
            urls = load_webhooks(path)
        self.assertEqual(urls, ["https://hooks.example.com/a", "https://hooks.example.com/b"])

    def test_load_webhooks_missing_file_returns_empty(self):
        self.assertEqual(load_webhooks(Path("Z:/missing.json")), [])

    def test_load_webhooks_filters_non_http(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "webhooks.json"
            path.write_text(
                json.dumps({"webhooks": ["https://good.example.com", "ftp://bad.example.com", "not-a-url"]}),
                encoding="utf-8",
            )
            urls = load_webhooks(path)
        self.assertEqual(urls, ["https://good.example.com"])


if __name__ == "__main__":
    unittest.main()

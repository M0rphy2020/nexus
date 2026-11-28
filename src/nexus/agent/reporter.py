"""Agent reporter: POSTs telemetry reports to the central NEXUS server."""

from __future__ import annotations

import time
import urllib.request

from nexus.agent.collector import AgentReport, collect_report


class Reporter:
    """Sends telemetry reports to a central server over HTTP POST."""

    def __init__(self, server_url: str, agent_id: str, labels: dict[str, str] | None = None) -> None:
        if not server_url.startswith("http"):
            raise ValueError(f"server URL must be http(s), got: {server_url}")
        self.server_url = server_url.rstrip("/")
        self.agent_id = agent_id
        self.labels = labels or {}

    def send(self, report: AgentReport) -> bool:
        """POST one report; returns True on 2xx, False on failure."""
        url = f"{self.server_url}/api/report"
        body = report.to_json().encode("utf-8")
        request = urllib.request.Request(
            url, data=body, headers={"Content-Type": "application/json"}, method="POST"
        )
        try:
            response = urllib.request.urlopen(request, timeout=10)
            return 200 <= response.status < 300
        except (OSError, Exception):
            return False

    def collect_and_send(self) -> bool:
        """Collect telemetry from this host and POST it."""
        report = collect_report(self.agent_id, self.labels)
        return self.send(report)


def run_agent(
    server_url: str,
    agent_id: str,
    *,
    interval: float = 30.0,
    labels: dict[str, str] | None = None,
) -> int:
    """Run the agent loop: collect → report → sleep → repeat."""
    reporter = Reporter(server_url, agent_id, labels)
    delay = max(5.0, float(interval))
    print(f"nexus-agent {agent_id}: reporting to {server_url} every {delay}s")
    print("Press Ctrl+C to stop. The agent never opens a listening port.")
    try:
        while True:
            try:
                if reporter.collect_and_send():
                    print(f"  reported at {time.strftime('%H:%M:%S')}")
                else:
                    print(f"  report failed at {time.strftime('%H:%M:%S')}; will retry")
            except Exception as exc:
                print(f"  collection error: {exc}")
            time.sleep(delay)
    except KeyboardInterrupt:
        print("nexus-agent stopped.")
        return 0

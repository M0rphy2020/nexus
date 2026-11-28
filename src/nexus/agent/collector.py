"""Agent-side telemetry collection: same collectors as the CLI, batched for reporting."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any

from nexus.sensors.system import collect_snapshot


@dataclass(frozen=True)
class AgentReport:
    """A batched telemetry report from one host, ready to POST to the server."""

    agent_id: str
    hostname: str
    platform: str
    kernel: str
    python_version: str
    timestamp: str
    snapshot: dict[str, Any]
    labels: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def to_json(self) -> str:
        import json

        return json.dumps(self.to_dict(), sort_keys=True)


def collect_report(agent_id: str, labels: dict[str, str] | None = None) -> AgentReport:
    """Collect one telemetry report from this host (read-only)."""
    snapshot = collect_snapshot()
    return AgentReport(
        agent_id=agent_id,
        hostname=snapshot.hostname,
        platform=snapshot.platform,
        kernel=snapshot.kernel,
        python_version=snapshot.python_version,
        timestamp=datetime.now(UTC).isoformat(),
        snapshot=snapshot.to_dict(),
        labels=labels or {},
    )

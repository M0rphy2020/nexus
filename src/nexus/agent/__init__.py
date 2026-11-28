"""NEXUS agent: runs on remote hosts and reports telemetry to a central server.

The agent is deliberately minimal — it collects the same read-only telemetry
the CLI uses, batches it, and POSTs a JSON report to the configured central
server. It never opens a listening port and never executes remote commands.
"""

from nexus.agent.collector import AgentReport, collect_report
from nexus.agent.reporter import Reporter, run_agent

__all__ = ["AgentReport", "Reporter", "collect_report", "run_agent"]

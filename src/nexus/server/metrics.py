"""Prometheus text-format metrics exporter for the NEXUS web console.

Emits standard `TYPE`/`HELP` blocks so Prometheus, Grafana, and any
OpenMetrics-compatible scraper can consume NEXUS telemetry without adapters.
"""

from __future__ import annotations


def _snapshot_metrics(snapshot: dict) -> list[str]:
    lines: list[str] = []
    cpu = snapshot.get("cpu", {})
    mem = snapshot.get("memory", {})
    disk = snapshot.get("disk", {})
    lines.append(f"nexus_cpu_load_percent {cpu.get('load_percent', 0)}")
    lines.append(f"nexus_cpu_logical_cores {cpu.get('logical_cores', 0)}")
    lines.append(f"nexus_memory_used_percent {mem.get('used_percent', 0)}")
    lines.append(f"nexus_memory_total_bytes {mem.get('total_bytes', 0)}")
    lines.append(f"nexus_memory_available_bytes {mem.get('available_bytes', 0)}")
    lines.append(f"nexus_disk_used_percent {disk.get('used_percent', 0)}")
    lines.append(f"nexus_disk_total_bytes {disk.get('total_bytes', 0)}")
    lines.append(f"nexus_disk_free_bytes {disk.get('free_bytes', 0)}")
    lines.append(f"nexus_network_interfaces {len(snapshot.get('network', []))}")
    return lines


def _service_metrics(services: dict) -> list[str]:
    lines: list[str] = []
    summary = services.get("summary", {})
    lines.append(f"nexus_services_total {services.get('count', 0)}")
    lines.append(f"nexus_services_running {summary.get('running', 0)}")
    lines.append(f"nexus_services_failed {summary.get('failed', 0)}")
    return lines


def _package_metrics(packages: dict) -> list[str]:
    return [f"nexus_package_updates_available {packages.get('count', 0)}"]


def _observation_metrics(observations: list) -> list[str]:
    return [f"nexus_observations_stored {len(observations)}"]


def _finding_metrics(diagnose: dict) -> list[str]:
    return [f"nexus_findings_total {diagnose.get('finding_count', 0)}"]


def render_metrics(
    status: dict,
    services: dict,
    packages: dict,
    diagnose: dict,
    observations_count: int,
) -> str:
    """Render a complete Prometheus text exposition page."""
    lines: list[str] = []

    lines.append("# HELP nexus_cpu_load_percent Current CPU utilization (0-100).")
    lines.append("# TYPE nexus_cpu_load_percent gauge")
    lines.extend(_snapshot_metrics(status))

    lines.append("# HELP nexus_services_total Total native services discovered.")
    lines.append("# TYPE nexus_services_total gauge")
    lines.extend(_service_metrics(services))

    lines.append("# HELP nexus_package_updates_available Pending package updates.")
    lines.append("# TYPE nexus_package_updates_available gauge")
    lines.extend(_package_metrics(packages))

    lines.append("# HELP nexus_findings_total Active diagnostic findings.")
    lines.append("# TYPE nexus_findings_total gauge")
    lines.extend(_finding_metrics(diagnose))

    lines.append("# HELP nexus_observations_stored Persisted telemetry observations.")
    lines.append("# TYPE nexus_observations_stored gauge")
    lines.append(f"nexus_observations_stored {observations_count}")

    lines.append("# HELP nexus_up Liveness probe.")
    lines.append("# TYPE nexus_up gauge")
    lines.append("nexus_up 1")

    return "\n".join(lines) + "\n"

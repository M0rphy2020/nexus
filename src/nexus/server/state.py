"""Thread-safe, TTL-cached telemetry views for the local NEXUS server."""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Callable
from typing import Any

from nexus.config import load_config
from nexus.diagnostics.engine import collect_diagnostics, requires_process_evidence
from nexus.diagnostics.incidents import build_incidents
from nexus.diagnostics.lifecycle import read_states
from nexus.diagnostics.remediation import build_remediation_plan
from nexus.doctor import checks_to_dict, overall_status, run_checks
from nexus.observability.anomalies import detect_trends
from nexus.observability.forecast import build_forecasts
from nexus.observability.history import read_observations
from nexus.packages.generic import inspect_updates
from nexus.platform import detect_package_backend
from nexus.sensors.processes import collect_processes, top_by_memory
from nexus.sensors.system import collect_snapshot
from nexus.services.backend import ServiceInspectionError
from nexus.services.inspection import inspect_services

MINIMUM_INTERVAL = 1.0


class TelemetryService:
    """Serialize and cache the same read-only collectors the CLI uses.

    Every view is produced inside a lock, so a burst of dashboard refreshes
    translates into at most one collector run per TTL window instead of
    hammering the host with ps/systemctl executions.
    """

    def __init__(self, interval: float = 2.0) -> None:
        self.interval = max(MINIMUM_INTERVAL, float(interval))
        self._lock = threading.Lock()
        self._cache: dict[str, tuple[float, Any]] = {}

    def _view(self, key: str, producer: Callable[[], Any]) -> Any:
        with self._lock:
            now = time.monotonic()
            cached = self._cache.get(key)
            if cached is not None and now - cached[0] < self.interval:
                return cached[1]
            value = producer()
            self._cache[key] = (now, value)
            return value

    def status(self) -> dict:
        payload = self._view("status", collect_snapshot).to_dict()
        payload["read_only"] = True
        return payload

    def doctor(self) -> dict:
        def produce() -> dict:
            snapshot = collect_snapshot()
            checks = run_checks(snapshot)
            return {
                "status": overall_status(checks),
                "checks": checks_to_dict(checks),
                "read_only": True,
            }

        return self._view("doctor", produce)

    def diagnose(self) -> dict:
        def produce() -> dict:
            snapshot = collect_snapshot()
            observations = read_observations()
            findings, errors = collect_diagnostics(snapshot, observations, load_config())
            incident_states = read_states()
            incidents = build_incidents(findings)
            cpu_samples = []
            memory_samples = []
            if requires_process_evidence(findings):
                try:
                    samples = collect_processes()
                except (OSError, RuntimeError) as exc:
                    errors.append(f"process inspection unavailable: {exc}")
                else:
                    cpu_samples = samples[:5]
                    memory_samples = top_by_memory(samples, 5)
            return {
                "finding_count": len(findings),
                "findings": [finding.to_dict() for finding in findings],
                "incident_count": len(incidents),
                "incidents": [
                    {
                        **incident.to_dict(),
                        "lifecycle_status": (
                            incident_states[incident.id].status
                            if incident.id in incident_states
                            else "open"
                        ),
                    }
                    for incident in incidents
                ],
                "remediation_steps": [step.to_dict() for step in build_remediation_plan(findings)],
                "observations_analyzed": len(observations),
                "process_evidence": {
                    "by_cpu": [sample.to_dict() for sample in cpu_samples],
                    "by_memory": [sample.to_dict() for sample in memory_samples],
                },
                "collection_errors": errors,
                "read_only": True,
            }

        return self._view("diagnose", produce)

    def services(self) -> dict:
        def produce() -> dict:
            manager = "windows" if os.name == "nt" else "systemd"
            try:
                services = inspect_services()
            except ServiceInspectionError as exc:
                return {
                    "service_manager": manager,
                    "services": [],
                    "count": 0,
                    "summary": {"running": 0, "failed": 0, "enabled": 0},
                    "failed_units": [],
                    "read_only": True,
                    "error": str(exc),
                }
            failed = [service.unit for service in services if service.active_state == "failed"]
            return {
                "service_manager": manager,
                "services": [
                    {
                        "unit": service.unit,
                        "load_state": service.load_state,
                        "active_state": service.active_state,
                        "sub_state": service.sub_state,
                        "description": service.description,
                        "enabled_state": service.enabled_state,
                    }
                    for service in services
                ],
                "count": len(services),
                "summary": {
                    "running": sum(service.active_state == "active" for service in services),
                    "failed": len(failed),
                    "enabled": sum(
                        service.enabled_state in {"enabled", "enabled-runtime"} for service in services
                    ),
                },
                "failed_units": failed,
                "read_only": True,
            }

        return self._view("services", produce)

    def packages(self) -> dict:
        def produce() -> dict:
            backend = detect_package_backend()
            manager = backend.name if backend else "unknown"
            if backend is None:
                return {
                    "package_manager": manager,
                    "updates": [],
                    "count": 0,
                    "read_only": True,
                    "error": "no supported native package manager was detected",
                }
            try:
                updates = inspect_updates(backend)
            except (OSError, RuntimeError) as exc:
                return {
                    "package_manager": manager,
                    "updates": [],
                    "count": 0,
                    "read_only": True,
                    "error": str(exc),
                }
            return {
                "package_manager": manager,
                "updates": [
                    {
                        "repository": update.repository,
                        "name": update.name,
                        "current_version": update.current_version,
                        "available_version": update.available_version,
                    }
                    for update in updates
                ],
                "count": len(updates),
                "read_only": True,
            }

        return self._view("packages", produce)

    def top(self, limit: int = 10) -> dict:
        def produce() -> dict:
            samples = collect_processes()
            return {
                "count": len(samples),
                "by_cpu": [sample.to_dict() for sample in samples],
                "by_memory": [sample.to_dict() for sample in top_by_memory(samples, len(samples))],
                "read_only": True,
            }

        payload = self._view("top", produce)
        return {
            "count": payload["count"],
            "by_cpu": payload["by_cpu"][:limit],
            "by_memory": payload["by_memory"][:limit],
            "read_only": True,
        }

    def observations(self, limit: int = 120) -> dict:
        def produce() -> dict:
            items = read_observations(limit=500)
            return {
                "observations": [
                    {"timestamp": observation.timestamp, "snapshot": observation.snapshot}
                    for observation in items
                ],
                "trend_findings": [finding.to_dict() for finding in detect_trends(items)],
                "forecasts": [forecast.to_dict() for forecast in build_forecasts(items, load_config())],
                "read_only": True,
            }

        payload = self._view("observations", produce)
        observations = payload["observations"][-limit:]
        return {
            "count": len(observations),
            "observations": observations,
            "trend_findings": payload["trend_findings"],
            "forecasts": payload["forecasts"],
            "read_only": True,
        }

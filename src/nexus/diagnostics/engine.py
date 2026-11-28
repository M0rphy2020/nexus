from dataclasses import asdict, dataclass
from typing import Any

from nexus.config import DEFAULT_CONFIG, NEXUSConfig
from nexus.core.models import SystemSnapshot
from nexus.doctor import run_checks
from nexus.observability.anomalies import detect_trends
from nexus.observability.forecast import build_forecasts, forecast_evidence
from nexus.observability.history import Observation
from nexus.packages.generic import inspect_updates
from nexus.services.backend import ServiceInspectionError
from nexus.services.inspection import inspect_services
from nexus.services.systemd import ServiceSnapshot


@dataclass(frozen=True)
class DiagnosticFinding:
    id: str
    category: str
    severity: str
    title: str
    evidence: str
    recommendation: str
    requires_confirmation: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _doctor_findings(
    snapshot: SystemSnapshot,
    thresholds=None,
) -> list[DiagnosticFinding]:
    findings: list[DiagnosticFinding] = []
    for check in run_checks(snapshot, thresholds=thresholds):
        if check.status != "warn":
            continue
        if check.name == "memory":
            findings.append(DiagnosticFinding("memory-pressure", "resource", "warning", "Memory pressure is elevated", check.detail, "Inspect memory-heavy processes and consider closing unused workloads before system pressure increases."))
        elif check.name == "disk":
            findings.append(DiagnosticFinding("disk-pressure", "storage", "warning", "Root filesystem usage is high", check.detail, "Review large files, caches, and package artifacts before the filesystem becomes constrained."))
        elif check.name == "network":
            findings.append(DiagnosticFinding("no-network-interface", "network", "warning", "No network interfaces were detected", check.detail, "Verify that the expected network adapter and connection manager are available."))
        else:
            findings.append(DiagnosticFinding(f"doctor-{check.name}", "health", "warning", f"Health check requires attention: {check.name}", check.detail, "Review the reported condition before attempting any system change."))
    return findings


def _service_findings(services: list[ServiceSnapshot]) -> list[DiagnosticFinding]:
    return [DiagnosticFinding(f"failed-service:{service.unit}", "service", "warning", f"Service is failed: {service.unit}", f"unit={service.unit}; active={service.active_state}, sub={service.sub_state}; {service.description}".strip(), f"Inspect {service.unit} logs and dependencies before considering a restart or other service action.") for service in services if service.active_state == "failed"]


def _package_findings(update_count: int) -> list[DiagnosticFinding]:
    if update_count == 0:
        return []
    return [DiagnosticFinding("package-updates-available", "packages", "info", "Package updates are available", f"Native package manager reports {update_count} available update(s).", "Review the package update plan before explicitly authorizing any package changes.", True)]


_TREND_CATEGORIES = {
    "memory_used_percent": ("memory-pressure-trend", "resource", "warning", "Memory pressure is persistent"),
    "disk_used_percent": ("disk-pressure-trend", "storage", "warning", "Disk usage is persistently high"),
    "cpu_load_percent": ("cpu-load-trend", "resource", "info", "CPU load remains elevated"),
}

PROCESS_EVIDENCE_FINDINGS = frozenset({"memory-pressure", "memory-pressure-trend", "cpu-load-trend"})


def requires_process_evidence(findings: list[DiagnosticFinding]) -> bool:
    """Whether the finding set warrants live process-table evidence."""
    return any(finding.id in PROCESS_EVIDENCE_FINDINGS for finding in findings)


def _trend_findings(observations: list[Observation], thresholds=None) -> list[DiagnosticFinding]:
    """Convert persisted trend evidence into regular diagnostic findings."""
    findings: list[DiagnosticFinding] = []
    for trend in detect_trends(observations, thresholds=thresholds):
        finding_id, category, severity, title = _TREND_CATEGORIES[trend.metric]
        findings.append(DiagnosticFinding(
            id=finding_id,
            category=category,
            severity=severity,
            title=title,
            evidence=trend.evidence,
            recommendation=trend.recommendation,
        ))
    return findings


def _forecast_findings(observations: list[Observation], config: NEXUSConfig | None = None) -> list[DiagnosticFinding]:
    """Turn a credible capacity forecast into a deterministic diagnostic finding."""
    findings: list[DiagnosticFinding] = []
    for forecast in build_forecasts(observations, config):
        if forecast.metric != "disk_used_percent" or forecast.days_remaining is None:
            continue
        findings.append(DiagnosticFinding(
            id="disk-capacity-forecast",
            category="storage",
            severity="warning",
            title="Disk usage is trending toward exhaustion",
            evidence=forecast_evidence(forecast),
            recommendation=(
                "Investigate what is consuming storage and plan cleanup or expansion "
                "before the predicted threshold crossing."
            ),
        ))
    return findings


def diagnose_system(
    snapshot: SystemSnapshot,
    services: list[ServiceSnapshot] | None = None,
    update_count: int | None = None,
    observations: list[Observation] | None = None,
    config: NEXUSConfig | None = None,
) -> list[DiagnosticFinding]:
    """Build deterministic, non-executing findings from current and historical system state."""
    config = config or DEFAULT_CONFIG
    findings = _doctor_findings(snapshot, thresholds=config.doctor)
    if services is not None:
        findings.extend(_service_findings(services))
    if update_count is not None:
        findings.extend(_package_findings(update_count))
    if observations:
        findings.extend(_trend_findings(observations, thresholds=config.trends))
        findings.extend(_forecast_findings(observations, config))
    severity_order = {"critical": 0, "warning": 1, "info": 2}
    return sorted(findings, key=lambda item: (severity_order.get(item.severity, 99), item.id))


def collect_diagnostics(
    snapshot: SystemSnapshot,
    observations: list[Observation] | None = None,
    config: NEXUSConfig | None = None,
) -> tuple[list[DiagnosticFinding], list[str]]:
    """Collect optional service/package/historical evidence without failing the whole diagnosis."""
    config = config or DEFAULT_CONFIG
    findings: list[DiagnosticFinding] = []
    errors: list[str] = []
    try:
        findings.extend(_service_findings(inspect_services()))
    except ServiceInspectionError as exc:
        errors.append(f"service inspection unavailable: {exc}")
    try:
        findings.extend(_package_findings(len(inspect_updates())))
    except (OSError, RuntimeError) as exc:
        errors.append(f"package inspection unavailable: {exc}")
    if observations:
        findings.extend(_trend_findings(observations, thresholds=config.trends))
        findings.extend(_forecast_findings(observations, config))
    findings = _doctor_findings(snapshot, thresholds=config.doctor) + findings
    severity_order = {"critical": 0, "warning": 1, "info": 2}
    findings.sort(key=lambda item: (severity_order.get(item.severity, 99), item.id))
    return findings, errors

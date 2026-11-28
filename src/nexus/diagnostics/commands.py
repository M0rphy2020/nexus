import argparse
import json

from nexus import __version__
from nexus.config import load_config
from nexus.diagnostics.engine import collect_diagnostics, requires_process_evidence
from nexus.diagnostics.incidents import build_incidents
from nexus.diagnostics.lifecycle import read_states
from nexus.diagnostics.remediation import build_remediation_plan
from nexus.observability.history import read_observations
from nexus.sensors.processes import collect_processes, format_percent, top_by_memory
from nexus.sensors.system import SensorError, collect_snapshot


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="nexus-diagnose",
        description="Analyze current Linux health signals without changing the system",
    )
    parser.add_argument("--version", action="version", version=f"nexus-diagnose {__version__}")
    parser.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    try:
        return _run(args)
    except SensorError as exc:
        print(f"nexus-diagnose: {exc}")
        return 2


def _run(args: argparse.Namespace) -> int:
    snapshot = collect_snapshot()
    observations = read_observations()
    config = load_config()
    findings, errors = collect_diagnostics(snapshot, observations, config)
    incident_states = read_states()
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
    incidents = build_incidents(findings)
    remediation = build_remediation_plan(findings)

    if args.json:
        print(json.dumps({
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
            "remediation_steps": [step.to_dict() for step in remediation],
            "observations_analyzed": len(observations),
            "process_evidence": {
                "by_cpu": [sample.to_dict() for sample in cpu_samples],
                "by_memory": [sample.to_dict() for sample in memory_samples],
            },
            "collection_errors": errors,
            "read_only": True,
        }, indent=2, sort_keys=True))
        return 0

    print("NEXUS diagnostics (read-only)")
    if observations:
        print(f"Historical evidence: {len(observations)} persisted observation(s) analyzed for persistent pressure.")
    if not findings:
        print("No actionable findings detected from the available health signals.")
    else:
        print(f"Findings: {len(findings)}")
        for finding in findings:
            confirmation = "yes" if finding.requires_confirmation else "no"
            print(f"[{finding.severity.upper():8}] {finding.title}")
            print(f"  Evidence:       {finding.evidence}")
            print(f"  Recommendation: {finding.recommendation}")
            print(f"  Confirmation:   {confirmation}")

    if cpu_samples or memory_samples:
        print()
        print("Top processes right now (read-only evidence):")
        for sample in cpu_samples:
            print(f"  [cpu]  {sample.pid:>7}  {sample.command}  {format_percent(sample.cpu_percent)} CPU / {sample.memory_percent:.1f}% MEM")
        for sample in memory_samples:
            print(f"  [mem]  {sample.pid:>7}  {sample.command}  {sample.memory_percent:.1f}% MEM / {format_percent(sample.cpu_percent)} CPU")

    print()
    print(f"Incidents: {len(incidents)}")
    for incident in incidents:
        state = incident_states.get(incident.id)
        marker = f" [{state.status.upper()}]" if state and state.status != "open" else ""
        print(f"  - {incident.id}: {incident.title}{marker}")
        print(f"    Summary: {incident.summary}")

    print()
    print("Remediation proposals (not executed):")
    if not remediation:
        print("  - none")
    for step in remediation:
        confirmation = "yes" if step.requires_confirmation else "no"
        print(f"  - {step.action}")
        print(f"    Risk: {step.risk} | Confirmation required: {confirmation}")
        print(f"    Reason: {step.reason}")
        if step.command:
            print(f"    Proposed command: {step.command}")

    if errors:
        print("Collection warnings:")
        for error in errors:
            print(f"  - {error}")

    print("No actions were executed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

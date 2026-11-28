import argparse
import json
import os
from pathlib import Path

from nexus import __version__
from nexus.automation.planner import plan_actions
from nexus.automation.rules import evaluate_rules
from nexus.config import load_config
from nexus.core.models import SystemSnapshot
from nexus.diagnostics.engine import collect_diagnostics, requires_process_evidence
from nexus.diagnostics.incidents import build_incidents
from nexus.diagnostics.lifecycle import read_states, set_status
from nexus.diagnostics.remediation import build_remediation_plan
from nexus.doctor import checks_to_dict, overall_status, run_checks
from nexus.history import DEFAULT_SERVICE_AUDIT_PATH as AUDIT_PATH
from nexus.history import collect_history
from nexus.observability.history import read_observations
from nexus.packages.actions import plan_package_updates
from nexus.packages.engine import execute_package_update
from nexus.packages.generic import inspect_updates
from nexus.platform import detect_package_backend
from nexus.reporting import snapshot_to_json
from nexus.sensors.processes import ProcessSample, collect_processes, format_percent, top_by_memory
from nexus.sensors.system import SensorError, collect_snapshot
from nexus.services.actions import plan_service_action
from nexus.services.backend import ServiceInspectionError
from nexus.services.engine import execute_service_action
from nexus.services.inspection import inspect_services


def _print_status(snapshot: SystemSnapshot, json_output: bool = False) -> None:
    if json_output:
        payload = snapshot.to_dict()
        payload["read_only"] = True
        print(json.dumps(payload, indent=2, sort_keys=True))
        return

    print(f"NEXUS {snapshot.platform} / {snapshot.kernel}")
    print(f"Host:    {snapshot.hostname}")
    print(f"CPU:     {snapshot.cpu.load_percent:.1f}% load / {snapshot.cpu.logical_cores} cores")
    print(f"Memory:  {snapshot.memory.used_percent:.1f}% used")
    print(f"Disk:    {snapshot.disk.used_percent:.1f}% used ({snapshot.disk.path})")
    print(f"Network: {len(snapshot.network)} interface(s)")


def _print_doctor(snapshot: SystemSnapshot, json_output: bool = False, thresholds=None) -> int:
    checks = run_checks(snapshot, thresholds=thresholds)
    status = overall_status(checks)

    if json_output:
        print(
            json.dumps(
                {
                    "status": status,
                    "checks": checks_to_dict(checks),
                    "read_only": True,
                },
                indent=2,
            )
        )
        return 1 if status == "warn" else 0

    for check in checks:
        print(f"[{check.status.upper():4}] {check.name}: {check.detail}")
    return 1 if status == "warn" else 0


def _print_incident(action: str, incident_id: str | None, note: str) -> int:
    if action == "list":
        states = read_states()
        if not states:
            print("No incident lifecycle records.")
            return 0
        for state in sorted(states.values(), key=lambda item: (item.updated_at, item.incident_id)):
            line = f"{state.updated_at} | {state.status.upper():13} | {state.incident_id}"
            if state.note:
                line += f" | {state.note}"
            print(line)
        return 0

    if not incident_id:
        print("Incident id is required for ack, resolve, and open.")
        return 2
    status = {"ack": "acknowledged", "resolve": "resolved", "open": "open"}[action]
    try:
        state = set_status(incident_id, status, note=note)
    except ValueError as exc:
        print(f"Invalid incident update: {exc}")
        return 2
    print(f"Incident {state.incident_id} is now {state.status}.")
    return 0


def _print_diagnose(snapshot: SystemSnapshot, json_output: bool = False) -> int:
    config = load_config()
    observations = read_observations()
    findings, errors = collect_diagnostics(snapshot, observations, config)
    incident_states = read_states()
    cpu_samples: list[ProcessSample] = []
    memory_samples: list[ProcessSample] = []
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
    warning_count = sum(1 for finding in findings if finding.severity in {"warning", "critical"})

    if json_output:
        print(
            json.dumps(
                {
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
                },
                indent=2,
                sort_keys=True,
            )
        )
        return 1 if warning_count else 0

    print("NEXUS diagnosis (read-only)")
    if observations:
        print(f"Historical evidence: {len(observations)} persisted observation(s) analyzed for persistent pressure.")
    if not findings:
        print("System signals look normal from the available evidence.")
        if errors:
            print(f"Collection warnings: {len(errors)}")
        print("No actions were executed.")
        return 0

    print(f"Findings: {len(findings)}")
    for finding in findings:
        print()
        print(f"[{finding.severity.upper():8}] {finding.title}")
        print(f"  Why it matters: {finding.evidence}")
        print(f"  Next step:      {finding.recommendation}")
        print(f"  Confirmation:   {'yes' if finding.requires_confirmation else 'no'}")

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
        print(f"    {incident.summary}")

    print()
    print("Suggested remediation (not executed):")
    if not remediation:
        print("  - none")
    for step in remediation:
        print(f"  - {step.action}")
        print(f"    Risk: {step.risk} | Confirmation required: {'yes' if step.requires_confirmation else 'no'}")
        print(f"    Reason: {step.reason}")
        if step.command:
            print(f"    Proposed command: {step.command}")

    if errors:
        print()
        print("Collection warnings:")
        for error in errors:
            print(f"  - {error}")

    print()
    print("No actions were executed. Review the evidence before approving any mutation.")
    return 1 if warning_count else 0


def _print_automation(snapshot: SystemSnapshot, json_output: bool = False) -> None:
    results = evaluate_rules(snapshot)
    proposals = plan_actions(results)

    if json_output:
        print(
            json.dumps(
                {
                    "rules": [
                        {
                            "rule": result.rule,
                            "triggered": result.triggered,
                            "message": result.message,
                            "action": result.action,
                        }
                        for result in results
                    ],
                    "proposals": [
                        {
                            "action_id": proposal.action_id,
                            "action": proposal.action,
                            "risk": proposal.risk,
                            "rationale": proposal.rationale,
                            "requires_confirmation": proposal.requires_confirmation,
                        }
                        for proposal in proposals
                    ],
                    "read_only": True,
                },
                indent=2,
                sort_keys=True,
            )
        )
        return

    print("NEXUS automation plan (dry-run)")

    for result in results:
        status = "TRIGGER" if result.triggered else "OK"
        print(f"[{status:7}] {result.rule}: {result.message}")

    if not proposals:
        print("No automation proposals are currently triggered.")
        return

    print("Action proposals:")
    for proposal in proposals:
        confirmation = "yes" if proposal.requires_confirmation else "no"
        print(f"  - {proposal.action_id}: {proposal.action}")
        print(f"    Risk: {proposal.risk} | Confirmation required: {confirmation}")
        print(f"    Rationale: {proposal.rationale}")

    print("No actions were executed. This command is observation-only.")


def _print_top(limit: int, json_output: bool = False) -> int:
    try:
        samples = collect_processes()
    except (OSError, RuntimeError) as exc:
        if json_output:
            print(
                json.dumps(
                    {
                        "count": 0,
                        "by_cpu": [],
                        "by_memory": [],
                        "read_only": True,
                        "error": str(exc),
                    },
                    indent=2,
                )
            )
        else:
            print("NEXUS top processes (read-only)")
            print(f"Process inspection failed: {exc}")
        return 1

    by_cpu = samples[:limit]
    by_memory = top_by_memory(samples, limit)

    if json_output:
        print(
            json.dumps(
                {
                    "count": len(samples),
                    "by_cpu": [sample.to_dict() for sample in by_cpu],
                    "by_memory": [sample.to_dict() for sample in by_memory],
                    "read_only": True,
                },
                indent=2,
                sort_keys=True,
            )
        )
        return 0

    print("NEXUS top processes (read-only)")
    print(f"Processes: {len(samples)}")
    print()
    cpu_available = any(sample.cpu_percent is not None for sample in samples)
    if cpu_available:
        print(f"Top {len(by_cpu)} by CPU:")
        for sample in by_cpu:
            print(f"  {sample.pid:>7}  {format_percent(sample.cpu_percent):>7} CPU  {sample.memory_percent:5.1f}% MEM  {sample.command}")
    else:
        print("Per-process CPU% is not reported by tasklist on this platform; samples are ranked by memory.")
    print()
    print(f"Top {len(by_memory)} by memory:")
    for sample in by_memory:
        print(f"  {sample.pid:>7}  {sample.memory_percent:5.1f}% MEM  {format_percent(sample.cpu_percent):>7} CPU  {sample.command}")
    print()
    print("Read-only ps output; no process was signaled or changed.")
    return 0


def _print_services(json_output: bool = False) -> int:
    manager = "windows" if os.name == "nt" else "systemd"
    try:
        services = inspect_services()
    except ServiceInspectionError as exc:
        if json_output:
            print(
                json.dumps(
                    {
                        "service_manager": manager,
                        "services": [],
                        "count": 0,
                        "read_only": True,
                        "error": str(exc),
                    },
                    indent=2,
                )
            )
        else:
            print("NEXUS system services (read-only)")
            print(f"Service inspection failed: {exc}")
        return 1

    running = [service for service in services if service.active_state == "active"]
    failed = [service for service in services if service.active_state == "failed"]
    stopped = [
        service
        for service in services
        if service.active_state in {"inactive", "deactivating"}
    ]
    enabled = [
        service
        for service in services
        if service.enabled_state in {"enabled", "enabled-runtime"}
    ]

    if json_output:
        print(
            json.dumps(
                {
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
                        "running": len(running),
                        "failed": len(failed),
                        "stopped": len(stopped),
                        "enabled": len(enabled),
                    },
                    "read_only": True,
                },
                indent=2,
            )
        )
        return 0

    print("NEXUS system services (read-only)")

    if not services:
        print("No service units were found.")
        return 0

    print(f"Services: {len(services)}")
    print(f"Running:  {len(running)}")
    print(f"Failed:   {len(failed)}")
    print(f"Stopped:  {len(stopped)}")
    print(f"Enabled:  {len(enabled)}")

    if failed:
        print("Failed services:")
        for service in failed:
            print(f"  - {service.unit}: {service.description}")

    return 0


def _inspect_packages(json_output: bool = False) -> tuple[int, list]:
    backend = detect_package_backend()
    manager = backend.name if backend else "unknown"
    if backend is None:
        message = "no supported native package manager was detected"
        if json_output:
            print(
                json.dumps(
                    {
                        "package_manager": manager,
                        "updates": [],
                        "count": 0,
                        "read_only": True,
                        "error": message,
                    },
                    indent=2,
                )
            )
        else:
            print("NEXUS package updates (read-only)")
            print(f"Package inspection failed: {message}")
        return 1, []

    try:
        updates = inspect_updates(backend)
    except (OSError, RuntimeError) as exc:
        if json_output:
            print(
                json.dumps(
                    {
                        "package_manager": manager,
                        "updates": [],
                        "count": 0,
                        "read_only": True,
                        "error": str(exc),
                    },
                    indent=2,
                )
            )
        else:
            print("NEXUS package updates (read-only)")
            print(f"Package inspection failed: {exc}")
        return 1, []

    if json_output:
        print(
            json.dumps(
                {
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
                },
                indent=2,
            )
        )
        return 0, updates

    print("NEXUS package updates (read-only)")

    if not updates:
        print(f"No pending package updates reported by {manager}.")
        return 0, []

    print(f"Updates: {len(updates)}")
    for update in updates:
        if update.current_version:
            change = f"{update.current_version} -> {update.available_version}"
        else:
            change = f"available: {update.available_version}"
        print(
            f"  - {update.repository}/{update.name}: "
            f"{change}"
        )
    print("No packages were changed.")
    return 0, updates


def _plan_package_updates(confirm: bool) -> int:
    print("NEXUS package update plan")
    code, updates = _inspect_packages()
    if code != 0:
        return code
    if not updates:
        return 0

    proposals = plan_package_updates(updates)
    print("Action proposals:")
    for proposal in proposals:
        print(f"  - {proposal.repository}/{proposal.package}")
        print(f"    {proposal.current_version} -> {proposal.available_version}")
        print(f"    Risk: {proposal.risk} | Confirmation required: yes")
        print(f"    Command: {' '.join(proposal.command)}")

    if not confirm:
        print("No packages were changed. Use --confirm only after reviewing the plan.")
        return 0

    print("Executing confirmed package update plan...")
    failures = 0
    for proposal in proposals:
        result = execute_package_update(proposal, confirmed=True)
        if result.return_code == 0:
            print(f"  OK  {proposal.repository}/{proposal.package}")
            continue

        failures += 1
        print(f"  FAIL {proposal.repository}/{proposal.package}")
        if result.return_code is not None:
            print(f"       return code: {result.return_code}")
        if result.stderr:
            print(f"       error: {result.stderr.strip()}")

    return 1 if failures else 0


def _print_service_action(service: str, action: str, dry_run: bool, confirm: bool) -> int:
    try:
        proposal = plan_service_action(service, action)
    except ValueError as exc:
        print(f"Invalid service action: {exc}")
        return 2
    except RuntimeError as exc:
        print(f"Service action planning failed: {exc}")
        return 1

    print("NEXUS service action")
    print()
    print(f"Service: {proposal.service}")
    print(f"Action:  {proposal.action}")
    print(f"Risk:    {proposal.risk}")
    print(f"Command: {' '.join(proposal.command)}")
    print(f"Reason:  {proposal.rationale}")
    print()

    if dry_run:
        print("No changes were made.")
        print("Dry-run only; confirmation required before execution.")
        execute_service_action(proposal, confirmed=False, audit_path=AUDIT_PATH)
        return 0

    result = execute_service_action(
        proposal,
        confirmed=confirm,
        audit_path=AUDIT_PATH,
    )
    if not result.executed:
        print("No changes were made.")
        print("Confirmation required before execution.")
        return 0

    if result.return_code == 0:
        print("Action completed successfully.")
        return 0

    print("Action execution failed.")
    if result.return_code is not None:
        print(f"Return code: {result.return_code}")
    if result.stderr:
        print(f"Error: {result.stderr.strip()}")
    return 1


def _print_history(limit: int, json_output: bool = False, source: str = "all") -> int:
    entries = collect_history(limit, source)

    if json_output:
        print(
            json.dumps(
                {
                    "count": len(entries),
                    "entries": entries,
                    "read_only": True,
                },
                indent=2,
                sort_keys=True,
            )
        )
        return 0

    print(f"NEXUS audit history (last {limit}, source: {source})")
    if not entries:
        print("No audit entries found.")
        return 0
    for entry in entries:
        if entry["source"] == "service":
            status = entry["result"]
            if entry["return_code"] is not None:
                status = f"{status} (exit {entry['return_code']})"
            print(f"{entry['timestamp']} | [service] {entry['action']} | {entry['target']} | {entry['risk']} | {status}")
        else:
            status = "OK" if entry["success"] else "FAIL"
            print(f"{entry['timestamp']} | [{status}] scheduler {entry['job']} | {entry['action']} | {entry['message']}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="nexus", description="Linux system intelligence CLI")
    parser.add_argument("--version", action="version", version=f"nexus {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    status = sub.add_parser("status", help="show a system snapshot")
    status.add_argument(
        "--json",
        action="store_true",
        help="emit machine-readable JSON output",
    )

    doctor = sub.add_parser("doctor", help="run non-destructive health checks")
    doctor.add_argument(
        "--json",
        action="store_true",
        help="emit machine-readable JSON output",
    )
    diagnose = sub.add_parser(
        "diagnose",
        help="explain what needs attention and propose safe next steps",
    )
    diagnose.add_argument(
        "--json",
        action="store_true",
        help="emit machine-readable JSON output",
    )
    incident = sub.add_parser("incident", help="acknowledge, resolve, or reopen a diagnostic incident")
    incident.add_argument("action", choices=("ack", "resolve", "open", "list"))
    incident.add_argument("incident_id", nargs="?", help="incident identifier, for example incident:storage:disk-capacity-forecast")
    incident.add_argument("--note", default="", help="optional operator note recorded with the status")
    sub.add_parser("automate", help="evaluate automation rules in dry-run mode").add_argument(
        "--json",
        action="store_true",
        help="emit machine-readable JSON output",
    )

    top = sub.add_parser("top", help="show the busiest processes without changing them")
    top.add_argument(
        "--json",
        action="store_true",
        help="emit machine-readable JSON output",
    )
    top.add_argument("--limit", type=int, default=10, help="number of processes per category")

    watch = sub.add_parser("watch", help="show a live read-only terminal dashboard")
    watch.add_argument("--interval", type=float, default=2.0, help="refresh interval in seconds (minimum 1)")
    watch.add_argument("--once", action="store_true", help="render a single frame and exit")

    serve = sub.add_parser("serve", help="serve the local read-only web console and JSON API")
    serve.add_argument("--host", default="127.0.0.1", help="interface to bind (default: loopback only)")
    serve.add_argument("--port", type=int, default=8791, help="port to listen on")
    serve.add_argument("--interval", type=float, default=2.0, help="telemetry cache TTL in seconds (minimum 1)")
    serve.add_argument("--token", help="require this token for every HTTP request")

    services = sub.add_parser("services", help="inspect systemd services without modifying them")
    services.add_argument(
        "--json",
        action="store_true",
        help="emit machine-readable JSON output",
    )

    packages = sub.add_parser("packages", help="inspect or plan native package updates")
    packages.add_argument(
        "--json",
        action="store_true",
        help="emit machine-readable JSON output",
    )
    package_actions = packages.add_subparsers(dest="package_action")
    update = package_actions.add_parser(
        "update",
        help="plan available package updates without modifying packages",
    )
    update.add_argument(
        "--confirm",
        action="store_true",
        help="explicitly authorize execution of the reviewed package update plan",
    )

    service = sub.add_parser("service", help="plan or execute a systemd service action")
    service.add_argument("action", choices=("start", "stop", "restart"))
    service.add_argument("service", help="systemd service unit, for example NetworkManager.service")
    service.add_argument("--dry-run", action="store_true", help="show the planned action without executing it")
    service.add_argument("--confirm", action="store_true", help="explicitly authorize execution of the planned action")

    history = sub.add_parser("history", help="show recent service and scheduler audit entries")
    history.add_argument("--limit", type=int, default=20, help="number of recent entries to show")
    history.add_argument(
        "--json",
        action="store_true",
        help="emit machine-readable JSON output",
    )
    history.add_argument(
        "--source",
        choices=("all", "service", "scheduler"),
        default="all",
        help="audit source to display",
    )

    report = sub.add_parser("report", help="write a JSON health report")
    report.add_argument("--output", type=Path, default=Path("nexus-report.json"))
    return parser


def main() -> int:
    args = build_parser().parse_args()
    try:
        return _dispatch(args)
    except SensorError as exc:
        print(f"nexus: {exc}")
        return 2


def _dispatch(args: argparse.Namespace) -> int:
    if args.command == "status":
        snapshot = collect_snapshot()
        _print_status(snapshot, args.json)
        return 0

    if args.command == "top":
        if args.limit < 1:
            print("Top limit must be at least 1.")
            return 2
        return _print_top(args.limit, args.json)

    if args.command == "watch":
        from nexus.watch import run_watch
        return run_watch(interval=args.interval, once=args.once)

    if args.command == "serve":
        if not 1 <= args.port <= 65535:
            print("Port must be between 1 and 65535.")
            return 2
        from nexus.server.app import run_server
        return run_server(host=args.host, port=args.port, interval=args.interval, token=args.token)

    if args.command == "incident":
        return _print_incident(args.action, args.incident_id, args.note)

    if args.command == "services":
        return _print_services(args.json)

    if args.command == "packages":
        if args.package_action == "update":
            if args.json:
                print("Error: --json is only supported for package inspection.")
                return 2
            return _plan_package_updates(args.confirm)
        return _inspect_packages(args.json)[0]

    if args.command == "service":
        return _print_service_action(args.service, args.action, args.dry_run, args.confirm)

    if args.command == "history":
        if args.limit < 1:
            print("History limit must be at least 1.")
            return 2
        return _print_history(args.limit, args.json, args.source)

    snapshot = collect_snapshot()

    if args.command == "doctor":
        return _print_doctor(snapshot, args.json, load_config().doctor)

    if args.command == "diagnose":
        return _print_diagnose(snapshot, args.json)

    if args.command == "automate":
        _print_automation(snapshot, args.json)
        return 0

    if args.command == "report":
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(snapshot_to_json(snapshot), encoding="utf-8")
        print(f"Report written to {args.output}")
        return 0

    return 2

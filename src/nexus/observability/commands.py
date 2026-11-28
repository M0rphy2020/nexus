from __future__ import annotations

import argparse
import json

from nexus import __version__
from nexus.config import load_config
from nexus.observability.anomalies import detect_trends
from nexus.observability.forecast import build_forecasts, latest_zscore
from nexus.observability.history import (
    analyze_observations,
    append_observation,
    prune_observations,
    read_observations,
)
from nexus.sensors.system import SensorError, collect_snapshot


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="nexus-observe",
        description="Record and analyze historical NEXUS system telemetry.",
    )
    parser.add_argument("--version", action="version", version=f"nexus-observe {__version__}")
    parser.add_argument(
        "command",
        nargs="?",
        choices=("record", "prune"),
        default="record",
        help="record a new observation (default) or prune the local history",
    )
    parser.add_argument("--limit", type=int, default=20, help="number of recent observations to analyze")
    parser.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    parser.add_argument("--keep", type=int, default=500, help="keep the newest N observations when pruning")
    parser.add_argument("--dry-run", action="store_true", help="show what pruning would do without changing the file")
    return parser


def main() -> int:
    args = build_parser().parse_args()

    if args.command == "prune":
        if args.keep < 1:
            print("Keep count must be at least 1.")
            return 2
        kept, removed = prune_observations(keep=args.keep, dry_run=args.dry_run)
        if args.json:
            print(
                json.dumps(
                    {
                        "command": "prune",
                        "kept": kept,
                        "removed": removed,
                        "dry_run": args.dry_run,
                        "scope": "local-history",
                    },
                    indent=2,
                    sort_keys=True,
                )
            )
        else:
            action = "would remove" if args.dry_run else "removed"
            print(f"Observation history: kept {kept}, {action} {removed}.")
        return 0

    if args.limit < 1:
        print("Observation limit must be at least 1.")
        return 2

    try:
        snapshot = collect_snapshot()
    except SensorError as exc:
        print(f"nexus-observe: {exc}")
        return 2
    observation = append_observation(snapshot)
    observations = read_observations(limit=args.limit)
    analysis = analyze_observations(observations)
    config = load_config()
    trends = detect_trends(observations, thresholds=config.trends)
    forecasts = build_forecasts(observations, config)
    zscores: dict[str, float] = {}
    for metric, group, field in (
        ("disk_used_percent", "disk", "used_percent"),
        ("memory_used_percent", "memory", "used_percent"),
        ("cpu_load_percent", "cpu", "load_percent"),
    ):
        values = []
        for item in observations:
            try:
                values.append(float(item.snapshot[group][field]))
            except (KeyError, TypeError, ValueError):
                continue
        score = latest_zscore(values)
        if score is not None:
            zscores[metric] = round(score, 2)
    analysis["recorded_at"] = observation.timestamp
    analysis["trend_findings"] = [finding.to_dict() for finding in trends]
    analysis["forecasts"] = [forecast.to_dict() for forecast in forecasts]
    analysis["recent_zscores"] = zscores

    if args.json:
        print(json.dumps(analysis, indent=2, sort_keys=True))
        return 0

    print("NEXUS historical observability")
    print(f"Recorded:     {observation.timestamp}")
    print(f"Observations: {analysis['observations']}")
    print(f"CPU:          {analysis['current']['cpu_load_percent']:.1f}%")
    print(f"Memory:       {analysis['current']['memory_used_percent']:.1f}%")
    print(f"Disk:         {analysis['current']['disk_used_percent']:.1f}%")

    if not analysis["baseline_available"]:
        print("Baseline:     waiting for a second observation")
        print("Run nexus-observe again later to calculate deltas.")
        return 0

    delta = analysis["delta"]
    print("Since previous observation:")
    print(f"  CPU:        {delta['cpu_load_percent']:+.1f} percentage points")
    print(f"  Memory:     {delta['memory_used_percent']:+.1f} percentage points")
    print(f"  Disk:       {delta['disk_used_percent']:+.1f} percentage points")

    for interface, traffic in analysis["network_delta"].items():
        print(
            f"  Network {interface}: "
            f"RX +{traffic['rx_bytes_delta']} bytes / "
            f"TX +{traffic['tx_bytes_delta']} bytes"
        )

    if trends:
        print("Trend findings:")
        for finding in trends:
            print(f"  [{finding.severity.upper()}] {finding.title}")
            print(f"    Evidence: {finding.evidence}")
            print(f"    Recommendation: {finding.recommendation}")
    else:
        print("Trend findings: none")

    print("Capacity forecasts:")
    for forecast in forecasts:
        if forecast.days_remaining is not None:
            line = (
                f"  {forecast.metric}: reaches {forecast.threshold:g}% in about "
                f"{forecast.days_remaining} day(s) (r²={forecast.r_squared:.2f}, {forecast.samples} observations"
            )
            if forecast.days_low is not None and forecast.days_high is not None:
                line += f", 95% range {forecast.days_low}-{forecast.days_high}d"
            line += f", EWMA momentum {forecast.momentum_per_day:+.2f}/day)"
            print(line)
        else:
            print(f"  {forecast.metric}: no credible trend yet ({forecast.samples} observations)")

    notable = {metric: score for metric, score in zscores.items() if abs(score) >= 3.0}
    if notable:
        print("Outlier notice (informational, never a finding):")
        for metric, score in notable.items():
            print(f"  {metric}: latest reading is a {score:.1f} sigma deviation from the recent window")

    return 0

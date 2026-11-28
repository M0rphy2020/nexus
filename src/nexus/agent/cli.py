"""nexus-agent: runs on a remote host and reports telemetry to a central NEXUS server."""

from __future__ import annotations

import argparse
import socket

from nexus import __version__
from nexus.agent.reporter import run_agent


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="nexus-agent",
        description="Run a NEXUS telemetry agent that reports to a central server",
    )
    parser.add_argument("--version", action="version", version=f"nexus-agent {__version__}")
    parser.add_argument("--server", required=True, help="central NEXUS server URL (e.g. http://central:8791)")
    parser.add_argument("--id", default=socket.gethostname(), help="agent identifier (defaults to hostname)")
    parser.add_argument("--interval", type=float, default=30.0, help="reporting interval in seconds (minimum 5)")
    parser.add_argument("--label", action="append", nargs=2, metavar=("KEY", "VALUE"), help="add a label (key-value pair)")
    args = parser.parse_args()

    labels = dict(args.label) if args.label else {}
    return run_agent(args.server, args.id, interval=args.interval, labels=labels)


if __name__ == "__main__":
    raise SystemExit(main())

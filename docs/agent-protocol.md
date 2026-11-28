# NEXUS Agent Protocol v1

## Overview

NEXUS supports multi-host monitoring through a lightweight agent/server architecture. Agents run on remote hosts, collect read-only telemetry, and POST structured JSON reports to a central NEXUS server. The server exposes the collected data via the web console and JSON API.

## Design principles

1. **Agents are push-only** — they never open a listening port
2. **Reports are read-only** — agents collect the same telemetry the CLI collects, nothing more
3. **The ingestion endpoint is the single controlled POST** — every other POST is rejected with 405
4. **Failures are silent** — a failed report is retried on the next interval; no alert storm
5. **Labels are free-form** — agents can attach arbitrary key-value metadata for filtering and grouping

## Wire format

Agent → Server: `POST /api/report`

```json
{
  "agent_id": "web-server-01",
  "hostname": "web-server-01.example.com",
  "platform": "Linux",
  "kernel": "6.12.4-arch1-1",
  "python_version": "3.13.1",
  "timestamp": "2026-11-28T12:00:00+00:00",
  "snapshot": {
    "cpu": {"load_percent": 42.5, "logical_cores": 16},
    "memory": {"used_percent": 68.2, "total_bytes": 33663237120, "available_bytes": 10731235328},
    "disk": {"path": "/", "total_bytes": 500107862016, "free_bytes": 150034506752, "used_percent": 70.0},
    "network": [{"name": "enp1s0", "rx_bytes": 123456789, "tx_bytes": 987654321}]
  },
  "labels": {"env": "production", "rack": "r42", "role": "web"}
}
```

Server response: `200 OK` with `{"status": "accepted"}`

## Server-side query

`GET /api/agents` returns the latest report for every known agent:

```json
{
  "count": 2,
  "agents": [
    {"agent_id": "web-server-01", "timestamp": "...", "report": {...}},
    {"agent_id": "db-server-01", "timestamp": "...", "report": {...}}
  ],
  "read_only": true
}
```

## Agent CLI

```bash
nexus-agent --server http://central-server:8791 --interval 30
nexus-agent --server http://central:8791 --id web-01 --label env prod --label rack r42
```

## Security considerations

- The agent makes outbound HTTP connections only; no inbound port is opened
- The server's `/api/report` endpoint is the single POST exception to the read-only 405 rule
- If the server has `--token` configured, agents should include it as a Bearer token
- Reports are capped at 1MB to prevent memory exhaustion
- Invalid JSON and reports missing `agent_id`/`timestamp` are rejected with 400

## Storage

Agent reports are stored in `.nexus/agents.db` (SQLite, WAL mode):
- `agent_reports` — append-only full history
- `agent_latest` — one row per agent (latest report, upserted)
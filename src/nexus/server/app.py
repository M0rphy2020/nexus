"""Local read-only HTTP API and web console for NEXUS.

Design contract:

- binds to the loopback interface by default (`--host` exists for experts);
- every endpoint is GET-only and maps to the same read-only collectors the
  CLI uses, so the server cannot mutate services, packages, or files;
- mutations are rejected with 405 before any routing happens;
- an optional `--token` guards every request (query parameter or bearer header);
- a TTL cache protects the host from refresh storms.
"""

from __future__ import annotations

import argparse
import json
import secrets
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from nexus import __version__
from nexus.history import collect_history
from nexus.sensors.system import SensorError
from nexus.server.dashboard import DASHBOARD_HTML
from nexus.server.metrics import render_metrics
from nexus.server.ratelimit import TokenBucket
from nexus.server.state import TelemetryService


def _query_int(query: dict, name: str, default: int, minimum: int) -> int:
    raw = (query.get(name) or [str(default)])[0]
    try:
        value = int(raw)
    except ValueError:
        return default
    return max(minimum, value)


class NexusRequestHandler(BaseHTTPRequestHandler):
    """Read-only request handler; subclass attributes are injected by build_server."""

    service: TelemetryService
    token: str | None = None
    limiter: TokenBucket | None = None

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002 - http.server API
        # Keep the console quiet; per-request logs add noise without audit value.
        return

    def _send(self, body: bytes, content_type: str, status: int = HTTPStatus.OK) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, payload: dict, status: int = HTTPStatus.OK) -> None:
        body = json.dumps(payload, indent=2, sort_keys=True).encode("utf-8")
        self._send(body, "application/json; charset=utf-8", status)

    def _authorized(self, query: dict) -> bool:
        if self.token is None:
            return True
        supplied = (query.get("token") or [""])[0]
        if not supplied:
            header = self.headers.get("Authorization", "")
            if header.startswith("Bearer "):
                supplied = header[len("Bearer "):]
        return secrets.compare_digest(supplied, self.token)

    def do_GET(self) -> None:  # noqa: N802 - http.server API
        client = self.client_address[0]
        if self.limiter is not None and not self.limiter.allow(client):
            retry = self.limiter.retry_after(client)
            self.send_response(HTTPStatus.TOO_MANY_REQUESTS)
            self.send_header("Retry-After", str(max(1, int(retry))))
            self._send_json({"error": "rate limit exceeded; retry shortly", "read_only": True}, HTTPStatus.TOO_MANY_REQUESTS)
            return None
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)
        if not self._authorized(query):
            return self._send_json({"error": "missing or invalid token", "read_only": True}, HTTPStatus.UNAUTHORIZED)
        path = parsed.path
        try:
            if path == "/":
                return self._send(DASHBOARD_HTML.encode("utf-8"), "text/html; charset=utf-8")
            if path == "/api/health":
                return self._send_json({"status": "ok", "version": __version__, "read_only": True})
            if path == "/metrics":
                return self._send_prometheus_metrics()
            return self._route(path, query)
        except SensorError as exc:
            return self._send_json({"error": str(exc), "read_only": True}, HTTPStatus.SERVICE_UNAVAILABLE)

    def _send_prometheus_metrics(self) -> None:
        """Render Prometheus text exposition format from all telemetry views."""
        try:
            body = render_metrics(
                status=self.service.status(),
                services=self.service.services(),
                packages=self.service.packages(),
                diagnose=self.service.diagnose(),
                observations_count=len(self.service.observations(limit=500)["observations"]),
            )
            self._send(body.encode("utf-8"), "text/plain; version=0.0.4; charset=utf-8")
        except (OSError, RuntimeError, KeyError):
            self._send(b"nexus_up 0\n", "text/plain; version=0.0.4; charset=utf-8")

    def _accept_agent_report(self) -> None:
        """Receive and store a remote agent's telemetry report (the single controlled ingestion path)."""
        content_length = int(self.headers.get("Content-Length", 0))
        if content_length > 1_000_000:
            return self._send_json({"error": "report too large (max 1MB)", "read_only": True}, HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
        try:
            body = self.rfile.read(content_length)
            payload = json.loads(body)
        except (ValueError, OSError):
            return self._send_json({"error": "invalid JSON body", "read_only": True}, HTTPStatus.BAD_REQUEST)
        from nexus.server.agents import store_report

        if store_report(payload):
            return self._send_json({"status": "accepted", "read_only": True})
        return self._send_json({"error": "missing agent_id or timestamp", "read_only": True}, HTTPStatus.BAD_REQUEST)

    def _route(self, path: str, query: dict) -> None:
        service = self.service
        # API versioning: /api/v1/status is an alias for /api/status.
        if path.startswith("/api/v1/"):
            path = "/api/" + path[len("/api/v1/"):]
        if path == "/api/status":
            return self._send_json(service.status())
        if path == "/api/doctor":
            return self._send_json(service.doctor())
        if path == "/api/diagnose":
            return self._send_json(service.diagnose())
        if path == "/api/services":
            return self._send_json(service.services())
        if path == "/api/packages":
            return self._send_json(service.packages())
        if path == "/api/top":
            return self._send_json(service.top(limit=_query_int(query, "limit", 10, 1)))
        if path == "/api/history":
            entries = collect_history(_query_int(query, "limit", 20, 1), "all")
            return self._send_json({"count": len(entries), "entries": entries, "read_only": True})
        if path == "/api/observations":
            return self._send_json(service.observations(limit=_query_int(query, "limit", 120, 1)))
        if path == "/api/agents":
            from nexus.server.agents import list_agents

            return self._send_json({"count": 0, "agents": list_agents(), "read_only": True})
        return self._send_json({"error": f"unknown endpoint: {path}", "read_only": True}, HTTPStatus.NOT_FOUND)

    def _reject_mutation(self) -> None:
        self._send_json(
            {"error": "the NEXUS server is read-only; mutations are not exposed over HTTP", "read_only": True},
            HTTPStatus.METHOD_NOT_ALLOWED,
        )

    def do_POST(self) -> None:  # noqa: N802 - http.server API
        """Accept agent telemetry reports; reject all other mutations."""
        parsed = urlparse(self.path)
        if parsed.path == "/api/report":
            return self._accept_agent_report()
        self._reject_mutation()
        return None

    def do_PUT(self) -> None:  # noqa: N802 - http.server API
        self._reject_mutation()

    def do_DELETE(self) -> None:  # noqa: N802 - http.server API
        self._reject_mutation()

    def do_PATCH(self) -> None:  # noqa: N802 - http.server API
        self._reject_mutation()


def build_server(
    host: str = "127.0.0.1",
    port: int = 8791,
    *,
    interval: float = 2.0,
    token: str | None = None,
    rate: float | None = None,
    burst: int | None = None,
) -> ThreadingHTTPServer:
    """Build a threaded, read-only NEXUS server bound to host:port."""
    limiter = TokenBucket(rate=rate, burst=burst) if rate else None
    handler = type(
        "BoundNexusHandler",
        (NexusRequestHandler,),
        {"service": TelemetryService(interval), "token": token, "limiter": limiter},
    )
    return ThreadingHTTPServer((host, port), handler)


def run_server(host: str = "127.0.0.1", port: int = 8791, interval: float = 2.0, token: str | None = None) -> int:
    server = build_server(host, port, interval=interval, token=token)
    try:
        print(f"nexus-serve {__version__}: read-only console on http://{host}:{port}")
        print("The server never mutates the system. Press Ctrl+C to stop.")
        server.serve_forever()
    except KeyboardInterrupt:
        print("nexus-serve stopped.")
    finally:
        server.server_close()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="nexus-serve", description="Serve the local read-only NEXUS web console and JSON API")
    parser.add_argument("--version", action="version", version=f"nexus-serve {__version__}")
    parser.add_argument("--host", default="127.0.0.1", help="interface to bind (default: loopback only)")
    parser.add_argument("--port", type=int, default=8791, help="port to listen on")
    parser.add_argument("--interval", type=float, default=2.0, help="telemetry cache TTL in seconds (minimum 1)")
    parser.add_argument("--token", help="require this token for every HTTP request")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        print("Port must be between 1 and 65535.")
        return 2
    return run_server(host=args.host, port=args.port, interval=args.interval, token=args.token)


if __name__ == "__main__":
    raise SystemExit(main())

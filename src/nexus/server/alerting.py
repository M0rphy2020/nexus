"""Webhook alerting: POST structured JSON when NEXUS forecasts are alarming.

Alerts are fire-and-forget HTTP POSTs with a timeout, so a slow or
misconfigured webhook never blocks the scheduler loop.
"""

from __future__ import annotations

import json
import urllib.request
from collections.abc import Callable
from pathlib import Path

from nexus.observability.forecast import MetricForecast

Runner = Callable[[str, bytes, dict], None]


def _default_post(url: str, body: bytes, headers: dict) -> None:
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    urllib.request.urlopen(request, timeout=5)


def send_forecast_alert(
    forecast: MetricForecast,
    webhook_url: str,
    *,
    hostname: str = "unknown",
    runner: Runner | None = None,
) -> bool:
    """POST a structured alert for a credible capacity forecast crossing."""
    payload = {
        "source": "nexus",
        "type": "capacity_forecast",
        "severity": "warning",
        "metric": forecast.metric,
        "threshold": forecast.threshold,
        "days_remaining": forecast.days_remaining,
        "slope_per_day": forecast.slope_per_day,
        "r_squared": forecast.r_squared,
        "samples": forecast.samples,
        "hostname": hostname,
        "message": (
            f"{forecast.metric} reaches {forecast.threshold:g}% in about "
            f"{forecast.days_remaining} day(s) (r²={forecast.r_squared:.2f}, "
            f"+{forecast.slope_per_day:.2f} pts/day over {forecast.samples} observations)"
        ),
    }
    body = json.dumps(payload, sort_keys=True).encode("utf-8")
    headers = {"Content-Type": "application/json", "User-Agent": "nexus-webhook/1.0"}
    execute = runner or _default_post
    try:
        execute(webhook_url, body, headers)
    except (OSError, Exception):
        return False
    return True


def alert_config_path() -> Path:
    return Path(".nexus/webhooks.json")


def load_webhooks(path: Path | None = None) -> list[str]:
    """Load configured webhook URLs from a local JSON file."""
    resolved = path or alert_config_path()
    if not resolved.exists():
        return []
    try:
        data = json.loads(resolved.read_text(encoding="utf-8"))
        urls = data.get("webhooks", [])
        return [str(url) for url in urls if isinstance(url, str) and url.startswith("http")]
    except (ValueError, OSError):
        return []

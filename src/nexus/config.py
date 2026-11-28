"""Configurable NEXUS thresholds.

Thresholds live in code as documented defaults and can be overridden with a
TOML file. Resolution order: explicit ``path`` argument, the ``NEXUS_CONFIG``
environment variable, then ``~/.config/nexus/config.toml``. Unknown keys and
invalid value types are rejected loudly instead of being ignored.
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

DEFAULT_CONFIG_PATH = Path.home() / ".config" / "nexus" / "config.toml"


@dataclass(frozen=True)
class DoctorThresholds:
    memory_warn_percent: float = 90.0
    disk_warn_percent: float = 85.0
    cpu_warn_percent: float = 90.0


@dataclass(frozen=True)
class TrendThresholds:
    memory_percent: float = 90.0
    disk_percent: float = 85.0
    cpu_percent: float = 80.0
    observations_required: int = 3


@dataclass(frozen=True)
class ForecastConfig:
    disk_percent: float = 85.0
    memory_percent: float = 90.0
    horizon_days: int = 90
    min_samples: int = 5
    min_fit_quality: float = 0.5


@dataclass(frozen=True)
class NEXUSConfig:
    doctor: DoctorThresholds
    trends: TrendThresholds
    forecast: ForecastConfig


DEFAULT_CONFIG = NEXUSConfig(doctor=DoctorThresholds(), trends=TrendThresholds(), forecast=ForecastConfig())


def _merge_section(section: str, template: object, value_types: dict[str, type], data: dict) -> object:
    if not isinstance(data, dict):
        raise ValueError(f"config section [{section}] must be a table")
    merged = dict(vars(template))
    for key, value in data.items():
        if key not in value_types:
            raise ValueError(f"unknown config key: {section}.{key}")
        expected = value_types[key]
        # bool is a subclass of int; reject it explicitly for both kinds of fields.
        if isinstance(value, bool) or not isinstance(value, expected):
            kind = "an integer" if expected is int else "a number"
            raise ValueError(f"config value {section}.{key} must be {kind}")
        merged[key] = value
    return type(template)(**merged)


_NUMERIC: tuple[type, ...] = (int, float)


def load_config(path: Path | None = None) -> NEXUSConfig:
    """Load NEXUS configuration, falling back to documented defaults."""
    resolved = path or _resolve_path()
    if not resolved or not Path(resolved).exists():
        return DEFAULT_CONFIG
    try:
        data = tomllib.loads(Path(resolved).read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ValueError(f"config file is unreadable: {resolved} ({exc})") from exc

    doctor = _merge_section(
        "doctor",
        DEFAULT_CONFIG.doctor,
        {"memory_warn_percent": _NUMERIC, "disk_warn_percent": _NUMERIC, "cpu_warn_percent": _NUMERIC},
        data.get("doctor", {}),
    )
    trends = _merge_section(
        "trends",
        DEFAULT_CONFIG.trends,
        {"memory_percent": _NUMERIC, "disk_percent": _NUMERIC, "cpu_percent": _NUMERIC, "observations_required": int},
        data.get("trends", {}),
    )
    forecast = _merge_section(
        "forecast",
        DEFAULT_CONFIG.forecast,
        {"disk_percent": _NUMERIC, "memory_percent": _NUMERIC, "horizon_days": int, "min_samples": int, "min_fit_quality": _NUMERIC},
        data.get("forecast", {}),
    )
    return NEXUSConfig(doctor=doctor, trends=trends, forecast=forecast)  # type: ignore[arg-type]


def _resolve_path() -> Path | None:
    override = os.environ.get("NEXUS_CONFIG")
    if override:
        return Path(override)
    return DEFAULT_CONFIG_PATH


__all__ = [
    "DEFAULT_CONFIG",
    "DEFAULT_CONFIG_PATH",
    "DoctorThresholds",
    "ForecastConfig",
    "NEXUSConfig",
    "TrendThresholds",
    "load_config",
]

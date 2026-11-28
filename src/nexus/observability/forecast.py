"""Statistical capacity forecasting over persisted observations.

The forecasting model is deliberately simple and inspectable:

- ``linear_trend`` fits an ordinary least squares line over
  ``(days, value)`` points derived from observation timestamps;
- ``days_until_threshold`` converts that fit into a prediction, but only
  when the evidence is credible: enough samples, a positive slope, a fit
  quality (r²) above the configured minimum, and a crossing inside the
  configured horizon. A bad forecast is worse than none, so the gates
  exist and are documented;
- ``latest_zscore`` reports how unusual the newest reading is compared
  with the recent window. It is informational evidence only: NEXUS never
  turns a single spike into a finding.
"""

from __future__ import annotations

import statistics
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import datetime

from nexus.config import DEFAULT_CONFIG, ForecastConfig, NEXUSConfig
from nexus.observability.history import Observation

SECONDS_PER_DAY = 86400.0


@dataclass(frozen=True)
class TrendResult:
    """Ordinary least squares fit over (days, value) points."""

    slope_per_day: float
    intercept: float
    r_squared: float
    samples: int

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class MetricForecast:
    """Gated capacity forecast for one metric."""

    metric: str
    threshold: float
    days_remaining: int | None
    slope_per_day: float
    r_squared: float
    samples: int
    days_low: int | None = None
    days_high: int | None = None
    momentum_per_day: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)


def _points(observations: Sequence[Observation], key: tuple[str, str]) -> list[tuple[float, float]]:
    """Convert persisted observations into (days, value) points for one metric."""
    group, field = key
    points: list[tuple[float, float]] = []
    for observation in observations:
        try:
            when = datetime.fromisoformat(observation.timestamp)
            value = float(observation.snapshot[group][field])
        except (ValueError, KeyError, TypeError):
            continue
        points.append((when.timestamp() / SECONDS_PER_DAY, value))
    return points


def linear_trend(points: Sequence[tuple[float, float]]) -> TrendResult | None:
    """Fit an ordinary least squares line; time is relative to the first point."""
    count = len(points)
    if count < 2:
        return None
    base = points[0][0]
    xs = [point[0] - base for point in points]
    ys = [point[1] for point in points]
    sum_x = sum(xs)
    sum_y = sum(ys)
    sum_xx = sum(x * x for x in xs)
    sum_xy = sum(x * y for x, y in zip(xs, ys, strict=True))
    sum_yy = sum(y * y for y in ys)

    denominator = count * sum_xx - sum_x * sum_x
    if denominator == 0:
        return None
    slope = (count * sum_xy - sum_x * sum_y) / denominator
    intercept = (sum_y - slope * sum_x) / count

    variance_y = count * sum_yy - sum_y * sum_y
    # A perfectly flat series has an exact fit; there is simply no growth.
    r_squared = 1.0 if variance_y == 0 else ((count * sum_xy - sum_x * sum_y) ** 2) / (denominator * variance_y)
    # Clamp to [0, 1] — floating point arithmetic can produce r² marginally outside the range.
    r_squared = max(0.0, min(1.0, r_squared))
    return TrendResult(slope_per_day=slope, intercept=intercept, r_squared=r_squared, samples=count)


def slope_standard_error(points: Sequence[tuple[float, float]], trend: TrendResult) -> float | None:
    """Standard error of the fitted slope via residual variance (needs n >= 3)."""
    count = trend.samples
    if count < 3:
        return None
    base = points[0][0]
    residuals_squared = 0.0
    sum_x = 0.0
    for x_raw, y in points:
        x = x_raw - base
        residuals_squared += (y - (trend.intercept + trend.slope_per_day * x)) ** 2
        sum_x += x
    mean_x = sum_x / count
    sxx = sum((point[0] - base - mean_x) ** 2 for point in points)
    if sxx == 0:
        return None
    residual_variance = residuals_squared / (count - 2)
    return (residual_variance / sxx) ** 0.5


def ewma(values: Sequence[float], alpha: float = 0.35) -> list[float]:
    """Exponentially weighted moving average; recent values weigh more."""
    if not values:
        return []
    if not 0 < alpha <= 1:
        raise ValueError("alpha must be in (0, 1]")
    smoothed = [float(values[0])]
    for value in values[1:]:
        smoothed.append(alpha * float(value) + (1 - alpha) * smoothed[-1])
    return smoothed


def _momentum(points: Sequence[tuple[float, float]]) -> float:
    """EWMA of day-over-day value changes; a short-term companion to the OLS slope."""
    deltas = [
        (second[1] - first[1]) / (second[0] - first[0])
        for first, second in zip(points, points[1:], strict=False)
        if second[0] > first[0]
    ]
    if not deltas:
        return 0.0
    return round(ewma(deltas)[-1], 4)


def days_until_threshold(
    points: Sequence[tuple[float, float]],
    threshold: float,
    *,
    min_samples: int = 5,
    min_r_squared: float = 0.5,
    horizon_days: int = 90,
) -> int | None:
    """Days until the fitted line crosses the threshold, or None when not credible."""
    if len(points) < min_samples:
        return None
    trend = linear_trend(points)
    if trend is None:
        return None
    if trend.slope_per_day <= 0 or trend.r_squared < min_r_squared:
        return None
    last_x = points[-1][0] - points[0][0]
    predicted_now = trend.intercept + trend.slope_per_day * last_x
    if predicted_now >= threshold:
        return None  # already at the threshold; current-pressure findings own that case
    days_remaining = (threshold - predicted_now) / trend.slope_per_day
    if days_remaining > horizon_days:
        return None
    return max(1, int(round(days_remaining)))


def latest_zscore(values: Sequence[float]) -> float | None:
    """Z-score of the newest value against the preceding window (informational only)."""
    if len(values) < 3:
        return None
    window, latest = list(values[:-1]), values[-1]
    spread = statistics.pstdev(window)
    if spread == 0:
        return None
    return (latest - statistics.fmean(window)) / spread


def build_forecasts(
    observations: Sequence[Observation],
    config: NEXUSConfig | None = None,
) -> list[MetricForecast]:
    """Build gated capacity forecasts for the capacity metrics."""
    forecast_config: ForecastConfig = (config or DEFAULT_CONFIG).forecast
    targets = (
        ("disk_used_percent", ("disk", "used_percent"), forecast_config.disk_percent),
        ("memory_used_percent", ("memory", "used_percent"), forecast_config.memory_percent),
    )
    forecasts: list[MetricForecast] = []
    for metric, key, threshold in targets:
        points = _points(observations, key)
        trend = linear_trend(points)
        days = days_until_threshold(
            points,
            threshold,
            min_samples=forecast_config.min_samples,
            min_r_squared=forecast_config.min_fit_quality,
            horizon_days=forecast_config.horizon_days,
        )
        days_low: int | None = None
        days_high: int | None = None
        if days is not None and trend is not None:
            error = slope_standard_error(points, trend)
            if error is not None:
                last_x = points[-1][0] - points[0][0]
                predicted_now = trend.intercept + trend.slope_per_day * last_x
                gap = threshold - predicted_now
                slope_low = trend.slope_per_day - 1.96 * error
                slope_high = trend.slope_per_day + 1.96 * error
                if slope_high > 0:
                    days_low = max(1, int(round(gap / slope_high)))
                if slope_low > 0:
                    days_high = max(days_low or 1, int(round(gap / slope_low)))
        forecasts.append(
            MetricForecast(
                metric=metric,
                threshold=threshold,
                days_remaining=days,
                slope_per_day=round(trend.slope_per_day, 4) if trend else 0.0,
                r_squared=round(trend.r_squared, 4) if trend else 0.0,
                samples=len(points),
                days_low=days_low,
                days_high=days_high,
                momentum_per_day=_momentum(points),
            )
        )
    return forecasts


def forecast_evidence(forecast: MetricForecast) -> str:
    """Human-readable evidence line for a credible forecast."""
    text = (
        f"Recent history ({forecast.samples} observations, fit quality r²={forecast.r_squared:.2f}) "
        f"reaches {forecast.threshold:g}% in about {forecast.days_remaining} day(s) at the current rate "
        f"(+{forecast.slope_per_day:.2f} points/day)."
    )
    if forecast.days_low is not None and forecast.days_high is not None:
        text += f" 95% range: {forecast.days_low}–{forecast.days_high} day(s)."
    if forecast.days_remaining is not None:
        text += f" Recent momentum (EWMA): {forecast.momentum_per_day:+.2f} points/day."
    return text

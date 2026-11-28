from __future__ import annotations

import unittest
from datetime import UTC, datetime, timedelta

from nexus.observability.forecast import (
    MetricForecast,
    build_forecasts,
    days_until_threshold,
    forecast_evidence,
    latest_zscore,
    linear_trend,
)
from nexus.observability.history import Observation


def observation(days_ago: float, *, disk: float, memory: float = 50.0, cpu: float = 10.0) -> Observation:
    when = datetime(2026, 11, 28, 12, 0, tzinfo=UTC) - timedelta(days=days_ago)
    return Observation(
        timestamp=when.isoformat(),
        snapshot={
            "cpu": {"load_percent": cpu},
            "memory": {"used_percent": memory},
            "disk": {"used_percent": disk},
        },
    )


class LinearTrendTests(unittest.TestCase):
    def test_exact_line_is_recovered(self) -> None:
        trend = linear_trend([(0.0, 10.0), (1.0, 10.5), (2.0, 11.0), (3.0, 11.5)])
        self.assertIsNotNone(trend)
        self.assertAlmostEqual(trend.slope_per_day, 0.5, places=6)
        self.assertAlmostEqual(trend.intercept, 10.0, places=6)
        self.assertAlmostEqual(trend.r_squared, 1.0, places=6)

    def test_flat_series_has_no_growth(self) -> None:
        trend = linear_trend([(0.0, 42.0), (1.0, 42.0), (2.0, 42.0)])
        self.assertIsNotNone(trend)
        self.assertAlmostEqual(trend.slope_per_day, 0.0, places=6)

    def test_too_few_points_return_none(self) -> None:
        self.assertIsNone(linear_trend([]))
        self.assertIsNone(linear_trend([(0.0, 1.0)]))


class DaysUntilThresholdTests(unittest.TestCase):
    def _rising(self, count: int = 8, start: float = 70.0, slope: float = 0.5):
        return [(float(index), start + slope * index) for index in range(count)]

    def test_credible_rising_series_predicts_crossing(self) -> None:
        # Value at day 7 is 73.5; 85% is (85 - 73.5) / 0.5 = 23 days away.
        self.assertEqual(days_until_threshold(self._rising(), 85.0), 23)

    def test_declining_series_is_never_forecast(self) -> None:
        points = [(float(index), 80.0 - 0.5 * index) for index in range(8)]
        self.assertIsNone(days_until_threshold(points, 85.0))

    def test_noisy_series_below_fit_gate_is_rejected(self) -> None:
        points = [(float(index), value) for index, value in enumerate([70.0, 78.0, 66.0, 80.0, 64.0, 82.0, 65.0, 79.0])]
        trend = linear_trend(points)
        self.assertLess(trend.r_squared, 0.5)
        self.assertIsNone(days_until_threshold(points, 85.0))

    def test_insufficient_samples_are_rejected(self) -> None:
        self.assertIsNone(days_until_threshold(self._rising(count=4), 85.0))

    def test_far_crossing_outside_horizon_is_rejected(self) -> None:
        points = [(float(index), 70.0 + 0.1 * index) for index in range(8)]
        self.assertIsNone(days_until_threshold(points, 85.0))
        self.assertEqual(days_until_threshold(points, 85.0, horizon_days=200), 143)

    def test_already_crossed_series_returns_none(self) -> None:
        points = [(float(index), 84.0 + 0.5 * index) for index in range(8)]
        self.assertIsNone(days_until_threshold(points, 85.0))


class ZScoreTests(unittest.TestCase):
    def test_notable_spike_is_scored(self) -> None:
        score = latest_zscore([10.0, 11.0, 9.0, 10.0, 12.0, 16.0])
        self.assertIsNotNone(score)
        self.assertAlmostEqual(score, 5.49, places=1)

    def test_constant_window_returns_none(self) -> None:
        self.assertIsNone(latest_zscore([10.0, 10.0, 10.0, 10.0, 10.0]))

    def test_short_window_returns_none(self) -> None:
        self.assertIsNone(latest_zscore([1.0, 2.0]))


class ForecastAssemblyTests(unittest.TestCase):
    def test_disk_forecast_from_rising_history(self) -> None:
        observations = [observation(days_ago=9 - index, disk=60.0 + 1.0 * index) for index in range(10)]
        forecasts = build_forecasts(observations)
        disk = next(forecast for forecast in forecasts if forecast.metric == "disk_used_percent")
        self.assertEqual(disk.days_remaining, 16)
        self.assertEqual(disk.samples, 10)
        self.assertAlmostEqual(disk.slope_per_day, 1.0, places=3)
        memory = next(forecast for forecast in forecasts if forecast.metric == "memory_used_percent")
        self.assertIsNone(memory.days_remaining)

    def test_malformed_timestamps_are_skipped(self) -> None:
        good = [observation(days_ago=5 - index, disk=60.0 + 1.0 * index) for index in range(6)]
        broken = Observation(
            timestamp="not-a-date",
            snapshot={"cpu": {"load_percent": 1.0}, "memory": {"used_percent": 50.0}, "disk": {"used_percent": 99.0}},
        )
        forecasts = build_forecasts([*good, broken])
        disk = next(forecast for forecast in forecasts if forecast.metric == "disk_used_percent")
        self.assertEqual(disk.samples, 6)
        self.assertEqual(disk.days_remaining, 20)

    def test_evidence_line_mentions_days_and_fit(self) -> None:
        forecast = MetricForecast(
            metric="disk_used_percent", threshold=85.0, days_remaining=12, slope_per_day=0.5, r_squared=0.9, samples=9
        )
        text = forecast_evidence(forecast)
        self.assertIn("12", text)
        self.assertIn("r²=0.90", text)
        self.assertIn("0.5", text)


if __name__ == "__main__":
    unittest.main()

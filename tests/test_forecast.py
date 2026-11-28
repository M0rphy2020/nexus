from __future__ import annotations

import unittest
from datetime import UTC, datetime, timedelta

from nexus.observability.forecast import (
    MetricForecast,
    build_forecasts,
    days_until_threshold,
    ewma,
    forecast_evidence,
    latest_zscore,
    linear_trend,
    slope_standard_error,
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
            metric="disk_used_percent", threshold=85.0, days_remaining=12, slope_per_day=0.5, r_squared=0.9, samples=9,
            days_low=9, days_high=17, momentum_per_day=0.48,
        )
        text = forecast_evidence(forecast)
        self.assertIn("12", text)
        self.assertIn("r²=0.90", text)
        self.assertIn("0.5", text)
        self.assertIn("95% range: 9–17 day(s)", text)
        self.assertIn("+0.48", text)

    def test_perfect_fit_has_degenerate_confidence_range(self) -> None:
        observations = [observation(days_ago=9 - index, disk=60.0 + 1.0 * index) for index in range(10)]
        forecasts = build_forecasts(observations)
        disk = next(forecast for forecast in forecasts if forecast.metric == "disk_used_percent")
        self.assertEqual(disk.days_remaining, 16)
        self.assertEqual(disk.days_low, 16)
        self.assertEqual(disk.days_high, 16)
        self.assertAlmostEqual(disk.momentum_per_day, 1.0, places=3)

    def test_noisy_credible_forecast_brackets_the_point_estimate(self) -> None:
        values = [70.0, 71.2, 72.1, 73.3, 74.2, 75.4, 76.1, 77.3]
        observations = [
            Observation(
                timestamp=(datetime(2026, 11, 20, 12, 0, tzinfo=UTC) + timedelta(days=index)).isoformat(),
                snapshot={"cpu": {"load_percent": 10.0}, "memory": {"used_percent": 50.0}, "disk": {"used_percent": value}},
            )
            for index, value in enumerate(values)
        ]
        forecasts = build_forecasts(observations)
        disk = next(forecast for forecast in forecasts if forecast.metric == "disk_used_percent")
        self.assertIsNotNone(disk.days_remaining)
        self.assertIsNotNone(disk.days_low)
        self.assertIsNotNone(disk.days_high)
        self.assertLessEqual(disk.days_low, disk.days_remaining)
        self.assertLessEqual(disk.days_remaining, disk.days_high)

    def test_ewma_smooths_recently_weighted(self) -> None:
        smoothed = ewma([10.0, 10.0, 10.0, 20.0, 20.0], alpha=0.7)
        self.assertEqual(smoothed[0], 10.0)
        self.assertGreater(smoothed[-1], 17.0)
        self.assertLess(smoothed[-1], 20.0)
        with self.assertRaises(ValueError):
            ewma([1.0], alpha=0.0)

    def test_slope_standard_error_is_zero_for_exact_lines(self) -> None:
        points = [(float(index), 10.0 + 0.5 * index) for index in range(6)]
        trend = linear_trend(points)
        error = slope_standard_error(points, trend)
        self.assertIsNotNone(error)
        self.assertAlmostEqual(error, 0.0, places=9)


if __name__ == "__main__":
    unittest.main()

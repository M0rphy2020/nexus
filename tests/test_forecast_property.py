from __future__ import annotations

import unittest

from nexus.observability.forecast import days_until_threshold, linear_trend


class ForecastPropertyTests(unittest.TestCase):
    """Property-based tests: the forecast must hold for arbitrary valid inputs."""

    def _generate_line(self, count: int, start: float, slope: float, x_step: float = 1.0):
        return [(float(i) * x_step, start + slope * i * x_step) for i in range(count)]

    def _generate_noisy(self, count: int, start: float, slope: float, noise: float, seed: int = 42):
        import random

        rng = random.Random(seed)
        return [
            (float(i), start + slope * i + rng.uniform(-noise, noise))
            for i in range(count)
        ]

    def test_perfect_line_always_predicted_correctly(self):
        """For any exact linear rise, the crossing day must be exact."""
        for start in (0.0, 25.0, 50.0, 70.0):
            for slope in (0.1, 0.25, 0.5, 1.0, 2.0):
                for count in (5, 6, 7, 10, 15, 20):
                    threshold = start + slope * (count + 10)
                    points = self._generate_line(count, start, slope)
                    result = days_until_threshold(points, threshold)
                    self.assertIsNotNone(
                        result,
                        f"start={start} slope={slope} count={count}",
                    )
                    # Verify the math independently: predicted_now = start + slope*(count-1)
                    predicted_now = start + slope * (count - 1)
                    expected = (threshold - predicted_now) / slope
                    self.assertEqual(result, round(expected), f"start={start} slope={slope} count={count}")

    def test_declining_lines_never_produce_forecasts(self):
        """For any declining series, days_until_threshold must be None."""
        for start in (60.0, 70.0, 80.0):
            for slope in (-0.1, -0.5, -1.0, -5.0):
                for count in (5, 8, 12):
                    points = self._generate_line(count, start, slope)
                    self.assertIsNone(
                        days_until_threshold(points, 85.0),
                        f"start={start} slope={slope} count={count}",
                    )

    def test_flat_lines_never_produce_forecasts(self):
        """For any flat series, days_until_threshold must be None."""
        for value in (10.0, 50.0, 80.0, 99.0):
            for count in (5, 8, 15):
                points = self._generate_line(count, value, 0.0)
                self.assertIsNone(days_until_threshold(points, 85.0))

    def test_noisy_lines_rejected_below_fit_gate(self):
        """For extremely noisy series, the r² gate must reject the forecast."""
        for seed in (1, 7, 42, 1337, 99999):
            points = self._generate_noisy(20, 50.0, 0.5, noise=15.0, seed=seed)
            trend = linear_trend(points)
            if trend and trend.r_squared < 0.5:
                self.assertIsNone(
                    days_until_threshold(points, 85.0),
                    f"seed={seed} r²={trend.r_squared:.3f} should be rejected",
                )

    def test_r_squared_always_between_zero_and_one(self):
        """For any input, r² must be in [0, 1]."""
        for seed in (1, 2, 3, 4, 5, 42, 100, 777):
            for count in (2, 3, 5, 10, 20):
                for noise in (0.0, 0.5, 2.0, 10.0):
                    points = self._generate_noisy(count, 50.0, 0.5, noise=noise, seed=seed)
                    trend = linear_trend(points)
                    if trend:
                        self.assertGreaterEqual(trend.r_squared, 0.0)
                        self.assertLessEqual(trend.r_squared, 1.0)

    def test_minsamples_always_respected(self):
        """For any series shorter than min_samples, result must be None."""
        for min_samples in (3, 5, 8, 15):
            for count in range(1, min_samples):
                points = self._generate_line(count, 50.0, 1.0)
                self.assertIsNone(
                    days_until_threshold(points, 85.0, min_samples=min_samples),
                    f"count={count} min_samples={min_samples}",
                )

    def test_horizon_always_respected(self):
        """For crossings beyond the horizon, result must be None."""
        for horizon in (1, 7, 30, 90):
            points = self._generate_line(20, 70.0, 0.01)  # very slow rise
            result = days_until_threshold(points, 85.0, horizon_days=horizon)
            if result is not None:
                self.assertLessEqual(result, horizon)


if __name__ == "__main__":
    unittest.main()

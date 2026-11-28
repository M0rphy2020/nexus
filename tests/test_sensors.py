from __future__ import annotations

import unittest
from unittest.mock import patch

from nexus.sensors.system import SensorError, collect_snapshot


class SensorPlatformTests(unittest.TestCase):
    def test_memory_sensor_failure_raises_clear_sensor_error(self) -> None:
        with patch("nexus.sensors.system._memory", side_effect=OSError("no telemetry source")):
            with self.assertRaises(SensorError) as context:
                collect_snapshot()
        self.assertIn("telemetry", str(context.exception))

    def test_sensor_error_is_a_runtime_error(self) -> None:
        self.assertTrue(issubclass(SensorError, RuntimeError))


if __name__ == "__main__":
    unittest.main()

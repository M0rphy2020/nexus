from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from nexus.config import DEFAULT_CONFIG, load_config


class ConfigTests(unittest.TestCase):
    def test_missing_file_returns_defaults(self) -> None:
        config = load_config(Path("Z:/definitely-missing/nexus.toml"))
        self.assertEqual(config, DEFAULT_CONFIG)

    def test_overrides_are_applied_and_gaps_keep_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "nexus.toml"
            path.write_text(
                "[doctor]\nmemory_warn_percent = 75\ndisk_warn_percent = 70\n\n"
                "[forecast]\nhorizon_days = 30\n",
                encoding="utf-8",
            )
            config = load_config(path)
        self.assertEqual(config.doctor.memory_warn_percent, 75)
        self.assertEqual(config.doctor.disk_warn_percent, 70)
        self.assertEqual(config.doctor.cpu_warn_percent, DEFAULT_CONFIG.doctor.cpu_warn_percent)
        self.assertEqual(config.forecast.horizon_days, 30)
        self.assertEqual(config.trends, DEFAULT_CONFIG.trends)

    def test_unknown_key_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "nexus.toml"
            path.write_text("[doctor]\nmemory_warning_percent = 75\n", encoding="utf-8")
            with self.assertRaises(ValueError) as context:
                load_config(path)
        self.assertIn("unknown config key: doctor.memory_warning_percent", str(context.exception))

    def test_wrong_type_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "nexus.toml"
            path.write_text('[forecast]\nhorizon_days = "soon"\n', encoding="utf-8")
            with self.assertRaises(ValueError) as context:
                load_config(path)
        self.assertIn("forecast.horizon_days must be an integer", str(context.exception))

    def test_boolean_values_are_rejected_for_numeric_fields(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "nexus.toml"
            path.write_text("[forecast]\nhorizon_days = true\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                load_config(path)

    def test_integer_toml_values_are_accepted_for_float_fields(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "nexus.toml"
            path.write_text("[doctor]\nmemory_warn_percent = 80\n", encoding="utf-8")
            config = load_config(path)
        self.assertEqual(config.doctor.memory_warn_percent, 80)

    def test_nexus_config_env_selects_the_file(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "nexus.toml"
            path.write_text("[forecast]\nhorizon_days = 45\n", encoding="utf-8")
            with patch.dict(os.environ, {"NEXUS_CONFIG": str(path)}):
                config = load_config()
        self.assertEqual(config.forecast.horizon_days, 45)


if __name__ == "__main__":
    unittest.main()

from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

from nexus.plugins.api import PLUGIN_API_VERSION, PluginContext, PluginRegistry


class ExamplePluginContractTests(unittest.TestCase):
    """Validates the shipped example plugin against the public plugin contract."""

    def _load_example(self):
        path = Path(__file__).resolve().parents[1] / "examples" / "plugins" / "disk_quoter.py"
        spec = importlib.util.spec_from_file_location("disk_quoter_example", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_example_plugin_honors_the_contract(self):
        module = self._load_example()
        self.assertEqual(module.manifest.api_version, PLUGIN_API_VERSION)
        self.assertTrue(module.manifest.name)
        self.assertEqual(module.manifest.capabilities, ("diagnostic",))

        registry = PluginRegistry()
        module.register(PluginContext(registry=registry))
        registered = registry.get("diagnostic")
        self.assertIn("disk-quoter/capacity-note", registered)
        self.assertEqual(registry.summary()["diagnostic"], 1)

    def test_duplicate_registration_is_still_rejected(self):
        module = self._load_example()
        registry = PluginRegistry()
        context = PluginContext(registry=registry)
        module.register(context)
        with self.assertRaises(ValueError):
            module.register(context)


if __name__ == "__main__":
    unittest.main()

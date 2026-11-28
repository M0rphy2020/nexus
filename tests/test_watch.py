from __future__ import annotations

import contextlib
import io
import unittest
from unittest.mock import patch

from nexus.core.models import CpuSnapshot, DiskSnapshot, MemorySnapshot, NetworkInterface, SystemSnapshot
from nexus.sensors.processes import ProcessSample
from nexus.sensors.system import SensorError
from nexus.services.systemd import ServiceSnapshot, SystemdError
from nexus.watch import _collect_frame, _glyphs, render_frame, run_watch


def _snapshot() -> SystemSnapshot:
    return SystemSnapshot(
        hostname="nexus-host",
        platform="Linux",
        kernel="6.17.1-cachyos",
        python_version="3.13.7",
        cpu=CpuSnapshot(load_percent=12.5, logical_cores=16),
        memory=MemorySnapshot(total_bytes=160000, available_bytes=90000, used_percent=43.75),
        disk=DiskSnapshot(path="/", total_bytes=1000000, free_bytes=400000, used_percent=60.0),
        network=(NetworkInterface(name="enp0s3", rx_bytes=1234, tx_bytes=5678),),
    )


def _services():
    return [
        ServiceSnapshot("example.service", "loaded", "failed", "failed", "Example", "disabled"),
        ServiceSnapshot("ok.service", "loaded", "active", "running", "Ok", "enabled"),
    ]


class WatchTests(unittest.TestCase):
    def _patched_collectors(self):
        return [
            patch("nexus.watch.collect_snapshot", return_value=_snapshot()),
            patch("nexus.watch.inspect_services", return_value=_services()),
            patch("nexus.watch.inspect_updates", return_value=[]),
            patch("nexus.watch.detect_package_backend", return_value=None),
            patch("nexus.watch.collect_processes", return_value=[ProcessSample(1234, "firefox", 12.5, 4.2)]),
            patch("nexus.watch.read_observations", return_value=[]),
        ]

    def test_frame_renders_all_sections(self):
        stack = contextlib.ExitStack()
        for patcher in self._patched_collectors():
            stack.enter_context(patcher)
        try:
            frame = _collect_frame()
        finally:
            stack.close()
        text = render_frame(frame)
        self.assertIn("NEXUS watch", text)
        self.assertIn("nexus-host", text)
        self.assertIn("CPU", text)
        self.assertIn("TOP CPU", text)
        self.assertIn("firefox", text)
        self.assertIn("example.service", text)
        self.assertIn("HEALTH", text)
        self.assertEqual(frame["health"], "healthy")

    def test_frame_tolerates_missing_telemetry(self):
        with contextlib.ExitStack() as stack:
            stack.enter_context(patch("nexus.watch.collect_snapshot", side_effect=SensorError("no /proc")))
            stack.enter_context(patch("nexus.watch.inspect_services", side_effect=SystemdError("unavailable")))
            stack.enter_context(patch("nexus.watch.inspect_updates", side_effect=RuntimeError("no backend")))
            stack.enter_context(patch("nexus.watch.collect_processes", side_effect=RuntimeError("no ps")))
            frame = _collect_frame()
        self.assertIsNone(frame["snapshot"])
        self.assertEqual(len(frame["errors"]), 4)
        text = render_frame(frame)
        self.assertIn("telemetry unavailable", text)
        self.assertIn("SERVICES unavailable", text)

    def test_run_once_renders_and_exits_cleanly(self):
        output = io.StringIO()
        stack = contextlib.ExitStack()
        for patcher in self._patched_collectors():
            stack.enter_context(patcher)
        try:
            with contextlib.redirect_stdout(output):
                code = run_watch(once=True)
        finally:
            stack.close()
        self.assertEqual(code, 0)
        self.assertIn("NEXUS watch", output.getvalue())

    def test_glyphs_fall_back_to_ascii_for_non_utf_consoles(self):
        with patch("sys.stdout", new=io.StringIO()):  # StringIO has no encoding attribute
            glyphs = _glyphs()
        self.assertEqual(glyphs["fill"], "#")
        self.assertEqual(glyphs["line"], "-")

    def test_glyphs_use_unicode_on_utf_consoles(self):
        class FakeUtfConsole(io.TextIOBase):
            encoding = "UTF-8"

        with patch("sys.stdout", new=FakeUtfConsole()):
            glyphs = _glyphs()
        self.assertEqual(glyphs["fill"], "█")
        self.assertEqual(glyphs["line"], "─")


if __name__ == "__main__":
    unittest.main()

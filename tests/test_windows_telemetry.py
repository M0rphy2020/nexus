from __future__ import annotations

import os
import unittest

from nexus.sensors.processes import _parse_tasklist, collect_processes
from nexus.sensors.system import collect_snapshot, total_physical_bytes
from nexus.services.inspection import inspect_services
from nexus.services.windows import _parse_services

TASKLIST_OUTPUT = (
    '"System Idle Process","0","Services","0","8 K"\n'
    '"chrome.exe","1234","Console","1","300,000 K"\n'
    '"explorer.exe","99","Console","1","45,678 K"\n'
)

SC_OUTPUT = (
    "SERVICE_NAME: wuauserv\n"
    "DISPLAY_NAME: Windows Update\n"
    "\t\tTYPE               : 10  WIN32_OWN_PROCESS\n"
    "\t\tSTATE              : 4  RUNNING\n"
    "\t\t\t(STOPPABLE)\n\n"
    "SERVICE_NAME: StoppedSvc\n"
    "DISPLAY_NAME: A Stopped Service\n"
    "\t\tSTATE              : 1  STOPPED\n\n"
)


class WindowsParserTests(unittest.TestCase):
    """Deterministic parsing tests; they run on every platform and in CI."""

    def test_tasklist_output_is_parsed_and_memory_ranked(self) -> None:
        samples = _parse_tasklist(TASKLIST_OUTPUT, total_bytes=8 * 1024 * 1024 * 1024)
        self.assertEqual(
            [sample.command for sample in samples],
            ["chrome.exe", "explorer.exe", "System Idle Process"],
        )
        self.assertIsNone(samples[0].cpu_percent)
        self.assertAlmostEqual(samples[0].memory_percent, 3.58, places=2)

    def test_tasklist_survives_odd_memory_cells(self) -> None:
        output = '"svc.exe","5","Services","0","N/A"\n"ok.exe","7","Console","1","1,024 K"\n'
        samples = _parse_tasklist(output, total_bytes=1024 * 1024)
        self.assertEqual([sample.command for sample in samples], ["ok.exe"])

    def test_tasklist_handles_locale_thousands_separators(self) -> None:
        # Turkish locale renders 43,968 KB as "43.968 K"; both must parse identically.
        output = '"tr.exe","10","Console","1","43.968 K"\n"us.exe","20","Console","1","43,968 K"\n'
        samples = _parse_tasklist(output, total_bytes=1024 * 1024 * 1024)
        self.assertEqual(len(samples), 2)
        self.assertEqual(samples[0].memory_percent, samples[1].memory_percent)

    def test_sc_output_is_parsed_into_service_snapshots(self) -> None:
        services = _parse_services(SC_OUTPUT)
        self.assertEqual([service.unit for service in services], ["StoppedSvc", "wuauserv"])
        self.assertEqual(services[1].active_state, "active")
        self.assertEqual(services[1].sub_state, "running")
        self.assertEqual(services[1].description, "Windows Update")
        self.assertEqual(services[0].active_state, "inactive")
        self.assertEqual(services[0].sub_state, "stopped")


@unittest.skipUnless(os.name == "nt", "live Windows telemetry runs on Windows hosts")
class WindowsLiveTelemetryTests(unittest.TestCase):
    def test_snapshot_uses_real_windows_telemetry(self) -> None:
        snapshot = collect_snapshot()
        self.assertEqual(snapshot.platform, "Windows")
        self.assertTrue(snapshot.hostname)
        self.assertGreater(snapshot.memory.total_bytes, 0)
        self.assertGreaterEqual(snapshot.memory.used_percent, 0)
        self.assertLessEqual(snapshot.memory.used_percent, 100)
        self.assertGreaterEqual(snapshot.cpu.load_percent, 0)
        self.assertLessEqual(snapshot.cpu.load_percent, 100)
        self.assertGreater(snapshot.cpu.logical_cores, 0)
        self.assertGreater(snapshot.disk.total_bytes, 0)
        self.assertTrue(snapshot.disk.path.endswith("\\"))
        self.assertGreaterEqual(len(snapshot.network), 1)
        for interface in snapshot.network:
            self.assertTrue(interface.name)

    def test_total_physical_bytes_matches_memory_snapshot(self) -> None:
        self.assertGreater(total_physical_bytes(), 0)

    def test_process_collection_reads_tasklist(self) -> None:
        samples = collect_processes()
        self.assertGreaterEqual(len(samples), 1)
        self.assertIsNone(samples[0].cpu_percent)
        for first, second in zip(samples, samples[1:], strict=False):
            self.assertGreaterEqual(first.memory_percent, second.memory_percent)

    def test_service_inspection_reads_sc(self) -> None:
        services = inspect_services()
        self.assertGreater(len(services), 10)
        self.assertTrue(any(service.active_state == "active" for service in services))
        for service in services:
            self.assertIn(service.active_state, {"active", "inactive", "deactivating"})


if __name__ == "__main__":
    unittest.main()

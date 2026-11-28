from __future__ import annotations

import subprocess
import unittest

from nexus.sensors.processes import (
    ProcessInspectionError,
    ProcessSample,
    _collect_processes_ps,
    collect_processes,
    top_by_memory,
)

PS_OUTPUT = (
    "  PID COMMAND         %CPU %MEM\n"
    "    1 systemd           0.0  0.1\n"
    " 1234 firefox          12.5  4.2\n"
    "  999 kworker/0:1       0.5  0.0\n"
)


class ProcessSensorTests(unittest.TestCase):
    def test_processes_are_parsed_and_sorted_by_cpu(self) -> None:
        result = subprocess.CompletedProcess([], 0, PS_OUTPUT, "")
        samples = _collect_processes_ps(lambda command: result)
        self.assertEqual([sample.command for sample in samples], ["firefox", "kworker/0:1", "systemd"])
        self.assertEqual(samples[0].pid, 1234)
        self.assertEqual(samples[0].cpu_percent, 12.5)
        self.assertEqual(samples[0].memory_percent, 4.2)

    def test_malformed_lines_are_skipped(self) -> None:
        output = "  PID COMMAND %CPU %MEM\n garbage line \n 7 zoom 5.0 1.0\n"
        result = subprocess.CompletedProcess([], 0, output, "")
        samples = _collect_processes_ps(lambda command: result)
        self.assertEqual([sample.command for sample in samples], ["zoom"])

    def test_unexpected_exit_code_raises(self) -> None:
        result = subprocess.CompletedProcess([], 1, "", "ps failed")
        with self.assertRaises(ProcessInspectionError):
            collect_processes(lambda command: result)

    def test_missing_ps_binary_is_wrapped(self) -> None:
        def missing(command):
            raise FileNotFoundError("ps not found")

        with self.assertRaises(ProcessInspectionError):
            collect_processes(missing)

    def test_top_by_memory_resorts_samples(self) -> None:
        samples = [ProcessSample(1, "a", 50.0, 1.0), ProcessSample(2, "b", 1.0, 30.0)]
        self.assertEqual([sample.command for sample in top_by_memory(samples, 1)], ["b"])


if __name__ == "__main__":
    unittest.main()

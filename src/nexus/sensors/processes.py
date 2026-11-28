"""Read-only process inspection for resource diagnosis.

Linux uses `ps -eo` (with CPU and memory percentages). On Windows the
process table is read from `tasklist`; per-process CPU percentage is not
reported there, so `cpu_percent` is `None` and samples are ranked by memory.
"""

from __future__ import annotations

import csv
import io
import os
import re
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass

from nexus.sensors.system import total_physical_bytes

CommandRunner = Callable[[Sequence[str]], subprocess.CompletedProcess[str]]

PS_COMMAND = ("ps", "-eo", "pid,comm,pcpu,pmem", "--sort=-pcpu")
TASKLIST_COMMAND = ("tasklist", "/fo", "csv", "/nh")


class ProcessInspectionError(RuntimeError):
    """Raised when process inspection cannot be completed safely."""


@dataclass(frozen=True)
class ProcessSample:
    """One read-only sample from the system process table."""

    pid: int
    command: str
    cpu_percent: float | None
    memory_percent: float

    def to_dict(self) -> dict:
        return asdict(self)


def format_percent(value: float | None) -> str:
    """Render a percentage, or an explicit n/a when the platform cannot report it."""
    return "n/a" if value is None else f"{value:.1f}%"


def _run_ps(command: Sequence[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(list(command), check=False, capture_output=True, text=True, timeout=10)


def _run_tasklist(command: Sequence[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(list(command), check=False, capture_output=True, text=True, encoding="oem", timeout=30)


def collect_processes(runner: CommandRunner | None = None) -> list[ProcessSample]:
    """Collect a read-only process table snapshot, ranked by the strongest signal available."""
    if os.name == "nt":
        return _collect_processes_windows(runner)
    return _collect_processes_ps(runner)


def _collect_processes_ps(runner: CommandRunner | None = None) -> list[ProcessSample]:
    """Collect the Linux `ps` table sorted by CPU usage."""
    try:
        result = (runner or _run_ps)(PS_COMMAND)
    except (OSError, subprocess.SubprocessError) as exc:
        raise ProcessInspectionError(f"unable to run ps: {exc}") from exc
    if result.returncode != 0:
        detail = result.stderr.strip() or "ps returned an unexpected exit code"
        raise ProcessInspectionError(detail)

    samples: list[ProcessSample] = []
    for line in result.stdout.splitlines():
        parts = line.split()
        if len(parts) < 4 or not parts[0].isdigit():
            continue
        try:
            samples.append(
                ProcessSample(
                    pid=int(parts[0]),
                    command=" ".join(parts[1:-2]),
                    cpu_percent=float(parts[-2]),
                    memory_percent=float(parts[-1]),
                )
            )
        except ValueError:
            continue
    samples.sort(key=lambda sample: sample.cpu_percent, reverse=True)
    return samples


def _memory_kb(text: str) -> int | None:
    """Extract the kilobyte count from a tasklist memory cell, locale-agnostic.

    Turkish and several other locales use '.' as the thousands separator
    ("43.968 K"), while others use ',' ("43,968 K"). Keep digits only.
    """
    digits = re.sub(r"[^0-9]", "", text)
    return int(digits) if digits else None


def _parse_tasklist(output: str, total_bytes: int) -> list[ProcessSample]:
    """Parse `tasklist /fo csv /nh` output into memory-ranked samples."""
    samples: list[ProcessSample] = []
    for row in csv.reader(io.StringIO(output)):
        if len(row) < 5 or not row[1].isdigit():
            continue
        memory_kb = _memory_kb(row[4])
        if memory_kb is None:
            continue
        memory_bytes = memory_kb * 1024
        memory_percent = 0.0 if total_bytes == 0 else memory_bytes / total_bytes * 100
        samples.append(
            ProcessSample(
                pid=int(row[1]),
                command=row[0],
                cpu_percent=None,
                memory_percent=round(memory_percent, 2),
            )
        )
    samples.sort(key=lambda sample: sample.memory_percent, reverse=True)
    return samples


def _collect_processes_windows(runner: CommandRunner | None = None) -> list[ProcessSample]:
    """Collect the Windows process table via tasklist (CPU percentage is not reported)."""
    try:
        result = (runner or _run_tasklist)(TASKLIST_COMMAND)
    except (OSError, subprocess.SubprocessError) as exc:
        raise ProcessInspectionError(f"unable to run tasklist: {exc}") from exc
    if result.returncode != 0:
        detail = result.stderr.strip() or "tasklist returned an unexpected exit code"
        raise ProcessInspectionError(detail)
    return _parse_tasklist(result.stdout, total_physical_bytes())


def top_by_memory(samples: list[ProcessSample], limit: int) -> list[ProcessSample]:
    """Return the highest-memory samples from an already collected snapshot."""
    return sorted(samples, key=lambda sample: sample.memory_percent, reverse=True)[:limit]

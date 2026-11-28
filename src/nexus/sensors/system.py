"""Read-only system telemetry sensors.

Linux is the primary platform (``/proc`` and ``/sys``). Windows is supported
for read-only telemetry so the platform can be developed and demonstrated on
workstations: memory via ``GlobalMemoryStatusEx``, CPU via ``GetSystemTimes``,
disk via the system drive, and interface counters via ``GetIfTable`` — all
through the standard library. Mutating engines remain Linux-only and fail
closed everywhere else.
"""

import ctypes
import os
import platform
import shutil
import time
from pathlib import Path

from nexus.core.models import (
    CpuSnapshot,
    DiskSnapshot,
    MemorySnapshot,
    NetworkInterface,
    SystemSnapshot,
)


class SensorError(RuntimeError):
    """Raised when required telemetry sources are unavailable."""


def _meminfo() -> dict[str, int]:
    values: dict[str, int] = {}
    for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
        key, value = line.split(":", 1)
        values[key] = int(value.strip().split()[0]) * 1024
    return values


def _memory_linux() -> MemorySnapshot:
    values = _meminfo()
    total = values.get("MemTotal", 0)
    available = values.get("MemAvailable", values.get("MemFree", 0))
    used = 0.0 if total == 0 else (1 - available / total) * 100
    return MemorySnapshot(total, available, round(used, 2))


def _cpu_linux() -> CpuSnapshot:
    cores = os.cpu_count() or 1
    try:
        load = os.getloadavg()[0]
        percent = min(100.0, max(0.0, load / cores * 100))
    except (AttributeError, OSError):
        percent = 0.0
    return CpuSnapshot(round(percent, 2), cores)


def _disk_linux() -> DiskSnapshot:
    usage = shutil.disk_usage("/")
    used = 0.0 if usage.total == 0 else (usage.used / usage.total) * 100
    return DiskSnapshot("/", usage.total, usage.free, round(used, 2))


def _network_linux() -> tuple[NetworkInterface, ...]:
    base = Path("/sys/class/net")
    interfaces: list[NetworkInterface] = []
    if not base.exists():
        return ()
    for interface in sorted(base.iterdir()):
        stats = interface / "statistics"
        try:
            rx = int((stats / "rx_bytes").read_text().strip())
            tx = int((stats / "tx_bytes").read_text().strip())
        except (FileNotFoundError, ValueError):
            continue
        interfaces.append(NetworkInterface(interface.name, rx, tx))
    return tuple(interfaces)


class _MemoryStatusEx(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def _global_memory_status() -> _MemoryStatusEx:
    status = _MemoryStatusEx()
    status.dwLength = ctypes.sizeof(_MemoryStatusEx)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        raise OSError("GlobalMemoryStatusEx failed")
    return status


def _memory_windows() -> MemorySnapshot:
    status = _global_memory_status()
    return MemorySnapshot(
        total_bytes=int(status.ullTotalPhys),
        available_bytes=int(status.ullAvailPhys),
        used_percent=float(status.dwMemoryLoad),
    )


def _total_physical_bytes_windows() -> int:
    return int(_global_memory_status().ullTotalPhys)


def _system_times_windows() -> tuple[int, int]:
    """Return (idle, total) CPU time in 100ns units; total includes idle."""
    from ctypes import wintypes

    idle, kernel, user = wintypes.FILETIME(), wintypes.FILETIME(), wintypes.FILETIME()
    if not ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
        raise OSError("GetSystemTimes failed")

    def value(filetime: wintypes.FILETIME) -> int:
        return (filetime.dwHighDateTime << 32) | filetime.dwLowDateTime

    idle_time = value(idle)
    total_time = value(kernel) + value(user)  # kernel time includes idle time
    return idle_time, total_time


def _cpu_windows(interval: float = 0.15) -> CpuSnapshot:
    cores = os.cpu_count() or 1
    idle1, total1 = _system_times_windows()
    time.sleep(max(0.05, float(interval)))
    idle2, total2 = _system_times_windows()
    total_delta = total2 - total1
    percent = 0.0
    if total_delta > 0:
        percent = (1 - (idle2 - idle1) / total_delta) * 100
    percent = min(100.0, max(0.0, percent))
    return CpuSnapshot(round(percent, 2), cores)


def _disk_windows() -> DiskSnapshot:
    drive = os.environ.get("SYSTEMDRIVE", "C:").rstrip("\\/") + "\\"
    usage = shutil.disk_usage(drive)
    used = 0.0 if usage.total == 0 else (usage.used / usage.total) * 100
    return DiskSnapshot(drive, usage.total, usage.free, round(used, 2))


class _MibIfRow(ctypes.Structure):
    _fields_ = [
        ("wszName", ctypes.c_wchar * 256),
        ("dwIndex", ctypes.c_ulong),
        ("dwType", ctypes.c_ulong),
        ("dwMtu", ctypes.c_ulong),
        ("dwSpeed", ctypes.c_ulong),
        ("dwPhysAddrLen", ctypes.c_ulong),
        ("bPhysAddr", ctypes.c_ubyte * 8),
        ("dwAdminStatus", ctypes.c_ulong),
        ("dwOperStatus", ctypes.c_ulong),
        ("dwLastChange", ctypes.c_ulong),
        ("dwInOctets", ctypes.c_ulong),
        ("dwInUcastPkts", ctypes.c_ulong),
        ("dwInNUcastPkts", ctypes.c_ulong),
        ("dwInDiscards", ctypes.c_ulong),
        ("dwInErrors", ctypes.c_ulong),
        ("dwInUnknownProtos", ctypes.c_ulong),
        ("dwOutOctets", ctypes.c_ulong),
        ("dwOutUcastPkts", ctypes.c_ulong),
        ("dwOutNUcastPkts", ctypes.c_ulong),
        ("dwOutDiscards", ctypes.c_ulong),
        ("dwOutErrors", ctypes.c_ulong),
        ("dwOutQLen", ctypes.c_ulong),
        ("dwDescrLen", ctypes.c_ulong),
        ("bDescr", ctypes.c_ubyte * 256),
    ]


def _network_windows() -> tuple[NetworkInterface, ...]:
    size = ctypes.c_ulong(0)
    ctypes.windll.iphlpapi.GetIfTable(None, ctypes.byref(size), 0)
    if size.value == 0:
        return ()
    buffer = (ctypes.c_ubyte * size.value)()
    result = ctypes.windll.iphlpapi.GetIfTable(ctypes.cast(buffer, ctypes.c_void_p), ctypes.byref(size), 0)
    if result != 0:
        raise OSError(f"GetIfTable failed with code {result}")

    count = ctypes.c_ulong.from_buffer(buffer).value
    rows = (_MibIfRow * count).from_buffer(buffer, ctypes.sizeof(ctypes.c_ulong))
    interfaces: list[NetworkInterface] = []
    for row in rows:
        try:
            description = bytes(row.bDescr[: row.dwDescrLen]).decode("oem", errors="replace")
        except (IndexError, ValueError):
            description = ""
        name = description or row.wszName
        name = name.replace("\x00", " ").strip()
        if not name:
            continue
        interfaces.append(NetworkInterface(name, int(row.dwInOctets), int(row.dwOutOctets)))
    return tuple(sorted(interfaces, key=lambda interface: interface.name))


# ---------------------------------------------------------------------------
# Platform dispatch
# ---------------------------------------------------------------------------


def _memory() -> MemorySnapshot:
    if os.name == "nt":
        return _memory_windows()
    return _memory_linux()


def _cpu() -> CpuSnapshot:
    if os.name == "nt":
        return _cpu_windows()
    return _cpu_linux()


def _disk() -> DiskSnapshot:
    if os.name == "nt":
        return _disk_windows()
    return _disk_linux()


def _network() -> tuple[NetworkInterface, ...]:
    if os.name == "nt":
        return _network_windows()
    return _network_linux()


def total_physical_bytes() -> int:
    """Best-effort physical memory size in bytes (0 when unavailable)."""
    if os.name == "nt":
        try:
            return _total_physical_bytes_windows()
        except OSError:
            return 0
    try:
        return _meminfo().get("MemTotal", 0)
    except OSError:
        return 0


def collect_snapshot() -> SystemSnapshot:
    """Collect local, read-only system information."""
    try:
        memory = _memory()
    except OSError as exc:
        raise SensorError(
            "system telemetry is unavailable (memory sensor failed); NEXUS targets Linux systems for full functionality"
        ) from exc
    return SystemSnapshot(
        hostname=platform.node(),
        platform=platform.system(),
        kernel=platform.release(),
        python_version=platform.python_version(),
        cpu=_cpu(),
        memory=memory,
        disk=_disk(),
        network=_network(),
    )

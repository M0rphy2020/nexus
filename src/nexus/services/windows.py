"""Read-only Windows service inspection via sc.exe.

Windows support covers inspection only: `nexus service` actions remain
fail-closed because no supported Linux service manager exists there.
"""

from __future__ import annotations

import subprocess
from collections.abc import Callable, Sequence

from nexus.services.backend import ServiceInspectionError
from nexus.services.systemd import ServiceSnapshot

CommandRunner = Callable[[Sequence[str]], subprocess.CompletedProcess[str]]

SC_COMMAND = ("sc", "query", "state=", "all")

_STATE_MAP = {
    1: ("inactive", "stopped"),
    2: ("inactive", "start_pending"),
    3: ("deactivating", "stop_pending"),
    4: ("active", "running"),
    5: ("active", "continue_pending"),
    6: ("active", "paused"),
    7: ("active", "pause_pending"),
}


def _run_sc(command: Sequence[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(list(command), check=False, capture_output=True, text=True, encoding="oem", timeout=30)


def _parse_services(output: str) -> list[ServiceSnapshot]:
    """Parse `sc query state= all` output into read-only service snapshots."""
    services: list[ServiceSnapshot] = []
    unit: str | None = None
    description = ""
    state_code: int | None = None
    for line in output.splitlines():
        stripped = line.strip()
        if stripped.startswith("SERVICE_NAME:"):
            if unit is not None and state_code is not None:
                active_state, sub_state = _STATE_MAP.get(state_code, ("inactive", f"state {state_code}"))
                services.append(
                    ServiceSnapshot(
                        unit=unit,
                        load_state="loaded",
                        active_state=active_state,
                        sub_state=sub_state,
                        description=description,
                        enabled_state="unknown",
                    )
                )
            unit = stripped.split(":", 1)[1].strip()
            description = ""
            state_code = None
        elif stripped.startswith("DISPLAY_NAME:"):
            description = stripped.split(":", 1)[1].strip()
        elif stripped.startswith("STATE"):
            parts = stripped.split(":", 1)[-1].split()
            if parts and parts[0].isdigit():
                state_code = int(parts[0])
    if unit is not None and state_code is not None:
        active_state, sub_state = _STATE_MAP.get(state_code, ("inactive", f"state {state_code}"))
        services.append(
            ServiceSnapshot(
                unit=unit,
                load_state="loaded",
                active_state=active_state,
                sub_state=sub_state,
                description=description,
                enabled_state="unknown",
            )
        )
    return sorted(services, key=lambda service: service.unit)


def inspect_services_windows(runner: CommandRunner | None = None) -> list[ServiceSnapshot]:
    """Inspect Windows services without starting, stopping, or changing anything."""
    try:
        result = (runner or _run_sc)(SC_COMMAND)
    except (OSError, subprocess.SubprocessError) as exc:
        raise ServiceInspectionError(f"unable to run sc: {exc}") from exc
    if result.returncode != 0:
        detail = result.stderr.strip() or "sc query failed"
        raise ServiceInspectionError(detail)
    return _parse_services(result.stdout)

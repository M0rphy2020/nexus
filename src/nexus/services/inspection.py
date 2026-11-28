"""Platform-dispatching, read-only native service inspection."""

from __future__ import annotations

import os

from nexus.services.systemd import ServiceSnapshot
from nexus.services.systemd import inspect_services as _inspect_systemd
from nexus.services.windows import inspect_services_windows

CommandRunner = object  # re-exported for type-checkers; see systemd/windows modules


def inspect_services(runner=None) -> list[ServiceSnapshot]:
    """Inspect native services read-only: systemd on Linux, sc.exe on Windows."""
    if os.name == "nt":
        return inspect_services_windows(runner)
    return _inspect_systemd(runner)

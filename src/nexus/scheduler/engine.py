from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from nexus.scheduler.audit import DEFAULT_AUDIT_PATH, new_entry, write_entry
from nexus.scheduler.models import ScheduledJob
from nexus.scheduler.notifications import notify
from nexus.scheduler.store import ScheduleStore

ActionRunner = Callable[[str], tuple[bool, str]]
Notifier = Callable[[str, str], bool]


class Scheduler:
    """Evaluate due NEXUS jobs without executing arbitrary shell commands."""

    def __init__(
        self,
        store: ScheduleStore | None = None,
        action_runner: ActionRunner | None = None,
        notifier: Notifier | None = None,
        audit_path: Path = DEFAULT_AUDIT_PATH,
    ) -> None:
        self.store = store or ScheduleStore()
        self.action_runner = action_runner or (lambda action: (False, f"No runner for {action}"))
        self.notifier = notifier or notify
        self.audit_path = audit_path

    def run_due(self, now: datetime | None = None) -> list[tuple[ScheduledJob, bool, str]]:
        current = now or datetime.now(UTC)
        results: list[tuple[ScheduledJob, bool, str]] = []
        for job in self.store.load():
            if not job.due(current):
                continue
            try:
                success, message = self.action_runner(job.action)
            except Exception as exc:  # per-job boundary: one failing job must not stop the others
                success = False
                message = f"action runner failed: {exc}"
            updated = job.mark_run(current)
            self.store.update(updated)
            write_entry(
                new_entry(
                    job=job.name,
                    action=job.action,
                    success=success,
                    message=message,
                    timestamp=current,
                ),
                self.audit_path,
            )
            results.append((updated, success, message))
            if job.notify:
                title = f"NEXUS: {job.name}"
                self.notifier(title, message)
        return results

from __future__ import annotations

import json
import os
from pathlib import Path

from nexus.scheduler.models import ScheduledJob


class ScheduleStoreError(RuntimeError):
    """Raised when the schedule store cannot be read safely."""


class ScheduleStore:
    """Small JSON-backed store for user-owned NEXUS schedules."""

    def __init__(self, path: Path = Path(".nexus/schedules.json")) -> None:
        self.path = path

    def load(self) -> list[ScheduledJob]:
        if not self.path.exists():
            return []
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ScheduleStoreError(
                f"schedules file is unreadable: {self.path} ({exc}); fix or remove the file"
            ) from exc
        if not isinstance(payload, dict):
            raise ScheduleStoreError(f"schedules file has an unexpected format: {self.path}")

        jobs: list[ScheduledJob] = []
        for item in payload.get("jobs", []):
            try:
                jobs.append(ScheduledJob.from_dict(item))
            except (KeyError, TypeError, ValueError):
                # One malformed job must not disable the remaining schedule.
                continue
        return jobs

    def save(self, jobs: list[ScheduledJob]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"version": 1, "jobs": [job.to_dict() for job in jobs]}
        temporary = self.path.with_name(self.path.name + ".tmp")
        temporary.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        os.replace(temporary, self.path)  # atomic on POSIX and Windows

    def add(self, job: ScheduledJob) -> None:
        jobs = [item for item in self.load() if item.name != job.name]
        jobs.append(job)
        self.save(jobs)

    def remove(self, name: str) -> bool:
        jobs = self.load()
        remaining = [item for item in jobs if item.name != name]
        if len(remaining) == len(jobs):
            return False
        self.save(remaining)
        return True

    def update(self, job: ScheduledJob) -> None:
        jobs = self.load()
        for index, item in enumerate(jobs):
            if item.name == job.name:
                jobs[index] = job
                self.save(jobs)
                return
        raise KeyError(job.name)

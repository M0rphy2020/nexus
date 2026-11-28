from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from nexus.diagnostics.lifecycle import read_states, set_status


class IncidentLifecycleTests(unittest.TestCase):
    def _db(self, directory: str) -> Path:
        return Path(directory) / "incidents.db"

    def test_status_round_trip_and_update(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            db = self._db(directory)
            state = set_status("incident:storage:disk-capacity-forecast", "acknowledged", note="operator seen", path=db)
            self.assertEqual(state.status, "acknowledged")
            states = read_states(db)
            self.assertEqual(states["incident:storage:disk-capacity-forecast"].status, "acknowledged")
            self.assertEqual(states["incident:storage:disk-capacity-forecast"].note, "operator seen")

            updated = set_status("incident:storage:disk-capacity-forecast", "resolved", path=db)
            self.assertEqual(updated.status, "resolved")
            self.assertEqual(read_states(db)["incident:storage:disk-capacity-forecast"].status, "resolved")

    def test_invalid_status_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(ValueError):
                set_status("incident:x", "closed", path=self._db(directory))

    def test_empty_incident_id_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(ValueError):
                set_status("   ", "acknowledged", path=self._db(directory))

    def test_missing_database_reads_as_empty(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(read_states(self._db(directory)), {})


if __name__ == "__main__":
    unittest.main()

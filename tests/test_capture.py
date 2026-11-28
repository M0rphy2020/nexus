from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from nexus.capture.manager import CaptureBackend, CaptureManager
from nexus.capture.models import CaptureSession, CaptureState
from nexus.capture.policy import CapturePolicy
from nexus.capture.storage import list_sessions


class FakeCaptureBackend(CaptureBackend):
    name = "fake"

    def available(self) -> bool:
        return True

    def start(self, session: CaptureSession) -> CaptureSession:
        return CaptureSession(session.session_id, CaptureState.RECORDING, session.started_at, session.storage_path)

    def pause(self, session: CaptureSession) -> CaptureSession:
        return CaptureSession(session.session_id, CaptureState.PAUSED, session.started_at, session.storage_path)

    def resume(self, session: CaptureSession) -> CaptureSession:
        return CaptureSession(session.session_id, CaptureState.RECORDING, session.started_at, session.storage_path)

    def stop(self, session: CaptureSession) -> CaptureSession:
        return CaptureSession(session.session_id, CaptureState.OFF, session.started_at, session.storage_path)


class CaptureManagerTests(unittest.TestCase):
    def test_capture_is_disabled_by_default(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            manager = CaptureManager(policy=CapturePolicy(storage_root=Path(tmp)), backend=FakeCaptureBackend())
            with self.assertRaises(PermissionError):
                manager.start()

    def test_lifecycle_is_explicit_and_persisted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            manager = CaptureManager(
                policy=CapturePolicy(enabled=True, storage_root=Path(tmp)),
                backend=FakeCaptureBackend(),
            )
            session = manager.start()
            self.assertEqual(session.state, CaptureState.RECORDING)
            self.assertEqual(manager.pause().state, CaptureState.PAUSED)
            self.assertEqual(manager.resume().state, CaptureState.RECORDING)
            self.assertEqual(manager.stop().state, CaptureState.OFF)
            self.assertEqual(len(manager.list()), 4)

    def test_unavailable_backend_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            manager = CaptureManager(policy=CapturePolicy(enabled=True, storage_root=Path(tmp)))
            with self.assertRaisesRegex(RuntimeError, "no safe screen capture backend"):
                manager.start()

    def test_list_sessions_skips_corrupt_metadata_lines(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            metadata = root / "sessions.jsonl"
            valid = json.dumps(
                {
                    "session_id": "s1",
                    "state": "recording",
                    "started_at": "2026-09-16T12:00:00+00:00",
                    "storage_path": str(root / "s1"),
                }
            )
            metadata.write_text("corrupt-line\n" + valid + "\n", encoding="utf-8")
            sessions = list_sessions(root)
            self.assertEqual(len(sessions), 1)
            self.assertEqual(sessions[0].session_id, "s1")


if __name__ == "__main__":
    unittest.main()

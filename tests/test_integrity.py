from __future__ import annotations

import unittest

from nexus.audit.integrity import build_chain_hashes, compute_entry_hash, verify_chain


class AuditIntegrityTests(unittest.TestCase):
    def _entries(self):
        return [
            {"action": "restart", "service": "a.service", "result": "success"},
            {"action": "stop", "service": "b.service", "result": "failed"},
            {"action": "start", "service": "c.service", "result": "success"},
        ]

    def test_valid_chain_verifies(self) -> None:
        entries = self._entries()
        hashes = build_chain_hashes(entries)
        self.assertTrue(verify_chain(entries, hashes))
        self.assertEqual(len(hashes), 3)

    def test_tampered_entry_fails_verification(self) -> None:
        entries = self._entries()
        hashes = build_chain_hashes(entries)
        entries[1]["result"] = "tampered"
        self.assertFalse(verify_chain(entries, hashes))

    def test_missing_entry_fails_verification(self) -> None:
        entries = self._entries()
        hashes = build_chain_hashes(entries)
        self.assertFalse(verify_chain(entries[:2], hashes))

    def test_empty_chain_is_valid(self) -> None:
        self.assertTrue(verify_chain([], []))

    def test_chain_hashes_are_deterministic(self) -> None:
        hashes1 = build_chain_hashes(self._entries())
        hashes2 = build_chain_hashes(self._entries())
        self.assertEqual(hashes1, hashes2)

    def test_different_previous_hash_changes_link(self) -> None:
        entry = {"action": "test"}
        hash1 = compute_entry_hash(entry, "genesis")
        hash2 = compute_entry_hash(entry, "different")
        self.assertNotEqual(hash1, hash2)

    def test_property_chain_always_detects_tampering(self) -> None:
        """For any entry modified at any position, the chain must break."""
        import copy
        import random

        rng = random.Random(42)
        for trial in range(50):
            count = rng.randint(3, 15)
            entries = [{"action": f"action-{i}", "result": rng.choice(["success", "failed"])} for i in range(count)]
            hashes = build_chain_hashes(entries)
            self.assertTrue(verify_chain(entries, hashes))

            tamper_index = rng.randrange(count)
            tampered = copy.deepcopy(entries)
            tampered[tamper_index]["result"] = "TAMPERED"
            self.assertFalse(
                verify_chain(tampered, hashes),
                f"trial={trial} tamper_index={tamper_index}",
            )


if __name__ == "__main__":
    unittest.main()

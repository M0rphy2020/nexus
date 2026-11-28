"""Hash-chain integrity for NEXUS audit logs.

Every audit entry carries the SHA-256 of its predecessor, forming a chain
that makes silent tampering detectable: modify one entry and every
subsequent link no longer matches.
"""

from __future__ import annotations

import hashlib
import json


def compute_entry_hash(entry_data: dict, previous_hash: str) -> str:
    """Compute the SHA-256 chain link for one audit entry."""
    payload = json.dumps(entry_data, sort_keys=True) + previous_hash
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def verify_chain(entries: list[dict], hashes: list[str]) -> bool:
    """Verify that every entry's hash matches the chain recomputed from the previous."""
    if len(entries) != len(hashes):
        return False
    previous = "genesis"
    for entry, stored_hash in zip(entries, hashes, strict=True):
        expected = compute_entry_hash(entry, previous)
        if expected != stored_hash:
            return False
        previous = stored_hash
    return True


def build_chain_hashes(entries: list[dict]) -> list[str]:
    """Compute the full chain of hashes for a list of entries."""
    previous = "genesis"
    hashes: list[str] = []
    for entry in entries:
        current = compute_entry_hash(entry, previous)
        hashes.append(current)
        previous = current
    return hashes

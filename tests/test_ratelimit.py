from __future__ import annotations

import time
import unittest

from nexus.server.ratelimit import TokenBucket


class TokenBucketTests(unittest.TestCase):
    def test_allows_burst_then_limits(self) -> None:
        bucket = TokenBucket(rate=1.0, burst=3)
        self.assertTrue(bucket.allow("client-1"))
        self.assertTrue(bucket.allow("client-1"))
        self.assertTrue(bucket.allow("client-1"))
        self.assertFalse(bucket.allow("client-1"))

    def test_refills_over_time(self) -> None:
        bucket = TokenBucket(rate=100.0, burst=1)
        self.assertTrue(bucket.allow("c"))
        self.assertFalse(bucket.allow("c"))
        time.sleep(0.05)
        self.assertTrue(bucket.allow("c"))

    def test_clients_are_isolated(self) -> None:
        bucket = TokenBucket(rate=1.0, burst=1)
        self.assertTrue(bucket.allow("a"))
        self.assertFalse(bucket.allow("a"))
        self.assertTrue(bucket.allow("b"))

    def test_retry_after_is_positive_when_limited(self) -> None:
        bucket = TokenBucket(rate=1.0, burst=1)
        bucket.allow("c")
        self.assertFalse(bucket.allow("c"))
        self.assertGreater(bucket.retry_after("c"), 0.0)

    def test_invalid_config_rejected(self) -> None:
        with self.assertRaises(ValueError):
            TokenBucket(rate=0)
        with self.assertRaises(ValueError):
            TokenBucket(rate=1, burst=0)


if __name__ == "__main__":
    unittest.main()

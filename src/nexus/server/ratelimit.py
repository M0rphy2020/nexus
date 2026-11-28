"""Token-bucket rate limiting for the NEXUS web console.

Limits are per client IP. The bucket refills at `rate` requests per second
with a `burst` capacity, so a single dashboard refresh does not trip the
limiter but a script hammering the API does.
"""

from __future__ import annotations

import threading
import time


class TokenBucket:
    """Thread-safe token bucket: rate limits without external dependencies."""

    def __init__(self, rate: float = 10.0, burst: int = 20) -> None:
        if rate <= 0 or burst < 1:
            raise ValueError("rate must be positive and burst must be at least 1")
        self.rate = float(rate)
        self.burst = float(burst)
        self._lock = threading.Lock()
        self._tokens: dict[str, float] = {}
        self._last: dict[str, float] = {}

    def allow(self, key: str) -> bool:
        """Return True if the request is allowed, False if rate-limited."""
        now = time.monotonic()
        with self._lock:
            tokens = self._tokens.get(key, self.burst)
            last = self._last.get(key, now)
            tokens = min(self.burst, tokens + (now - last) * self.rate)
            if tokens < 1.0:
                self._tokens[key] = tokens
                self._last[key] = now
                return False
            self._tokens[key] = tokens - 1.0
            self._last[key] = now
            return True

    def retry_after(self, key: str) -> float:
        """Seconds until the client may retry (0 if allowed right now)."""
        with self._lock:
            tokens = self._tokens.get(key, self.burst)
            if tokens >= 1.0:
                return 0.0
            return (1.0 - tokens) / self.rate

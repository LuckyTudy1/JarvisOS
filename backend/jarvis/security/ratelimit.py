"""Token-bucket rate limiting keyed by client/action."""

from __future__ import annotations

import threading
import time


class RateLimiter:
    def __init__(self, rate_per_second: float, burst: float | None = None, max_keys: int = 10_000):
        self.rate = float(rate_per_second)
        self.burst = float(burst if burst is not None else max(1.0, rate_per_second * 2))
        self._buckets: dict[str, tuple[float, float]] = {}
        self._lock = threading.Lock()
        self._max_keys = max_keys

    def allow(self, key: str, cost: float = 1.0, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        with self._lock:
            tokens, last = self._buckets.get(key, (self.burst, now))
            tokens = min(self.burst, tokens + (now - last) * self.rate)
            if tokens >= cost:
                self._buckets[key] = (tokens - cost, now)
                return True
            self._buckets[key] = (tokens, now)
            if len(self._buckets) > self._max_keys:
                self._buckets.pop(next(iter(self._buckets)))
            return False

    def retry_after(self, key: str, cost: float = 1.0) -> float:
        with self._lock:
            tokens, _ = self._buckets.get(key, (self.burst, time.monotonic()))
        missing = max(0.0, cost - tokens)
        return missing / self.rate if self.rate else 60.0

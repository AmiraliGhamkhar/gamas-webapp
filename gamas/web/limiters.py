"""Per-IP sliding-window request budgets for the web surface.

One instance lives inside each WSGI app, so it is scoped to a worker
process: a multi-process deployment gets the budget per process. Keys are
pruned once they go idle, so an open proxy range cannot grow it forever.
"""

from __future__ import annotations

import threading
import time
from collections import deque

AUTH_CREDENTIAL_POSTS_PER_IP_PER_MINUTE = 30
AUTH_OTP_POSTS_PER_IP_PER_MINUTE = 20
PAYMENT_POSTS_PER_IP_PER_MINUTE = 20

#: Credential/OTP routes get a narrow per-IP budget so a noisy client cannot
#: make the process expensive (scrypt + OTP delivery); durable per-account
#: protections in :mod:`gamas.web_auth` are the durable defense.


class SlidingWindowLimiter:
    def __init__(self, limit: int, window_seconds: float) -> None:
        self._limit = int(limit)
        self._window = float(window_seconds)
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        with self._lock:
            hits = self._hits.setdefault(key, deque())
            while hits and now - hits[0] >= self._window:
                hits.popleft()
            if len(self._hits) > 1024:
                for stale in [
                    k
                    for k, v in self._hits.items()
                    if k != key and (not v or now - v[-1] >= self._window)
                ]:
                    del self._hits[stale]
            if len(hits) >= self._limit:
                return False
            hits.append(now)
            return True


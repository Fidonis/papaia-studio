"""A small per-caller sliding-window limit for lookups of people (ADR-0060).

The gateway limits requests per session already; this second, narrower limit
sits on the few routes that return names of other people, so even a valid
session cannot page through a team faster than a person picking a name would.
It is per process: with several control-plane replicas the effective limit is
a multiple, which still keeps a scripted enumeration slow.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable

__all__ = ["SlidingWindowLimiter"]

_MAX_KEYS = 10_000


class SlidingWindowLimiter:
    """At most ``limit`` hits per ``window`` seconds for each key."""

    def __init__(
        self, limit: int, window: float, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self.limit = limit
        self.window = window
        self._clock = clock
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def hit(self, key: str) -> bool:
        """Record a hit; ``False`` when ``key`` is over its limit (nothing recorded)."""
        now = self._clock()
        with self._lock:
            if len(self._hits) > _MAX_KEYS:
                # Drop idle callers rather than growing without bound.
                self._hits = {
                    k: v for k, v in self._hits.items() if v and v[-1] > now - self.window
                }
            hits = self._hits.setdefault(key, deque())
            while hits and hits[0] <= now - self.window:
                hits.popleft()
            if len(hits) >= self.limit:
                return False
            hits.append(now)
            return True

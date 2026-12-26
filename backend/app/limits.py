"""Counts of recent events, to refuse too many of them.

They are in memory: they start again with the process, and two processes would each keep their own. Run one process
until they move to a shared store.
"""

import math
import threading
import time
from collections.abc import Callable

from app.errors import AppError

DAY_SECONDS = 24 * 60 * 60
_KEYS_KEPT = 10_000

type Key = tuple[str, str]


class RecentCounts:
    """No window can be longer than a day."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._times: dict[Key, list[float]] = {}

    def take(self, limits: dict[Key, int], window: int, problem: str) -> None:
        """One from each, or none and a 429."""
        with self._lock:
            now = self._clock()
            if len(self._times) >= _KEYS_KEPT:
                self._times = {key: times for key, times in self._times.items() if times[-1] > now - DAY_SECONDS}
            recent = {key: [moment for moment in self._times.get(key, []) if moment > now - window] for key in limits}
            waits = [recent[key][0] + window - now for key, limit in limits.items() if len(recent[key]) >= limit]
            if waits:
                raise AppError(problem, 429, {"Retry-After": str(max(1, math.ceil(max(waits))))})
            for key, times in recent.items():
                self._times[key] = [*times, now]

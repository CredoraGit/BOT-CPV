import threading
import time
from collections import deque


class RateLimiter:
    """Allows `limit` calls per `seconds` for each key. Kept in memory: there is one API process."""

    def __init__(self, limit: int, seconds: float) -> None:
        self.limit = limit
        self.seconds = seconds
        self._calls: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        with self._lock:
            if len(self._calls) > 10_000:
                self._calls = {k: c for k, c in self._calls.items() if c[-1] > now - self.seconds}
            calls = self._calls.setdefault(key, deque())
            while calls and calls[0] <= now - self.seconds:
                calls.popleft()
            if len(calls) >= self.limit:
                return False
            calls.append(now)
            return True

    def reset(self) -> None:
        with self._lock:
            self._calls.clear()

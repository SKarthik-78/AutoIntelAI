"""
backend/ratelimit.py
AutoIntel AI - Small in-memory failed-login limiter (stdlib only)

Used by backend.auth.login_user_limited(), which the Streamlit login page
falls back to when the API server is unreachable. Without it that fallback
would check passwords with no attempt limit at all, bypassing the limit
the API enforces on /login.
"""

import threading
import time
from collections import defaultdict
from typing import Callable, DefaultDict, List


class LoginLimiter:
    def __init__(self, max_attempts: int, window_seconds: int,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.max_attempts = max_attempts
        self.window = window_seconds
        self._clock = clock
        self._failures: DefaultDict[str, List[float]] = defaultdict(list)
        self._lock = threading.Lock()

    def _recent(self, key: str) -> List[float]:
        cutoff = self._clock() - self.window
        self._failures[key] = [t for t in self._failures[key] if t > cutoff]
        return self._failures[key]

    def blocked(self, key: str) -> bool:
        with self._lock:
            return len(self._recent(key)) >= self.max_attempts

    def record_failure(self, key: str) -> None:
        with self._lock:
            self._recent(key)
            self._failures[key].append(self._clock())

    def reset(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)

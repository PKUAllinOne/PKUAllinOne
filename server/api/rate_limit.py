"""进程内简易限流（Phase1 白名单，无 Redis）。"""

from __future__ import annotations

import time
from threading import Lock


class TokenBucket:
    def __init__(self, *, rate: float, capacity: float) -> None:
        self._rate = rate
        self._capacity = capacity
        self._tokens = capacity
        self._updated = time.monotonic()
        self._lock = Lock()

    def consume(self, amount: float = 1.0) -> bool:
        with self._lock:
            now = time.monotonic()
            elapsed = now - self._updated
            self._updated = now
            self._tokens = min(self._capacity, self._tokens + elapsed * self._rate)
            if self._tokens >= amount:
                self._tokens -= amount
                return True
            return False


# 全局限流：约 20 req/s 持续，突发 60（MOCK 联调够用）
CHAT_RATE_LIMITER = TokenBucket(rate=20.0, capacity=60.0)

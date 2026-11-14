"""进程内简易限流（Phase1 白名单，无 Redis）。参数外置 `.env`，按环境收紧/放宽。"""

from __future__ import annotations

import time
from threading import Lock

from core.config import env_float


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


# 全局限流：默认约 20 req/s 持续、突发 60（本地联调够用）；
# 共享环境收紧（如 0.2 req/s、突发 5）只需在 .env 里覆盖，见 deploy/.env.example。
CHAT_RATE_LIMITER = TokenBucket(
    rate=env_float("CHAT_RATE_LIMIT", 20.0),
    capacity=env_float("CHAT_RATE_BURST", 60.0),
)

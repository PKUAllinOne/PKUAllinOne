"""进程内简易限流（Phase1 白名单，无 Redis）。参数外置 `.env`，按环境收紧/放宽。"""

from __future__ import annotations

import hashlib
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


class AuthLimiter:
    """每进程的 IP/账号固定 TTL 窗口；不信任转发头，不保证跨 worker 全局限流。"""
    def __init__(self, *, limit: int = 20, ttl: float = 60.0, max_entries: int = 2048):
        if limit < 1 or ttl <= 0 or max_entries < 2:
            raise ValueError("认证限流配置必须为正且容量至少为 2")
        self.limit, self.ttl, self.max_entries = limit, ttl, max_entries
        self.entries: dict[str, tuple[float, int]] = {}
        self.lock = Lock()

    def consume(self, ip: str, account: str) -> bool:
        keys = ("ip:" + ip, "account:" + hashlib.sha256(account.encode()).hexdigest())
        now = time.monotonic()
        with self.lock:
            for key in list(self.entries):
                if self.entries[key][0] <= now:
                    del self.entries[key]
            if any(self.entries.get(k, (0, 0))[1] >= self.limit for k in keys):
                return False
            missing = sum(k not in self.entries for k in keys)
            # 容量满时拒绝新身份，不通过驱逐未过期记录绕过限速。
            if len(self.entries) + missing > self.max_entries:
                return False
            for k in keys:
                expires, count = self.entries.get(k, (now + self.ttl, 0))
                self.entries[k] = (expires, count + 1)
            return True


AUTH_RATE_LIMITER = AuthLimiter(
    limit=int(env_float("AUTH_RATE_BURST", 20)),
    ttl=env_float("AUTH_RATE_TTL", 60),
    max_entries=int(env_float("AUTH_RATE_MAX_ENTRIES", 2048)),
)

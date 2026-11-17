"""HS256 JWT（sub=user_id，带 exp）。密钥来自 env JWT_SECRET。"""

from __future__ import annotations

import time
from typing import Any

import jwt

from core.config import jwt_secret

DEFAULT_TTL_SECONDS = 60 * 60 * 24 * 7  # 7 天


def create_access_token(user_id: str, *, ttl_seconds: int = DEFAULT_TTL_SECONDS) -> str:
    now = int(time.time())
    payload = {"sub": user_id, "iat": now, "exp": now + ttl_seconds}
    return jwt.encode(payload, jwt_secret(), algorithm="HS256")


def decode_access_token(token: str) -> dict[str, Any]:
    """校验签名与过期；失败抛 jwt 异常由调用方转成 401。"""
    return jwt.decode(token, jwt_secret(), algorithms=["HS256"])

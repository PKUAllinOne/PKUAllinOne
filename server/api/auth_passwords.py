"""密码哈希（bcrypt）。明文只在请求体内短暂存在，不明文落盘。"""

from __future__ import annotations

import bcrypt

PASSWORD_MESSAGE = "密码至少 8 字符且 UTF-8 编码不超过 72 字节"


def validate_password(password: str) -> str:
    if len(password) < 8 or len(password.encode("utf-8")) > 72:
        raise ValueError(PASSWORD_MESSAGE)
    return password


def hash_password(password: str) -> str:
    validate_password(password)
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


# 与真实账号使用相同成本；未知账号也必须执行一次校验。
DUMMY_HASH = hash_password("dummy-password-not-an-account")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        validate_password(password)
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except (ValueError, TypeError):
        return False

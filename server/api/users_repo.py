"""users 表读写（打桩点：测试 monkeypatch 本模块函数，不连真库）。"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from psycopg.errors import UniqueViolation

from core.db import connect


@dataclass(frozen=True)
class UserRow:
    id: str
    account: str
    password_hash: str
    created_at: datetime | None = None


def new_user_id() -> str:
    return f"u-{uuid.uuid4().hex[:12]}"


def create_user(account: str, password_hash: str) -> UserRow:
    user_id = new_user_id()
    try:
        with connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO users (id, account, password_hash)
                VALUES (%s, %s, %s)
                RETURNING id, account, password_hash, created_at
                """,
                (user_id, account, password_hash),
            )
            row = cur.fetchone()
            conn.commit()
    except UniqueViolation as exc:
        raise ValueError("account_exists") from exc
    assert row is not None
    return UserRow(id=row[0], account=row[1], password_hash=row[2], created_at=row[3])


def get_user_by_account(account: str) -> UserRow | None:
    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, account, password_hash, created_at
            FROM users WHERE account = %s
            """,
            (account,),
        )
        row = cur.fetchone()
    if row is None:
        return None
    return UserRow(id=row[0], account=row[1], password_hash=row[2], created_at=row[3])


def get_user_by_id(user_id: str) -> UserRow | None:
    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, account, password_hash, created_at
            FROM users WHERE id = %s
            """,
            (user_id,),
        )
        row = cur.fetchone()
    if row is None:
        return None
    return UserRow(id=row[0], account=row[1], password_hash=row[2], created_at=row[3])

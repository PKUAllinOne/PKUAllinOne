"""sessions / messages 表读写（用户隔离；测试可 monkeypatch 本模块）。"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from core.db import connect

HISTORY_MESSAGE_LIMIT = 20


@dataclass(frozen=True)
class SessionRow:
    id: str
    title: str
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class MessageRow:
    id: str
    role: str
    content: str
    sources: list
    status: str
    created_at: datetime


def new_session_id() -> str:
    return f"s-{uuid.uuid4().hex[:12]}"


def new_message_id() -> str:
    return f"m-{uuid.uuid4().hex[:12]}"


def _dt_iso(value: datetime) -> str:
    if value.tzinfo is None:
        return value.isoformat() + "Z"
    return value.isoformat()


def session_to_dict(row: SessionRow) -> dict[str, str]:
    return {
        "id": row.id,
        "title": row.title,
        "created_at": _dt_iso(row.created_at),
        "updated_at": _dt_iso(row.updated_at),
    }


def message_to_dict(row: MessageRow) -> dict[str, Any]:
    return {
        "id": row.id,
        "role": row.role,
        "content": row.content,
        "sources": row.sources if isinstance(row.sources, list) else [],
        "status": row.status,
        "created_at": _dt_iso(row.created_at),
    }


def create_session(user_id: str, title: str = "") -> SessionRow:
    session_id = new_session_id()
    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO sessions (id, user_id, title)
            VALUES (%s, %s, %s)
            RETURNING id, title, created_at, updated_at
            """,
            (session_id, user_id, title),
        )
        row = cur.fetchone()
        conn.commit()
    assert row is not None
    return SessionRow(id=row[0], title=row[1], created_at=row[2], updated_at=row[3])


def list_sessions(user_id: str) -> list[SessionRow]:
    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, title, created_at, updated_at
            FROM sessions
            WHERE user_id = %s
            ORDER BY updated_at DESC
            """,
            (user_id,),
        )
        rows = cur.fetchall()
    return [
        SessionRow(id=r[0], title=r[1], created_at=r[2], updated_at=r[3]) for r in rows
    ]


def get_session_for_user(user_id: str, session_id: str) -> SessionRow | None:
    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, title, created_at, updated_at
            FROM sessions
            WHERE id = %s AND user_id = %s
            """,
            (session_id, user_id),
        )
        row = cur.fetchone()
    if row is None:
        return None
    return SessionRow(id=row[0], title=row[1], created_at=row[2], updated_at=row[3])


def touch_session(session_id: str, *, title: str | None = None) -> None:
    with connect() as conn, conn.cursor() as cur:
        if title is not None:
            cur.execute(
                """
                UPDATE sessions
                SET updated_at = NOW(), title = CASE
                    WHEN title = '' OR title IS NULL THEN %s
                    ELSE title
                END
                WHERE id = %s
                """,
                (title, session_id),
            )
        else:
            cur.execute(
                "UPDATE sessions SET updated_at = NOW() WHERE id = %s",
                (session_id,),
            )
        conn.commit()


def list_messages(
    user_id: str,
    session_id: str,
    *,
    limit: int = 50,
    before: str | None = None,
) -> list[MessageRow] | None:
    """按用户校验会话后返回消息；会话不存在或不属于该用户时返回 None。"""
    if get_session_for_user(user_id, session_id) is None:
        return None

    with connect() as conn, conn.cursor() as cur:
        if before:
            cur.execute(
                """
                SELECT id, role, content, sources, status, created_at
                FROM messages
                WHERE session_id = %s
                  AND created_at < (
                      SELECT created_at FROM messages
                      WHERE id = %s AND session_id = %s
                  )
                ORDER BY created_at DESC
                LIMIT %s
                """,
                (session_id, before, session_id, limit),
            )
        else:
            cur.execute(
                """
                SELECT id, role, content, sources, status, created_at
                FROM messages
                WHERE session_id = %s
                ORDER BY created_at DESC
                LIMIT %s
                """,
                (session_id, limit),
            )
        rows = list(reversed(cur.fetchall()))
    return [_message_from_row(r) for r in rows]


def load_history_for_agent(user_id: str, session_id: str) -> list[dict[str, str]] | None:
    """供 stream_reply 使用的 {role, content} 列表；归属失败返回 None。"""
    rows = list_messages(user_id, session_id, limit=HISTORY_MESSAGE_LIMIT)
    if rows is None:
        return None
    return [{"role": m.role, "content": m.content} for m in rows if m.status == "completed"]


def insert_message(
    session_id: str,
    *,
    role: str,
    content: str,
    status: str,
    sources: list | None = None,
    message_id: str | None = None,
) -> MessageRow:
    mid = message_id or new_message_id()
    sources_json = json.dumps(sources or [], ensure_ascii=False)
    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO messages (id, session_id, role, content, status, sources)
            VALUES (%s, %s, %s, %s, %s, %s::jsonb)
            RETURNING id, role, content, sources, status, created_at
            """,
            (mid, session_id, role, content, status, sources_json),
        )
        row = cur.fetchone()
        cur.execute("UPDATE sessions SET updated_at = NOW() WHERE id = %s", (session_id,))
        conn.commit()
    assert row is not None
    return _message_from_row(row)


def _message_from_row(row: tuple) -> MessageRow:
    sources = row[3]
    if isinstance(sources, str):
        sources = json.loads(sources)
    if sources is None:
        sources = []
    return MessageRow(
        id=row[0],
        role=row[1],
        content=row[2],
        sources=list(sources),
        status=row[4],
        created_at=row[5],
    )

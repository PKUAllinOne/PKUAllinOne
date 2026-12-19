"""sessions / messages 表读写（用户隔离；测试可 monkeypatch 本模块）。"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from core.db import connect
from server.api.attachments_routes import AttachmentRow, attachment_to_dict
from server.api.errors import ApiHTTPError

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
    attachments: list = field(default_factory=list)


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
        "attachments": list(row.attachments),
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
                SELECT m.id, m.role, m.content, m.sources, m.status, m.created_at
                FROM messages m LEFT JOIN chat_turns t
                  ON m.id = t.user_message_id OR m.id = t.assistant_message_id
                WHERE m.session_id = %s
                  AND (COALESCE(t.ordinal, 0), m.created_at,
                       CASE WHEN m.role = 'user' THEN 0 ELSE 1 END, m.id) < (
                      SELECT COALESCE(bt.ordinal, 0), b.created_at,
                             CASE WHEN b.role = 'user' THEN 0 ELSE 1 END, b.id
                      FROM messages b LEFT JOIN chat_turns bt
                        ON b.id = bt.user_message_id OR b.id = bt.assistant_message_id
                      WHERE b.id = %s AND b.session_id = %s
                  )
                ORDER BY COALESCE(t.ordinal, 0) DESC, m.created_at DESC,
                         CASE WHEN m.role = 'user' THEN 0 ELSE 1 END DESC, m.id DESC
                LIMIT %s
                """,
                (session_id, before, session_id, limit),
            )
        else:
            cur.execute(
                """
                SELECT m.id, m.role, m.content, m.sources, m.status, m.created_at
                FROM messages m LEFT JOIN chat_turns t
                  ON m.id = t.user_message_id OR m.id = t.assistant_message_id
                WHERE m.session_id = %s
                ORDER BY COALESCE(t.ordinal, 0) DESC, m.created_at DESC,
                         CASE WHEN m.role = 'user' THEN 0 ELSE 1 END DESC, m.id DESC
                LIMIT %s
                """,
                (session_id, limit),
            )
        rows = list(reversed(cur.fetchall()))
        attachments = _load_message_attachments(cur, [r[0] for r in rows])
    return [_message_from_row(r, attachments.get(r[0])) for r in rows]


def _load_message_attachments(cur, message_ids: list[str]) -> dict[str, list[dict]]:
    if not message_ids:
        return {}
    cur.execute(
        """
        SELECT ma.message_id, a.id, a.user_id, a.filename, a.mime, a.size,
               a.created_at, a.expires_at, a.deleted_at
        FROM message_attachments ma
        JOIN attachments a ON a.id = ma.attachment_id
        WHERE ma.message_id = ANY(%s)
        ORDER BY ma.message_id, ma.position
        """,
        (message_ids,),
    )
    now = datetime.now(UTC)
    grouped: dict[str, list[dict]] = {}
    for row in cur.fetchall():
        grouped.setdefault(row[0], []).append(
            attachment_to_dict(AttachmentRow(*row[1:]), now=now))
    return grouped


def _load_history(cur, session_id: str) -> list[dict[str, str]]:
    cur.execute(
        """
        SELECT u.content, a.content FROM chat_turns t
        JOIN messages u ON u.id = t.user_message_id
        JOIN messages a ON a.id = t.assistant_message_id
        WHERE t.session_id = %s AND t.status = 'completed'
        ORDER BY t.ordinal DESC LIMIT %s
        """,
        (session_id, HISTORY_MESSAGE_LIMIT // 2),
    )
    turns = list(reversed(cur.fetchall()))
    history = [m for u, a in turns for m in (
        {"role": "user", "content": u}, {"role": "assistant", "content": a}
    )]
    # 旧消息没有轮次证据：仅保留原已完成记录，不推测配对或回填轮次。
    cur.execute(
        """
        SELECT m.role, m.content FROM messages m
        WHERE m.session_id = %s AND m.status = 'completed'
          AND NOT EXISTS (SELECT 1 FROM chat_turns t
              WHERE t.user_message_id = m.id OR t.assistant_message_id = m.id)
        ORDER BY m.created_at DESC, m.id DESC LIMIT %s
        """,
        (session_id, max(0, HISTORY_MESSAGE_LIMIT - len(history))),
    )
    return [{"role": r, "content": c} for r, c in reversed(cur.fetchall())] + history


def load_history_for_agent(user_id: str, session_id: str) -> list[dict[str, str]] | None:
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT id FROM sessions WHERE id = %s AND user_id = %s",
                    (session_id, user_id))
        if cur.fetchone() is None:
            return None
        return _load_history(cur, session_id)


@dataclass(frozen=True)
class PreparedTurn:
    id: str
    session_id: str
    assistant_message_id: str
    status: str
    history: list
    content: str = ""
    sources: list | None = None
    error: dict | None = None


def request_fingerprint(session_id: str | None, message: str) -> str:
    body = json.dumps([session_id, message], ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def _expire_stale(cur, user_id: str) -> None:
    error = json.dumps({"code": "stale_turn", "message": "旧执行租约已过期，须确认停止后释放会话",
                        "retryable": False}, ensure_ascii=False)
    cur.execute(
        """
        UPDATE chat_turns SET status = 'failed', error = %s::jsonb, finished_at = NOW()
        WHERE user_id = %s AND status = 'running' AND lease_expires_at < NOW()
        RETURNING assistant_message_id
        """, (error, user_id),
    )
    for (mid,) in cur.fetchall():
        cur.execute("UPDATE messages SET status = 'failed' WHERE id = %s AND status = 'running'",
                    (mid,))
    # 不清 execution_active：租约不是模型已停止的证明。


def prepare_turn(user_id: str, session_id: str | None, message: str,
                 client_request_id: str | None, *, title: str, lease_seconds: float,
                 attachment_ids: list[str] | None = None) -> PreparedTurn:
    """一个事务锁定归属、幂等键、历史与固定 user/assistant 占位。"""
    fingerprint = request_fingerprint(session_id, message)
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT id FROM users WHERE id = %s FOR UPDATE", (user_id,))
        if cur.fetchone() is None:
            raise ApiHTTPError(401, "unauthorized", "未登录或登录态无效")
        if session_id:
            cur.execute("SELECT id FROM sessions WHERE id = %s AND user_id = %s FOR UPDATE",
                        (session_id, user_id))
            if cur.fetchone() is None:
                raise ApiHTTPError(404, "not_found", "会话不存在或不属于当前用户")
        _expire_stale(cur, user_id)
        if client_request_id:
            cur.execute(
                """
                SELECT t.id, t.session_id, t.assistant_message_id, t.status,
                       t.request_fingerprint, a.content, a.sources, t.error
                FROM chat_turns t JOIN messages a ON a.id = t.assistant_message_id
                WHERE t.user_id = %s AND t.client_request_id = %s
                """, (user_id, client_request_id),
            )
            previous = cur.fetchone()
            if previous:
                # 保留租约过期转终态，即使随后返回冲突。
                conn.commit()
                if previous[4] != fingerprint:
                    raise ApiHTTPError(409, "request_conflict", "请求标识已用于不同内容")
                if previous[3] == "running":
                    raise ApiHTTPError(409, "turn_running", "请求仍在执行，请稍后查询")
                return PreparedTurn(previous[0], previous[1], previous[2], previous[3], [],
                                    previous[5], previous[6], previous[7])
        sid = session_id or new_session_id()
        if session_id:
            cur.execute("SELECT id FROM chat_turns WHERE session_id = %s "
                        "AND (status = 'running' OR execution_active) LIMIT 1", (sid,))
            if cur.fetchone():
                conn.commit()
                raise ApiHTTPError(409, "session_busy", "会话仍有未确认停止的执行")
        else:
            cur.execute("INSERT INTO sessions (id, user_id, title) VALUES (%s, %s, %s)",
                        (sid, user_id, title))
        history = _load_history(cur, sid)
        cur.execute("SELECT COALESCE(MAX(ordinal), 0) + 1 FROM chat_turns WHERE session_id = %s",
                    (sid,))
        ordinal = cur.fetchone()[0]
        tid, uid, aid = f"t-{uuid.uuid4().hex}", new_message_id(), new_message_id()
        cur.execute(
            """
            INSERT INTO messages (id, session_id, role, content, status)
            VALUES (%s, %s, 'user', %s, 'completed'), (%s, %s, 'assistant', '', 'running')
            """, (uid, sid, message, aid, sid),
        )
        _link_message_attachments(cur, uid, user_id, attachment_ids)
        cur.execute(
            """
            INSERT INTO chat_turns (id, user_id, session_id, client_request_id,
                request_fingerprint, ordinal, user_message_id, assistant_message_id,
                status, lease_expires_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'running',
                    NOW() + %s * INTERVAL '1 second')
            """, (tid, user_id, sid, client_request_id, fingerprint, ordinal, uid, aid, lease_seconds),
        )
        cur.execute("UPDATE sessions SET updated_at = NOW(), title = CASE WHEN title = '' "
                    "THEN %s ELSE title END WHERE id = %s", (title, sid))
        conn.commit()
    return PreparedTurn(tid, sid, aid, "running", history)


def _link_message_attachments(cur, message_id: str, user_id: str,
                              attachment_ids: list[str] | None) -> None:
    unique = list(dict.fromkeys(attachment_ids or []))
    if not unique:
        return
    cur.execute(
        """
        SELECT id FROM attachments
        WHERE id = ANY(%s) AND user_id = %s
          AND deleted_at IS NULL AND expires_at > NOW()
        """,
        (unique, user_id),
    )
    found = {row[0] for row in cur.fetchall()}
    if len(found) != len(unique):
        raise ApiHTTPError(400, "invalid_request", "图片附件不存在或已过期", retryable=False)
    for position, attachment_id in enumerate(unique):
        cur.execute(
            "INSERT INTO message_attachments (message_id, attachment_id, position) "
            "VALUES (%s, %s, %s)",
            (message_id, attachment_id, position),
        )


def finish_turn(turn_id: str, *, status: str, content: str, sources: list,
                error: dict | None = None, execution_stopped: bool = True) -> bool:
    if status not in {"completed", "failed", "cancelled"}:
        raise ValueError("invalid terminal status")
    with connect() as conn, conn.cursor() as cur:
        # 和prepare保持user→session/turn的锁顺序，避免终态与新请求互相等待。
        cur.execute("SELECT u.id FROM users u JOIN chat_turns t ON t.user_id = u.id "
                    "WHERE t.id = %s FOR UPDATE OF u", (turn_id,))
        if cur.fetchone() is None:
            return False
        cur.execute(
            """
            UPDATE chat_turns SET status = %s, error = %s::jsonb, finished_at = NOW(),
                execution_active = execution_active AND %s
            WHERE id = %s AND status = 'running' RETURNING assistant_message_id, session_id
            """, (status, json.dumps(error) if error else None, not execution_stopped, turn_id),
        )
        row = cur.fetchone()
        if row is None:
            return False
        cur.execute("UPDATE messages SET content = %s, sources = %s::jsonb, status = %s "
                    "WHERE id = %s AND status = 'running' RETURNING id",
                    (content, json.dumps(sources, ensure_ascii=False), status, row[0]))
        if cur.fetchone() is None:
            raise RuntimeError("轮次助手占位状态不一致")
        cur.execute("UPDATE sessions SET updated_at = NOW() WHERE id = %s", (row[1],))
        conn.commit()
    return True


def release_execution(turn_id: str) -> None:
    """仅生产者已在自己的线程 close 后调用。"""
    with connect() as conn, conn.cursor() as cur:
        cur.execute("UPDATE chat_turns SET execution_active = FALSE WHERE id = %s", (turn_id,))
        conn.commit()


def release_stale_turn(user_id: str, turn_id: str, *, confirmed_stopped: bool = False) -> bool:
    """运维核实旧进程/上游停止后显式释放；不重新调用 Agent。"""
    if not confirmed_stopped:
        raise ValueError("必须确认旧执行已停止")
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT id FROM users WHERE id = %s FOR UPDATE", (user_id,))
        _expire_stale(cur, user_id)
        cur.execute("UPDATE chat_turns SET execution_active = FALSE WHERE id = %s "
                    "AND user_id = %s AND status <> 'running' AND lease_expires_at < NOW() "
                    "RETURNING id", (turn_id, user_id))
        changed = cur.fetchone() is not None
        conn.commit()
    return changed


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


def _message_from_row(row: tuple, attachments: list | None = None) -> MessageRow:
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
        attachments=list(attachments or []),
    )

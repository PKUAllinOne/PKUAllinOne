"""内存假实现：挂到 users_repo / sessions_repo，测试不连真库。"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from threading import RLock
from typing import Any

from server.api.errors import ApiHTTPError
from server.api.sessions_repo import MessageRow, PreparedTurn, SessionRow, request_fingerprint
from server.api.users_repo import UserRow, new_user_id


def _now() -> datetime:
    return datetime.now(UTC)


@dataclass
class MemoryStore:
    users_by_id: dict[str, UserRow] = field(default_factory=dict)
    users_by_account: dict[str, UserRow] = field(default_factory=dict)
    sessions: dict[str, SessionRow] = field(default_factory=dict)
    session_owners: dict[str, str] = field(default_factory=dict)
    messages: dict[str, list[MessageRow]] = field(default_factory=dict)
    turns: dict[str, dict] = field(default_factory=dict)
    lock: Any = field(default_factory=RLock)

    def install(self, monkeypatch: Any) -> None:
        monkeypatch.setattr("server.api.users_repo.create_user", self.create_user)
        monkeypatch.setattr("server.api.users_repo.get_user_by_account", self.get_user_by_account)
        monkeypatch.setattr("server.api.users_repo.get_user_by_id", self.get_user_by_id)
        monkeypatch.setattr("server.api.sessions_repo.create_session", self.create_session)
        monkeypatch.setattr("server.api.sessions_repo.list_sessions", self.list_sessions)
        monkeypatch.setattr("server.api.sessions_repo.get_session_for_user", self.get_session_for_user)
        monkeypatch.setattr("server.api.sessions_repo.touch_session", self.touch_session)
        monkeypatch.setattr("server.api.sessions_repo.list_messages", self.list_messages)
        monkeypatch.setattr(
            "server.api.sessions_repo.load_history_for_agent", self.load_history_for_agent
        )
        monkeypatch.setattr("server.api.sessions_repo.insert_message", self.insert_message)
        monkeypatch.setattr("server.api.sessions_repo.prepare_turn", self.prepare_turn)
        monkeypatch.setattr("server.api.sessions_repo.finish_turn", self.finish_turn)
        monkeypatch.setattr("server.api.sessions_repo.release_execution", self.release_execution)
        monkeypatch.setattr("server.api.sessions_repo.release_stale_turn", self.release_stale_turn)
        from server.api.rate_limit import AuthLimiter, TokenBucket
        monkeypatch.setattr("server.api.auth_routes.AUTH_RATE_LIMITER", AuthLimiter(limit=1000))
        monkeypatch.setattr("server.api.main.CHAT_RATE_LIMITER", TokenBucket(rate=1000, capacity=1000))

    def create_user(self, account: str, password_hash: str) -> UserRow:
        if account in self.users_by_account:
            raise ValueError("account_exists")
        user = UserRow(id=new_user_id(), account=account, password_hash=password_hash, created_at=_now())
        self.users_by_id[user.id] = user
        self.users_by_account[account] = user
        return user

    def get_user_by_account(self, account: str) -> UserRow | None:
        return self.users_by_account.get(account)

    def get_user_by_id(self, user_id: str) -> UserRow | None:
        return self.users_by_id.get(user_id)

    def create_session(self, user_id: str, title: str = "") -> SessionRow:
        from server.api.sessions_repo import new_session_id

        now = _now()
        row = SessionRow(id=new_session_id(), title=title, created_at=now, updated_at=now)
        self.sessions[row.id] = row
        self.session_owners[row.id] = user_id
        self.messages[row.id] = []
        return row

    def list_sessions(self, user_id: str) -> list[SessionRow]:
        owned = [
            self.sessions[sid]
            for sid, owner in self.session_owners.items()
            if owner == user_id
        ]
        return sorted(owned, key=lambda s: s.updated_at, reverse=True)

    def get_session_for_user(self, user_id: str, session_id: str) -> SessionRow | None:
        if self.session_owners.get(session_id) != user_id:
            return None
        return self.sessions.get(session_id)

    def touch_session(self, session_id: str, *, title: str | None = None) -> None:
        row = self.sessions.get(session_id)
        if row is None:
            return
        new_title = row.title
        if title is not None and (not row.title):
            new_title = title
        updated = SessionRow(
            id=row.id,
            title=new_title,
            created_at=row.created_at,
            updated_at=_now(),
        )
        self.sessions[session_id] = updated

    def list_messages(
        self,
        user_id: str,
        session_id: str,
        *,
        limit: int = 50,
        before: str | None = None,
    ) -> list[MessageRow] | None:
        if self.get_session_for_user(user_id, session_id) is None:
            return None
        items = list(self.messages.get(session_id, []))
        if before:
            idx = next((i for i, m in enumerate(items) if m.id == before), None)
            if idx is None:
                return []
            items = items[:idx]
        items = items[-limit:]
        attached = {
            t["uid"]: t.get("attachment_ids", [])
            for t in self.turns.values()
            if t["prepared"].session_id == session_id and t.get("attachment_ids")
        }
        if not attached:
            return items
        from server.api import attachments_routes

        resolved = {
            mid: [attachments_routes.attachment_to_dict(row)
                  for aid in ids
                  if (row := attachments_routes.get_attachment(aid)) is not None]
            for mid, ids in attached.items()
        }
        return [replace(m, attachments=resolved[m.id]) if m.id in resolved else m
                for m in items]

    def load_history_for_agent(self, user_id: str, session_id: str) -> list[dict[str, str]] | None:
        rows = self.list_messages(user_id, session_id, limit=20)
        if rows is None:
            return None
        turns = [t for t in self.turns.values() if t["prepared"].session_id == session_id]
        managed = {mid for t in turns for mid in (t["uid"], t["prepared"].assistant_message_id)}
        completed = [t for t in turns if t["prepared"].status == "completed"][-10:]
        by_id = {m.id: m for m in self.messages[session_id]}
        history = [{"role": by_id[mid].role, "content": by_id[mid].content}
                   for t in completed for mid in (t["uid"], t["prepared"].assistant_message_id)]
        legacy = [m for m in self.messages[session_id]
                  if m.id not in managed and m.status == "completed"]
        remaining = 20 - len(history)
        return [{"role": m.role, "content": m.content}
                for m in (legacy[-remaining:] if remaining else [])] + history

    def insert_message(
        self,
        session_id: str,
        *,
        role: str,
        content: str,
        status: str,
        sources: list | None = None,
        message_id: str | None = None,
    ) -> MessageRow:
        from server.api.sessions_repo import new_message_id

        mid = message_id or new_message_id()
        row = MessageRow(
            id=mid,
            role=role,
            content=content,
            sources=list(sources or []),
            status=status,
            created_at=_now(),
        )
        self.messages.setdefault(session_id, []).append(row)
        self.touch_session(session_id)
        return row

    def _expire_stale(self, user_id):
        for tid, t in self.turns.items():
            if t["user_id"] == user_id and t["expires"] < time.monotonic():
                self.finish_turn(tid, status="failed", content=t["prepared"].content, sources=[],
                                 error={"code": "stale_turn", "message": "旧执行租约已过期",
                                        "retryable": False}, execution_stopped=False)

    def prepare_turn(self, user_id, session_id, message, client_request_id, *, title,
                     lease_seconds, attachment_ids=None):
        with self.lock:
            if user_id not in self.users_by_id:
                raise ApiHTTPError(401, "unauthorized", "未登录或登录态无效")
            if session_id and not self.get_session_for_user(user_id, session_id):
                raise ApiHTTPError(404, "not_found", "会话不存在或不属于当前用户")
            self._expire_stale(user_id)
            fp = request_fingerprint(session_id, message)
            if client_request_id:
                for t in self.turns.values():
                    if t["user_id"] == user_id and t["key"] == client_request_id:
                        if t["fingerprint"] != fp:
                            raise ApiHTTPError(409, "request_conflict", "请求标识已用于不同内容")
                        if t["prepared"].status == "running":
                            raise ApiHTTPError(409, "turn_running", "请求仍在执行")
                        return t["prepared"]
            if session_id and any(t["prepared"].session_id == session_id and
                                  (t["prepared"].status == "running" or t["active"])
                                  for t in self.turns.values()):
                raise ApiHTTPError(409, "session_busy", "会话仍有未确认停止的执行")
            sid = session_id or self.create_session(user_id, title).id
            history = self.load_history_for_agent(user_id, sid)
            u = self.insert_message(sid, role="user", content=message, status="completed")
            a = self.insert_message(sid, role="assistant", content="", status="running")
            prepared = PreparedTurn("t-" + uuid.uuid4().hex, sid, a.id, "running", history)
            self.turns[prepared.id] = {"prepared": prepared, "user_id": user_id,
                                       "key": client_request_id, "fingerprint": fp,
                                       "uid": u.id, "active": True,
                                       "expires": time.monotonic() + lease_seconds,
                                       "attachment_ids": list(dict.fromkeys(attachment_ids or []))}
            self.touch_session(sid, title=title)
            return prepared

    def finish_turn(self, turn_id, *, status, content, sources, error=None, execution_stopped=True):
        with self.lock:
            t = self.turns[turn_id]
            p = t["prepared"]
            if p.status != "running":
                return False
            t["prepared"] = replace(p, status=status, content=content, sources=sources, error=error)
            t["active"] = t["active"] and not execution_stopped
            self.messages[p.session_id] = [
                replace(m, content=content, status=status, sources=sources)
                if m.id == p.assistant_message_id else m for m in self.messages[p.session_id]
            ]
            return True

    def release_execution(self, turn_id):
        with self.lock:
            self.turns[turn_id]["active"] = False

    def release_stale_turn(self, user_id, turn_id, *, confirmed_stopped=False):
        if not confirmed_stopped:
            raise ValueError("必须确认旧执行已停止")
        with self.lock:
            self._expire_stale(user_id)
            t = self.turns[turn_id]
            if t["user_id"] != user_id or t["expires"] >= time.monotonic():
                return False
            t["active"] = False
            return True

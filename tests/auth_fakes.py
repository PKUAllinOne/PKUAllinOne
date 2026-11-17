"""内存假实现：挂到 users_repo / sessions_repo，测试不连真库。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from server.api.sessions_repo import MessageRow, SessionRow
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
        return items[-limit:]

    def load_history_for_agent(self, user_id: str, session_id: str) -> list[dict[str, str]] | None:
        rows = self.list_messages(user_id, session_id, limit=20)
        if rows is None:
            return None
        return [
            {"role": m.role, "content": m.content}
            for m in rows
            if m.status == "completed"
        ]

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

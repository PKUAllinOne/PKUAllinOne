"""GET/POST /api/sessions、GET /api/sessions/{id}/messages（一律按当前用户过滤）。"""

from __future__ import annotations

from fastapi import APIRouter, Query
from pydantic import BaseModel

from server.api import sessions_repo
from server.api.deps import RequireUser
from server.api.errors import ApiHTTPError

router = APIRouter()


class CreateSessionBody(BaseModel):
    title: str | None = None


@router.get("/api/sessions")
def list_sessions(user: RequireUser) -> dict:
    items = [sessions_repo.session_to_dict(s) for s in sessions_repo.list_sessions(user.id)]
    return {"items": items}


@router.post("/api/sessions", status_code=201)
def create_session(user: RequireUser, body: CreateSessionBody | None = None) -> dict:
    title = (body.title or "").strip() if body else ""
    session = sessions_repo.create_session(user.id, title=title)
    return sessions_repo.session_to_dict(session)


@router.get("/api/sessions/{session_id}/messages")
def list_messages(
    session_id: str,
    user: RequireUser,
    limit: int = Query(default=50, ge=1, le=100),
    before: str | None = None,
) -> dict:
    rows = sessions_repo.list_messages(user.id, session_id, limit=limit, before=before)
    if rows is None:
        raise ApiHTTPError(404, "not_found", "会话不存在", retryable=False)
    return {"items": [sessions_repo.message_to_dict(m) for m in rows]}

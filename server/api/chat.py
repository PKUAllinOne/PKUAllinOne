"""POST /api/chat SSE 编排：读历史、落库用户/助手消息与 sources。"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Iterator
from typing import Any

from fastapi import Request

from server.api import sessions_repo
from server.api.agent_events import extract_sources_items, iter_agent_events
from server.api.errors import ApiHTTPError
from server.api.sse import format_sse

logger = logging.getLogger("server.api.chat")

_TITLE_MAX = 40

# 契约④ §2 的 ReAct 过程事件：原样转发即可，旧前端不认识事件名会直接忽略，兼容不受影响。
PROCESS_KINDS = ("thinking", "tool_call", "tool_result")


def ensure_citation_ids(sources: list) -> list:
    items: list = []
    for i, raw in enumerate(sources, start=1):
        src = dict(raw) if isinstance(raw, dict) else {}
        if not src.get("citation_id"):
            src["citation_id"] = str(i)
        items.append(src)
    return items


def _title_from_message(message: str) -> str:
    text = message.strip().replace("\n", " ")
    if len(text) <= _TITLE_MAX:
        return text
    return text[:_TITLE_MAX].rstrip() + "…"


def prepare_chat(
    user_id: str,
    session_id: str | None,
    message: str,
) -> tuple[str, list[dict[str, str]]]:
    """校验/创建会话、读历史、写入用户消息。返回 (session_id, history)。"""
    if session_id:
        owned = sessions_repo.get_session_for_user(user_id, session_id)
        if owned is None:
            raise ApiHTTPError(404, "not_found", "会话不存在或不属于当前用户", retryable=False)
        history = sessions_repo.load_history_for_agent(user_id, session_id) or []
        sid = session_id
    else:
        created = sessions_repo.create_session(user_id, title=_title_from_message(message))
        sid = created.id
        history = []

    sessions_repo.insert_message(
        sid,
        role="user",
        content=message,
        status="completed",
        sources=[],
    )
    if session_id:
        sessions_repo.touch_session(sid, title=_title_from_message(message))
    return sid, history


_END = object()


def _next_or_end(it: Iterator[tuple[str, Any]]) -> Any:
    """线程内消化 StopIteration，避免经 to_thread 回传到事件循环时挂起/异常。"""
    try:
        return next(it)
    except StopIteration:
        return _END


async def _async_iter_sync(gen: Iterator[tuple[str, Any]]) -> AsyncIterator[tuple[str, Any]]:
    """在线程池中拉取同步生成器，避免长时间阻塞事件循环。"""
    it = iter(gen)
    while True:
        item = await asyncio.to_thread(_next_or_end, it)
        if item is _END:
            break
        yield item


async def sse_chat_stream(
    message: str,
    session_id: str,
    request_id: str,
    http_request: Request,
    history: list | None = None,
    *,
    persist: bool = True,
) -> AsyncIterator[str]:
    sources: list = []
    token_parts: list[str] = []
    try:
        async for kind, payload in _async_iter_sync(
            iter_agent_events(message, history or [], request_id)
        ):
            if await http_request.is_disconnected():
                if persist:
                    sessions_repo.insert_message(
                        session_id,
                        role="assistant",
                        content="".join(token_parts),
                        status="cancelled",
                        sources=[],
                    )
                return
            if kind == "status" and isinstance(payload, dict):
                yield format_sse("status", payload)
            elif kind in PROCESS_KINDS and isinstance(payload, dict):
                yield format_sse(kind, payload)
            elif kind == "token" and isinstance(payload, dict):
                text = payload.get("text")
                if isinstance(text, str):
                    token_parts.append(text)
                yield format_sse("token", payload)
            elif kind == "sources":
                sources = extract_sources_items(payload)
            elif kind == "error" and isinstance(payload, dict):
                if persist:
                    sessions_repo.insert_message(
                        session_id,
                        role="assistant",
                        content="".join(token_parts),
                        status="failed",
                        sources=[],
                    )
                yield format_sse(
                    "error",
                    {
                        "message": payload.get("message", "回答生成失败，请重试"),
                        "code": payload.get("code", "internal_error"),
                        "retryable": bool(payload.get("retryable", True)),
                        "request_id": request_id,
                    },
                )
                return

        if await http_request.is_disconnected():
            if persist:
                sessions_repo.insert_message(
                    session_id,
                    role="assistant",
                    content="".join(token_parts),
                    status="cancelled",
                    sources=[],
                )
            return

        cited = ensure_citation_ids(sources)
        message_id = sessions_repo.new_message_id()
        if persist:
            sessions_repo.insert_message(
                session_id,
                role="assistant",
                content="".join(token_parts),
                status="completed",
                sources=cited,
                message_id=message_id,
            )

        yield format_sse("sources", {"items": cited})
        yield format_sse(
            "done",
            {
                "message_id": message_id,
                "session_id": session_id,
                "request_id": request_id,
            },
        )
    except Exception:  # SSE 内异常须变为 error 事件
        logger.exception("chat stream failed request_id=%s", request_id)
        if persist:
            try:
                sessions_repo.insert_message(
                    session_id,
                    role="assistant",
                    content="".join(token_parts),
                    status="failed",
                    sources=[],
                )
            except Exception:  # 落库失败不掩盖 SSE error
                logger.exception("persist failed assistant message request_id=%s", request_id)
        yield format_sse(
            "error",
            {
                "message": "回答生成失败，请重试",
                "code": "internal_error",
                "retryable": True,
                "request_id": request_id,
            },
        )

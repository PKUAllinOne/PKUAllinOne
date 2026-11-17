"""POST /api/chat SSE 编排。"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import AsyncIterator, Iterator
from typing import Any

from fastapi import Request

from server.api.agent_events import extract_sources_items, iter_agent_events
from server.api.sse import format_sse

logger = logging.getLogger("server.api.chat")


def ensure_citation_ids(sources: list) -> list:
    items: list = []
    for i, raw in enumerate(sources, start=1):
        src = dict(raw) if isinstance(raw, dict) else {}
        if not src.get("citation_id"):
            src["citation_id"] = str(i)
        items.append(src)
    return items


_END = object()

# 契约④ §2 的 ReAct 过程事件：原样转发即可，旧前端不认识事件名会直接忽略，兼容不受影响。
PROCESS_KINDS = ("thinking", "tool_call", "tool_result")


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
) -> AsyncIterator[str]:
    sources: list = []
    try:
        # history 由调用方（会话落库后从库里读）传入；本期无会话存储时恒为空。
        async for kind, payload in _async_iter_sync(iter_agent_events(message, history or [], request_id)):
            if await http_request.is_disconnected():
                return
            if kind == "status" and isinstance(payload, dict):
                yield format_sse("status", payload)
            elif kind in PROCESS_KINDS and isinstance(payload, dict):
                yield format_sse(kind, payload)
            elif kind == "token" and isinstance(payload, dict):
                yield format_sse("token", payload)
            elif kind == "sources":
                sources = extract_sources_items(payload)
            elif kind == "error" and isinstance(payload, dict):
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
            return

        yield format_sse("sources", {"items": ensure_citation_ids(sources)})
        yield format_sse(
            "done",
            {
                "message_id": f"m-{uuid.uuid4().hex[:6]}",
                "session_id": session_id,
                "request_id": request_id,
            },
        )
    except Exception:  # SSE 内异常须变为 error 事件
        logger.exception("chat stream failed request_id=%s", request_id)
        yield format_sse(
            "error",
            {
                "message": "回答生成失败，请重试",
                "code": "internal_error",
                "retryable": True,
                "request_id": request_id,
            },
        )

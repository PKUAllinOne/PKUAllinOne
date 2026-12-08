"""从 Agent 拉取内部事件（仅 stream_reply）。"""

from __future__ import annotations

from collections.abc import Iterator
from threading import Event
from time import monotonic
from typing import Any

from server.agent.stream import stream_reply

# 契约④ §2 里 ReAct 的三类过程事件也要转发：漏在白名单外会被当成未知事件，
# /api/chat 就在 tool_call 那一步按 internal_error 断掉。usage 是第四阶段新增事件。
FORWARDED_KINDS = ("status", "token", "error", "thinking", "tool_call", "tool_result",
                   "usage")


def extract_sources_items(payload: Any) -> list:
    """将 Agent sources 载荷统一为 list[dict]。"""
    if isinstance(payload, list):
        return list(payload)
    if isinstance(payload, dict):
        items = payload.get("items")
        if isinstance(items, list):
            return list(items)
        nested = payload.get("sources")
        if isinstance(nested, list):
            return list(nested)
    return []


def iter_agent_events(
    message: str,
    history: list[Any],
    request_id: str,
    *,
    attachments: list[Any] | None = None,
    deadline: float | None = None,
    stop: Event | None = None,
) -> Iterator[tuple[str, Any]]:
    """贯穿整请求预算与停止信号；流执行中的看门狗由 API 收口。

    `attachments` 是后端已解析好的本轮图片（`{id, mime, data: bytes}`），
    只在本轮用户消息里用一次；没有附件时连参数都不传，保持旧调用兼容。
    """
    extra: dict[str, Any] = {}
    if attachments is not None:
        extra["attachments"] = attachments
    gen = stream_reply(message, history, request_id, user_context=None,
                       deadline=deadline, stop=stop, **extra)
    try:
        for event in gen:
            if stop is not None and stop.is_set():
                return
            if deadline is not None and monotonic() >= deadline:
                raise TimeoutError
            yield from _normalize_agent_event(event)
    finally:
        if hasattr(gen, "close"):
            gen.close()


def _normalize_agent_event(event: Any) -> Iterator[tuple[str, Any]]:
    if isinstance(event, tuple) and len(event) == 2:
        kind, payload = event
        if kind == "sources":
            yield kind, extract_sources_items(payload)
            return
        if kind in FORWARDED_KINDS:
            yield kind, payload
            return

    if isinstance(event, dict):
        kind = event.get("type") or event.get("event")
        if kind == "sources":
            yield kind, extract_sources_items(event.get("data", event))
            return
        if kind in FORWARDED_KINDS:
            payload = event.get("data", event)
            if isinstance(payload, dict):
                payload = {k: v for k, v in payload.items() if k != "type"}
            yield kind, payload
            return

    yield "error", {"message": "Agent 返回了未知事件", "code": "internal_error", "retryable": True}

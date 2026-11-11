"""从 Agent 拉取内部事件（仅 stream_reply）。"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from server.agent.stream import stream_reply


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
) -> Iterator[tuple[str, Any]]:
    """产出 (kind, payload)：status | token | sources | error。"""
    for event in stream_reply(message, history, request_id, user_context=None):
        yield from _normalize_agent_event(event)


def _normalize_agent_event(event: Any) -> Iterator[tuple[str, Any]]:
    if isinstance(event, tuple) and len(event) == 2:
        kind, payload = event
        if kind == "sources":
            yield kind, extract_sources_items(payload)
            return
        if kind in ("status", "token", "error"):
            yield kind, payload
        return

    if isinstance(event, dict):
        kind = event.get("type") or event.get("event")
        if kind == "sources":
            yield kind, extract_sources_items(event.get("data", event))
            return
        if kind in ("status", "token", "error"):
            payload = event.get("data", event)
            if isinstance(payload, dict):
                payload = {k: v for k, v in payload.items() if k != "type"}
            yield kind, payload
            return

    yield "error", {"message": "Agent 返回了未知事件", "code": "internal_error", "retryable": True}

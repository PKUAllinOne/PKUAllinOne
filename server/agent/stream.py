"""Agent 对 API 层的唯一入口：`stream_reply`（契约④ 内部事件，不发 done）。

事件词汇 = 契约④ §2：`status` / `thinking` / `tool_call` / `tool_result` / `token` /
`sources`，失败改发 `error`；`done` 和 SSE 编排由 server/api 负责（领地：后端服务岗）。

`history` 真正进图（多轮上下文补全）、检索与模型故障按异常类型区分而不是靠字符串猜、
工具过程成对上报 `tool_call` / `tool_result`（`tool_call_id` 配对，明细只进正文和 sources）。
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from time import monotonic
from typing import Any

from core.embeddings import EmbeddingError
from core.llm import LLMError
from server.agent.errors import RECOVERABLE_RETRIEVAL_CODES, AgentError
from server.agent.graph import graph, loop_timeout
from server.agent.prompts import PROMPT_VERSION
from server.retrieval.types import RetrievalError

logger = logging.getLogger("server.agent.stream")

# 契约④ §2 的事件载荷：只透传这些字段，图里的中间状态不外泄
_EVENT_FIELDS: dict[str, tuple[str, ...]] = {
    "status": ("step", "message"),
    "thinking": ("text",),
    "tool_call": ("tool_call_id", "name", "args"),
    "tool_result": ("tool_call_id", "ok", "summary", "count"),
}


def _to_event(payload: dict[str, Any]) -> dict[str, Any] | None:
    kind = payload.get("kind")
    fields = _EVENT_FIELDS.get(kind or "")
    if not fields:
        return None
    event = {"type": kind}
    for field in fields:
        if payload.get(field) is not None:
            event[field] = payload[field]
    return event


def stream_reply(
    message: str,
    history: list | None = None,
    request_id: str = "",
    user_context: dict | None = None,
) -> Iterator[dict[str, Any]]:
    """逐事件 yield：status* → (thinking|tool_call|tool_result|token)* → sources。"""
    _ = user_context  # 本期匿名调用；个人课表等用户体系上线后按权限过滤
    logger.info("stream_reply start request_id=%s history_turns=%d prompt=%s",
                request_id or "-", len(history or []), PROMPT_VERSION)

    sources: list[dict[str, Any]] = []
    last_status: dict[str, Any] | None = None
    inputs = {"question": message, "history": history or [], "request_id": request_id,
              "deadline": monotonic() + loop_timeout()}
    try:
        for mode, payload in graph.stream(inputs, stream_mode=["custom", "updates"]):
            if mode != "custom":
                for delta in payload.values() if isinstance(payload, dict) else []:
                    if isinstance(delta, dict) and delta.get("sources") is not None:
                        sources = list(delta["sources"])
                continue
            if not (isinstance(payload, tuple) and len(payload) == 2):
                continue
            kind, data = payload
            if kind == "token":
                yield {"type": "token", "text": data}
                continue
            if kind != "event" or not isinstance(data, dict):
                continue
            event = _to_event(data)
            if event is None or (event["type"] == "status" and event == last_status):
                continue  # 连续两轮同样的进度文案没有信息量
            if event["type"] == "status":
                last_status = event
            yield event
    except Exception as exc:  # 任何上游异常都要变成契约内的 error 事件
        error = classify(exc)
        logger.exception("stream_reply failed request_id=%s code=%s", request_id or "-", error.code)
        yield error.to_event()
        return

    logger.info("stream_reply done request_id=%s sources=%d", request_id or "-", len(sources))
    yield {"type": "sources", "items": sources}


def classify(exc: Exception) -> AgentError:
    """区分资料不足（正常拒答，不走这里）、检索故障和模型故障。"""
    if isinstance(exc, RetrievalError):
        if exc.code in RECOVERABLE_RETRIEVAL_CODES:
            return AgentError("retrieval_unavailable", "资料查询暂时不可用，请稍后重试",
                              bool(exc.retryable))
        return AgentError("internal_error", "检索请求参数有误", False)
    if isinstance(exc, EmbeddingError):
        return AgentError("retrieval_unavailable", "资料查询暂时不可用，请稍后重试",
                          bool(exc.retryable))
    if isinstance(exc, LLMError):
        return AgentError("model_unavailable", exc.message, bool(exc.retryable))
    return AgentError("internal_error", "服务暂时不可用，请稍后重试", True)

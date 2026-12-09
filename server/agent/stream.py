"""Agent 对 API 层的唯一入口：`stream_reply`（契约④ 内部事件，不发 done）。

事件词汇 = 契约④ §2：`status` / `thinking` / `tool_call` / `tool_result` / `token` /
`sources` / `usage`，失败改发 `error`；`done` 和 SSE 编排由 server/api 负责（领地：后端服务岗）。

`history` 真正进图（多轮上下文补全）、检索与模型故障按异常类型区分而不是靠字符串猜、
工具过程成对上报 `tool_call` / `tool_result`（`tool_call_id` 配对，明细只进正文和 sources）。
图片只随本轮用户消息读一次；本轮 token 计量（含图片换算 token）以 `usage` 上报，只报不扣。
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from threading import Event
from typing import Any

from core.embeddings import EmbeddingError
from core.llm import LLMError
from server.agent import usage as usage_meter
from server.agent.errors import RECOVERABLE_RETRIEVAL_CODES, AgentError, check_request
from server.agent.graph import graph, initial_state
from server.agent.prompts import PROMPT_VERSION
from server.retrieval.types import RetrievalError

logger = logging.getLogger("server.agent.stream")

# 契约④ §2 的事件载荷：只透传这些字段，图里的中间状态不外泄
_EVENT_FIELDS: dict[str, tuple[str, ...]] = {
    "status": ("step", "message"),
    "thinking": ("text",),
    "tool_call": ("tool_call_id", "name", "args"),
    "tool_result": ("tool_call_id", "ok", "summary", "count"),
    "usage": ("prompt_tokens", "completion_tokens", "total_tokens", "estimated"),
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


def _prompt_text(question: str, history: list | None) -> str:
    turns = [t.get("content") for t in history or [] if isinstance(t, dict)]
    return "\n".join([question, *(text for text in turns if isinstance(text, str))])


def _usage_event(acc: dict | None, question: str, history: list | None,
                 answer: str) -> dict:
    payload = usage_meter.finalize(acc, prompt_text=_prompt_text(question, history),
                                   answer_text=answer)
    return {"type": "usage", **payload}


def _with_missing(acc: dict | None, answer: str) -> dict:
    """出错收口：已经出过正文就按"生成调用缺 usage"处理，走兜底估算。"""
    current = dict(acc or usage_meter.empty())
    if answer:
        current["missing_calls"] = int(current.get("missing_calls", 0)) + 1
    return current


def stream_reply(
    message: str,
    history: list | None = None,
    request_id: str = "",
    user_context: dict | None = None,
    attachments: list | None = None,
    *,
    deadline: float | None = None,
    stop=None,
) -> Iterator[dict[str, Any]]:
    """逐事件 yield：status* → (thinking|tool_call|tool_result|token)* → sources → usage。"""
    _ = user_context  # 本期匿名调用；个人课表等用户体系上线后按权限过滤
    logger.info("stream_reply start request_id=%s history_turns=%d images=%d prompt=%s",
                request_id or "-", len(history or []), len(attachments or []),
                PROMPT_VERSION)

    sources: list[dict[str, Any]] = []
    answer_parts: list[str] = []
    usage: dict = usage_meter.empty()
    last_status: dict[str, Any] | None = None
    closed = Event()

    def stopped():
        return closed.is_set() or bool(stop is not None and (
            stop() if callable(stop) else stop.is_set()))

    inputs = None
    updates = None
    try:
        inputs = initial_state(message, history, request_id, attachments=attachments,
                               deadline=deadline, stop=stopped)
        usage = inputs.get("usage") or usage
        check_request(inputs["request_deadline"], stopped)
        updates = graph.stream(inputs, stream_mode=["custom", "updates"])
        for mode, payload in updates:
            check_request(inputs["request_deadline"], stopped)
            if mode != "custom":
                for delta in payload.values() if isinstance(payload, dict) else []:
                    if not isinstance(delta, dict):
                        continue
                    if delta.get("sources") is not None:
                        sources = list(delta["sources"])
                    if isinstance(delta.get("usage"), dict):
                        usage = delta["usage"]
                continue
            if not (isinstance(payload, tuple) and len(payload) == 2):
                continue
            kind, data = payload
            if kind == "token":
                answer_parts.append(data)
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
        check_request(inputs["request_deadline"], stopped)
    except Exception as exc:  # noqa: BLE001 -- 流边界将任何上游异常收敛为 error 事件
        error = classify(exc)
        logger.warning("stream_reply failed: %s", type(exc).__name__)
        closed.set()
        answer = "".join(answer_parts)
        if usage_meter.consumed(usage) or answer:
            yield _usage_event(_with_missing(usage, answer), message, history, answer)
        yield error.to_event()
        return
    finally:
        closed.set()
        if updates is not None:
            close = getattr(updates, "close", None)
            if close is not None:
                close()

    answer = "".join(answer_parts)
    logger.info("stream_reply done request_id=%s sources=%d usage=%d estimated=%s",
                request_id or "-", len(sources),
                usage.get("total_tokens", 0), usage.get("missing_calls", 0) > 0)
    yield {"type": "sources", "items": sources}
    yield _usage_event(usage, message, history, answer)


def classify(exc: Exception) -> AgentError:
    """区分资料不足（正常拒答，不走这里）、检索故障和模型故障。"""
    if isinstance(exc, AgentError):
        return exc
    if isinstance(exc, LLMError) and exc.code in ("timeout", "cancelled"):
        return AgentError("internal_error", exc.message, bool(exc.retryable))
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

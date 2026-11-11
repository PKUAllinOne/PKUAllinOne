"""Agent 对 API 层的唯一入口：`stream_reply`（契约④ 内部事件，不发 done）。

事件词汇与后端 Phase1 草稿一致：`status` / `token` / `sources` / `error`；
`done` 和 SSE 编排由 server/api 负责（领地：潘宇辉）。

与草稿的差别：history 真正进图、检索/模型故障按异常类型区分而不是靠字符串猜。
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from typing import Any

from core.embeddings import EmbeddingError
from core.llm import LLMError
from server.agent.errors import RECOVERABLE_RETRIEVAL_CODES, AgentError
from server.agent.graph import graph
from server.retrieval.types import RetrievalError

logger = logging.getLogger("server.agent.stream")

STATUS_RETRIEVING = {"step": "retrieving", "message": "正在查找相关资料"}
STATUS_GENERATING = {"step": "generating", "message": "正在组织回答"}


def stream_reply(
    message: str,
    history: list | None = None,
    request_id: str = "",
    user_context: dict | None = None,
) -> Iterator[dict[str, Any]]:
    """逐事件 yield：status* → token* → sources；失败改发 error。"""
    _ = user_context  # 本期匿名调用；个性化资料等用户体系上线再接
    logger.info("stream_reply start request_id=%s history_turns=%d",
                request_id or "-", len(history or []))

    yield {"type": "status", **STATUS_RETRIEVING}

    sources: list[dict[str, Any]] = []
    generating_announced = False

    try:
        for mode, payload in graph.stream(
            {"question": message, "history": history or []},
            stream_mode=["custom", "updates"],
        ):
            if mode == "custom" and isinstance(payload, tuple) and payload[0] == "token":
                if not generating_announced:
                    generating_announced = True
                    yield {"type": "status", **STATUS_GENERATING}
                yield {"type": "token", "text": payload[1]}
            elif mode == "updates" and isinstance(payload, dict):
                for delta in payload.values():
                    if isinstance(delta, dict) and "sources" in delta:
                        sources = list(delta["sources"])
    except Exception as exc:  # 任何上游异常都要变成契约内的 error 事件
        error = classify(exc)
        logger.exception("stream_reply failed request_id=%s code=%s",
                         request_id or "-", error.code)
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

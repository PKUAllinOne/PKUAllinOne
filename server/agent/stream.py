"""Agent 内部流式事件：API 层通过 stream_reply 消费，不发 done。"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from typing import Any

from server.agent.graph import graph

logger = logging.getLogger("server.agent.stream")

_STATUS_RETRIEVING = {"type": "status", "step": "retrieving", "message": "正在查找相关资料"}
_STATUS_GENERATING = {"type": "status", "step": "generating", "message": "正在组织回答"}


def stream_reply(
    message: str,
    history: list | None = None,
    request_id: str = "",
    user_context: dict | None = None,
) -> Iterator[dict[str, Any]]:
    """Yield status | token | sources | error dict events. Never yield done."""
    _ = history, user_context  # 本期预留；多轮 history 尚未接入图
    logger.info("stream_reply start request_id=%s", request_id or "-")

    yield dict(_STATUS_RETRIEVING)

    sources: list[dict[str, Any]] = []
    generating_announced = False

    try:
        for mode, payload in graph.stream(
            {"question": message},
            stream_mode=["custom", "updates"],
        ):
            if mode == "custom" and isinstance(payload, tuple) and payload[0] == "token":
                if not generating_announced:
                    generating_announced = True
                    yield dict(_STATUS_GENERATING)
                yield {"type": "token", "text": payload[1]}
            elif mode == "updates" and isinstance(payload, dict):
                for delta in payload.values():
                    if isinstance(delta, dict) and "sources" in delta:
                        sources = list(delta["sources"])
    except Exception as exc:  # noqa: BLE001 —— 须映射为契约 error 事件
        code, retryable, user_message = _map_exception(exc)
        logger.exception(
            "stream_reply failed request_id=%s code=%s",
            request_id or "-",
            code,
        )
        yield {
            "type": "error",
            "code": code,
            "message": user_message,
            "retryable": retryable,
        }
        return

    yield {"type": "sources", "items": sources}


def _map_exception(exc: Exception) -> tuple[str, bool, str]:
    if _is_retrieval_unavailable(exc):
        return "retrieval_unavailable", True, "资料查询暂时不可用，请稍后重试"
    if _is_model_unavailable(exc):
        return "model_unavailable", True, "回答生成失败，请重试"
    return "internal_error", True, "服务暂时不可用，请稍后重试"


def _is_retrieval_unavailable(exc: Exception) -> bool:
    name = type(exc).__name__
    if name in {"RetrievalError", "EmbeddingError"}:
        return True
    code = getattr(exc, "code", None)
    if code in {"unavailable", "retrieval_unavailable"}:
        return True
    msg = str(exc).lower()
    return "retrieval" in msg or "fixture" in msg or "pgvector" in msg


def _is_model_unavailable(exc: Exception) -> bool:
    msg = str(exc).lower()
    if "deepseek" in msg or "api key" in msg or "openai" in msg:
        return True
    try:
        from openai import APIConnectionError, APIError, APITimeoutError

        if isinstance(exc, (APIError, APITimeoutError, APIConnectionError)):
            return True
    except ImportError:
        pass
    return isinstance(exc, (TimeoutError, ConnectionError))

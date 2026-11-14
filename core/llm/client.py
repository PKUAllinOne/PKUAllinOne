"""DeepSeek 客户端：流式给回答、非流式给短任务（query 改写），真实现调 API。

上层（agent/api）只依赖 `chat_stream` / `chat` 两个入口；失败统一收敛为 LLMError，
供 Agent 把模型故障和拒答、检索故障区分开（契约④要求）。
"""

import logging

from core.config import DEEPSEEK_API_KEY, DEEPSEEK_MODEL, env_float

logger = logging.getLogger("core.llm")


class LLMError(RuntimeError):
    """模型侧故障，与检索故障分开（契约④要求 Agent 区分拒答和故障）。"""

    def __init__(self, code: str, message: str, retryable: bool = False):
        super().__init__(message)
        self.code, self.message, self.retryable = code, message, retryable


def chat_stream(messages: list[dict]):
    """流式生成：逐段 yield 回答文本。"""
    yield from _stream_real(messages)


def chat(messages: list[dict]) -> str:
    """非流式单轮生成，用于检索 query 改写这类短任务。"""
    return _chat_real(messages)


# ---------- 真实现：DeepSeek ----------


def _client():
    from openai import OpenAI

    if not DEEPSEEK_API_KEY:
        raise LLMError("model_unavailable", "未配置 DEEPSEEK_API_KEY（cp deploy/.env.example .env 并填写）")
    # timeout 必须显式给：openai 默认不限时，上游卡住会把 SSE 拖到客户端超时
    return OpenAI(api_key=DEEPSEEK_API_KEY, base_url="https://api.deepseek.com",
                  timeout=env_float("DEEPSEEK_TIMEOUT", 60.0), max_retries=1)


def _wrap(exc: Exception) -> LLMError:
    logger.warning("deepseek failed: %s: %s", type(exc).__name__, exc)
    return LLMError("model_unavailable", "回答生成失败，请重试", True)


def _chat_real(messages: list[dict]) -> str:
    try:
        completion = _client().chat.completions.create(
            model=DEEPSEEK_MODEL, messages=messages, stream=False
        )
        return completion.choices[0].message.content or ""
    except LLMError:
        raise
    except Exception as exc:  # openai 侧异常统一收敛成 LLMError，供 Agent 分类
        raise _wrap(exc) from exc


def _stream_real(messages: list[dict]):
    try:
        stream = _client().chat.completions.create(
            model=DEEPSEEK_MODEL, messages=messages, stream=True
        )
        for chunk in stream:
            delta = chunk.choices[0].delta.content
            if delta:
                yield delta
    except LLMError:
        raise
    except Exception as exc:  # 流式中途断开同样按模型故障上报，不能伪装成拒答
        raise _wrap(exc) from exc

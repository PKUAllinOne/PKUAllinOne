"""DeepSeek 客户端：流式给回答、非流式给短任务（query 改写），真实现调 API / mock 回放 fixtures（同接口，环境变量 MOCK_LLM 切换）。

mock 纪律（docs/demo/Demo示范实现指南 §二）：fixtures 录制自真实运行（record.py），
接口签名零私货；q2 拒答回放逐字手工打磨。
"""

import json
import logging
import time
from pathlib import Path

from core.config import DEEPSEEK_API_KEY, DEEPSEEK_MODEL, mock_llm

FIXTURES_DIR = Path(__file__).parent / "fixtures"
logger = logging.getLogger("core.llm")


class LLMError(RuntimeError):
    """模型侧故障，与检索故障分开（契约④要求 Agent 区分拒答和故障）。"""

    def __init__(self, code: str, message: str, retryable: bool = False):
        super().__init__(message)
        self.code, self.message, self.retryable = code, message, retryable


def chat_stream(messages: list[dict]):
    """流式生成：逐段 yield 回答文本。两种模式同一个接口——上层（agent/api）无感知。"""
    if mock_llm():
        yield from _stream_mock(messages)
    else:
        yield from _stream_real(messages)


def chat(messages: list[dict]) -> str:
    """非流式单轮生成，用于检索 query 改写这类短任务。真/mock 同接口。"""
    if mock_llm():
        return _chat_mock(messages)
    return _chat_real(messages)



def _normalize(q: str) -> str:
    return q.strip().rstrip("？！?!。.")


def _last_user(messages: list[dict]) -> str:
    for m in reversed(messages):
        if m.get("role") == "user":
            return m.get("content", "")
    return ""


# ---------- mock：同接口的假实现，按"最后一问"匹配 fixtures 回放 ----------


def _stream_mock(messages: list[dict]):
    target = _normalize(_last_user(messages))
    for path in sorted(FIXTURES_DIR.glob("*.stream.jsonl")):
        lines = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
        meta = lines[0].get("_meta", {})
        if _normalize(meta.get("question", "")) == target:
            for obj in lines[1:]:
                if "text" in obj:
                    time.sleep(0.04)  # 打字机节奏
                    yield obj["text"]
            return
    # 无 fixture（放映模式遇到未录制的问题）：走拒答，行为与 prompt 规则 2 一致
    for piece in ["抱歉，", "知识库里没有相关资料，", "这个问题我回答不了。"]:
        time.sleep(0.04)
        yield piece


def _chat_mock(messages: list[dict]) -> str:
    """回放里模型不改写：原样返回 rewrite 请求里的 question，保证放映模式行为确定。"""
    payload = _last_user(messages)
    try:
        return str(json.loads(payload).get("question", payload))
    except (json.JSONDecodeError, AttributeError):
        return payload


# ---------- 真实现：DeepSeek ----------


def _client():
    from openai import OpenAI

    if not DEEPSEEK_API_KEY:
        raise LLMError("model_unavailable", "未配置 DEEPSEEK_API_KEY（cp deploy/.env.example .env 并填写）")
    return OpenAI(api_key=DEEPSEEK_API_KEY, base_url="https://api.deepseek.com")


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

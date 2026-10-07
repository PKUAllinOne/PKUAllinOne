"""DeepSeek 流式客户端：真实现调 API / mock 回放 fixtures（同接口，环境变量 MOCK_LLM 切换）。

mock 纪律（docs/demo/Demo示范实现指南 §二）：fixtures 录制自真实运行（record.py），
接口签名零私货；q2 拒答回放逐字手工打磨。
"""

import json
import time
from pathlib import Path

from core.config import DEEPSEEK_API_KEY, mock_llm

FIXTURES_DIR = Path(__file__).parent / "fixtures"


def chat_stream(messages: list[dict]):
    """流式生成：逐段 yield 回答文本。两种模式同一个接口——上层（agent/api）无感知。"""
    if mock_llm():
        yield from _stream_mock(messages)
    else:
        yield from _stream_real(messages)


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


# ---------- 真实现：DeepSeek 流式 ----------


def _stream_real(messages: list[dict]):
    from openai import OpenAI

    if not DEEPSEEK_API_KEY:
        raise RuntimeError("未配置 DEEPSEEK_API_KEY（cp deploy/.env.example .env 并填写）")
    client = OpenAI(api_key=DEEPSEEK_API_KEY, base_url="https://api.deepseek.com")
    stream = client.chat.completions.create(model="deepseek-chat", messages=messages, stream=True)
    for chunk in stream:
        delta = chunk.choices[0].delta.content
        if delta:
            yield delta

"""本轮 token 计量（契约④ §2.2）：上游 usage 优先，拿不到时按已生成内容兜底估算。

Agent 只上报、不扣额度——额度记账、超额拦截与重置由后端负责。
每次模型调用传一个空 dict 作为 sink；调用返回后 sink 为空即表示上游没给 usage。
"""

from __future__ import annotations


def empty() -> dict:
    return {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0,
            "calls": 0, "missing_calls": 0}


def merge(acc: dict | None, sink: dict | None) -> dict:
    """把一次调用的 usage sink 并进累计值；sink 为空记一笔缺失，留给兜底估算。"""
    current = dict(acc or empty())
    current["calls"] = int(current.get("calls", 0)) + 1
    if sink:
        current["prompt_tokens"] = int(current.get("prompt_tokens", 0)) + int(
            sink.get("prompt_tokens", 0))
        current["completion_tokens"] = int(current.get("completion_tokens", 0)) + int(
            sink.get("completion_tokens", 0))
        current["total_tokens"] = int(current.get("total_tokens", 0)) + int(
            sink.get("total_tokens", 0))
    else:
        current["missing_calls"] = int(current.get("missing_calls", 0)) + 1
    return current


def estimate_tokens(text: str) -> int:
    """兜底估算：中日韩字符按 1 token，其余字符按 4 个约 1 token。

    只用于上游没返回 usage 的断流/取消/超时场景，数值标记 `estimated=true`。
    """
    if not text:
        return 0
    wide = sum(1 for ch in text if "\u2e80" <= ch <= "\u9fff"
               or "\u3000" <= ch <= "\u303f" or "\uff00" <= ch <= "\uffef")
    narrow = len(text) - wide
    return wide + (narrow + 3) // 4


def finalize(acc: dict | None, *, prompt_text: str, answer_text: str) -> dict:
    """收口成契约 TokenUsage；有任何一次调用缺 usage 就整体标记 estimated。"""
    current = dict(acc or empty())
    prompt_tokens = int(current.get("prompt_tokens", 0))
    completion_tokens = int(current.get("completion_tokens", 0))
    total_tokens = int(current.get("total_tokens", 0))
    estimated = int(current.get("missing_calls", 0)) > 0
    if estimated:
        prompt_tokens = max(prompt_tokens, estimate_tokens(prompt_text))
        completion_tokens = max(completion_tokens, estimate_tokens(answer_text))
        total_tokens = max(total_tokens, prompt_tokens + completion_tokens)
    return {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens,
            "total_tokens": total_tokens, "estimated": estimated}


def consumed(acc: dict | None) -> bool:
    current = acc or {}
    return bool(current.get("calls") or current.get("prompt_tokens")
                or current.get("completion_tokens"))

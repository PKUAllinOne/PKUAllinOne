"""Agent 侧错误类型（契约④ §5：异常用带 code 和 retryable 的 AgentError）。

对外仍使用既有错误码枚举。期限耗尽和协作取消明确报错，不伪装成资料不足或成功。
"""

from __future__ import annotations

from time import monotonic

RECOVERABLE_RETRIEVAL_CODES = {"timeout", "unavailable", "invalid_config"}


class AgentError(RuntimeError):
    def __init__(self, code: str, message: str, retryable: bool = False):
        super().__init__(message)
        self.code, self.message, self.retryable = code, message, retryable

    def to_event(self) -> dict:
        return {"type": "error", "code": self.code,
                "message": self.message, "retryable": self.retryable}


def check_request(deadline=None, stop=None) -> None:
    """deadline 是 monotonic 绝对时刻；stop 支持 Event 或无参谓词。"""
    if stop is not None and (stop() if callable(stop) else stop.is_set()):
        raise AgentError("internal_error", "请求已取消", False)
    if deadline is not None and monotonic() >= deadline:
        raise AgentError("internal_error", "请求处理超时，请重试", True)

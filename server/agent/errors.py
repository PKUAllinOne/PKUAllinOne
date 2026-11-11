"""Agent 侧错误类型（契约④ §5：异常用带 code 和 retryable 的 AgentError）。

code 取值不超出 openapi.yaml 的错误码枚举：retrieval_unavailable / model_unavailable /
internal_error。检索参数是我们自己传错的，算 internal_error，不能骗调用方"等一下会好"。
"""

from __future__ import annotations

RECOVERABLE_RETRIEVAL_CODES = {"timeout", "unavailable", "invalid_config"}


class AgentError(RuntimeError):
    def __init__(self, code: str, message: str, retryable: bool = False):
        super().__init__(message)
        self.code, self.message, self.retryable = code, message, retryable

    def to_event(self) -> dict:
        return {"type": "error", "code": self.code,
                "message": self.message, "retryable": self.retryable}

"""契约④ ApiError 形状的 HTTP 异常。"""

from __future__ import annotations


class ApiHTTPError(Exception):
    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        *,
        retryable: bool = False,
        request_id: str | None = None,
    ) -> None:
        self.status_code = status_code
        self.code = code
        self.message = message
        self.retryable = retryable
        self.request_id = request_id
        super().__init__(message)

    def as_body(self) -> dict:
        body = {
            "code": self.code,
            "message": self.message,
            "retryable": self.retryable,
        }
        if self.request_id:
            body["request_id"] = self.request_id
        return body

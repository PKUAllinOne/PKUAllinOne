"""Authorization: Bearer 解析；缺失/无效 → 401 ApiError。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated

import jwt
from fastapi import Depends, Header

from server.api import users_repo
from server.api.auth_tokens import decode_access_token
from server.api.errors import ApiHTTPError


@dataclass(frozen=True)
class CurrentUser:
    id: str
    account: str


def _unauthorized(message: str = "未登录或登录态无效") -> ApiHTTPError:
    return ApiHTTPError(401, "unauthorized", message, retryable=False)


def get_current_user(
    authorization: Annotated[str | None, Header()] = None,
) -> CurrentUser:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise _unauthorized()
    token = authorization[7:].strip()
    if not token:
        raise _unauthorized()
    try:
        payload = decode_access_token(token)
    except jwt.PyJWTError as exc:
        raise _unauthorized() from exc
    user_id = payload.get("sub")
    if not isinstance(user_id, str) or not user_id:
        raise _unauthorized()
    user = users_repo.get_user_by_id(user_id)
    if user is None:
        raise _unauthorized()
    return CurrentUser(id=user.id, account=user.account)


RequireUser = Annotated[CurrentUser, Depends(get_current_user)]

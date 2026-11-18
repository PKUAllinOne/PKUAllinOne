"""POST /api/auth/register|login、GET /api/me。"""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel, Field

from server.api import users_repo
from server.api.auth_passwords import hash_password, verify_password
from server.api.auth_tokens import create_access_token
from server.api.deps import RequireUser
from server.api.errors import ApiHTTPError

router = APIRouter()


class AuthRequest(BaseModel):
    account: str = Field(min_length=1)
    password: str = Field(min_length=8)


def _token_response(user: users_repo.UserRow) -> dict:
    return {
        "access_token": create_access_token(user.id),
        "token_type": "bearer",
        "user": {"id": user.id, "account": user.account},
    }


@router.post("/api/auth/register", status_code=201)
def register(body: AuthRequest) -> dict:
    account = body.account.strip()
    if not account:
        raise ApiHTTPError(400, "invalid_request", "请输入账号", retryable=False)
    try:
        user = users_repo.create_user(account, hash_password(body.password))
    except ValueError as exc:
        if str(exc) == "account_exists":
            raise ApiHTTPError(409, "invalid_request", "账号已存在", retryable=False) from exc
        raise
    return _token_response(user)


@router.post("/api/auth/login")
def login(body: AuthRequest) -> dict:
    account = body.account.strip()
    user = users_repo.get_user_by_account(account) if account else None
    if user is None or not verify_password(body.password, user.password_hash):
        raise ApiHTTPError(401, "unauthorized", "账号或密码错误", retryable=False)
    return _token_response(user)


@router.get("/api/me")
def me(user: RequireUser) -> dict:
    return {"id": user.id, "account": user.account}

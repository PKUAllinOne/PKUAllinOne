"""POST /api/auth/register|login、GET /api/me。"""

from __future__ import annotations

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field, field_validator

from server.api import users_repo
from server.api.auth_passwords import DUMMY_HASH, hash_password, validate_password, verify_password
from server.api.auth_tokens import create_access_token
from server.api.deps import RequireUser
from server.api.errors import ApiHTTPError
from server.api.rate_limit import AUTH_RATE_LIMITER

router = APIRouter()


class AuthRequest(BaseModel):
    account: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=8, max_length=72)

    @field_validator("account")
    @classmethod
    def account_valid(cls, value: str) -> str:
        value = value.strip()
        if not value or len(value) > 64:
            raise ValueError("账号须为 1 至 64 字符")
        return value

    @field_validator("password")
    @classmethod
    def password_valid(cls, value: str) -> str:
        return validate_password(value)


def _limit(request: Request, account: str):
    ip = request.client.host if request.client else "unknown"
    if not AUTH_RATE_LIMITER.consume(ip, account):
        raise ApiHTTPError(429, "rate_limited", "认证请求过于频繁，请稍后再试", retryable=True)


def _token_response(user: users_repo.UserRow) -> dict:
    return {
        "access_token": create_access_token(user.id),
        "token_type": "bearer",
        "user": {"id": user.id, "account": user.account},
    }


@router.post("/api/auth/register", status_code=201)
def register(body: AuthRequest, request: Request) -> dict:
    account = body.account
    _limit(request, account)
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
def login(body: AuthRequest, request: Request) -> dict:
    account = body.account
    _limit(request, account)
    user = users_repo.get_user_by_account(account)
    valid = verify_password(body.password, user.password_hash if user else DUMMY_HASH)
    if user is None or not valid:
        raise ApiHTTPError(401, "unauthorized", "账号或密码错误", retryable=False)
    return _token_response(user)


@router.get("/api/me")
def me(user: RequireUser) -> dict:
    return {"id": user.id, "account": user.account}

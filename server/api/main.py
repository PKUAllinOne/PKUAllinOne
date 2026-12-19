"""契约④：auth / sessions / chat（Bearer）+ health / hello。

快速开始（需 .env 的 API key 与 pgvector，见 README.md）：
    cp deploy/.env.example .env && uv sync
    uv run uvicorn server.api.main:app --port 8000    # 打开 http://127.0.0.1:8000
"""

import asyncio
import logging
import threading
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from core.config import app_env, assert_runtime_config, is_shared_env
from core.db import connect as db_connect
from core.db import init_schema, psycopg
from server.api import sessions_repo
from server.api.attachments_routes import load_attachments_for_chat
from server.api.attachments_routes import router as attachments_router
from server.api.auth_passwords import PASSWORD_MESSAGE
from server.api.auth_routes import router as auth_router
from server.api.chat import prepare_chat, replay_turn, request_timeout, sse_chat_stream
from server.api.deps import RequireUser
from server.api.errors import ApiHTTPError
from server.api.rate_limit import CHAT_RATE_LIMITER
from server.api.sessions_routes import router as sessions_router

logger = logging.getLogger("server.api.main")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # 启动期 fail-fast：共享环境（staging/production）缺 key 或指着开发库时拒绝启动，
    # 而不是带着坏配置静默跑（core/config.assert_runtime_config）。
    assert_runtime_config()
    await asyncio.to_thread(_init_schema_or_degrade)
    logger.info("startup ok APP_ENV=%s", app_env())
    yield


def _init_schema_or_degrade() -> None:
    """启动时幂等建表（core/db 的加法迁移；users/sessions/messages 也从这里进）。

    共享环境建不了表就拒启；dev 允许先起 API 看页面（没起 pgvector 时告警继续）。
    """
    try:
        with db_connect() as conn:
            init_schema(conn)
            conn.commit()
    except (OSError, ValueError, TimeoutError, psycopg.Error) as exc:
        if is_shared_env():
            raise RuntimeError(f"启动配置不合法（APP_ENV={app_env()}）：数据库建表失败") from exc
        logger.warning("schema init skipped（%s）：%s", app_env(), type(exc).__name__)


app = FastAPI(title="PKUAllinOne Demo", lifespan=lifespan)
app.include_router(auth_router)
app.include_router(sessions_router)
app.include_router(attachments_router)

# 前端构建产物（web/ 下 npm run build 产出）。开发期用 `npm run dev`（vite 代理 /api）。
WEB_DIST = Path(__file__).resolve().parents[2] / "web" / "dist"


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=20000)
    session_id: str | None = Field(default=None, max_length=64)
    attachments: list[str] = Field(default_factory=list, max_length=8)
    client_request_id: str | None = Field(default=None, max_length=128)

    @field_validator("message")
    @classmethod
    def message_must_not_be_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("blank message")
        return stripped

    @field_validator("session_id")
    @classmethod
    def empty_session_id_as_none(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            return None
        return value

    @field_validator("client_request_id")
    @classmethod
    def empty_client_request_id_as_none(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            return None
        return value


def _new_request_id() -> str:
    return uuid.uuid4().hex[:12]


def _validation_message(exc: RequestValidationError) -> str:
    for err in exc.errors():
        loc = err.get("loc", ())
        if loc and loc[-1] == "message":
            return "请输入有效的问题内容"
        if loc and loc[-1] == "password":
            return PASSWORD_MESSAGE
        if loc and loc[-1] == "account":
            return "账号须为 1 至 64 字符"
        if loc and loc[-1] == "attachments":
            return "图片附件数量或格式无效"
    return "请求参数无效"


@app.exception_handler(ApiHTTPError)
async def api_http_error_handler(request: Request, exc: ApiHTTPError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content=exc.as_body())


@app.exception_handler(psycopg.Error)
@app.exception_handler(OSError)
async def storage_error_handler(request: Request, exc: Exception) -> JSONResponse:
    error = ApiHTTPError(503, "storage_unavailable", "存储暂不可用", retryable=True,
                         request_id=_new_request_id())
    return JSONResponse(status_code=503, content=error.as_body())


@app.exception_handler(RequestValidationError)
async def request_validation_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    request_id = _new_request_id()
    return JSONResponse(
        status_code=400,
        content={
            "code": "invalid_request",
            "message": _validation_message(exc),
            "retryable": False,
            "request_id": request_id,
        },
    )


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/health/ready")
def ready():
    """就绪检查：配置校验 + 数据库可达（不真调上游 API，不花额度）。

    `/api/health` 保持轻量探活不变（契约④）；本端点供负载均衡/compose healthcheck 用，
    DB 不可用或配置非法时返回 503。
    """
    checks: dict[str, str] = {}
    try:
        assert_runtime_config()
        checks["config"] = "ok"
    except RuntimeError as exc:
        checks["config"] = str(exc)
    try:
        with db_connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT 1")
        checks["db"] = "ok"
    except (OSError, ValueError, TimeoutError, psycopg.Error):  # 连接失败/配置无效/超时
        checks["db"] = "unavailable"
    ok = all(value == "ok" for value in checks.values())
    return JSONResponse(
        status_code=200 if ok else 503,
        content={"status": "ok" if ok else "degraded", "env": app_env(), "checks": checks},
    )


@app.post("/api/chat")
async def chat(req: ChatRequest, request: Request, user: RequireUser):
    request_id = req.client_request_id or _new_request_id()
    if not CHAT_RATE_LIMITER.consume():
        return JSONResponse(
            status_code=429,
            content={
                "code": "rate_limited",
                "message": "请求过于频繁，请稍后再试",
                "retryable": True,
                "request_id": request_id,
            },
        )

    deadline = time.monotonic() + request_timeout()
    abandoned = threading.Event()
    abandonment_handled = threading.Event()

    def cancel_prepared(turn):
        try:
            sessions_repo.finish_turn(turn.id, status="cancelled", content="", sources=[],
                                      error={"code": "cancelled", "message": "准备请求已终止",
                                             "retryable": False})
        except Exception:  # noqa: BLE001 准备取消的存储异常不回显连接信息
            logger.warning("准备取消持久化失败，需租约核查 request_id=%s", request_id)
        finally:
            abandonment_handled.set()

    def prepare():
        attachment_payloads = load_attachments_for_chat(user.id, req.attachments)
        turn = prepare_chat(user.id, req.session_id, req.message, req.client_request_id,
                            attachment_ids=[a["id"] for a in attachment_payloads])
        if abandoned.is_set() and turn.status == "running":
            cancel_prepared(turn)
        return turn, attachment_payloads

    preparation = asyncio.create_task(asyncio.to_thread(prepare))
    try:
        turn, attachment_payloads = await asyncio.wait_for(
            asyncio.shield(preparation), timeout=max(0.001, deadline - time.monotonic()))
    except (asyncio.CancelledError, TimeoutError) as exc:
        abandoned.set()

        def abandon_done(task):
            # 处理 worker 刚返回、取消标志尚未被它观察到的边界。
            if task.cancelled() or task.exception() is not None:
                return
            prepared, _ = task.result()
            if prepared.status == "running" and not abandonment_handled.is_set():
                asyncio.create_task(asyncio.to_thread(cancel_prepared, prepared))
        preparation.add_done_callback(abandon_done)
        if isinstance(exc, asyncio.CancelledError):
            raise
        raise ApiHTTPError(504, "request_timeout", "准备请求已超时", request_id=request_id) from exc
    except ApiHTTPError as exc:
        if not exc.request_id:
            exc.request_id = request_id
        raise

    stream = (replay_turn(turn, request_id) if turn.status != "running" else
              sse_chat_stream(req.message, turn.session_id, request_id, request,
                              turn.history, attachments=attachment_payloads or None,
                              turn_id=turn.id, message_id=turn.assistant_message_id,
                              deadline=deadline))
    return StreamingResponse(stream, media_type="text/event-stream")


@app.get("/test/hello")
def test_hello():
    # 课程 Demo 验收点：/test/hello 路径显示 hello world
    return PlainTextResponse("hello world")


_NO_BUILD_HINT = """
<!doctype html><html lang="zh"><head><meta charset="utf-8"><title>前端未构建</title>
<style>body{font-family:-apple-system,'PingFang SC',sans-serif;max-width:560px;margin:80px auto;padding:0 20px;color:#1f2329}
code{background:#f2f3f5;border-radius:4px;padding:2px 6px}
.card{border:1px solid #e9eaee;border-radius:12px;padding:18px 22px;line-height:1.9}</style></head>
<body><h2>还没有前端构建产物</h2>
<div class="card">请先在 <code>web/</code> 下执行：
<pre><code>npm install\nnpm run build</code></pre>
然后刷新本页；开发热更新模式用 <code>npm run dev</code>（需另起 uvicorn 于 8000 端口）。</div>
</body></html>
"""


@app.get("/")
def index():
    # dist 不存在时给一条人话提示，而不是 404
    if not WEB_DIST.is_dir():
        return HTMLResponse(_NO_BUILD_HINT)
    return HTMLResponse((WEB_DIST / "index.html").read_text(encoding="utf-8"))


# 静态资源挂载必须放在 API 路由之后，避免吞掉 /api/*
if WEB_DIST.is_dir():
    app.mount("/", StaticFiles(directory=WEB_DIST, html=True), name="web")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)

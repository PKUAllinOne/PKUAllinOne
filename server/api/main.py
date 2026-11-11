"""契约④的最小实现：POST /api/chat → SSE 事件流（token / sources / done / error）。

放映模式快速开始（无需任何 key、无需起 pgvector）：
    cp deploy/.env.example .env && uv sync
    uv run uvicorn server.api.main:app --port 8000    # 打开 http://127.0.0.1:8000

冒险模式（全真 API）：见 README.md。
开工后由后端服务岗接管：会话管理、部署等（契约④的辅助端点均后置）。
"""

import uuid
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from server.api.chat import sse_chat_stream
from server.api.rate_limit import CHAT_RATE_LIMITER

app = FastAPI(title="PKUAllinOne Demo")

# 前端构建产物（web/ 下 npm run build 产出）。开发期用 `npm run dev`（vite 代理 /api）。
WEB_DIST = Path(__file__).resolve().parents[2] / "web" / "dist"


class ChatRequest(BaseModel):
    message: str = Field(min_length=1)
    session_id: str | None = None
    client_request_id: str | None = None

    @field_validator("message")
    @classmethod
    def message_must_not_be_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("blank message")
        return stripped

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
    return "请求参数无效"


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


@app.post("/api/chat")
async def chat(req: ChatRequest, request: Request):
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

    session_id = req.session_id if req.session_id else _new_request_id()
    return StreamingResponse(
        sse_chat_stream(req.message, session_id, request_id, request),
        media_type="text/event-stream",
    )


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
<div class="card">放映模式请先在 <code>web/</code> 下执行：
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

"""契约④的最小实现：POST /api/chat → SSE 事件流（token / sources / done / error）。

放映模式快速开始（无需任何 key、无需起 pgvector）：
    cp deploy/.env.example .env && uv sync
    uv run uvicorn server.api.main:app --port 8000    # 打开 http://127.0.0.1:8000

冒险模式（全真 API）：见 README.md。
开工后由后端服务岗接管：会话管理、部署等（契约④的辅助端点均后置）。
"""

import json
import uuid
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from server.agent.graph import graph

app = FastAPI(title="PKUAllinOne Demo")

# 前端构建产物（web/ 下 npm run build 产出）。开发期用 `npm run dev`（vite 代理 /api）。
WEB_DIST = Path(__file__).resolve().parents[2] / "web" / "dist"


class ChatRequest(BaseModel):
    session_id: str = "demo"  # 多轮会话是后置功能，暂不使用（契约④）
    message: str


@app.post("/api/chat")
def chat(req: ChatRequest):
    return StreamingResponse(_sse_stream(req.message), media_type="text/event-stream")


@app.get("/test/hello")
def test_hello():
    # 课程 Demo 验收点：/test/hello 路径显示 hello world
    return PlainTextResponse("hello world")


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _sse_stream(message: str):
    sources: list = []
    try:
        # stream_mode 组合：custom = generate 节点逐 token 吐出；updates = 各节点落定的状态
        for mode, payload in graph.stream({"question": message}, stream_mode=["custom", "updates"]):
            if mode == "custom" and isinstance(payload, tuple) and payload[0] == "token":
                yield _sse("token", {"text": payload[1]})
            elif mode == "updates" and isinstance(payload, dict):
                for delta in payload.values():
                    if isinstance(delta, dict) and "sources" in delta:
                        sources = delta["sources"]
        if sources:
            yield _sse("sources", {"items": sources})
        yield _sse("done", {"message_id": uuid.uuid4().hex[:8]})
    except Exception as e:  # noqa: BLE001 —— SSE 里任何错误都必须变成 error 事件（契约④）
        print(f"[api] 生成失败：{e}")
        yield _sse("error", {"message": "回答生成失败，请重试"})


_NO_BUILD_HINT = """
<!doctype html><html lang="zh"><head><meta charset="utf-8"><title>前端未构建</title>
<style>body{font-family:-apple-system,"PingFang SC",sans-serif;max-width:560px;margin:80px auto;padding:0 20px;color:#1f2329}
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

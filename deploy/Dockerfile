# API 镜像：需要 compose 中的 db 服务（pgvector）与 .env 中的 API key。
# 构建上下文为仓库根目录：docker compose -f deploy/docker-compose.yml build

# ---- 前端构建（React + Vite + Tailwind）----
FROM node:20-slim AS web
WORKDIR /build
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

# ---- API ----
FROM python:3.12-slim-bookworm

WORKDIR /app

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1

COPY pyproject.toml uv.lock ./
COPY core/ core/
COPY pipeline/ pipeline/
COPY crawler/ crawler/
COPY server/ server/
# contracts/ 是运行时依赖：schema 校验（server/retrieval/validation）在 import 时读取
COPY contracts/ contracts/

# 构建后非 editable 安装，避免运行时依赖 dev 构建工具；parser 只按需装既有 extra。
ARG INSTALL_JIAOWU=false
RUN if [ "$INSTALL_JIAOWU" = "true" ]; then \
      uv sync --frozen --no-dev --no-editable --extra jiaowu; \
    else uv sync --frozen --no-dev --no-editable; fi

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONPATH="/app"

# 前端产物：server/api/main.py 挂载 web/dist 提供静态站点
COPY --from=web /build/dist web/dist

EXPOSE 8000

CMD ["uvicorn", "server.api.main:app", "--host", "0.0.0.0", "--port", "8000"]

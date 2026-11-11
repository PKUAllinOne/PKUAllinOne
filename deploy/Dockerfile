# API 镜像：放映模式（MOCK_*）可不依赖 pgvector；冒险模式需 compose 中的 db 服务。
# 构建上下文为仓库根目录：docker compose -f deploy/docker-compose.yml build
FROM python:3.12-slim-bookworm

WORKDIR /app

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1

COPY pyproject.toml uv.lock ./
COPY core/ core/
COPY pipeline/ pipeline/
COPY server/ server/

RUN uv sync --frozen --no-dev

ENV PATH="/app/.venv/bin:$PATH"

EXPOSE 8000

CMD ["uvicorn", "server.api.main:app", "--host", "0.0.0.0", "--port", "8000"]

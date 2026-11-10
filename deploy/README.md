# 部署（Demo / 本地）

本目录提供 **pgvector** 与 **FastAPI API** 的 Docker 编排。密钥与连接串只走仓库根目录 `.env`（模板见 [`.env.example`](.env.example)），不要写进镜像或 compose 明文。

## 1. 准备环境变量

在仓库根目录：

```bash
cp deploy/.env.example .env
```

- **放映模式**（默认）：保持 `MOCK_LLM=1`、`MOCK_SEARCH=1`，API key 可留空；可不启动数据库。
- **冒险模式**：填入 `DEEPSEEK_API_KEY`、`SILICONFLOW_API_KEY`，设 `MOCK_LLM=0`、`MOCK_SEARCH=0`，并启动 `db` 服务（见下）。

Compose 会给 `api` 容器注入 `DATABASE_URL=postgresql://pku:pku@db:5432/pku_demo`（覆盖模板里的 `localhost`），以便在容器网络内连 pgvector。

## 2. 启动

在仓库根目录执行（推荐先有 `.env`，便于覆盖 `MOCK_*`）：

```bash
docker compose -f deploy/docker-compose.yml --env-file .env up -d --build
```

**尚无 `.env` 时**（compose 内已默认 `MOCK_*=1`，`env_file.required=false`，可省略 `--env-file`）：

```bash
docker compose -f deploy/docker-compose.yml up -d --build
```

仅 API（放映模式、不依赖数据库）：

```bash
# 有 .env
docker compose -f deploy/docker-compose.yml --env-file .env up -d --build api
# 无 .env
docker compose -f deploy/docker-compose.yml up -d --build api
```

仅数据库：

```bash
docker compose -f deploy/docker-compose.yml up -d db
```

停止并删除容器（保留 `pgdata` 卷）：

```bash
docker compose -f deploy/docker-compose.yml down
```

## 3. 验收与健康检查

```bash
curl -s http://localhost:8000/api/health
# 期望：{"status":"ok"}

curl -s http://localhost:8000/test/hello
# 期望：hello world
```

浏览器访问 `http://localhost:8000/`：若镜像内没有 `web/dist`，会显示「前端未构建」提示；聊天 UI 需在宿主机 `cd web && npm ci && npm run build` 后重新构建镜像，或自行挂载 `web/dist`（本期未默认挂载）。

## 4. 说明与注意

| 项 | 说明 |
| --- | --- |
| 构建上下文 | `api` 的 Dockerfile 在 `deploy/Dockerfile`，上下文为仓库根（需 `pyproject.toml`、`core/`、`server/` 等） |
| `depends_on` | `api` 对 `db` 为 **软依赖**（`required: false`）；只 `up api` 时不必起 pgvector |
| 全量 `up` | 同时起 `db` 与 `api` 时，API 会等 `db` 健康后再启动（mock 模式下仍会通过，仅多等几秒） |
| 冒险模式 | 需 `db` + 正确 key + `MOCK_*=0`；入库与清洗仍在宿主机用 `uv run`（见根目录 [README.md](../README.md)） |
| 端口 | API `8000`，PostgreSQL `5432`（与本地已有服务冲突时请改 compose 映射） |

本地不用 Docker 跑 API 时，仍可用根目录 README 中的 `uv run uvicorn server.api.main:app --port 8000`。

# 部署（本地开发 / 共享环境）

本目录提供 **pgvector** 与 **FastAPI API** 的 Docker 编排。密钥与连接串只走 `.env` 文件（模板见 [`.env.example`](.env.example) / [`.env.prod.example`](.env.prod.example)），不要写进镜像或 compose 明文。

## 0. 环境隔离（先读这节）

一套代码跑在多处，靠三样东西保持互不干扰：

| 隔离维度 | 机制 | 谁来定 |
| --- | --- | --- |
| **我是谁** | `APP_ENV`（`dev` / `ci` / `staging` / `production`） | 每个环境的 `.env` 文件 |
| **数据存哪** | `DATABASE_URL`（库名区分：`pku_demo` / `pku_staging` / `pku_prod`） | 每个环境的 `.env` 文件 |
| **跑哪套容器** | compose project 名（`-p`）+ 独立 env 文件 + 独立数据卷 | 启动命令 |

**fail-fast 校验**：`staging` / `production` 启动时强制校验（`core/config.assert_runtime_config`，挂在 FastAPI lifespan 上）——缺 API key、或 `DATABASE_URL` 还指着开发库 `pku_demo`，**服务直接拒绝启动**并在日志写明缺什么。设计取向是：宁可起不来，也不能带着坏配置静默跑。`dev` / `ci` 不做约束（没填 key 也能跑测试、看页面）。

| `APP_ENV` | 用途 | 启动校验 | 限流默认 |
| --- | --- | --- | --- |
| `dev`（默认） | 本地开发 | 无 | 20 req/s、突发 60 |
| `ci` | 测试 / 脚本打桩 | 无 | 同 dev |
| `staging` | 预发（同机与 prod 各一套） | 严格 | 0.2 req/s、突发 5（env 可调） |
| `production` | 生产 | 严格 | 0.2 req/s、突发 5（env 可调） |

**配置文件放哪**：

- 本地开发：仓库根 `.env`（模板 `deploy/.env.example`，已 gitignore）；
- 共享环境：**仓库外**，如 `/etc/pkuallinone/prod.env`、`/etc/pkuallinone/staging.env`（模板 `deploy/.env.prod.example`，`chmod 600`）。放仓库外的原因：共享服务器上的配置属于运维资产，不该跟着 `git pull` 被覆盖，也永远不进 git。

**开发 / 生产还有意做成不同的地方**（不是遗漏，是防误伤）：

- 本地 compose 映射 `5432`（方便 psql 调试）；共享环境编排**不映射数据库端口**，库只在 compose 内网可达；
- compose 文件不写死 `container_name`——容器名由 `-p` 项目名决定，同机 staging / prod 各在自己的命名空间，互不抢名字、数据卷（`pgdata`）也各自独立；
- 共享环境写库有防呆：`ingest` 在 `staging` / `production` 下必须显式加 `--force`（它是事务内替换文档全部 chunks 的破坏性写入）。

**健康检查分层**：

- `GET /api/health`——轻量探活，不碰 DB（契约④）；
- `GET /api/health/ready`——就绪检查：配置校验 + DB 可达（不真调上游 API、不花额度），不可用返回 503。共享环境 compose 的 healthcheck 指向它。

**启动即建表**：API 启动时执行 `core/db.init_schema`（幂等 DDL，`CREATE TABLE IF NOT EXISTS`）。共享环境建表失败直接拒启；dev 允许先起 API（没起 pgvector 时告警继续）。后续 users / sessions 等新表走同一入口。

## 1. 本地开发（dev）

在仓库根目录：

```bash
cp deploy/.env.example .env
```

填入 `DEEPSEEK_API_KEY`、`SILICONFLOW_API_KEY`（各自申请、各自保管，见 AGENTS.md「环境与 key」）。

Compose 会给 `api` 容器注入 `DATABASE_URL=postgresql://pku:pku@db:5432/pku_demo`（覆盖模板里的 `localhost`），以便在容器网络内连 pgvector。

## 2. 启动（本地）

在仓库根目录执行（推荐先有 `.env`）：

```bash
docker compose -f deploy/docker-compose.yml --env-file .env up -d --build
```

仅数据库：

```bash
docker compose -f deploy/docker-compose.yml up -d db
```

停止并删除容器（保留 `pgdata` 卷）：

```bash
docker compose -f deploy/docker-compose.yml down
```

## 3. 共享环境（staging / production，同机可各起一套）

编排文件 [docker-compose.prod.yml](docker-compose.prod.yml)。首次准备配置（**放仓库外**）：

```bash
sudo mkdir -p /etc/pkuallinone
sudo cp deploy/.env.prod.example /etc/pkuallinone/prod.env
sudo chmod 600 /etc/pkuallinone/prod.env
# 编辑 prod.env：填 key、POSTGRES_DB（如 pku_prod）、POSTGRES_PASSWORD、HOST_PORT
```

启动（`-p` 决定项目命名空间，两套环境各自独立）：

```bash
# 生产
docker compose -p pku-prod -f deploy/docker-compose.prod.yml \
  --env-file /etc/pkuallinone/prod.env up -d --build

# 预发（复制 prod.env 为 staging.env，改 APP_ENV=staging、POSTGRES_DB=pku_staging、HOST_PORT）
docker compose -p pku-staging -f deploy/docker-compose.prod.yml \
  --env-file /etc/pkuallinone/staging.env up -d --build
```

注意：

- **数据库端口不映射宿主机**，只在 compose 内网可达。运维要进库用 `docker compose -p pku-prod exec db psql -U pku -d pku_prod`；
- 配置改了要 `up -d` 重建容器才生效（`restart` 不重读 env）；
- 数据入库（共享环境）：`APP_ENV` 为共享档时 `ingest` 必须显式 `--force`——它是破坏性替换写入：
  `docker compose -p pku-prod -f deploy/docker-compose.prod.yml --env-file /etc/pkuallinone/prod.env run --rm api python -m server.retrieval.ingest --force`；
- 更新发布：仓库根 `git pull` → 重新 `up -d --build`。回滚用 `git checkout <旧提交>` 后重建。

## 4. 验收与健康检查

```bash
curl -s http://localhost:8000/api/health
# 期望：{"status":"ok"}（轻量探活，不碰 DB）

curl -s http://localhost:8000/api/health/ready
# 期望：{"status":"ok","env":"dev","checks":{"config":"ok","db":"ok"}}
# DB 挂了或配置非法 → 503 {"status":"degraded",...}

curl -s http://localhost:8000/test/hello
# 期望：hello world
```

浏览器访问 `http://localhost:8000/`：镜像构建含前端产物（`deploy/Dockerfile` 多阶段构建：node 构建 `web/dist` → 拷入 API 镜像）。改前端后需重新 `up -d --build`。

## 5. 说明与注意

| 项 | 说明 |
| --- | --- |
| 构建上下文 | `api` 的 Dockerfile 在 `deploy/Dockerfile`，上下文为仓库根（需 `pyproject.toml`、`core/`、`server/` 等） |
| `depends_on` | 本地编排 `api` 对 `db` 为 **软依赖**（`required: false`）；共享环境编排为硬依赖 |
| 全量 `up` | 同时起 `db` 与 `api` 时，API 会等 `db` 健康后再启动 |
| 数据 | 入库与清洗仍在宿主机用 `uv run`（见根目录 [README.md](../README.md)） |
| 端口 | 本地 API `8000`、PostgreSQL `5432`（冲突时改 compose 映射）；共享环境 `HOST_PORT` 在 env 文件里定 |

本地不用 Docker 跑 API 时，仍可用根目录 README 中的 `uv run uvicorn server.api.main:app --port 8000`。

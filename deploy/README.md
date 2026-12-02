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

**一键（推荐）**——仓库根目录，需已有 `.env`：

```bash
make up
# 或：bash deploy/dev-up.sh
```

等价手写：

```bash
docker compose -f deploy/docker-compose.yml --env-file .env up -d --build
```

仅数据库：

```bash
docker compose -f deploy/docker-compose.yml up -d db
```

停止并删除容器（保留 `pgdata` 卷）：

```bash
make down
# 或：docker compose -f deploy/docker-compose.yml down
```

探活：

```bash
make health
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
- 默认启动只执行幂等建表，不自动 ingest。`CLEAN_DATA_HOST_PATH` 挂到 `/app/data/clean`，只读且宿主目录须存在；先核对目标库和选定子目录，不盲目全量入库；
- 手工入库（共享环境）须另行确认替换范围后显式 `--force --data-dir /app/data/clean/<选定子目录>`，它会替换选定文档全部 chunks。执行前核对输入文件及备份，不把全量命令作为启动步骤；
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

## 6. 课程服务器（无 rootless Docker 时）

课服若无法 `docker compose`（无权限 / 无 Docker），采用 **本机进程** 方案：

| 组件 | 做法 |
| --- | --- |
| Postgres / pgvector | 用户态安装（如 micromamba 环境内的 postgres），自选端口（例：`55451`） |
| API | `uv run uvicorn server.api.main:app --host 127.0.0.1 --port 8011` |
| 配置 | 仓库外 `runtime.env`（含 `DATABASE_URL`、`JWT_SECRET`、模型 key），`chmod 600` |
| 前端 | 本机 `cd web && npm ci && npm run build`，再 `scp -r dist` 到课服 `web/dist`（课服常无 GitHub 凭据，勿依赖服务器 `git pull`） |
| 访问 | **不要公网暴露 8011**；演示机 SSH 隧道：`ssh -N -L 8011:127.0.0.1:8011 -p <ssh端口> <user>@<课服>`，浏览器打开 `http://127.0.0.1:8011` |

启动脚本模板：[pku-start.example.sh](pku-start.example.sh)（复制到课服 `~/bin/pku-start.sh` 后按路径修改）。

最小验收：

```bash
curl -s http://127.0.0.1:8011/api/health
curl -s http://127.0.0.1:8011/api/health/ready
```

## 7. 常见故障排查

| 现象 | 可能原因 | 处理 |
| --- | --- | --- |
| 启动直接退出，日志提 `JWT_SECRET` / `pku_demo` | `APP_ENV=staging\|production` 校验失败 | 补齐密钥；生产库名不要用 `pku_demo` |
| `/api/health` ok 但 `/ready` 503 | DB 未起、连错库、防火墙 | 查 `DATABASE_URL`、postgres 进程、`connect_timeout` |
| 登录 401 / 注册 500 | JWT 未配、表未建、时区/编码 | 确认 lifespan 建表成功；`JWT_SECRET` ≥32 且非弱占位 |
| chat 一直转圈后 error | 模型 key 无效、超时、上游限流 | 看 uvicorn 日志异常**类型名**（不应出现 key 明文）；调大 `AGENT_REQUEST_TIMEOUT` 或先 MOCK |
| 课服 `git fetch` 要用户名密码 | 无 GitHub 凭据 | 本地拉代码构建前端，`scp` `web/dist`；或配置 deploy key |
| 隧道连上但页面旧 | `web/dist` 未更新 | 重新 `npm run build` 并覆盖课服 `dist` 后重启 API |
| 429 `rate_limited` | 进程内 TokenBucket | 调 `.env` 的 `CHAT_RATE_LIMIT` / `CHAT_RATE_BURST`；多实例需网关限流 |
| 端口占用 | 本机或其他组占用 | 换 `PKU_PORT` / compose `HOST_PORT` |

并发自测（打桩、不连真模型）：`make smoke-concurrent`。

## 8. 会话执行、认证与镜像边界

- 同一用户的非空 `client_request_id` 绑定规范化后的问题和输入 `session_id`。相同请求终态重放固定消息 ID；不同内容、running、同会话另一执行均返回 409。空 ID 兼容，但不保证跨请求幂等。
- `chat_turns` 是加法 DDL，固定 user/assistant ID 与 ordinal；assistant 初始 running，终态条件更新一次。新历史只使用 completed 整轮；legacy 已完成记录按原记录保留，不臆造配对。
- `AGENT_REQUEST_TIMEOUT` 默认 90 秒，含准备和流消费。生产者持有同步生成器并在同线程关闭，队列有界。超时/取消只请求停止；`CHAT_STOP_GRACE` 等待有界，不意味着同步上游已立刻停止。未退出生产者仍占用会话。
- `CHAT_STALE_GRACE` 默认 30 秒。租约过期后下一次准备会将遗留 running 标为 failed（`stale_turn`），原请求可重放，不自动调模型；执行占用仍保留。运维必须核实旧进程和上游已停止，再在受控维护环境调用 `sessions_repo.release_stale_turn(user_id, turn_id, confirmed_stopped=True)`；该操作有归属及过期条件，禁止未经核实自动释放。
- 密码至少 8 字符且 UTF-8 不超过 72 字节，不截断；账号 1–64 字符。未知账号执行 dummy bcrypt 校验，登录错误统一。认证限流分别按 socket IP/账号，TTL 与表容量有界；不信任任意转发头。限流仅每进程有效，多 worker/多实例需额外网关全局限流。
- 共享环境 JWT 必填且至少 32 字节，拒绝明显占位/重复弱值；模板留空，错误不会回显值。生产 compose 显式透传 JWT、认证/请求预算与 DB 超时。
- Docker 使用 `--frozen --no-dev --no-editable`，构建工具仅用于构建，不带 dev 测试组。API 不需要教务 parser；确需镜像执行 parser 时设置 `INSTALL_JIAOWU=true`，只启用已有 `jiaowu` extra。此 extra 不包含 python-pptx，PPT 清洗应使用宿主机已准备的离线环境，不假定生产 API 含全套 parser。

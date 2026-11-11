# PKUAllinOne · 北大百事通

> 把散落的北大信息，装进一个对话框——你用大白话问北大的办事流程、联系方式、课程信息、培养方案，它只根据知识库回答，并附上来源。

**当前状态**：整条链路已经真实跑通——真爬语料（教务部通知 10 篇）→ 清洗切片 → BGE-M3 向量化 → pgvector 入库 → 检索 + DeepSeek 生成。两套演示模式随时可跑：**放映模式**（全回放、零 key 零数据库，稳定复现）和**冒险模式**（全真 API + 真数据库）。

## 新人三步走

1. **知道我们在做什么** → 读 [docs/项目介绍与规划.md](docs/项目介绍与规划.md)。不用有背景知识，它从"为什么做"讲到 RAG 原理，顺着读就行。
2. **看到它真的能用** → 按下面"快速开始"跑放映模式，五分钟内在浏览器里看到三问演示（正常作答带来源 / 干净拒答 / 双来源）。想看懂每一站发生了什么，读 [docs/demo/Demo走读.md](docs/demo/Demo走读.md)（不要求背景知识）。
3. **开工** → 读 [docs/roles/00-总览.md](docs/roles/00-总览.md) §一的角色阅读路线表，按你的岗位读对应契约文档，到你的目录（领地）里干活。

给 AI 编程助手看的组规（红线、领地划分）在 [AGENTS.md](AGENTS.md)。

**对接后端 HTTP**：先读 [docs/api/对外接口-Phase1.md](docs/api/对外接口-Phase1.md)（本期已实现 / 未实现一览），字段权威见 [`contracts/openapi.yaml`](contracts/openapi.yaml)，联调示例见 [docs/roles/后端服务-联调指南.md](docs/roles/后端服务-联调指南.md)。

**前端开发与接口调用**：启动方式、SSE 事件、来源字段和组件职责见 [web/README.md](web/README.md)。

## 环境配置（clone 后先做一次）

先安装 [uv](https://docs.astral.sh/uv/) 和 Node.js 18+；只有冒险模式需要 Docker。

```bash
cp deploy/.env.example .env
```

这条命令会把环境模板复制到**仓库根目录的 `.env`**。模板已进 git，真实 `.env` 已被 `.gitignore` 忽略：

- 放映模式：保持默认 `MOCK_LLM=1`、`MOCK_SEARCH=1`，两个 API key 都可以留空，也不需要启动数据库；
- 冒险模式：在 `.env` 填入自己的 `DEEPSEEK_API_KEY`、`SILICONFLOW_API_KEY`，再把两个 mock 开关改为 `0`；
- 不要把真实 `.env`、API key 或 Cookie 提交到仓库。

## 快速开始：放映模式（零 key、零数据库）

完成上面的 `.env` 复制后，在仓库根目录执行：

```bash
uv sync

# 前端（React + Vite + Tailwind；需 Node 18+）
cd web && npm ci && npm run build && cd ..

uv run uvicorn server.api.main:app --port 8000
# 打开 http://127.0.0.1:8000，点三个示例问题
# 课程验收点：http://127.0.0.1:8000/test/hello 显示 hello world
```

前端开发热更新：`cd web && npm run dev`（5173 端口，`/api` 自动代理到本机 8000 的 uvicorn）。

## 冒险模式（全真 API）

1. 在仓库根目录 `.env` 填 `DEEPSEEK_API_KEY` / `SILICONFLOW_API_KEY`，设置 `MOCK_LLM=0`、`MOCK_SEARCH=0`
2. `docker compose -f deploy/docker-compose.yml up -d`（本地 pgvector）
3. 手工收集页面放 `data/raw/` → 在 `pipeline/clean.py` 的 SOURCES 登记 → `uv run python -m pipeline.clean`
4. `uv run python -m server.retrieval.ingest`（向量化入库）
5. `uv run python record.py`（真跑三问，把检索结果与生成流录成 fixtures）
6. `.env` 改回 `MOCK_LLM=1`、`MOCK_SEARCH=1` → 回到放映模式稳定复现

## 目录导览

| 目录 | 是什么 | 领地主人 |
| --- | --- | --- |
| `contracts/` | 全部交接点的机器可校验契约（JSON schema / OpenAPI），**只能加不能擅改** | 全员过会 |
| `crawler/` | 数据获取（含教务部试点排雷报告） | 数据域负责人 |
| `pipeline/` | 清洗与切片，`data/raw/` → 契约②产物 | 数据域负责人 |
| `server/retrieval/` | 向量化入库 + 检索（契约③） | RAG 架构 |
| `server/agent/` | 问答编排与提示词 | Agent 岗 |
| `server/api/` | FastAPI 服务、SSE 流式接口（契约④） | 后端服务 |
| `web/` | 聊天前端（React + Vite + Tailwind），使用说明见 [web/README.md](web/README.md) | 前端 |
| `core/` | 共享基础设施：配置、数据库、embedding、LLM 客户端与回放 fixtures | 全员共护 |
| `eval/` | 评测集（契约⑤，人工标注资产，进 git） | 数据域负责人出题、全员共用 |
| `deploy/` | `.env` 模板、docker-compose（pgvector） | 后端服务 |
| `docs/` | 项目介绍与规划、角色契约系列（roles/00–05）、Demo 文档（demo/）、课堂报告 | 项目管理岗 |

依赖方向只准单向：`server/api → server/agent → server/retrieval → core`，`pipeline → core`。其余红线见 [AGENTS.md](AGENTS.md)。

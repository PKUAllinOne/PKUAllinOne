# 后端服务 · Phase1 多 Agent 分工手册

> **读者**：参与后端 Phase1 的 AI Agent 与人类开发者（领地主人：潘宇辉）。  
> **地位**：本手册约束「怎么派工、怎么写/审/测」；接口字段以 [`contracts/openapi.yaml`](../../contracts/openapi.yaml) 与 [04-契约-问答服务API.md](04-契约-问答服务API.md) 为准，冲突时以 `contracts/` 为准。  
> **配套**：[后端服务-联调指南.md](后端服务-联调指南.md)（curl / SSE / 错误码上手）、[分工-后端服务.md](分工-后端服务.md)、[AGENTS.md](../../AGENTS.md)。  
> **注意**：[分工-后端服务.md](分工-后端服务.md) 描述的是**产品全量目标**；本手册是其 **Phase1 子集**，勿按全量清单开工。

***

## 1. 范围冻结

### 1.1 权威顺序

1. `contracts/openapi.yaml`
2. `docs/roles/04-契约-问答服务API.md`
3. `docs/roles/分工-后端服务.md`
4. `docs/阶段一提交/软件项目开发计划.md`（B6）

### 1.2 本期必做（不多做）

| ID | 交付 | 可写路径 |
| --- | --- | --- |
| P0-1 | `POST /api/chat` SSE：`status*` → `token*` → `sources` → `done`；失败 `error` | `server/api/` |
| P0-2 | `GET /api/health` → `{"status":"ok"}`；保留 `GET /test/hello` | `server/api/` |
| P0-3 | 挂载 `web/dist`（禁止改 `web/`） | `server/api/` |
| P0-4 | `stream_reply(message, history, request_id, user_context)` | `server/agent/stream.py`；`graph.py` **仅允许**补齐 `citation_id` 与透传/默认 `source_type`（不得改流水线结构） |
| P0-5 | Source 必填 `citation_id,title,url,snippet`；URL **透传不改写** | Agent 产出；API 防御性补 `citation_id` 须记审查项 |
| P0-6 | 联调文档齐全 | `docs/roles/` |
| P0-7 | API Dockerfile + Compose + 部署 README + healthcheck | `deploy/` |
| P0-8 | 无真 DB / 真外网 API 的契约测试 | `tests/` |
| P0-9 | 性能白名单：限流 429、上游超时、非阻塞 SSE、`request_id` 日志；MOCK 下 ≥20 并发不崩 | `server/api/` + 压测脚本 |

### 1.3 本期禁止（不少做之外的红线）

- 登录 / JWT / 会话持久化 / `/api/feedback` / 用户表
- 破坏性修改 `contracts/`；改 `web/`、`pipeline/`、`crawler/`、`server/retrieval/` 内部算法
- C7 云上 HTTPS / 公网验收
- 硬编码密钥；依赖反向（必须 `api → agent → retrieval → core`）
- 借性能名义引入 Redis / Celery / 多机监控栈

### 1.4 与 B6 的对齐

- **做**：Docker / 部署脚本（B6 中的部署部分）
- **不做**：会话持久化 REST（契约④写明非本期前置）
- OpenAPI 中 auth / sessions 路径保留，联调指南标注「本期未启用」

### 1.5 误开工草稿（须走审测）

分支 `feat/backend-phase1-api` 上已有草稿，**未审未测不得视为完成**：

- `server/api/main.py`、`sse.py`、`chat.py`、`agent_events.py`、`tests/test_api_sse.py`
- `deploy/Dockerfile`、`docker-compose.yml`、`README.md`、`.env.example`

Writer 可复用；Reviewer **零基**对照契约审查。

***

## 2. 强制流程：写 → 审 → 测（三角色）

```text
DOC/契约对齐 → Writer 实现 → Reviewer 对照契约审查
                                      ↓ 驳回
                                 Writer 修改
                                      ↓ 通过
                                 Tester 写跑测试 / 并发冒烟
                                      ↓ 失败
                                 Writer 修改
                                      ↓ 通过
                                 WORKLOG 记一笔 + CRITIC 可挑刺
```

### 2.1 硬规则

1. **同一 WP 的 Writer / Reviewer / Tester 必须是三个不同 agent**（不同 agent_id）。
2. Reviewer **默认只读**：输出缺陷清单；禁止顺手扩 scope。
3. Tester **以失败为默认**：先写契约测试，禁止「只 curl 一次算过」。
4. 单 PR ≤ 400 行；跨领地改动必须在本手册或 PR 中单列。
5. 合入前：`uv run pytest`（与 CI 一致）；本期默认 **不改** `contracts/`。
6. 分支命名：`feat/<做什么>`；commit：`feat|fix|docs|chore: …`。

### 2.2 席位

| 席位 | 可写路径 | 禁止 |
| --- | --- | --- |
| DOC | `docs/roles/*`、`WORKLOG-backend.md` | 业务代码 |
| API | `server/api/**` | `server/agent/` 内部图、擅自大改 `deploy/`、`web/` |
| AGENT_ADAPTER | `server/agent/stream.py`；`graph.py` 仅允许补 `citation_id` 与透传/默认 `source_type`（与 §1.2 P0-4 一致） | 改检索实现、改 OpenAPI、改图拓扑 |
| DEPLOY | `deploy/**` | 改 API 业务逻辑 |
| QA | `tests/**`、可选 `scripts/smoke_*` | 为过测放宽契约 |
| REVIEW_* | 无（只出审查报告） | 偷偷改代码扩 scope |
| **CRITIC（常驻）** | 可提补丁 PR 建议；经对应 Writer 落地 | 绕过审测直接合入；扩本期禁止项 |

***

## 3. 常驻 CRITIC 席（质疑 · 优化 · 互促）

### 3.1 使命

在 Phase1 全程 **不退出**：持续读代码与测试结果，**质疑**设计与实现，提出可验证的优化，与 Writer/QA **来回交互**，直到缺陷关闭或明确 Won't Fix（记入 WORKLOG）。

### 3.2 工作节奏

1. 每个 WP 的 Tester 通过后，CRITIC 必须跑一轮「挑刺报告」。
2. 报告格式固定：
   - **质疑点**（对照哪条契约 / NFR）
   - **复现步骤**（命令或测试名）
   - **建议改法**（最小 diff 思路）
   - **优先级** P0/P1/P2
3. P0 必须回到原 WP 的 Writer 修复，并重新 Reviewer + Tester。
4. P1 可开小 `fix/` 分支，仍走三角色。
5. 允许 CRITIC 与 QA **结对**：CRITIC 出反例，QA 落成失败测试，Writer 修到绿。

### 3.3 CRITIC 关注清单（性能与正确性）

- SSE 顺序与缺字段；断连是否停止上游
- `request_id` 是否贯穿日志
- MOCK 下 ≥20 并发是否饿死事件循环 / 内存泄漏迹象
- 限流是否返回 OpenAPI 的 `rate_limited`
- 是否违反依赖方向或硬编码密钥
- 文档是否与实现漂移

***

## 4. 工作包（WP）与三角色

### WP0 — 文档

| 角色 | 席位 |
| --- | --- |
| Writer | DOC |
| Reviewer | REVIEW_DOC |
| Tester | QA（按联调指南 15 分钟能否对出字段表） |

**产出**：本手册、联调指南、WORKLOG 规范。

### WP1 — `stream_reply`

| 角色 | 席位 |
| --- | --- |
| Writer | AGENT_ADAPTER |
| Reviewer | REVIEW_AGENT |
| Tester | QA |

**完成标准**：脱离 FastAPI 可测；事件 `status/token/sources/error`；不发 `done`；MOCK 稳定；Source 含 `citation_id`。

### WP2 — API / SSE / Health

| 角色 | 席位 |
| --- | --- |
| Writer | API |
| Reviewer | REVIEW_API |
| Tester | QA |

**完成标准**：只经 `stream_reply` 消费；不导入 LangGraph；health/hello 可用；断连停止；`done` 含 `message_id/session_id/request_id`。

### WP3 — 契约测试

| 角色 | 席位 |
| --- | --- |
| Writer | QA（写测试代码） |
| Reviewer | REVIEW_QA |
| Tester | **另一名** QA agent（不同 agent_id）复跑 `uv run pytest`，禁止与 Writer 同一 agent |

**最低用例**：health；成功 SSE；sources 一次；error 形状；空 message → 400。

### WP4 — 部署

| 角色 | 席位 |
| --- | --- |
| Writer | DEPLOY |
| Reviewer | REVIEW_DEPLOY |
| Tester | QA 按 `deploy/README.md` 打钩 |

### WP5 — 性能与并发

依据《软件需求说明书》：并发 ≥20；首字 ≤5s；完整 ≤30s；检索 ≤1s（检索属 RAG）。

**白名单**：进程内限流 → 429；上游超时 → `retryable=true`；SSE 不堵事件循环；`request_id` 日志。  
**验收**：MOCK 下 ≥20 并发短请求不崩；记录 p50/p95 首事件时间到 WORKLOG。

### 排期

```text
WP0 → (WP1 ∥ 开始准备 WP4 草稿审测)
    → WP2（依赖 WP1 的 stream_reply）
    → WP3
    → WP4 收口
    → WP5
全程：CRITIC 盯梢
```

***

## 5. Reviewer 通用清单

- [ ] 路径是否在本 WP 允许范围内？有无少做 / 多做？
- [ ] 依赖方向 / 密钥 / contracts 是否违规？
- [ ] HTTP/SSE 字段与 OpenAPI 是否逐项一致？
- [ ] 断连、去重、上游异常是否有明确结果？
- [ ] 是否偷加性能白名单外组件？
- [ ] 联调文档与 WORKLOG 是否同步？

***

## 6. WORKLOG 记录规范

每次 WP 状态变化在仓库根 `WORKLOG-backend.md` 追加：

```text
### YYYY-MM-DD HH:mm · WPx · Writer|Reviewer|Tester|CRITIC
- 做了什么 / 结论（通过|驳回|挑刺）
- 关键文件
- 复现命令（若有）
- 遗留项
```

***

## 7. 变更本手册

本手册变更须在 WORKLOG 留痕；若改变本期范围，必须同步改联调指南，并通知前端 / Agent 岗。

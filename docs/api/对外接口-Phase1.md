# 对外 HTTP 接口说明（Phase1）

> **读者**：前端、联调、测试、外部协作者。  
> **机器契约（字段权威）**：[`contracts/openapi.yaml`](../../contracts/openapi.yaml)  
> **联调手册（示例与验收）**：[`docs/roles/后端服务-联调指南.md`](../roles/后端服务-联调指南.md)  
> **冲突时**：以 `contracts/openapi.yaml` 为准，并提 PR 同步本文与联调指南。

---

## 1. 基址与模式

| 项 | 值 |
| --- | --- |
| 本地基址 | `http://127.0.0.1:8000` |
| 内容类型（JSON） | `application/json` |
| 流式问答 | `POST /api/chat` → `text/event-stream` |
| 鉴权（本期） | **不需要**；OpenAPI 中 bearer 为后置可选 |
| 上游依赖 | DeepSeek / 硅基流动 API key + pgvector（`.env` 配置） |

启动：

```bash
cp deploy/.env.example .env
uv sync
uv run uvicorn server.api.main:app --port 8000
```

Docker：见 [`deploy/README.md`](../../deploy/README.md)。

---

## 2. 本期已实现接口

### 2.1 `GET /api/health`

探活。**不访问数据库**。

**200**

```json
{"status": "ok"}
```

### 2.1b `GET /api/health/ready`

就绪检查（运维用，**不在 OpenAPI**）：配置校验 + 数据库可达，不真调上游 API。不可用返回 **503**，`checks` 里写明是配置还是 DB 问题。compose healthcheck 指向它。

### 2.2 `GET /test/hello`

课程验收点（**不在 OpenAPI**，以本文为准）。

**200** `text/plain`：`hello world`

### 2.3 `POST /api/chat`

流式问答（契约④核心）。

**请求体**

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `message` | string | 是 | 最短 1 字符；空串 → **400**（SSE 未开始） |
| `session_id` | string \| null | 否 | `null` / 省略 / `""` → 服务端生成临时 id，**本期不落库**，仅在 `done` 回传 |
| `client_request_id` | string | 否 | 若提供则作为 `request_id`（日志关联；重投不保证幂等） |

**成功：SSE 事件顺序（必须）**

```text
status*  →  token*  →  sources（恰好一次）  →  done（最后）
```

| 事件 | data 关键字段 |
| --- | --- |
| `status` | `step`: `retrieving` \| `generating`；可选 `message` |
| `token` | `text` |
| `sources` | `items`: Source[]（可空数组） |
| `done` | `message_id`, `session_id`, `request_id` |
| `error` | `code`, `message`, `retryable`, `request_id`（出现后结束流） |

**Source（成功回答时）**

| 字段 | 必填 | 说明 |
| --- | --- | --- |
| `citation_id` | 是 | 与正文 `[1]` 对应 |
| `title` | 是 | |
| `url` | 是 | 后端不改写 |
| `snippet` | 是 | |
| `source_type` | 建议 | `official` \| `community` \| `personal`（检索未给时后端默认 `official`） |
| `doc_id` / `chunk_id` / `section_path` | 否 | 有则透传，便于追溯 |

**错误（SSE 开始前）**

| HTTP | body.code | 含义 |
| --- | --- | --- |
| 400 | `invalid_request` | 参数非法（如空 message） |
| 429 | `rate_limited` | 过频；`retryable: true` |

**curl 示例**

```bash
curl -sN -X POST http://127.0.0.1:8000/api/chat \
  -H "Content-Type: application/json" \
  -d "{\"message\":\"补退选怎么操作？\",\"client_request_id\":\"demo-1\"}"
```

**浏览器**：`EventSource` 仅支持 GET；请用 `fetch` + `ReadableStream` 解析 SSE（见联调指南 §8）。

### 2.4 静态站点

`GET /`：若存在 `web/dist` 则托管前端；否则返回「请先 npm run build」提示页。

---

## 3. OpenAPI 中有、本期未实现的路径

调用预期多为 **404**（路由未挂载）。请勿在 Phase1 前端依赖：

| 路径 | 用途（后置） |
| --- | --- |
| `POST /api/auth/register` | 注册 |
| `POST /api/auth/login` | 登录 |
| `GET /api/me` | 当前用户 |
| `GET\|POST /api/sessions` | 会话列表 / 新建 |
| `GET /api/sessions/{id}/messages` | 历史消息 |
| `POST /api/feedback` | 反馈 |

说明：OpenAPI 描述「空 session_id 时创建会话」面向**产品终态**；Phase1 仅 ephemeral id，无持久化。

---

## 4. 错误码（ApiError）

| code | 典型场景 | retryable |
| --- | --- | --- |
| `invalid_request` | 参数错误 | false |
| `rate_limited` | 限流 | true |
| `model_unavailable` | 生成失败 | true |
| `retrieval_unavailable` | 检索失败 | true |
| `internal_error` | 未分类内部错误 | true/视情况 |
| `unauthorized` / `forbidden` / `not_found` | 后置鉴权/资源 | — |

完整枚举见 OpenAPI `components.schemas.ApiError`。

---

## 5. 与当前前端（`web/`）兼容性

现有 [`web/src/api/chat.ts`](../../web/src/api/chat.ts) 行为：

| 点 | 前端现状 | 后端适配 |
| --- | --- | --- |
| 请求体 | `{ session_id: "demo", message }` | 已兼容；固定 `demo` 会原样出现在 `done.session_id` |
| SSE | 处理 `token` / `sources` / `done` / `error` | 额外的 `status` 事件会被前端忽略（正向兼容） |
| Source 类型 | 仅 `title/url/snippet` | 多传的 `citation_id`/`source_type` 不影响；**建议前端后续补类型** |
| HTTP 4xx | `throw Error(HTTP status)`，未解析 ApiError JSON | 后端仍返回标准 ApiError；**建议前端解析 `message`** |

后端 **不改** `web/`（前端领地）；以上为联调注意项。

---

## 5.1 分类浏览（BL-S-02，契约增量）

需登录（`Authorization: Bearer`）。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/documents` | 查询参数：`domain` / `department` / `category` / `q` / `limit` / `offset` |
| GET | `/api/documents/{doc_id}` | 文档详情（含截断后的 `content`） |

字段权威见 `contracts/openapi.yaml` 的 `DocumentList` / `DocumentDetail`。

---

## 6. 并发冒烟（后端自测 · BL-S-04）

```bash
uv run python scripts/smoke_concurrent_chat.py
# 可选：SMOKE_CONCURRENCY=20
# 可选：SMOKE_OUT=docs/backend/smoke_concurrent_chat_result.json
```

脚本会：`APP_ENV=ci` + 内存会话（`MemoryStore`）+ 打桩 `stream_reply`，并自动签发 JWT；不连真库、不调真模型。

期望：全部为 `200` 或 `429`（全局限流），无 5xx；打印 p50/max 耗时。说明见《软件需求说明书》≥20 并发目标。

**留档（2026-12-02）**：`docs/backend/smoke_concurrent_chat_result.json`  
并发 20 → `ok=20`、`rate_limited=0`、`other=0`，p50≈1.37s，max≈1.39s，`pass=true`。

---

## 7. 联调检查清单（前端）

- [ ] health / hello 可通
- [ ] chat SSE 顺序与 `done` 三字段
- [ ] `sources.items` 渲染引用；容忍未知字段
- [ ] 400 / 429 / `event: error` 有 UI
- [ ] 不调用 §3 未实现路径
- [ ] 开发期走 Vite `/api` 代理；生产同源

---

## 8. 变更流程

对外可见的字段、事件顺序、错误码变更：同 PR 更新 `contracts/openapi.yaml`、本文、联调指南与测试，并通知前端 / Agent。

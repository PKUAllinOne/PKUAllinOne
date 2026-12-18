# 契约④：Agent 内部接口与问答 API

> 本契约由 AI 生成，供开发参考；开发过程中可修改，但须与上下游同学协商，并及时知会相关使用方。

> 目的：固定两段边界——后端怎样调用 Agent，前端怎样调用后端。机器可校验版本见 `contracts/openapi.yaml`。

## 交付节奏

**Phase1（已交付）**：匿名问答链路——`POST /api/chat` 流式返回 `token / sources / done`；静态前端挂载 `web/dist`；`GET /test/hello`、`GET /api/health` 探活；Source 至少包含 `citation_id`、`title`、`url`、`snippet`、`source_type`。该阶段不带登录和对话持久化。

**上一阶段（已交付，登录与会话落库）**：

- 实现 `/api/auth/register`、`/api/auth/login`、`GET /api/me`（自建账号，不接校内统一身份认证）；
- 实现 `/api/sessions*`：用户、会话、消息、sources 落库，历史对话可恢复；
- `/api/chat` 带 `Authorization: Bearer <token>`，按当前用户校验会话归属后调用 Agent；
- OpenAPI 的 `bearerAuth` 从可选收紧为受保护接口必需。

**第四阶段（契约增量，已定稿）**：本轮只做加法——新增接口、新增可选字段、新增事件，旧客户端可忽略。

- 分类浏览补全：`GET /api/documents` 补可见性过滤、`source_type`、`sort`，新增 `GET /api/documents/facets`；
- 图片附件：新增 `POST /api/attachments`，`ChatRequest.attachments` 引用 `attachment_id`；
- token 计量与免费额度：新增 `GET /api/me/usage`、SSE `usage` 事件、`done.usage`，超额返回 `quota_exceeded`；
- `User` 增加 `plan`（当前取值只有 `free`），为后续档位留口。

未定数值（免费额度（5 小时与周双窗口）、附件大小与条数上限、保留期、额度重置时点）由实现岗位自定，外置到 `.env` 并在分工会上知会；不在代码里写死。

## 1. 后端调用 Agent

完整服务在鉴权、会话归属检查、历史读取和用户消息保存后调用 Agent：

```python
stream_reply(
    message: str,
    history: list[ChatMessage],
    request_id: str,
    user_context: dict | None = None,
    attachments: list[AttachmentRef] | None = None,
) -> Iterator[AgentEvent]
```

- `history` 是后端查好的历史消息；Agent 决定哪些进入提示词；
- `request_id` 贯穿后端、Agent、RAG 和模型日志；
- `user_context` 只放回答所需信息，不放密码、登录 token 或密钥；
- `attachments` 是本轮用户消息携带的图片（已由后端校验归属与有效期）；**图片只能挂在用户消息上**，模型侧不支持 assistant 消息携带图片；
- Agent 产生 `status`、`thinking`、`tool_call`、`tool_result`、`token`、`sources`、`usage` 内部事件（见 §2 的事件规则），异常使用带 `code` 和 `retryable` 的 `AgentError`；
- `message_id`、数据库写入、额度记账和 SSE 由后端负责。

## 2. 流式问答 `POST /api/chat`

请求：

```json
{
  "session_id": "abc123",
  "message": "补退选怎么操作？",
  "attachments": ["att-7f2c"],
  "client_request_id": "浏览器生成的去重ID"
}
```

`session_id` 为空时，后端创建新会话。`client_request_id` 可选，用于避免重复提交。`attachments` 可选，传 `POST /api/attachments` 返回的 id（见 §2.1）。

成功响应是 SSE：

```text
event: status
data: {"step":"retrieving","message":"召回中"}

event: thinking
data: {"text":"这是资料目录类问题，直接走 query_table…"}

event: tool_call
data: {"tool_call_id":"tc_1","name":"query_table","args":{"kind":"material","course":"高数B","type":"试卷"}}

event: tool_result
data: {"tool_call_id":"tc_1","ok":true,"summary":"找到 3 份往年卷","count":3}

event: token
data: {"text":"补退选分两个阶段："}

event: sources
data: {"items":[{"citation_id":"1","title":"补退选通知","url":"https://…","snippet":"原文片段","doc_id":"jww-btx-2026-001","chunk_id":"jww-btx-2026-001-c002"}]}

event: usage
data: {"prompt_tokens":1820,"completion_tokens":316,"total_tokens":2136,"estimated":false}

event: done
data: {"message_id":"m-8f3a2c","session_id":"abc123","request_id":"r-123","usage":{"prompt_tokens":1820,"completion_tokens":316,"total_tokens":2136,"estimated":false}}
```

时序：`status* → (thinking | tool_call | tool_result | token)* → sources → usage → done`；SSE 单连接保序，事件不需要序号；`error` 可出现在任何阶段并结束流。

事件规则：

- `status` 可出现多次，`step` 是枚举：`thinking / retrieving / reranking / querying / generating`，只描述阶段进度；`message` 可选，中文文案默认由前端按 `step` 映射，后端只在偏离常规时才给；
- `thinking` 是 **Agent 的显式思考步骤**（ReAct think 输出给用户看的过程叙述，一两句话的行动计划），**不是模型隐式思维链**——隐式思维链不出流。按增量小块发送，不攒大段；
- `tool_call` / `tool_result` 成对出现，`tool_call_id` 配对；`tool_result` 只给摘要（`summary`、`count`），工具返回的明细不进 SSE，进正文或 sources；`ok=false` 时结果卡显示失败但流继续，Agent 可改道或降级；
- `token` 按生成顺序追加；
- 成功结束时必须发一次 `sources`，没有来源就发空数组；
- `usage` 在 `sources` 之后、`done` 之前出现一次，结构见 §2.2；`done` 里再带一份同样的 `usage`，前端只认 `done.usage` 也可以；
- `done` 最后发送，并返回消息、会话、请求 ID 和本轮用量；
- 客户端断开时，后端停止后续模型/工具调用并记录消息状态。

旧客户端兼容：不认识的事件名直接忽略即可（新事件对旧前端不可见，旧前端行为不变）。

## 2.1 图片附件 `POST /api/attachments`

前端粘贴或选择文件后先上传，拿到 `attachment_id` 再发问；`/api/chat` 只传 id，不传图片本体。

- 请求 `multipart/form-data`，一次一个文件；响应是 `Attachment`：`id`、`filename`、`mime`、`size`、`created_at`、`expires_at`、`expired`。
- **格式按文件实际内容判断**，只接受 JPEG / PNG / GIF / WebP，不看文件名和声明的 MIME；不接受的格式返回 415（`unsupported_media_type`），超限返回 413（`attachment_too_large`）。
- 大小上限、条数上限、保留期由后端岗自定并写入 `.env`；**到期由定时清理删除文件**，历史消息里保留元数据并把 `expired` 置 true，前端显示"图片已过期"而不是报错。
- 附件只属于上传用户：其他用户不能引用、不能读取；引用无效、已过期或不属于本人的 id 时 `/api/chat` 返回 400。
- 传给模型的方式（内联 base64、公开 URL 还是 Files API）由 Agent 岗决定，契约只固定"图片只随本轮用户消息进入模型，不进入 assistant 消息"——模型侧对 assistant 消息携带图片会直接报错。
- 用户上传的图片属于个人数据：存储位置在仓库外并走 `.env`，不进 git、不进共享 fixtures，清理周期与保留期要能对评审讲清楚。

## 2.2 token 计量与免费额度

`GET /api/me/usage` 返回 `QuotaUsage`：`plan` 与 `five_hour` / `weekly` 双窗口 `QuotaWindowUsage`（每窗口包含 `limit_tokens`、`used_tokens`、`remaining_tokens`、`resets_at`），并保留旧单日字段（`daily_limit_tokens`、`used_tokens`、`remaining_tokens`、`resets_at`）作为可选向后兼容字段。前端据此展示双窗口剩余额度。

- **口径**：以上游模型返回的 usage 为准；**图片按尺寸换算的 token 一并计入**（每张有上限，与文本一起计费）。
- **拦截**：开始 SSE 前先校验当前 5 小时与周窗口剩余额度，任一窗口用尽返回 429 且 `code=quota_exceeded`，与限流的 `rate_limited` 区分；`retryable=false`，前端提示当前窗口额度已用完并展示 `resets_at`。
- **兜底**：断流、取消或超时导致拿不到 usage 时，按已生成内容估算并把 `usage.estimated` 置 true——不允许因为拿不到 usage 就不记账。
- **幂等与断连**：`client_request_id` 重放不重复计量；取消或断流的轮次按实际已消耗记账。这两条必须一致，否则同一轮会被算两次或漏算。
- **档位**：`User.plan` 当前只有 `free`，字段先留着；双窗口额度数值（`QUOTA_FIVE_HOUR_TOKENS` / `QUOTA_WEEKLY_TOKENS`）与重置时点由后端岗自定，外置到 `.env`。
- **记账归属**：额度记账由后端负责，Agent 只上报本轮 usage，不自己扣额度。

## 3. 来源与引用

`Source` 字段：

| 字段 | 必填 | 含义 |
| --- | --- | --- |
| `citation_id` | 是 | 当前消息内唯一；正文 `[1]` 对应 `"1"`，不能仅靠数组位置猜 |
| `title` | 是 | 来源标题 |
| `url` | 是 | 来自 document 的 `source_url` |
| `snippet` | 是 | 支持回答的原文片段 |
| `doc_id`、`chunk_id` | 否 | 追溯知识库记录 |
| `section_path` | 否 | 原文位置 |
| `source_type`、`published_at` | 否 | 来源性质和原文时间 |
| `access_required` | 否 | 打开原文是否需要校园认证或其他权限，默认 `false` |

Agent 只返回实际用于回答的来源并去重。正文引用 ID 必须在 sources 中存在，未使用的检索结果不列为答案依据。

当 `source_type=community` 时，前端必须展示“学生分享/社区资料”标识和固定鉴别提示，不能只显示普通链接。`access_required=true` 时显示“原站需登录后打开”，无权限用户不能获得对应 snippet。

## 3.1 分类浏览 `GET /api/documents*`

分类浏览**只服务前端页面，不是 Agent 工具**——Agent 仍然只用 `search` 与 `query_table`，不因为浏览页新增工具。

| 接口 | 用途 |
| --- | --- |
| `GET /api/documents` | 按 `domain` / `department` / `category` / `source_type` / `q` 过滤，`sort` 排序，`limit` / `offset` 分页，返回 `DocumentList` |
| `GET /api/documents/facets` | 返回 `domain` / `department` / `category` 的取值与文档数，供前端渲染分类导航 |
| `GET /api/documents/{doc_id}` | 文档详情，含截断后的 `content` |

- **可见性必须与 `search` 一致**：只返回共享且公开的资料，排除 `extra.deleted`、`extra.restricted`、`extra.knowledge_access != public` 以及 `extra.index_status` 为 deleted / restricted / missing 的文档。浏览接口不能成为绕过检索权限的后门。
- `source_type=community` 的条目必须带 `access_required`，前端按社区资料标识展示，不得当作官方依据；受限内容不得通过浏览接口返回正文。
- `facets` 的计数口径与列表的可见性过滤完全一致，否则前端会出现"点了没内容"的空分类。
- 排序默认 `published_at` 倒序（空值靠后）、标题升序；`sort=updated` 需要 `documents` 表补 `updated_at` 列后启用。
- 实现时先注册 `/api/documents/facets` 再注册 `/api/documents/{doc_id}`，避免静态路径被当成 `doc_id`。
- `category` 目前是自由字符串，没有权威词表；前端按 `facets` 动态渲染，不硬编码分类列表。

## 4. 登录与会话

**本期启用自建账号体系**。产品 API 使用 `Authorization: Bearer <token>`；注册和登录不需要 token，其余受保护接口需要。

**不接校内统一身份认证（IAAA）**：作为第三方应用接入需要注册与联调，周期不可控，会拖累本阶段节点。是否在后续版本接入，另行评估（见总览待定清单 #8）。接口形状不变，将来替换认证实现时前端无需改。

| 接口 | 用途 |
| --- | --- |
| `POST /api/auth/register` | 创建用户 |
| `POST /api/auth/login` | 登录并获取 token |
| `GET /api/me` | 获取当前用户（含 `plan`） |
| `GET /api/me/usage` | 当前用户免费额度与已用量（5 小时 / 周双窗口） |
| `GET /api/sessions` | 当前用户的会话列表 |
| `POST /api/sessions` | 新建会话 |
| `GET /api/sessions/{id}/messages` | 当前用户指定会话的历史消息 |
| `POST /api/attachments` | 上传对话图片附件 |
| `POST /api/chat` | 流式问答 |
| `GET /api/documents` | 分类浏览列表（见 §3.1） |
| `GET /api/documents/facets` | 分类维度与计数 |
| `GET /api/documents/{doc_id}` | 文档详情 |
| `POST /api/feedback` | 保存用户反馈 |
| `GET /api/health` | 服务健康检查 |

后端保存用户、会话、消息及 sources。所有会话和消息查询都按当前用户过滤，不能仅凭 `session_id` 取数。

个人课表只属于对应用户，不能进入共享检索结果。Plib 资料等受限内容在检索、历史消息读取和 sources 展示时都要校验权限；原站需登录才能打开的，sources 中标注 `access_required=true`，且不能把原站正文抓回来充当 snippet——snippet 用我们自己索引的元数据字段（标题、课程、类型、学期、更新时间）。

## 5. 错误

- 开始 SSE 前：使用 400、401、403、404、429、5xx；
- SSE 开始后：以 `event: error` 结束；

```text
event: error
data: {"code":"retrieval_unavailable","message":"资料查询暂时不可用，请稍后重试","retryable":true,"request_id":"r-123"}
```

`code` 给程序处理，`message` 给用户看，`retryable` 表示是否值得重试。技术堆栈只进服务端日志，并关联 `request_id`。

本轮新增的错误码（都是加法，旧客户端按未知 code 兜底即可）：

| `code` | HTTP | 场景 | `retryable` |
| --- | --- | --- | --- |
| `quota_exceeded` | 429 | 当前窗口免费额度用尽（5 小时或周窗口） | false |
| `attachment_too_large` | 413 | 附件超过大小上限 | false |
| `unsupported_media_type` | 415 | 附件格式不是 JPEG / PNG / GIF / WebP | false |

429 现在有两条语义：`rate_limited` 是请求太密、可重试；`quota_exceeded` 是额度用完、只能等 `resets_at`。前端必须分开提示，不能都显示成"请稍后重试"。

## 6. 验收

- Agent 可脱离 FastAPI 和用户数据库独立测试；
- 前端只凭 OpenAPI 就能完成登录、历史恢复和流式问答；
- 引用 ID、来源列表和原文片段可以一一核对；
- 用户不能读取或写入其他用户的会话；
- 重复请求、断连、检索故障和模型故障都有明确结果；
- 一次请求可以通过 `request_id` 串起服务、Agent 和工具日志；
- 分类浏览与 `search` 的可见性一致：已下线、受限和个人资料不会出现在列表、facets 与详情里；
- 额度用尽时返回 `quota_exceeded`，且重放同一 `client_request_id` 不会重复计量；
- 图片附件只能被上传者引用；过期清理后历史消息显示"已过期"而不是报错；
- 图片只随用户消息进入模型，assistant 消息不携带图片。

## 7. 使用与变更

- **使用方**：后端按内部接口调用 Agent；前端按 OpenAPI 使用登录、会话、附件、额度和问答服务；Agent 按 Source 约定整理引用并上报本轮 usage。
- **变更通知**：内部 Agent 接口变化必须通知后端和 Agent；HTTP 字段、SSE 事件、错误码或权限语义变化必须通知后端和前端；来源结构变化同时通知 RAG 和 Agent；浏览接口的可见性规则变化必须通知 RAG 与前端。
- **同步修改**：人话版、`contracts/openapi.yaml`、服务端实现、前端类型、SSE fixtures 和联调测试放在同一个 PR。
- 新增事件或可选字段要说明旧客户端如何处理；删除字段、改变事件顺序或改变字段含义必须过会，并明确双方的迁移时间。

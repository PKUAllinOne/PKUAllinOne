# 契约④：Agent 内部接口与问答 API

> 本契约由 AI 生成，供开发参考；开发过程中可修改，但须与上下游同学协商，并及时知会相关使用方。

> 目的：固定两段边界——后端怎样调用 Agent，前端怎样调用后端。机器可校验版本见 `contracts/openapi.yaml`。

## 交付节奏

**Phase1（已交付）**：匿名问答链路——`POST /api/chat` 流式返回 `token / sources / done`；静态前端挂载 `web/dist`；`GET /test/hello`、`GET /api/health` 探活；Source 至少包含 `citation_id`、`title`、`url`、`snippet`、`source_type`。该阶段不带登录和对话持久化。

**当前阶段（第三次课堂展示前，登录与会话落库）**：

- 实现 `/api/auth/register`、`/api/auth/login`、`GET /api/me`（自建账号，不接校内统一身份认证）；
- 实现 `/api/sessions*`：用户、会话、消息、sources 落库，历史对话可恢复；
- `/api/chat` 带 `Authorization: Bearer <token>`，按当前用户校验会话归属后调用 Agent；
- OpenAPI 的 `bearerAuth` 从可选收紧为受保护接口必需。

## 1. 后端调用 Agent

完整服务在鉴权、会话归属检查、历史读取和用户消息保存后调用 Agent：

```python
stream_reply(
    message: str,
    history: list[ChatMessage],
    request_id: str,
    user_context: dict | None = None,
) -> Iterator[AgentEvent]
```

- `history` 是后端查好的历史消息；Agent 决定哪些进入提示词；
- `request_id` 贯穿后端、Agent、RAG 和模型日志；
- `user_context` 只放回答所需信息，不放密码、登录 token 或密钥；
- Agent 产生 `status`、`thinking`、`tool_call`、`tool_result`、`token`、`sources` 内部事件（见 §2 的事件规则），异常使用带 `code` 和 `retryable` 的 `AgentError`；
- `message_id`、数据库写入和 SSE 由后端负责。

## 2. 流式问答 `POST /api/chat`

请求：

```json
{
  "session_id": "abc123",
  "message": "补退选怎么操作？",
  "client_request_id": "浏览器生成的去重ID"
}
```

`session_id` 为空时，后端创建新会话。`client_request_id` 可选，用于避免重复提交。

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

event: done
data: {"message_id":"m-8f3a2c","session_id":"abc123","request_id":"r-123"}
```

时序：`status* → (thinking | tool_call | tool_result | token)* → sources → done`；SSE 单连接保序，事件不需要序号；`error` 可出现在任何阶段并结束流。

事件规则：

- `status` 可出现多次，`step` 是枚举：`thinking / retrieving / reranking / querying / generating`，只描述阶段进度；`message` 可选，中文文案默认由前端按 `step` 映射，后端只在偏离常规时才给；
- `thinking` 是 **Agent 的显式思考步骤**（ReAct think 输出给用户看的过程叙述，一两句话的行动计划），**不是模型隐式思维链**——隐式思维链不出流。按增量小块发送，不攒大段；
- `tool_call` / `tool_result` 成对出现，`tool_call_id` 配对；`tool_result` 只给摘要（`summary`、`count`），工具返回的明细不进 SSE，进正文或 sources；`ok=false` 时结果卡显示失败但流继续，Agent 可改道或降级；
- `token` 按生成顺序追加；
- 成功结束时必须发一次 `sources`，没有来源就发空数组；
- `done` 最后发送，并返回消息、会话和请求 ID；
- 客户端断开时，后端停止后续模型/工具调用并记录消息状态。

旧客户端兼容：不认识的事件名直接忽略即可（新事件对旧前端不可见，旧前端行为不变）。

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

## 4. 登录与会话

**本期启用自建账号体系**。产品 API 使用 `Authorization: Bearer <token>`；注册和登录不需要 token，其余受保护接口需要。

**不接校内统一身份认证（IAAA）**：作为第三方应用接入需要注册与联调，周期不可控，会拖累本阶段节点。是否在后续版本接入，另行评估（见总览待定清单 #8）。接口形状不变，将来替换认证实现时前端无需改。

| 接口 | 用途 |
| --- | --- |
| `POST /api/auth/register` | 创建用户 |
| `POST /api/auth/login` | 登录并获取 token |
| `GET /api/me` | 获取当前用户 |
| `GET /api/sessions` | 当前用户的会话列表 |
| `POST /api/sessions` | 新建会话 |
| `GET /api/sessions/{id}/messages` | 当前用户指定会话的历史消息 |
| `POST /api/chat` | 流式问答 |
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

## 6. 验收

- Agent 可脱离 FastAPI 和用户数据库独立测试；
- 前端只凭 OpenAPI 就能完成登录、历史恢复和流式问答；
- 引用 ID、来源列表和原文片段可以一一核对；
- 用户不能读取或写入其他用户的会话；
- 重复请求、断连、检索故障和模型故障都有明确结果；
- 一次请求可以通过 `request_id` 串起服务、Agent 和工具日志。

## 7. 使用与变更

- **使用方**：后端按内部接口调用 Agent；前端按 OpenAPI 使用登录、会话和问答服务；Agent 按 Source 约定整理引用。
- **变更通知**：内部 Agent 接口变化必须通知后端和 Agent；HTTP 字段、SSE 事件、错误码或权限语义变化必须通知后端和前端；来源结构变化同时通知 RAG 和 Agent。
- **同步修改**：人话版、`contracts/openapi.yaml`、服务端实现、前端类型、SSE fixtures 和联调测试放在同一个 PR。
- 新增事件或可选字段要说明旧客户端如何处理；删除字段、改变事件顺序或改变字段含义必须过会，并明确双方的迁移时间。

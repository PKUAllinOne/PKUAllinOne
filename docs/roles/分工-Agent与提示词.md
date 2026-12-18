# Agent 与提示词

> 工具和流式接口细节看契约③④⑤。

## 当前阶段（第四阶段：图片多模态 + token 统计）

上一阶段已交付：ReAct 循环、工具选择、多轮上下文管理与过程事件输出。本阶段两件事，外加配合全链路优化。

### 1. 图片多模态（契约④ §2.1）

- **视觉模型与调用方式由本岗定**（内联 base64、公开 URL 或 Files API），但必须满足硬约束：
  - 图片只随本轮**用户消息**进入模型，**绝不放进 assistant 消息**——模型侧对 assistant 带图直接报错；
  - 格式按文件实际内容判断，只接受 JPEG / PNG / GIF / WebP；大小与条数上限由后端岗定并写入 `.env`，本岗只读取；
  - 走 `.env` 的模型配置，不在代码里写死型号；`core/llm` 若要加第二个 client，属于 `core/` 改动，需通知全员。
- **prompt 适配**：图片里没有可依据的内容时要如实说明或拒答，**不能凭图片编造政策、时间、学分**；图片只是理解问题的输入，sources 仍然只列实际引用的资料。
- 图片与检索怎么配合（先读图再检索、还是先检索再核对图片）由本岗定，并用评测题验证效果。

### 2. token 统计（契约④ §2.2）

- **上报本轮 usage**：以上游模型返回的 usage 为准，**图片按尺寸换算的 token 一并计入**；
- 拿不到 usage（断流、取消、超时）时，按已生成内容兜底估算并把 `estimated` 标 true——不允许因为拿不到 usage 就不上报；
- **只上报、不扣额度**：额度记账、超额拦截与重置由后端负责，Agent 不自己判断"还能不能用"。

### 3. 配合全链路优化（负责人：金善煜）

全链路优化由 RAG 架构岗主导，本岗配合 prompt 与流程侧改动；范围由 RAG 岗提出并过会，prompt 改动要有同批评测题的前后对照。

### 本阶段验收

- 带图提问能正确理解图片内容，图片里没有依据时会说明或拒答，不编造；
- 历史回放不会把图片塞进 assistant 消息；
- 每轮都上报 usage，兜底估算有 `estimated` 标记；
- 图片相关改动有评测题或 bad case 对照。

## 目标

根据用户问题和对话历史，**选择工具、检查资料、生成有依据的回答**。

## 要做什么

1. 用成熟 Agent 框架搭建流程：理解问题 → 检索 → 检查资料 → 生成。
2. 编写提示词：忠于资料、资料不足时拒答、冲突资料说明时间和来源。
3. 处理多轮问题：利用后端传来的 history 改写检索 query、补足指代。
4. 调用 RAG tool：根据问题在 `search` 和 `query_table` 之间选择，必要时有限重查。
5. 生成 token，并整理实际使用的 sources 和 `citation_id`。
6. 区分无资料、检索故障和模型故障，用评测集检查每次调整。

## 输入与输出

| 你拿到什么 | 你交出什么 |
| --- | --- |
| 后端的 `message`、`history`、`request_id`、`attachments` | `status`、`token`、`sources`、`usage` 内部事件 |
| RAG 的 SearchHit / TableResult | 有依据的回答和引用 |
| 检索异常 | 可识别的 AgentError |
| 评测题和 bad case | prompt、流程及评测结果的改进 |

内部调用保持简单：

```python
stream_reply(message, history, request_id, user_context=None, attachments=None)
```

来源使用 `citation_id` 对应正文 `[1]`，并携带 `title`、`url`、`snippet`；`doc_id`、`chunk_id` 用于追溯。

## 两个数据域怎么用

- 教务政策、截止日期、学分和申请条件：使用官方 `search` 结果。
- 课程内容匹配：`search(domain="course")`；精确条件（学分、教师、课表、学期）：`query_table(kind="course")`；综合问题组合两者。
- 课程资料目录："有哪些往年卷/资料"走 `query_table(kind="material")`，只返回元数据和原站链接。
- Plib 资料是**学生上传内容**，回答时用"学生分享的"这类表述，**不能当成官方依据**；与官方规定冲突时以官方为准并说明差异。
- Plib sources 保留 `source_type=community`、`published_at`、`access_required`，供前端提示用户鉴别。
- 树洞相关行为本期不涉及。

## 怎么衔接

- 开始即可用 RAG fixtures 搭流程，不必等真实数据库。
- 后端负责传历史和保存消息；Agent 只决定本次回答需要哪些历史。
- 检索没结果时可以改写 query 重查；工具故障时返回明确错误。
- 只把实际支持回答的资料放进 sources，引用编号必须能对应。

### 第四阶段与后端的接口（实现口径）

- **附件**：后端校验归属/大小/条数后，把本轮图片读成 bytes，经
  `iter_agent_events(..., attachments=[{"id": ..., "mime": ..., "data": b"..."}])`
  → `stream_reply(message, history, request_id, attachments=...)` 传入。Agent 再按文件内容
  嗅探 JPEG/PNG/GIF/WebP；不合法的返回 `unsupported_media_type` 错误事件。
  图片只在本轮视觉调用里使用，不进图状态、不进历史。
- **视觉模型**：型号走 `.env` 的 `DEEPSEEK_VISION_MODEL`（留空=本环境不启用图片问答，
  Agent 会如实告知"无法查看图片"，不编造）。可选 `VISION_BASE_URL` 与 `VISION_API_KEY`
  支持路由到兼容 OpenAI 协议的多模态端点（留空时回退 DeepSeek）。转写文本只进 system prompt。
- **usage**：成功时 Agent 在 `sources` 之后追加一次内部事件
  `{"type": "usage", "prompt_tokens": ..., "completion_tokens": ..., "total_tokens": ..., "estimated": bool}`；
  后端透传为 SSE `usage` 并写入 `done.usage`。断流/取消/超时也会先报一次（`estimated=true`）。
  额度记账、超额拦截由后端负责，Agent 只报不扣。

## 完成标准

- Agent 可以脱离 Web 服务独立测试。
- 普通问题、多轮追问、无资料和工具故障都有正确行为。
- 回答要点能从引用原文中找到依据。
- 工具调用次数有上限，一次请求可用 `request_id` 追踪。
- prompt 或流程调整有同批评测题的前后对照。

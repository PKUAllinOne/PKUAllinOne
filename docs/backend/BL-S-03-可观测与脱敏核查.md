# BL-S-03 错误处理、日志与可观测性 · 核查笔记

- **日期**：2026-12-02
- **范围**：`server/api`、`server/agent`、`core/llm`、`server/retrieval`

## 超时友好提示

| 场景 | code | 对外 message |
|---|---|---|
| 整请求 / LLM 超时 | `request_timeout` | 请求处理超时 / 回答生成超时，请稍后重试 |
| 客户端取消 | `cancelled` | 请求已取消 |
| 检索/Embedding 临时故障 | `retrieval_unavailable` | 资料查询暂时不可用，请稍后重试 |
| 模型其它故障 | `model_unavailable` | 回答生成暂时不可用，请稍后重试 |

契约④ OpenAPI 错误码枚举已包含上述 code；不再把超时一律收成 `internal_error`。

## 日志脱敏核查（抽查）

| 位置 | 行为 | 结论 |
|---|---|---|
| `core/llm/client.py` | 失败只记 `type(exc).__name__` | 不落 key / 响应体 |
| `server/agent/stream.py` | start 记 `PROMPT_VERSION` 与 history 轮数；失败记异常类型 | 不落用户原文 |
| `server/retrieval/search.py` | `query_hash` + hit_ids + 耗时 | 不落明文 query |
| `server/agent/tools.py` | `parameter_keys` + count | 不落工具参数全文 |
| `server/api/chat.py` / `main.py` | 警告带 `request_id` | 不落 token / 密码 |

**红线**：新增日志不得打印 `Authorization`、`.env` 密钥、密码哈希明文、完整 prompt/用户消息正文。

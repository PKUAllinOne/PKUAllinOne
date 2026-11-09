# Agent 与提示词

> 工具和流式接口细节看契约③④⑤。

## 目标

根据用户问题和对话历史，**选择工具、检查资料、生成有依据的回答**。

## 要做什么

1. 用成熟 Agent 框架搭建流程：理解问题 → 检索 → 检查资料 → 生成。
2. 编写提示词：忠于资料、资料不足时拒答、冲突资料说明时间和来源。
3. 处理多轮问题：利用后端传来的 history 改写检索 query、补足指代。
4. 调用 RAG tool：根据问题选择 `search`、`query_table` 或 `search_experience`，必要时有限重查。
5. 生成 token，并整理实际使用的 sources 和 `citation_id`。
6. 区分无资料、检索故障和模型故障，用评测集检查每次调整。

## 输入与输出

| 你拿到什么 | 你交出什么 |
| --- | --- |
| 后端的 `message`、`history`、`request_id` | `status`、`token`、`sources` 内部事件 |
| RAG 的 SearchHit / TableResult | 有依据的回答和引用 |
| 检索异常 | 可识别的 AgentError |
| 评测题和 bad case | prompt、流程及评测结果的改进 |

内部调用保持简单：

```python
stream_reply(message, history, request_id, user_context=None)
```

来源使用 `citation_id` 对应正文 `[1]`，并携带 `title`、`url`、`snippet`；`doc_id`、`chunk_id` 用于追溯。

## 三个数据域怎么用

- 教务政策、截止日期、学分和申请条件：优先使用官方 `search` 结果。
- 课程内容匹配：本期统一调用 `search(domain="course")`；后续精确筛选再接 `query_table(kind="course")`，综合问题组合两者。
- 课程体验、办事经验等主观问题：本期统一调用 `search`，用 `source_type=community` 过滤并标识经验来源；后续再视需要拆 `search_experience`。
- 树洞内容使用“有同学提到”等经验表述，不推断普遍结论；与官方规定冲突时以官方为准并说明差异。
- 树洞 sources 保留 `source_type=community`、`published_at`、`access_required`，供前端提示用户鉴别。

## 怎么衔接

- 开始即可用 RAG fixtures 搭流程，不必等真实数据库。
- 后端负责传历史和保存消息；Agent 只决定本次回答需要哪些历史。
- 检索没结果时可以改写 query 重查；工具故障时返回明确错误。
- 只把实际支持回答的资料放进 sources，引用编号必须能对应。

## 完成标准

- Agent 可以脱离 Web 服务独立测试。
- 普通问题、多轮追问、无资料和工具故障都有正确行为。
- 回答要点能从引用原文中找到依据。
- 工具调用次数有上限，一次请求可用 `request_id` 追踪。
- prompt 或流程调整有同批评测题的前后对照。

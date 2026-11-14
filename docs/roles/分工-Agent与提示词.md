# Agent 与提示词

> 工具和流式接口细节看契约③④⑤。

## 当前阶段（第三次课堂展示前）

本阶段的核心是把 [graph.py](../../server/agent/graph.py) 现在的**四节点固定流水线**（rewrite → retrieve → generate → format）改成**完整多步 ReAct 循环**。

这是本阶段**唯一会动主链路**的活，所以它优先级最高，也最需要留退路：

- **11/17 前**必须跑通端到端。滑了就退到"单次工具决策"（保留固定流水线，只加一个"这题该查官方还是查结构化数据"的分支），保住其他部分别受影响。
- 实现路径：LangGraph 里把线性边改成**条件边**，节点变成 think → act(调工具) → observe → 判断是否继续，终止条件包括"资料够了"和"达到最大步数"。框架不换、代码不重写。
- **工具选择**是本阶段的展示亮点。本期有两个工具、语义差异清晰：
  - 政策、规定、截止日期、办理流程 → `search`；
  - 学分、教师、课表、学期等精确条件 → `query_table(kind="course")`；
  - "这门课有哪些往年卷" → `query_table(kind="material")`；
  - "课程讲什么内容" → `search(domain="course")`。
- **多轮对话**要做真正的上下文管理，不只是"改写 query"：指代消解、上下文继承、话题切换。
- **过程事件输出**（给前端渲染 loading 用，随 ReAct 改造一起做）：按契约④ §2 的事件规则产出 `status`（step 枚举 `thinking|retrieving|reranking|querying|generating`）、`thinking`（think 步骤的显式过程叙述，**一两句话的行动计划**，增量小块发送——不是模型隐式思维链，也不写长篇推理）、`tool_call` / `tool_result`（`tool_call_id` 配对，result 只给 `summary` 和 `count` 摘要，明细进正文或 sources）。事件 payload 见契约④ §2 示例。
- `search_experience`（树洞）本期不实现，工具清单里不要留空壳。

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
| 后端的 `message`、`history`、`request_id` | `status`、`token`、`sources` 内部事件 |
| RAG 的 SearchHit / TableResult | 有依据的回答和引用 |
| 检索异常 | 可识别的 AgentError |
| 评测题和 bad case | prompt、流程及评测结果的改进 |

内部调用保持简单：

```python
stream_reply(message, history, request_id, user_context=None)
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

## 完成标准

- Agent 可以脱离 Web 服务独立测试。
- 普通问题、多轮追问、无资料和工具故障都有正确行为。
- 回答要点能从引用原文中找到依据。
- 工具调用次数有上限，一次请求可用 `request_id` 追踪。
- prompt 或流程调整有同批评测题的前后对照。

# RAG 架构

> 字段和工具细节看契约②③⑤。

## 当前阶段（第四阶段：全链路优化 + 浏览与下线支撑）

上一阶段已交付：混合召回 + 重排、一键批量评测脚本、`query_table`（`kind="course"` / `kind="material"`）。本阶段三件事：

1. **全链路优化**（负责人：金善煜，与 Agent 岗协同）：
   - 范围由本岗提出并过会，候选包括检索参数与重排、切片基线、prompt 配合、延迟预算、评测指标；
   - 纪律：任何参数改动都用**同一批评测题**做前后对照；评测口径变了要重跑基线并说明差异；不要一次改多个变量。
2. **分类浏览的检索层支撑**（契约④ §3.1）：
   - 提供"列举 + 分页 + 分类计数（facets）"能力，供后端直接调用，**不作为 Agent 工具**——Agent 仍只在 `search` 与 `query_table` 之间选；
   - **可见性判定必须与 `search` 完全一致**（复用同一套公共谓词），`search` / `query_table` / 浏览三处共用一套判定，不允许各写一份；
   - `documents` 表补 `updated_at` 列并同步 `ingest` 的 `DOCUMENT_COLUMNS`（加法迁移），`sort=updated` 才能启用。
3. **下线入口 `retire_documents(domain, keep_doc_ids)`**（契约③ §4.1）：
   - **只按 `domain` 限定**：标记 `extra.deleted` / `extra.index_status` 并删除其 chunks，不物理删文档行（保留可追溯性）；
   - 只在**全量交付**时调用，增量交付调用会误删未交付的文档；
   - 失败整批回滚、保留旧状态，报告列出被下线的 `doc_id`。

### 本阶段验收

- 优化前后有同批评测题的对照数字，基线可复跑；
- 浏览、`search`、`query_table` 对同一份数据的可见性结论一致；
- 重爬后源页面撤下的文档不再被召回与浏览，下线记录可追溯，且不影响另一个域；
- `retire_documents` 重复执行结果一致，失败时旧状态完整保留。

## 目标

把各数据域的 document 变成**可入库、可检索、可引用**的知识服务，并以 tool 提供给 Agent。

## 要做什么

1. 提供通用切片器和默认参数，生成稳定的 chunk。
2. 提供幂等的 `ingest`，处理向量化、索引、更新和失败报告；提供按域限定的 `retire_documents` 处理下线。
3. 提供 `search`：语义/关键词召回、过滤、重排，返回带来源的 SearchHit。
4. 提供 `query_table`：按 `kind` 查询结构化数据（本期含 `course`、`material`），课程记录按学期过滤。
5. 本期两个数据域共用 embedding 和 `search`，用 `source_type` 区分来源；结构化数据统一走 `query_table`，不另开工具。
6. 提供分类浏览所需的列举与 facets 能力，供后端直接调用，**不作为 Agent 工具**；可见性判定与 `search` 共用一套。
7. 明确空结果和故障：无资料返回 `[]`，系统故障抛出带错误码的异常。
8. 提供同签名 fixtures，记录检索命中、耗时和 bad case。

## 输入与输出

| 你拿到什么 | 你交出什么 |
| --- | --- |
| 数据域的 document/chunk 和特殊结构说明 | 切片基线、schema 校验、入库报告 |
| 课程 CourseRecord 和 Plib MaterialRecord | 课程关系表、资料索引表 |
| Agent 的 query、top_k、filters | 排序后的 SearchHit 列表 |
| 精确查询条件 | 结构化行数据和来源 |
| 评测题与检索 bad case | Hit@k、耗时、错误率及调优结果 |

## 给 Agent 的核心结果

每条检索结果至少带：

`text`、`chunk_id`、`doc_id`、`title`、`source_url`、`section_path`、`score`。

同时带 `source_type`、`published_at`、`fetched_at`、`access_required`，帮助 Agent 判断来源效力、时效和访问权限。`score` 只用于本次结果排序。

## 怎么衔接

- 先和数据域确认 document 样例，再尽早给出切片基线。
- 先给 Agent fixtures，让两边并行开发。
- Agent 反馈“资料不够”时，用 `request_id` 或评测题检查实际召回结果。
- 数据更新时，通过统一入库流程替换旧 chunk。

## 完成标准

- 同一批 document 可以重复切片和入库，结果可复现。
- Agent 不看数据库代码就能使用检索工具。
- 每条结果都能追回 document 和真实来源 URL。
- 空结果、参数错误、超时的表现明确不同。
- 有一版可复跑的检索基线。

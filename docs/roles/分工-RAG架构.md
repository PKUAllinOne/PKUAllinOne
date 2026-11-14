# RAG 架构

> 字段和工具细节看契约②③⑤。

## 当前阶段（第三次课堂展示前）

本阶段你干三件事，**优先级从高到低**：

1. **混合召回 + 重排**：向量 + 关键词两路合并，叠 BGE-reranker 重排。重排用硅基流动 API，走 `.env`，不自己部署模型。
2. **一键批量评测脚本**：这是本阶段**最重要的交付物**。给定 `eval/questions.jsonl`，一条命令跑出：
   - 检索命中率（Hit@3）、重排前后对比；
   - 每题的耗时、失败原因（是没召回到、召回到了没用好、还是工具报错）；
   - 结果写入可追溯的记录文件，参数改动能复现对照。

   题目由两位数据域负责人各出 10 条（见 [分工-数据域负责人](分工-数据域负责人.md)），**脚本不用等题齐了才写**——先拿现有三道 demo 题跑通链路，题到了直接重跑即可。
3. **实现 `query_table`**：`kind="course"` 和 `kind="material"` 两种结构化查询。签名已在契约③定好，本期落地。`search_experience`（树洞）本期不做。

## 目标

把各数据域的 document 变成**可入库、可检索、可引用**的知识服务，并以 tool 提供给 Agent。

## 要做什么

1. 提供通用切片器和默认参数，生成稳定的 chunk。
2. 提供幂等的 `ingest`，处理向量化、索引、更新和失败报告。
3. 提供 `search`：语义/关键词召回、过滤、重排，返回带来源的 SearchHit。
4. 提供 `query_table`：按 `kind` 查询结构化数据（本期含 `course`、`material`），课程记录按学期过滤。
5. 本期两个数据域共用 embedding 和 `search`，用 `source_type` 区分来源；结构化数据统一走 `query_table`，不另开工具。
6. 明确空结果和故障：无资料返回 `[]`，系统故障抛出带错误码的异常。
7. 提供同签名 fixtures，记录检索命中、耗时和 bad case。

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

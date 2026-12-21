# 评测报告

时间：2026-12-21T10:05:22.782165+00:00

路线：tool；题目 23；RAG 应答分母 12；错误 0；incomplete 0。

## 执行覆盖（不是准确率）

| 工具 | 所需题目分母 | 尝试题目 | 完成题目 | incomplete | 错误 | 调用/完成 | 覆盖率 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| query_table | 8 | 8 | 8 | 0 | 0 | 9/9 | 100.0% |
| search | 15 | 15 | 15 | 0 | 0 | 15/15 | 100.0% |

## RAG search（不含表格/Agent）

| 阶段 | 来源 Hit@3 | 目标 Hit@3 | 目标 Recall@3 | 全部目标齐全 | MRR |
| --- | --- | --- | --- | --- | --- |
| 重排前 | 58.3% | 58.3% | 54.2% | 50.0% | 54.2% |
| 最终结果 | 75.0% | 75.0% | 70.8% | 66.7% | 66.7% |

## query_table（独立分母，无 RAG stage）

表格应答分母 6；目标命中 83.3%；目标召回 83.3%；全部目标齐全 83.3%；仅工具观察 2。
缺字段、无数据及拒答题仅观察工具，不代表 Agent 拒答正确。
- course：所需题目分母 1；尝试 1 题；覆盖 100.0%；调用 1，完成 1，错误 0。
- material：所需题目分母 7；尝试 7 题；覆盖 100.0%；调用 8，完成 8，错误 0。

## Agent（生成模型额度；人工语义判定）

尝试 0；错误 0；引用语法闭包 0/0；工具名未验证 0；待人工 judge 0。
行为准确率/答案语义质量：N/A；不以 answer_points 关键词命中替代语义判定。

## 可追溯性

请求后端不等于实际后端；缺少运行时 observation 时标 unverified。
clean 文件/题集指纹不是数据库快照；DB 快照默认不采集。
- 忽略标注：jww-0011（targets.jiaowu.jsonl，未知 qid）。

| qid | 状态 | RAG依据 | 表格依据 | 原因 | 耗时 ms |
| --- | --- | --- | --- | --- | --- |
| demo-0001 | ok | fragment | 不评分 | rerank_missed | 14930.327 |
| demo-0002 | ok | 不评分 | 不评分 | behavior_requires_agent_evaluation | 2209.095 |
| demo-0003 | ok | fragment | 不评分 | not_recalled | 3161.99 |
| crs-0001 | ok | 不评分 | exact_fields | table_targets_found | 267.329 |
| crs-0002 | ok | 不评分 | exact_fields | table_targets_found | 439.41 |
| crs-0003 | ok | 不评分 | exact_fields | table_targets_found | 250.961 |
| crs-0004 | ok | fragment | 不评分 | success | 416.481 |
| crs-0005 | ok | fragment | 不评分 | success | 360.749 |
| crs-0006 | ok | 不评分 | exact_fields | table_targets_found | 237.512 |
| crs-0007 | ok | 不评分 | exact_fields | table_targets_found | 493.935 |
| crs-0008 | ok | 不评分 | exact_fields | table_targets_missed | 415.557 |
| crs-0009 | ok | 不评分 | 不评分 | behavior_requires_agent_evaluation | 262.902 |
| crs-0010 | ok | 不评分 | 不评分 | behavior_requires_agent_evaluation | 239.614 |
| jww-0001 | ok | fragment | 不评分 | success | 5143.437 |
| jww-0002 | ok | fragment | 不评分 | success | 4981.378 |
| jww-0003 | ok | fragment | 不评分 | success | 4315.381 |
| jww-0004 | ok | fragment | 不评分 | success | 7123.67 |
| jww-0005 | ok | fragment | 不评分 | success | 7213.878 |
| jww-0006 | ok | fragment | 不评分 | success | 7594.629 |
| jww-0007 | ok | fragment | 不评分 | not_recalled | 5587.163 |
| jww-0008 | ok | fragment | 不评分 | not_recalled | 7361.439 |
| jww-0009 | ok | 不评分 | 不评分 | behavior_requires_agent_evaluation | 3957.664 |
| jww-0010 | ok | 不评分 | 不评分 | behavior_requires_agent_evaluation | 5626.173 |

## 阶段五复核

本轮以当前提交的分域清洗文件重建隔离的 PostgreSQL + pgvector 数据库。共 3,219 篇文档、49,390 个切片、551 条课程目录、1,929 条资料和 1,991 条开课记录。以 JSON 中的数据库快照和文件哈希为准。15 次检索均记录为本地 BGE-M3，使用混合召回和本地 BGE 重排。

12 道检索应答题中，9 道至少命中一个目标，8 道找齐全部目标。以下未完整命中的标注片段均可在对应来源的清洗切片中找到。

| 题号 | 复核结果 |
| --- | --- |
| demo-0001 | 目标已进入重排候选，最终未进入前三。 |
| demo-0003、jww-0007 | 合并召回结果缺少目标片段。 |
| jww-0008 | 退课结果公布时间排第一，缺少成绩单记载 W 的规则片段。 |
| crs-0008 | 资料 ID 和原站链接正确。标注要求匹配 extra.description 为空字符串，查询未请求 include_description，返回行缺少该字段。保留原始评分。 |

现有标注中的 jww-0011 不在 23 题主集中，本次按默认配置忽略。未修改题目或标注。

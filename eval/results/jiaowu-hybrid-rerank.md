# 检索评测

时间：2026-11-17T19:53:05.597812+00:00

题目 11；应答评分 9；片段标注 9；工具错误 0；跳过 0。

拒答/澄清仅记录检索结果，不计入命中率，也不判定 Agent 行为。

| 阶段 | 来源 Hit@3 | 目标 Hit@3 | 目标 Recall@3 | 全部目标齐全 | MRR |
| --- | --- | --- | --- | --- | --- |
| 重排前 | 88.9% | 88.9% | 83.3% | 77.8% | 66.7% |
| 最终结果 | 88.9% | 88.9% | 83.3% | 77.8% | 72.2% |

目标优先使用片段标注，无片段标注时使用来源 URL；混合口径请看逐题评分依据。

| qid | 评分依据 | 重排前 | 最终 | 原因 | 耗时 ms |
| --- | --- | --- | --- | --- | --- |
| jww-0001 | fragment | True | True | success | 2029.383 |
| jww-0002 | fragment | True | True | success | 1285.832 |
| jww-0003 | fragment | True | True | success | 1270.458 |
| jww-0004 | fragment | True | True | success | 1409.18 |
| jww-0005 | fragment | True | True | success | 1654.913 |
| jww-0006 | fragment | True | True | success | 1284.537 |
| jww-0007 | fragment | False | False | rerank_missed | 1378.047 |
| jww-0008 | fragment | True | True | not_recalled | 1622.244 |
| jww-0009 | 不评分 | N/A | N/A | behavior_requires_agent_evaluation | 1223.387 |
| jww-0010 | 不评分 | N/A | N/A | behavior_requires_agent_evaluation | 1224.532 |
| jww-0011 | fragment | True | True | success | 1331.75 |

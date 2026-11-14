# eval/ —— Agentic RAG 评测集

`questions.jsonl` 每行一道题，格式见 `docs/roles/05-契约-评测集.md`。

- `demo-0001`：正常检索与回答；
- `demo-0002`：知识库外问题，应拒答，`source_urls` 为空；
- `demo-0003`：换一种问法仍应命中正确来源。

每道题包含答案要点、来源列表和 `expected_behavior`。后续补充多轮、多来源、表格查询、工具故障等题目，并通过 `history`、`required_tools`、`tags` 表达。

评测时分别记录检索命中、Agent 行为、答案要点、引用正确性、延迟和错误，不只看最终回答。确认后的 bad case 补成新题，改动前后用同一批题对照。

## 本阶段要交什么

两位数据域负责人**各出 10 条本域示例问题**，作为测召回效果的第一批基线：

| 负责人 | 域 | `qid` 前缀 | 出题范围 |
| --- | --- | --- | --- |
| 董钰 | `jiaowu-web` | `jww-` | 教务通知、规章制度、办事指南；PDF 附件入库后可加专问附件内容的题 |
| 张璟怡 | `course` | `crs-` | 课程精确条件题（`query_table(kind="course")`）与资料目录题（`query_table(kind="material")`），两类都要有 |

每题的要求（来源可核对、问法贴近真实、一题一考点、含拒答题与换说法题、标注 `required_tools`）见 [契约⑤ §本域示例问题的交付要求](../docs/roles/05-契约-评测集.md)。

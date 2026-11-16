# RAG 验收记录（2026-11-16）

本次交付覆盖混合召回、重排与一键检索评测。接口签名及 contracts 保持不变，
代码位于 `feat/rag-hybrid-eval`，需按组规 review 后合入。

## 真实数据和环境

- 复用 MidoriEnv、RTX 4070 Laptop、已有 BGE-M3 和 BGE-reranker-v2-m3 缓存，未安装依赖。
- BGE-M3 缓存快照：`5617a9f61b028005a4858fdac845db406aefb181`；
  reranker 快照：`953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e`。
- 仅启动已有 `pku-demo-db`（pgvector/pg16）；未操作 `compiler-lab`，未重新入库或覆盖现有数据。
- 数据库为旧 Demo 的 10 篇文档 / 37 个块。仓库另有更新后的分域 clean 数据，
  本次没有将其导入；clean 文件指纹与真库内容不是同一概念。
- 使用既有 `questions.jsonl` 的 3 题及 `targets.demo.jsonl` 的两个原文锚点；
  两题应答计分，一题拒答只观察检索结果，不判定行为正确性。
- 每路候选 30，RRF 常数 60，Top-k=3；本地重排 batch=4，最大输入 1024 tokens。
  三组报告基于同一数据库；评测前后只读数据指纹见 `results/database-snapshot.json`。

## 对照结果

| 方案 | 来源 Hit@3 | 目标片段 Hit@3 | 目标 MRR@3 |
| --- | --- | --- | --- |
| 纯向量，无重排 | 100% | 100%（2/2） | 0.7500 |
| 向量 + 关键词 RRF，无重排 | 100% | 50%（1/2） | 0.2500 |
| 向量 + 关键词 RRF，本地 BGE 重排 | 100% | 100%（2/2） | 0.4167 |

混合召回将 `demo-0003` 的操作步骤片段排到 Top-3 外，重排后恢复命中。
这说明重排流程确实改变排名并能修正这个案例，但**不能声称比纯向量基线更优**：
纯向量在这两题上已经全部命中，MRR 还更高。
本次验证的是功能可运行、指标可核对；正式效果结论需要各域补齐标注集后再评测。
首次查询包含模型冷启动，不用它推断在线稳态延迟。

完整逐题原文、候选排名、分数和时间保留在：

- `results/dense.json` / `results/dense.md`
- `results/hybrid.json` / `results/hybrid.md`
- `results/hybrid-rerank.json` / `results/hybrid-rerank.md`

## 验证和交接

- 完整 pytest：181 项通过；最终报告字段修订后，受影响的评测测试再次通过。
- 全仓 Ruff 通过，`git diff --check` 通过。
- 真库只读召回 + 两个真实本地模型通过；没有 key，API 重排仅通过 mock 验证。
- 两位数据域负责人继续各提交 10 题，并在独立 targets 文件标注目标片段，
  用 `python -m eval.run --questions <题目文件> --targets <片段文件>` 一键评测。
- 既有 `demo-0003` 问法包含“大一下学期”，来源是秋季通知，需数据域负责人核对题目与学期。
  脚本只检查标注证据是否被检索到，不验证答案要点、学期适用性或拒答行为。
- eval 文档、脚本及片段标注请数据域负责人 review；检索内部变更请 Agent 岗互审。

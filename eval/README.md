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

## 一键运行（RAG 交付）

从仓库根执行；本机直接复用 MidoriEnv，不创建环境或执行 `uv sync`：

```powershell
& 'C:\Users\Haruka\Desktop\Midori\MidoriEnv\Scripts\python.exe' -m eval.run --targets eval/targets.demo.jsonl
```

团队标准环境也可以 `uv run python -m eval.run --targets eval/targets.demo.jsonl`。
数据库须已启动且完成入库；评测只读取数据库，不自动清空、迁移或重新入库。
默认评测 `eval/questions.jsonl`，每次生成 `eval/results/<UTC时间>.json` 和同名 `.md`：
Markdown 便于阅读，JSON 保留每题各阶段的原文、ID、分数、目标排名、耗时及错误码。
没有硅基流动 key 时自动使用已有本地 BGE-M3 和 BGE-reranker-v2-m3 缓存；不会下载模型。
首次运行包含模型加载时间；做延迟对比时须区分冷启动与热运行。

可选参数：`--questions <JSONL>`、`--targets <JSONL>`、`--domain jiaowu-web`、
`--top-k 3`、`--output eval/results/my-run.json`。输出路径必须为独立 `.json` 文件。
工具错误不会中断剩余题目；有工具错误或不支持的题目时退出码为 1，输入/配置错误为 2。
正常完成返回 0，命中率低属于评测结果，退出码不代表质量达标。

## 数据域如何标注目标片段

`questions.jsonl` 沿用契约⑤，出题时填写真实来源。另建 `targets.<域>.jsonl`，每行对应一道题：

```json
{"qid":"jww-0001","targets":[{"source_url":"填入已抓取的真实来源URL","text":"从目标片段逐字复制的一小段原文"}]}
```

也可用 `{"chunk_id":"实际块ID"}`；同一目标中的字段需同时匹配，`text` 必须是**单个块内**的原文子串。
多个 `targets` 表示多个必要证据：Hit 表示至少找到一个，Recall 表示找到的比例，all_found 表示全部齐全。
短原文锚点比 chunk ID 更耐切片变化；不要使用整页共有的标题作为片段标注。
`targets.demo.jsonl` 已从现有原文标注两道应答题的核心锚点，供流程验收，不能代替完整答案核验。
不提供片段标注时只按 `source_urls` 判来源命中，**不能据此声称命中了正确段落**。
无片段的题不会自动用 `answer_points` 匹配，避免把同义改写当成逐字原文。

多轮题若单独测检索，可在对应标注中另填 `query`（人工整理的完整独立问题）；
没有独立问题的 history 题明确跳过。本脚本不调用 LLM 做改写或生成。
涉及 `query_table` 或混合工具的题明确跳过，不伪装成 search 的检索成功。

## 指标与排障

- `dense` / `keyword`：每路最多 `max(RAG_CANDIDATE_K, top_k)` 个候选；
  `merged`：RRF 合并去重后的全集；`candidates`：实际送重排的截断候选池。
- `before` / `hits`：同一候选池的重排前/后 Top-k，报告 Hit@k、Recall@k、MRR、全部证据是否齐全。
  source 指标按来源 URL；target 优先按片段，无片段时退回来源。逐题记录评分依据。
- `not_recalled`：必要目标未完整进入两路召回并集；`fusion_truncated`：合并后被候选上限截掉；
  `rerank_missed`：候选齐全，但重排后 Top-k 不齐；`top_k_missed_without_rerank`：关闭重排后的排序遗漏；
  `tool_error`：工具故障，保留错误码及已得到的中间结果。**错误题仍计入应答题分母**。
- 拒答/澄清题记录检索结果，但不计入应答 Hit@k；检索返回低相关资料并不能证明 Agent 应作答。
  这些题的拒答/澄清正确性、答案要点覆盖与“查到但没用好”，需 Agent/回答层另外评测。
- JSON 包含全局、分域、分标签汇总，问题集/片段标注/本地 clean 文件/检索代码的 SHA-256、
  Git revision 与检索参数。**本地 clean 文件指纹不等于数据库快照**；对比时固定同一数据库数据，
  数据更新后保留旧报告并重新跑基线，勿把数据变化当作算法提升。

## 可复跑对照

所有算法参数从 `.env` / 进程环境读取，完整表见 `server/retrieval/README.md`。
以下三组保持同一测试集、片段标注和数据库；`--output` 命名区分报告：

```powershell
$env:RAG_RETRIEVAL_MODE='dense'; $env:RAG_RERANK_MODE='none'
& 'C:\Users\Haruka\Desktop\Midori\MidoriEnv\Scripts\python.exe' -m eval.run --targets eval/targets.demo.jsonl --output eval/results/dense.json
$env:RAG_RETRIEVAL_MODE='hybrid'; $env:RAG_RERANK_MODE='none'
& 'C:\Users\Haruka\Desktop\Midori\MidoriEnv\Scripts\python.exe' -m eval.run --targets eval/targets.demo.jsonl --output eval/results/hybrid.json
$env:RAG_RERANK_MODE='local'
& 'C:\Users\Haruka\Desktop\Midori\MidoriEnv\Scripts\python.exe' -m eval.run --targets eval/targets.demo.jsonl --output eval/results/hybrid-rerank.json
Remove-Item Env:RAG_RETRIEVAL_MODE, Env:RAG_RERANK_MODE
```

当前只含三道 demo 题（两道应答、一题拒答）。两位数据域负责人仍需各提交本域 10 题，
并核对来源和目标片段；demo 上的数字仅用于验收功能，不能推出两个域的整体质量。

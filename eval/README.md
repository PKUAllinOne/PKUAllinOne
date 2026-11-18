# eval —— 三条独立评测路线

问题文件 `questions.jsonl` 保持原样，默认 23 题。人工标注独立存放，评测不调用 LLM 自动补全历史，不把工具观察当成 Agent 回答正确。

## 运行边界与路线

复用已有 Python 环境，不安装、不下载、不迁移或写数据库。以下命令仅说明运行方法；真实评测须另外获得 DB/模型调用授权。

```sh
python -m eval.run --mode tool
python -m eval.run --mode rag --domain jiaowu-web
python -m eval.run --mode agent
```

- **tool（默认）**：按 `required_tools` 执行真实 `search_with_trace` 和/或正式 `query_table`。无工具声明时仅走 search；无表格标注时不猜条件，也不改走 search。不调用生成 LLM；search 仍会执行 embedding/rerank，可能使用 API 额度或已有本地模型，不能称为“无模型运行”。
- **rag**：仅 search 的召回/融合/重排对照。表格题记 `incomplete`，不混入 RAG stage 分母。
- **agent**：显式调用 `run_agent(question, history)`，保留原始历史，**会消耗生成模型额度**。执行前打印警告。检查错误、引用语法闭包、工具调用计数；仅计数无工具名时 `required_tools` 为 `unverified_count_only`。拒答/澄清、答案语义和引用蕴含均为 `manual_judge required`，不根据 `answer_points` 关键词计算语义质量。

正式表格接口为：

```python
server.retrieval.table.query_table(
    kind, conditions, limit=20, sort=None, user_context=None,
    *, deadline=None, stop=None,
)
```

当前分支若尚无该接口，报告 `unavailable`，不会回退 `server.agent.tools` 的 JSONL 内存目录。返回 `rows` 原样保留真实 `source_url`、资料字段和 `record_type`（如 metadata/offering）；缺字段不从查询条件补造。

## 标注发现与参数

默认自动发现 `targets.demo.jsonl`、`targets.jiaowu.jsonl`、`targets.course.jsonl`，只使用问题文件内的已知 qid。`targets.jiaowu` 的 `jww-0011` 不在默认题集，控制台、JSON `ignored_targets` 和 Markdown 均明确记录忽略。

- `--targets <JSONL>` 可重复，显式提供后替换自动发现集合。允许完整题集标注用于子题集，额外 qid 明确忽略；加 `--strict-targets` 则未知 qid 报错。重复 qid 始终报错。
- `--questions <JSONL>`、`--domain course`、`--top-k 3`、`--output eval/results/my-run.json`。
- `--db-snapshot` 显式连接真实 DB，只读必要知识表的计数/行哈希。默认不采集、不连接快照 DB，不读用户/账号表，不记录连接串或密钥；快照故障报告错误，非静默降级。
- 有工具/Agent 错误、incomplete 或快照错误时退出码 1；输入/配置错误为 2；正常执行为 0。命中率低不影响退出码。

输出 JSON 和同名 Markdown。调用故障不会终止剩余题目或多次表格查询；异常正文不写入报告。

## search 标注

`targets` 中各字段需同时匹配，多个对象是多个必要证据：`chunk_id`/`source_url` 精确匹配，`text` 是单个块内原文子串。没有片段标注仅按来源 URL，不能声称命中正确段落。无标注也不使用 `answer_points` 匹配。

```json
{"qid":"jww-0008","query":"2026年秋季本科生中期退课结果何时公布，成绩单如何记载？","targets":[{"text":"成绩单上该门课程如实记载为W"}]}
```

tool/rag 的 history 题必须有人工明确填写的独立 `query`，否则 `incomplete/history_requires_explicit_query`。即使有 `table_queries` 也不隐藏历史测试未完成。该路线测试的是人工整理后的工具输入，不是 Agent 的多轮理解能力。

## table 标注

`table_queries` 支持多次调用，参数原样交给正式接口。`table_targets` 各对象为一个必要目标；字段及嵌套对象条件精确匹配，缺键与 null/空字符串区分。没有 table_targets 时只按问题的真实 source_urls。多个结果池合并后统计目标是否齐全，不进入 dense/keyword/merged/before/hits 指标。

```json
{"qid":"crs-0007","table_queries":[{"kind":"material","conditions":{"course_id":"00132301"}},{"kind":"material","conditions":{"course_id":"00331501"},"limit":20,"sort":"updated"}],"table_targets":[{"material_id":"plib:2107","course_id":"00132301"},{"material_id":"plib:2138","course_id":"00331501"}]}
```

`inspect_fields` / `missing_fields` 使用点分字段路径（如 `extra.description`），保留 present/value；`expect_empty` 是样本预期，工具失败不等于空结果。字段观察、缺失或预期无数据只能说明工具返回情况，不证明 Agent 正确拒答。

课程标注来自真实 `data/clean/course/materials.jsonl`：2138 的 type 是“试卷”；2100、2107 的 semester 为 null；2107 介绍为空；2138 只有目录和介绍，没有试卷正文。`crs-0010` 查询正式 `record_type=offering` 开课记录，不用资料标题中的学期或教师推断学分/课表。真实 DB 若有更多数据，与样本预期的差异必须另核对。

## 独立指标与可追溯性

- `coverage` 是**执行覆盖，不是准确率**：总题数、完成、错误、incomplete。`tools` 按 search/query_table 分开列 required/attempted/completed 分母、调用数和覆盖率；表格再按 course/material 列分母。
- RAG 只统计已执行 search 的应答题；工具错误仍在分母。保留 dense/keyword/merged/candidates/before/hits 的 source/target Hit、Recall、MRR 和 all_found。拒答/澄清不进入该分母。
- 表格应答独立分母，只统计真实字段/来源匹配；拒答题仅工具观察。Agent 指标独立，无 RAG/table 准确率、无自动语义准确率。
- JSON 包含题集/标注指纹、clean 文件 SHA-256、Git revision/dirty 状态、工作树代码哈希、依赖包版本。`dataset_sha256` 和 clean 指纹**都不是数据库快照**。
- 后端分 requested 与 actual。缺少 `core.embeddings.last_backend_info()` 的实际后端 observation 时 actual 为 null/unverified；trace 的 backend 只能列为未验证信息，不拿请求配置冒充实际调用。模型版本未知时不声称已验证。
- 算法参数仍由已有检索配置读取；报告不保存 key、连接串、API URL 或本地模型路径。对照实验必须固定题集、标注、DB 与代码版本，并区分冷启动/热运行。

## 离线回归

仅运行 `tests/test_rag_eval.py`、`tests/test_eval_coverage.py`，在 search/query_table/run_agent 契约接口 monkeypatch；不连接真 DB、不调用模型。测试启动前禁用 dotenv 文件加载（也可在 Python 入口把 `dotenv.load_dotenv` 替换为空操作），避免导入配置读取 `.env`。复用仓库已有 `.venv`，不要执行 `uv sync`。

# 教务公开资料采集与交接

第四阶段入口：`python -m crawler.jiaowu.schedule --once`。支持到期复查、新链接发现、
有限批次续跑和完整文件快照发布；默认关闭，不写数据库。配置、服务器 cron 示例、
本地验证与接入缺口见 [自动更新交接](../../docs/jiaowu-auto-update.md)。
下文的 `crawler.jiaowu.sync` 仍是旧版一次性批次工具，不应直接当作定时更新入口。

本版从通知、规章、办事指南和下载目录自动发现链接，保存原始文件，离线生成 document/chunk。
只访问匿名公开页面，不登录学生服务，不猜附件 ID。旧版三页 Demo 的代码、原始样本和测试保留在仓库；当前 `data/clean/jiaowu-web/` 使用本版产物。

本次规模、覆盖缺口及真实联调结果见 [教务交接记录](../../docs/jiaowu-handoff.md)。
打开 `data/clean/jiaowu-web/preview.html` 可浏览正文；`quality-report.json` 列出逐资源解析状态。
历史通知不等于现行政策，培养方案的年份和适用年级不能忽略。

## 环境与离线复现

从仓库根执行（PowerShell）：

```powershell
uv sync --extra jiaowu
# 使用已提交的原件重建，不联网、不调用模型
uv run python -m pipeline.jiaowu.corpus --checkpoint data/raw/jiaowu-web/dean.pku.edu.cn/2026-11-18/checkpoint.json --output ../教务复核
# schema、原件存在性、问题与证据片段核对
uv run python -m pipeline.jiaowu.verify --data-dir ../教务复核 --output ../教务复核/check.json
uv run pytest
uv run ruff check .
```

`uv` 不在 PATH 时可替换为 `python -m uv`。只有采集需要联网，只有真实入库/问答需要模型配置。
配置与 key 放本机 `.env`，不放数据包。CI 测试使用人工构造文件和接口替代实现，不调用外部服务。

## 继续采集

```powershell
uv run python -m crawler.jiaowu.sync --output ../教务资料库/batches/new --max-requests 2000 --max-bytes 20000000
# 相同批次断点续跑，并重试网络失败；成功且哈希相同的文件不重下
uv run python -m crawler.jiaowu.sync --output ../教务资料库/batches/new --retry-failed
uv run python -m pipeline.jiaowu.corpus --checkpoint ../教务资料库/batches/new/checkpoint.json --output ../教务资料库/clean/new
```

列表优先于正文，正文优先于附件。请求间隔至少 1 秒，单文件默认最多 20 MB、单批最多 4 GB。
连续 5 次网络失败或一次 HTTP 429 会停下并保留断点。大小超限记录为 partial，不按网络故障重试。
恢复时校验已有文件哈希；同一批次有进程锁，防止并发写坏断点。新一轮更新请用新批次目录，
断点续跑不会自动检查已成功 URL 的线上更新，也不会据此宣称定时同步已完成。

`checkpoint.json` 记录发现队列及 success/pending/failed/restricted/partial；
`crawl_log.jsonl` 按契约①使用 success/partial/failed 记录访问结果；restricted 映射为 failed 并保留原因。
下载中心提示登录可见更多：本版仅涵盖匿名页面能发现的链接，不尝试获取登录后内容。
初步检查 robots.txt 返回 403，未获得规则；本版保持低频公开访问，不绕过拒绝访问。

## 课程目录（courseSearch）

`courseSearch.php` 的课程查询接口返回结构化 JSON，单独采集，不与通知正文混在一起：

```bash
uv run python -m crawler.jiaowu.courses                       # 默认当前学期，原始页存 data/raw/jiaowu-course/
uv run python -m crawler.jiaowu.courses --term 26-27-1        # 指定学期
uv run python -m crawler.jiaowu.courses --no-fetch            # 断网时用已有原始页重建开课表
```

单页 10 条，按 `startrow` 翻页，`checkpoint.json` 支持中断续跑，请求间隔默认 2 秒。
教学班行按课程号合并成契约 `course` 的开课记录（`course_id + semester` 唯一），
教学班、教室、备注保留在 `extra.sections`；输出 `data/clean/course/course_offerings.jsonl`。

## 可提交的数据包

本机完整原件与 Git 审查包分开管理。导出命令将入包原件复制到仓库，并用仓库相对路径重建清洗数据：

```powershell
uv run python -m pipeline.jiaowu.package --checkpoint ../教务资料库/batches/new/checkpoint.json --raw-output data/raw/jiaowu-web/dean.pku.edu.cn/2026-11-18 --clean-output data/clean/jiaowu-web
```

默认每文件 20 MB、合计 100 MB，优先纳入所有已抓到的 HTML、验收所用的2026级学生手册和小附件。未纳入的大文件在导出断点和质量报告里
明确标为 partial，**不会只交清洗正文却缺原件**。完整原件留在本机；大附件的长期共享存储需团队确定。
该限制是当前 PR 的交付范围，不修改全组 `.gitignore` 或契约。更大的批次可调参数，但应使用新的输出目录。
原始字节通过 `.gitattributes` 禁止换行转换；每条记录包含原始 SHA-256、抓取时间和来源 URL。

## 清洗与来源

- HTML 保留正文标题、段落、表格行及链接，去导航、分享区和装饰图标；真实正文图片标记未 OCR。
- PDF 抽取文字，片段保留 PDF 页序号（从 1 开始，未必等于印刷页码）；低文字页显式记录。
  加密、损坏、解析警告或超过 2000 页的 PDF 留原件并报错，不将不完整文字当成功产物。
- 支持 DOCX、XLSX、XLS；保留表格单元格内容与工作表/行号。旧 DOC、压缩包、扫描图像等不保证解析。
- 切片按章节/页合并短段落，正文上限 650 字符、边界重叠 70 字符，表格行不跨行合并。
  PDF 页内文本不是版面理解，复杂表格、跨页条款、图片仍需人工核对。
- `source_type=official`；公开来源 `extra.access_required=false`。通知发布日期取原文，未知为 null；
  更新/修订文字另外保留，不用抓取日期冒充发布日期。附件不猜发布日期。
- 附件 `extra.attachment_of` 指向来源页面文档，多个父页面及原始 URL 一并保留。
  相同来源 URL 的 doc_id 稳定；内容更新后应让现有 ingest 整篇替换，不能把块序号当永久内容标识。

## 真实入库和检索

本数据符合现有契约②，直接调用已有 RAG 接口，无需改 RAG/Agent/API。
本机验收库应与其他项目隔离，`.env` 设 `APP_ENV=dev`，`DATABASE_URL` 指向自己的 pgvector。
本次实际端口 15432，仅监听 127.0.0.1；55432 被本机 Windows 保留，未修改系统保留端口。

```powershell
# 完整 document 加入历史通知干扰项；默认不超过 600 个片段，不切掉文档剩余内容
uv run python -m eval.jiaowu_sample --output ../教务资料库/validation/sample
uv run python -m server.retrieval.ingest --data-dir ../教务资料库/validation/sample
uv run python -m eval.run --questions ../教务资料库/validation/sample/questions.jsonl --targets eval/targets.jiaowu.jsonl --domain jiaowu-web --output ../教务资料库/validation/retrieval.json
```

上述是**有限样本真实联调**，不能当全库准确率。不要把本地验收命令用于共享/生产库。
如确认要在自己的库导入整包，可将 ingest 的 `--data-dir` 指向 `data/clean/jiaowu-web`，但调用量会明显增加。
入库不会清除本批以外的旧文档；对比评测应使用独立数据库，并保留实际库快照。

`eval/questions.jsonl` 新增 10 道正式教务题（含 2 道拒答）；仓库现有测试要求每域恰好 10 题。
`eval/questions.jiaowu-extended.jsonl` 保存相同 10 题并加 1 道 PDF 题，测试保证前 10 题同步。
`eval/targets.jiaowu.jsonl` 与扩展题集对应，提供准确来源和原文锚点；配套命令应显式使用扩展题集。
问题由 AI 根据原文整理、做过锚点和 PDF 页面核对，仍请域负责人及 reviewer 审阅，不冒充人工标注已验收。

历史三页 Demo 如需复现，指定另外的输出目录，避免覆盖新数据：

```powershell
uv run python -m pipeline.jiaowu --log data/raw/jiaowu-web/dean.pku.edu.cn/2026-11-11-demo/crawl_log.jsonl --output ../教务旧版演示
```

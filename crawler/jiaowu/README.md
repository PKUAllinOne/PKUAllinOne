# 教务部学生资料：课堂演示版

针对选课、培养方案两个公开学生页面，以及关联的《北京大学本科生选课办法》。
第一版交付正文和关联链接，不递归抓全站，不登录选课/成绩单服务，不下载或解析附件。
无需 API key、数据库或浏览器。没有新增项目依赖，也没有改 contracts、共享 core 或其他组员模块。

## 一分钟看结果

打开 `data/clean/jiaowu-web/preview.html`：3 篇正文，67 个片段，31 条关联链接。
其中 17 条是培养方案下载链接。目录里的链接可直接打开官网；正文区展示清洗后的 Markdown。
这些是真实抓取页面；链接目标未全部访问，不宣称附件全文可检索或下载地址均已验证。

特别注意：选课服务页标注更新日期 2021-09-01，并关联旧学期通知；选课办法正文为
2025 年 6 月修订。程序保留时间原文；`published_at=null`，不把更新日期或抓取时间冒充发布日期。
片段携带页面更新/修订信息；具体日程仍应查询当学期通知。培养方案年份不代表适用于所有年级。

## 从仓库根复现（PowerShell）

```powershell
uv sync
# 离线重建：不需要联网，可重复演示
uv run python -m pipeline.jiaowu --log data/raw/jiaowu-web/dean.pku.edu.cn/2026-11-11-demo/crawl_log.jsonl
# 本次 Windows 测试；--basetemp 用新的本地临时目录
uv run pytest --basetemp=../tmp/pytest-jiaowu-review
uv run ruff check .
# 如需重新采集，使用新的批次目录；默认仅 3 页，请求间隔 1 秒
uv run python -m crawler.jiaowu --output data/raw/jiaowu-web/dean.pku.edu.cn/new-demo
```

若 uv 不在 PATH，可用 `python -m uv` 替换 `uv`。先运行新批次采集，再将清洗命令的
`--log` 指向新目录。默认来源在 `sources.json`，每批最多 10 个，限制为公开学生/规章页面。
首次检查 robots.txt 返回 HTTP 403，未取得站点规则；本次仅低频访问明确给出的页面及一条政策链接。
采集保留原始字节、哈希、时间和失败记录；同内容文件名不变，不递归请求附件。
清洗遇到失败批次、哈希损坏或无法识别正文时停止，不覆盖已有交付。
本版没有自动重试、定时更新、全站覆盖、附件全文解析或真实向量检索演示。

## 给 RAG 同学

文件为 `data/clean/jiaowu-web/{documents,chunks}.jsonl`，逐条通过已有 schema 校验。
每份文档 `source_type=official`、`extra.access_required=false`，附原始文件和 URL。
`extra.links` 保存名称、分类、绝对 URL 和 `status=link_only`；不得根据链接标题编造附件内容。
`extra.page_update_label` / `revision_label` 保留页面时间文字。
切片采用完整自然段/条款/单条链接；不按长度截断条件或 URL，无重叠。
相同来源与内容重跑 ID 和片段相同；更新后需整篇替换旧片段，不能以片段序号作为跨版本内容标识。

已有入库工具可直接接收：

```python
import json
from pathlib import Path
from server.retrieval.ingest import ingest
root = Path("data/clean/jiaowu-web")
documents = [json.loads(x) for x in (root / "documents.jsonl").read_text("utf-8").splitlines()]
chunks = [json.loads(x) for x in (root / "chunks.jsonl").read_text("utf-8").splitlines()]
report = ingest(documents, chunks)  # 此步骤需要 RAG 自己的数据库和 embedding 配置
print(report.to_dict())
```

已有 CLI 也可读取分域目录，但一旦存在分域文件，CLI 不再读取根目录旧 Demo 合并样例；
联调前与 RAG 同学确认使用哪一批数据，避免误以为旧 Demo 问题仍由原样例回答。
本次只验证入库接口接收（模型、数据库替换为测试实现），没有宣称真实向量化、召回或整站问答通过。

## 课堂展示与人工复核

展示顺序：官网选课办法 → 离线清洗命令 → JSONL/预览 → 追溯原文。
可讲解 `PageParser` 与 `Node` 的组合关系，以及“采集 → 原始文件/日志 → 解析 → 切片 → 校验/导出”。
本模块展示数据获取和切片；课程要求的两个核心功能及完整 OOA/OOD 图示仍由全组组织。

以下为根据本次页面整理的验收问题，待人工核对，不冒充正式人工标注评测集或准确率：

|问题|应核对的原文要点|
|---|---|
|每学期主修一般选多少学分？|2025 年修订办法：14–25 学分，超学分需审批且有条件|
|已经及格的课程能否重修？|已及格的课程不得申请重修|
|中期退课成绩单如何记录？|记录为 W，具体操作和时间以教务部通知为准|
|2025 年理科培养方案哪里下载？|培养方案页“相关下载”下 id=216 的链接|
|本学期具体补退选截止日？|本批不足以回答；不能从 2021 年页面或旧通知推断|

提交前验证：全仓 82 项测试、Ruff 通过。测试覆盖原文清洗、17 条下载链接、日期、
片段/来源追溯、损坏及失败保护、抓取范围限制、现有 RAG 接收产物。

提交前已同步 main（a3b74f7），无冲突。按单 PR ≤400 行分为三份原始样本、
采集清洗代码及测试、交付数据及说明五批。先合入原始样本，再合代码，最后合交付数据。
`.gitattributes` 让原始 HTML 保留响应字节，避免 Windows/Linux 换行转换导致哈希失配。

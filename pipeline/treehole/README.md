# 树洞数据交付

清洗模块 clean.py 去除 HTML、基础脱敏、去重复评论，输出符合 document 契约的资料。
切片组件 scripts/treehole_chunks.py 复用 RAG 基线，为评论块补充主帖背景。
自动初筛组件 scripts/treehole_review.py 仅在调用时向模型发送清洗文本，返回 keep/drop/error。
组件不修改现有登录、搜索、正文或评论命令；不生成向量、不连接数据库。

初筛配置见 deploy/.env.example 的 TREEHOLE_REVIEW_，key 使用本地 DEEPSEEK_API_KEY。
规则或模型不能保证事实正确、隐私已完全消除。文档保留访问限制，不能自动公开入库。
source_url 使用树洞入口，extra.thread_id 定位帖子，不伪造深链接。
RAG 交付需要 documents.jsonl 和 chunks.jsonl 同时提供，不能只给 chunk。
向量生成及数据库联调由 RAG 配合；不得为召回清除权限字段。

Windows 本地全量检查（仓库根目录）：

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check .
```

## 演示指令与交付文件

先配置本人 .env，确认树洞登录；只有自动初筛需要 DEEPSEEK_API_KEY，不需要 embedding key。

```powershell
.\.venv\Scripts\python.exe -m crawler.treehole login
.\.venv\Scripts\python.exe -m crawler.treehole whoami
# 单纯搜索：不调用 LLM，不主动落盘；终端滚屏可能保留内容
.\.venv\Scripts\python.exe -m crawler.treehole search "校园网" --limit 3
# 搜索后读取正文和评论（仍不落盘）
.\.venv\Scripts\python.exe -m crawler.treehole collect "校园网" --limit 3 --max-comments 10
# 清洗、全文和逐块自动审核，争取收集5条合格chunk；输出目录必须尚不存在
.\.venv\Scripts\python.exe -m scripts.treehole_demo --review --target-chunks 5 --keyword "校园网" --limit 3 --max-posts 30 --max-pages 10 --output "$HOME\desktop\treehole-demo\target-01"
# 无网络备用：合成数据，不调用LLM，不冒充已审核的真实资料
.\.venv\Scripts\python.exe -m scripts.treehole_demo --synthetic --output "$HOME\desktop\treehole-demo\offline-01"
```

演示流程：关键词→采集→基础清洗→LLM自动初筛→document/chunk→RAG入库前置校验。
默认关键词为校园网、中期退课、放假；重复 --keyword 可指定多个。
--review 显式启用外部模型，不受 MOCK_LLM 影响；清洗文本将发给配置的服务。
目标模式逐页搜索、帖子与切片去重，达到n条立即停止，不通过审核的内容不凑数。
max-posts限制总唯一帖子数，max-pages限制每词页数；未达到目标仍保存现有结果。
退出码0=成功，1=运行失败或无目标模式无文档，2=目标未达成。

输出在仓库外，只供本人内部演示；与实时查询不落盘模式不同，会保存受限原文：

| 文件 | 交付说明 |
| --- | --- |
| documents.jsonl、chunks.jsonl | 成对交给RAG做格式、向量化和入库联调 |
| reviews.jsonl、report.json | 决策理由、扫描范围、数量、目标和停止原因 |
| raw/、crawl_log.jsonl | 本地溯源原件和采集日志；按使用范围受限交接 |
| preview.md | 清洗预览，不代表全部内容均已通过逐块审核 |

report中的kept是全文与切片通过次数合计；documents_kept/chunks_kept分别计数，
最终产物数量看documents/chunks。target_reached=false表示目标不足，不是伪造成功。
embedding=not_run、database=not_used，未调用向量服务或数据库。
模型初筛没有人工关卡，但不等于事实核验或隐私保证；日期政策须核对官方来源。
文档保留human_reviewed=false和访问限制，当前公共search会过滤受限资料。
真实样本、会话、.env不进Git；raw_path是本机路径，跨机器交接需同步原件或调整路径。

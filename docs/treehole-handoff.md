# 树洞登录采集演示与 RAG 受限数据交接

## 当前代码位置（2026-11-11 实际核对）

远程 main=ea9514f，包含登录和搜索采集。PR #11 合入 feat/treehole-search-main，
PR #12 合入 feat/treehole-clean-review，尚不代表清洗演示已经进入 main。
完整演示可使用 feat/treehole-chunk-demo 或本交接分支 docs/treehole-handoff。
后续正式合入 main 后，再将下列完整演示指令的代码基线切换到 main。
不要将功能 PR 继续合入旧功能分支而误认为已进入 main。

## 一、登录和实时采集演示

同学首次拉代码需自行 uv sync --python 3.12 创建环境，并按 deploy/.env.example 配置
自己的 .env；不要复制他人的 .venv、密码、会话或 key。以下在仓库根目录执行：

```powershell
.\.venv\Scripts\python.exe -m crawler.treehole login
.\.venv\Scripts\python.exe -m crawler.treehole whoami
.\.venv\Scripts\python.exe -m crawler.treehole search "校园网" --limit 3
# 将8735663换成搜索返回的真实pid；该示例帖可能没有评论
.\.venv\Scripts\python.exe -m crawler.treehole thread 8735663 --max-comments 40
.\.venv\Scripts\python.exe -m crawler.treehole collect "校园网" --limit 3 --max-comments 10
```

讲解顺序：本人短信登录→确认会话有效→关键词发现帖子→读取正文和相关评论。
login负责认证并保存加密会话；whoami检查会话；search只返回搜索结果；
collect进一步读取最多limit个帖子的正文和每帖最多max-comments条评论，均不生成chunk。
comments.complete=false 表示采样上限或失败，不可据此判断社区没有其他意见。
上述命令不主动落盘原文，但终端滚屏可留存。它们不调用 LLM 或 embedding，
也不代表主项目 Agent 已能实时调用树洞。没有结果时请按真实情况展示。

## 二、生成交接数据（完整演示分支）

```powershell
.\.venv\Scripts\python.exe -m scripts.treehole_demo --review --target-chunks 5 --keyword "校园网" --limit 3 --max-posts 30 --max-pages 10 --output "$HOME\desktop\treehole-demo\handoff-run-01"
```

需自己的 DEEPSEEK_API_KEY 和 TREEHOLE_REVIEW_ 配置；不需要 embedding key。
输出目录必须在仓库外且尚不存在。清洗后的材料会发给配置的聊天模型。
模型先审全文、再审切片，目标不足也保留已通过产物；不保证一定得到5条。
LLM初筛不等于事实核验或人工批准，human_reviewed=false必须保留。

## 三、现有样本交付给 RAG

原目录：本人桌面 treehole-demo/target-01。已核对：1 document、1 chunk、
1 embedding；chunk_id集合相同，向量1024维、全部有限值、范数约1。
该检查确认文件结构与关联，不重新调用收费服务，也不能独立证明向量语义质量。

交接文件：documents.jsonl、chunks.jsonl、embeddings.jsonl、reviews.jsonl、report.json。
原始样本raw/与crawl_log.jsonl由数据负责人受限保存，按需要另行提供；不要公开上传。
raw_path是数据负责人本机路径，收件人不应认为该绝对路径在自己的机器可用。
report.json记录采集当时embedding=not_run；后来单独生成embeddings.jsonl，
不能用旧报告判断没有向量，也不应篡改原始运行记录。

document用doc_id关联chunk；embedding通过chunk_id/doc_id关联，不能按文件行号猜配。
source_type=community；source_url目前是树洞入口，extra.thread_id用于登录后定位。
只采纳chunks.jsonl中的已通过切片；document全文/preview可能还包含未通过逐块审核的内容。
来源时间可能过期，社区经验不能作为当前退课或放假政策的官方依据。

## 四、RAG 接入边界与验收

现有 core.embeddings.embed_texts / server.retrieval.ingest 可以处理这些格式。
现有 ingest 读取document/chunk后自行生成向量，不会自动读取embeddings.jsonl；
如要复用已有向量，需要RAG同学单独实现导入，不能把向量拼入chunk破坏契约。
在允许的本地测试库中，RAG同学可按下面方式验证（会调用embedding并写数据库）：

```powershell
# 仅由配置好embedding及数据库的RAG同学执行，路径改为收到的样本目录
.\.venv\Scripts\python.exe -m server.retrieval.ingest --data-dir "C:\path\to\treehole-sample"
```

必须保留 access_required=true、restricted=true、deleted状态和来源时间。
当前共享 search 会过滤这些受限记录，即使指定 source_type=community 也不会放行。
不能为展示清空限制字段；RAG/后端需设计按当前用户授权的独立接入路径，
并处理无权用户拒绝访问、会话过期、原帖删除后的下架；不要共享开发者token。
影响公共检索签名或契约时走既有讨论流程，本交接不私自修改契约。

验收分两层：

1. 数据层：schema与外键通过，文本/时间/来源可追溯，向量维度和ID一致。
2. 授权检索层：授权者召回正确chunk，无权者不能取回；引用不越权，删除后不再返回。

目前完成数据层预检，未完成真实入库、按用户授权检索或主Agent接入。
不能把正常公共search的空结果误判成embedding生成失败。

## 五、离线回归

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check .
```

测试使用合成配置/回放，不依赖真实key，不自动上传帖子给模型。

## 六、已有 chunk → embedding 命令演示

先运行第二节的生成chunk命令。下面读取其已有产物，不重复爬取或审核：

```powershell
.\.venv\Scripts\python.exe -m scripts.treehole_embed --chunks "$HOME\desktop\treehole-demo\handoff-run-01\chunks.jsonl" --output "$HOME\desktop\treehole-demo\handoff-run-01\embeddings.jsonl"
```

替换为你的实际目录；输出文件必须不存在且在仓库外。若演示使用target-03，两个路径都改为target-03。
在本地.env配置SILICONFLOW_API_KEY；默认服务为硅基流动、模型BAAI/bge-m3。
DeepSeek官方聊天key不能代替；也可使用已准备好的本地BGE-M3与依赖。
运行会将chunk文字发送给配置的embedding服务，可能产生费用；失败后现有工具尝试本地模型。
成功显示vectors和dimension（1024），文件保留chunk_id、doc_id、model、embedding对应关系。
不会写数据库、不会修改原chunk或原report.json；入库和授权检索仍由RAG接手。

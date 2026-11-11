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

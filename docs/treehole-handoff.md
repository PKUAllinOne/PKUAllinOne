# 树洞数据交接与演示

## 配置与演示命令

使用完整功能分支 `docs/treehole-handoff`，以下均在仓库根目录执行。
首次安装 uv 后运行 `uv sync --python 3.12`。复制 `deploy/.env.example` 为 `.env`；已有配置只补缺失项，不覆盖。

```dotenv
# 仅写入本地 .env，key 不提交、不转发
DEEPSEEK_API_KEY=填写自己的DeepSeek聊天key
SILICONFLOW_API_KEY=填写自己的硅基流动key
TREEHOLE_BASE_URL=https://treehole.pku.edu.cn
TREEHOLE_IAAA_URL=https://iaaa.pku.edu.cn/iaaa/oauthlogin.do
TREEHOLE_APP_ID=PKU Helper
TREEHOLE_TIMEOUT=20
TREEHOLE_USERNAME=
TREEHOLE_SESSION_FILE=~/.pkuallinone/treehole.session
TREEHOLE_REVIEW_BASE_URL=https://api.deepseek.com
TREEHOLE_REVIEW_MODEL=deepseek-chat
TREEHOLE_REVIEW_TIMEOUT=45
EMBEDDING_API_BASE_URL=https://api.siliconflow.cn/v1
EMBEDDING_API_MODEL=BAAI/bge-m3
```

登录搜索无需模型key；审核使用DeepSeek key；embedding使用硅基流动key。
密码、验证码在终端输入，不写入.env。PowerShell显式使用项目Python，避免Conda base环境混淆。

```powershell
# 1. 登录并保存加密会话；检查登录态
.\.venv\Scripts\python.exe -m crawler.treehole login
.\.venv\Scripts\python.exe -m crawler.treehole whoami
# 2. 单纯搜索最多3帖，不生成chunk、不主动落盘
.\.venv\Scripts\python.exe -m crawler.treehole search "校园网" --limit 3
# 3. 进一步读取正文、每帖最多10条评论，不主动落盘
.\.venv\Scripts\python.exe -m crawler.treehole collect "校园网" --limit 3 --max-comments 10
# 4. 清洗、LLM全文及逐块初筛，争取5条chunk，保存结果
.\.venv\Scripts\python.exe -m scripts.treehole_demo --review --target-chunks 5 --keyword "校园网" --limit 3 --max-posts 30 --max-pages 10 --output "$HOME\desktop\treehole-demo\demo-01"
# 5. 读取已有chunk，调用工具生成embedding，不入库
.\.venv\Scripts\python.exe -m scripts.treehole_embed --chunks "$HOME\desktop\treehole-demo\demo-01\chunks.jsonl" --output "$HOME\desktop\treehole-demo\demo-01\embeddings.jsonl"
# 6. 离线全量检查，不调用收费API
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check .
```

输出目录必须在仓库外且尚不存在；重复运行请同时更换两条命令中的demo-01。
最多扫描30个唯一帖子、每词10页；不足5条仍保存已有结果，target_reached=false、退出码2。
kept是全文与切片通过次数合计，最终数量看documents/chunks。embedding输出文件必须不存在，成功显示向量数量与1024维。
审核、向量生成会发送文本到相应服务并可能计费；终端滚屏也可能留存采集内容。

## 已完成

登录验证 → 关键词搜索、正文评论采集 → 基础清洗脱敏 → LLM自动初筛 → document/chunk → 调用现有工具生成embedding。

切片通过现有RAG入库前置校验；已核对样本包含1个document、1条chunk、1条1024维向量，ID对应一致。
模型初筛没有人工关卡，不代表事实核验或隐私保证；社区日期和政策须核对官方来源。

## 给RAG的交接

交付documents.jsonl、chunks.jsonl、embeddings.jsonl、reviews.jsonl、report.json。
真实资料受限传递，不提交Git；原始文件和抓取记录由数据负责人保留，raw_path是本机路径。
采集报告embedding=not_run是当时状态，后来单独生成向量不会改写旧报告。

- 用doc_id/chunk_id关联；仅chunks文件中的切片通过逐块审核。
- 保留source_type=community、access_required=true、restricted=true及时间、删除状态。
- 现有ingest会重新向量化，不直接读取已有embedding文件；复用向量需RAG增加导入适配。
- 公共search会过滤受限资料，需RAG/后端实现当前用户授权检索，不能清空权限标记。

尚未完成真实数据库入库、受限召回和主项目Agent接入，后续由RAG、后端和Agent同学联调。

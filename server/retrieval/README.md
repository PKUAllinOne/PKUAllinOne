# RAG 第一阶段交接

范围：`server/retrieval/`、RAG 使用的 `core/embeddings/` / `core/db/`、RAG 测试及依赖声明。
不修改 `contracts/`、数据域 pipeline、Agent、HTTP API、前端或部署文件。
当前阶段（第三次课堂展示前）：混合检索（语义+关键词）、重排（BGE-reranker）、
`query_table`（course/material）与一键评测脚本 `uv run python -m eval.run`。

## 给 Agent

```python
from server.retrieval.search import search
from server.retrieval.types import RetrievalError

hits = search("补退选怎么操作？", top_k=3, filters={"domain": "jiaowu-web"})
```

- 保留契约③签名。默认 `source_type=official`；三个域使用同一个工具及 embedding。
- 社区资料显式使用 `filters={"domain": "treehole", "source_type": "community"}`。
  这是针对契约③“统一工具”和“默认不混入社区资料”的实现约定，联调时请与 Agent 同步。
- 过滤支持 `domain`、`department`、`category`、`source_type`、`published_after`、`published_before`。
  时间须带时区，边界包含端点；未知发布时间不满足时间范围，不能拿抓取时间代替。
- `top_k` 为 1–50 的整数。未知字段、非法值、倒置时间范围明确报错。
- 每条结果有原文、chunk/doc ID、标题、真实 URL、章节路径、score、domain/department/category、
  source_type、published_at、fetched_at、access_required。score 仅用于本次排序。
- 合法空结果为 `[]`。`RetrievalError` 有 `code/message/retryable`，故障不会被当成无资料。
- 无鉴权上下文，因此本期只返回无需额外授权的共享内容；`extra.access_required`、
  `extra.restricted`、`extra.deleted` 为 true 的资料被排除，个人资料不进入共享库。
  社区资料未提供 `extra.access_required` 时保守视为受限，公开授权样例须显式填 false。
- `MOCK_SEARCH` 已移除（放映模式随代码退役）；测试打桩 `search`/`connect`，见 `tests/`。
- 真实向量查询可能返回低相关块；本期没有未经评测的统一拒答阈值。
  Agent 仍需检查证据是否足以作答。
- Agent 后续负责将这些字段转换为契约④的 Source，并统一正文引用和 `citation_id`。

## 给数据域

```python
from server.retrieval.ingest import ingest

report = ingest(documents, chunks)  # 已按域切片，原样接收
report = ingest(documents)          # 使用默认切片基线
print(report.to_dict())
```

- 接收契约②的 Python 字典列表，先做全批 schema、JSON、非空、重复 ID、文档外键和顺序校验。
  无效输入抛 `RetrievalError(code="invalid_input")`，不连接模型/数据库，不做部分写入。
- 新数据显式给出 `source_type`；只兼容 `jiaowu-web` 且来源 host 为 `dean.pku.edu.cn`
  的旧 Demo 自动补 official。发布时间未知就保留 null。
- 每份文档至少有一个 chunk；传空 chunks 不表示删除文档。不会根据本批缺席推断整篇删除。
  限制/删除状态通过 document.extra 标记，重入库后立即不再被检索。
- 默认切片为标题/段落优先，400 字目标、50 字重叠；表格及含代码块的段落允许超过目标长度，
  保留上下文。长文本使用句末/字数边界，ID 对相同内容及配置确定生成。
  `chunk_document` 是入库基线；pipeline 继续自己切片或把全文交给 ingest，不反向 import server。
- 模型成功生成该文档的全部向量后，事务内完整更新 document，并替换其全部 chunks；
  写入失败回滚该文档，其他文档可以继续。chunk_id 不能转移给其他文档。
- 第一阶段重跑会重新向量化，并幂等替换，不做增量缓存；`skipped` 固定为 0。
- 报告 `document_count/input_chunk_count` 为输入数量，`succeeded/skipped/failed` 以文档为单位，
  `chunk_count` 为成功写入块数；另有按 doc_id 的失败原因、切片配置、模型和 UTC 入库时间。
  初始化失败直接抛系统错误；逐文档模型/写入失败进入报告。CLI 有失败时退出码为 1。

命令行入口保留 `python -m server.retrieval.ingest`，可加 `--data-dir <目录>`。
有分域文件时只读取 `data/clean/<domain>/{documents,chunks}.jsonl`，否则兼容根目录 Demo。
目录名必须等于 domain，两个文件必须齐全，避免把同一份新旧样例重复导入。

## 配置及本地模型

以下变量放在仓库根 `.env` 或进程环境，均不写入代码。复用已有 `SILICONFLOW_API_KEY` 和
`DATABASE_URL`；无需修改 `deploy/`。

| 变量 | 默认值 | 用途 |
| --- | --- | --- |
| `EMBEDDING_API_BASE_URL` | `https://api.siliconflow.cn/v1` | 硅基流动地址 |
| `EMBEDDING_API_MODEL` | `BAAI/bge-m3` | 只接受它或 `Pro/BAAI/bge-m3` |
| `EMBEDDING_API_TIMEOUT` | `10` | 每次请求超时秒数，禁用 SDK 自动重试 |
| `EMBEDDING_API_BATCH_SIZE` | `32` | API 每批文本数 |
| `BGE_M3_LOCAL_PATH` | `BAAI/bge-m3` | 使用已缓存模型；也可指向已有模型目录 |
| `BGE_M3_LOCAL_DEVICE` | `auto` | 有 CUDA 则 GPU，否则 CPU；可明确指定 |
| `BGE_M3_LOCAL_BATCH_SIZE` | `4` | 本地推理批量 |
| `RAG_DB_CONNECT_TIMEOUT` | `5` | 数据库连接超时秒数 |
| `RAG_DB_STATEMENT_TIMEOUT_MS` | `10000` | 单条数据库语句超时毫秒 |

API 优先；未配 key、超时、服务错误、非法向量响应均触发本地回退。任一 API 批次失败时，
丢弃本次部分结果并整次转用本地，保持输入顺序。两端都是无 query 指令的 BGE-M3 dense，
1024 维，并统一单位化；本地只读缓存，绝不自动下载，不静默截断超过 8192 token 的文本。
本地模型延迟加载并复用；只有实际回退时才导入 torch / sentence-transformers。
两端具体权重/服务实现的数值差异须在有真实 key 时再测，模型升级后应全量重新入库。

依赖变更理由：新增可选 `local-embedding`，供本地回退使用 SentenceTransformer；
原有 openai 客户端只能调用远程服务。transformers 限定在已验证的 4.x API 系列。
默认安装和 CI 不启用这个 extra，因此不为纯 API/fixtures 模式引入 PyTorch。
当前电脑直接复用用户给定的 MidoriEnv、CUDA PyTorch 和缓存模型，不创建环境，不执行 uv sync。

PowerShell 从仓库根执行：

```powershell
& 'C:\Users\Haruka\Desktop\Midori\MidoriEnv\Scripts\python.exe' -m server.retrieval.ingest
& 'C:\Users\Haruka\Desktop\Midori\MidoriEnv\Scripts\python.exe' -m pytest -q
```

## 共享 core 变更通知（合入时同步全组）

- `core/embeddings.embed_texts` 保留签名，增加远程优先、本地回退、输入/向量校验。
- `core/db.init_schema` 幂等增加 document.source_type / published_at / content_hash、chunk.extra；
  旧教务 Demo 补来源类型。没有删除表、列或修改 contracts。数据库连接增加超时。
- 当前 Windows 环境实测 psycopg-binary 先加载会导致稍后 PyArrow 导入原生崩溃；
  数据库适配层仅在 Windows 且已有 PyArrow 时先加载它，避免冲突，不新增 PyArrow 依赖。
- 已有数据库需要先重新执行入库入口来完成迁移；旧 chunk 来源元数据由重新入库补齐。
- fixtures 只补元数据，保留原文、分数、录制时间和拒答说明；没有伪称重新录制。
- Agent/API 的引用编号问题仍归对应负责人，本次没有跨边界修改。

测试只使用 mock/临时文件，不依赖外部服务；真实 GPU/pgvector 验证单独执行。

## 混合召回、重排及评测（本次新增）

`search(query, top_k=3, filters=None)` 签名和 SearchHit 字段保持不变。
默认两路召回：BGE-M3 dense + 中文二/三元词组和英文/数字关键词；关键词在 PostgreSQL 中匹配
标题、章节和正文（权重 3/2/1），两路均在 LIMIT 前应用相同的来源、权限、时间和域过滤。
按 chunk_id 去重，使用等权 RRF 合并，取候选池送 BGE-reranker，再返回 Top-k。
关键词实现面向当前课程项目规模，不需要中文分词依赖、搜索服务或数据库扩展迁移；
语料明显增大后可在接口内部替换为有索引的检索实现。

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `RAG_RETRIEVAL_MODE` | `hybrid` | `hybrid` 或 `dense`，方便保存向量基线 |
| `RAG_CANDIDATE_K` | `30` | 每路和送重排候选上限，实际至少 top_k，范围 1–200 |
| `RAG_RRF_K` | `60` | RRF 平滑常数，范围 1–1000 |
| `RAG_RERANK_MODE` | `auto` | `auto` 有 key 用 API、无 key 用本地；另可显式 `local` / `api` / `none` |
| `RAG_RERANK_MODEL` | `BAAI/bge-reranker-v2-m3` | API 重排模型 |
| `RAG_RERANK_BASE_URL` | `https://api.siliconflow.cn/v1` | API 根地址，自动追加 `/rerank` |
| `RAG_RERANK_TIMEOUT` | `20` | API 请求超时秒数，范围 (0,120] |
| `BGE_RERANKER_LOCAL_PATH` | `BAAI/bge-reranker-v2-m3` | 已缓存模型 ID 或本地目录，绝不自动下载 |
| `BGE_RERANKER_LOCAL_DEVICE` | `auto` | 有 CUDA 用 CUDA，否则 CPU |
| `BGE_RERANKER_LOCAL_BATCH_SIZE` | `4` | 本地推理批量，范围 1–64 |
| `BGE_RERANKER_MAX_LENGTH` | `1024` | query+片段输入的 token 截断上限，范围 32–8192 |

本地部署为用户授权的开发机方案，复用已有 `local-embedding` 可选依赖中的 CrossEncoder 和 CUDA
PyTorch，不引入新依赖。缓存路径先解析为本地快照，避免模型库的 processor 探测意外联网。
本地与 API 均使用“正文 + 标题 + 章节”作为重排文本；本地 sigmoid 分数只用于本次排序，
不作为拒答阈值。超长片段可能被截断，调长窗口需评估显存和延迟。
API 故障或本地模型不可用仍抛 RetrievalError，不静默降级成无重排结果；`none` 仅用于显式基线。
模型按进程延迟加载和复用，本地推理串行保护 GPU；多个服务进程会各加载一份，部署时须留意显存。

评测入口：`python -m eval.run --targets eval/targets.demo.jsonl`，详细标注说明、参数和对照命令见
[`eval/README.md`](../../eval/README.md)。`search_with_trace` 仅为评测暴露中间排名，Agent 继续调用 search。
本次不改 contracts/core/deploy/Agent，结构化 query_table 不在本次交付范围。
跨领地的 eval 文档/标注/脚本需数据域负责人 review；API/重排后 score 语义请 Agent 岗一起确认。

## 本次验证记录

- 65 项 pytest 测试通过，包含已有 8 项契约测试；RAG 相关文件的 Ruff 检查通过。
  全仓默认 Ruff 规则还有原有 `core/llm/client.py:41` E741，属于 Agent 领地，本次未改。
- 已有 BGE-M3 缓存在 RTX 4070 Laptop 上通过真实推理，输出 1024 维单位向量。
- 临时 pgvector schema 中，从旧表结构执行加法迁移两次，通过重复入库验证（10 文档/37 块）。
- 真库验证：缩短文档后无旧块残留、元数据完整更新、向量写入故障后事务回滚、
  chunk 归属冲突拒绝、发布时间/来源/权限过滤在 top_k 前生效。
- 没有配置硅基流动真实 key，因此远程成功、乱序响应、部分失败及整批回退使用 mock 验证；
  本地回退和数据库均已真实验证。没有调用 DeepSeek，也不把 fixtures 当作检索分数。

## 按域下线文档

从 `server.retrieval.ingest` 导入 `retire_documents`，在该域全量数据校验、入库均成功后，
调用 `retire_documents(domain="jiaowu-web", keep_doc_ids=all_live_ids)`。
必须传入整个域要保留的 ID 集合。**空集合会下线整个域**，增量、局部快照或抓取失败时禁止调用。
共享环境人工操作须明确确认后传入 `force=True`。

下线在单独的事务中完成，保留文档及来源，记录 `extra.retired_at`，删除对应切片。
返回的 `IngestReport.retired_doc_ids` 列出本次处理的 ID，已下线且无切片的文档不重复计数。
数据库操作失败时整批回滚并抛出 `RetrievalError`。下线事务不包含此前的 `ingest` 操作。

## 分类浏览与检索的可见性

列表、详情和 facets 可从 `server.retrieval.visibility` 导入 `DOCUMENT_VISIBILITY_SQL`。
查询中使用 `FROM documents AS d`，把该常量放入 WHERE，在分页或聚合前过滤。
常量只依赖文档列。来源范围（检索默认 official）、域及其他业务条件仍由调用方参数化传入。

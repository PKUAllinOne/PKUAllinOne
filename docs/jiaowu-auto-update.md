# 教务自动更新交接（2026-12-10）

本轮完成公开教务资料的本地自动更新工具及服务器定时配置示例。基于 main 的第四阶段契约和已合并的 Plib PR #88，复用教务原有采集/清洗函数，没有修改 RAG、Agent、API、前端、数据库或契约。

**交付的是程序、配置、测试与一次真实检查证据；服务器任务尚未安装，数据库尚未自动更新。** 用户已选择先本地验证、由后端在确认服务器后启用。没有登录共享服务器，也没有消费 embedding/LLM 额度。

## 与之前的区别

- 旧 `crawler.jiaowu.sync` 只续跑一个批次，已成功 URL 不再访问。
- 新 `crawler.jiaowu.schedule` 周期执行 `refresh.run`。目录默认24小时、正文168小时、附件720小时复查，首次发现的新 URL 当轮排队。每次最多200次请求，至少相隔1秒；本次预算用完保留队列，下次接着跑。
- 未变原件保留原路径，不留下重复原件；未变正文复用旧文档和切片，不重新清洗拆分。`checked_at` 表示检查时间，`last_changed_at` 表示原始字节最近变动；document 的 `updated_at` 只在清洗正文变化时更新，不冒充 `published_at`。
- 新内容全部生成、校验成功后才原子切换 `current.json`，读者始终读取一个完整版本。网络、访问限制、损坏附件或解析异常会保留旧版本。429/403等错误停止当批，下次至少等待配置的失败冷却时间；不会绕过访问限制。
- 原件意外丢失或损坏后，只有重新下载的哈希匹配旧 manifest，才可复用旧正文修复引用；否则仍报错。发布指针已成功但进度文件未更新时中断，也可安全恢复。
- 404/410追加失败记录，保留旧正文为 `extra.index_status=pending_verification`；连续两次独立复查才列下线候选。候选不是删除决定，报告始终 `retirement_safe=false`，不调用删除或下线操作。目录暂未出现某链接也不等于下架。

## 本地运行

仓库根目录执行：

```powershell
uv sync --frozen --extra jiaowu
# 先复制模板到仓库外，再编辑配置；不含密码或API key。
Copy-Item crawler/jiaowu/auto-update.env.example ../教务资料库/jiaowu-update.env
# 将配置里的 JIAOWU_SYNC_ENABLED 改为 true，JIAOWU_AUTO_INGEST 保持 false。
uv run --frozen --extra jiaowu python -m crawler.jiaowu.schedule --env-file ../教务资料库/jiaowu-update.env --once
```

不加 `--once` 是本地持续运行：首次立即执行；未完成的批次等5分钟继续，完成后等24小时，Ctrl+C停止。必须保持机器开机。配置读取不覆盖已有进程环境变量；如全局 `CRAWL_SCHEDULE_ENABLED=false`，它会否决本域开关。显式设置全局开关时，启用须同时为 true。

默认工作目录在仓库外相邻的 `教务资料库/auto-update`，可用 `JIAOWU_STATE_DIR` 改为绝对路径。首次从 Git 的2026-11-18原件和清洗包初始化并验证1,290份文档；后续只使用本工作目录状态，不重复重建基线。已有批次中明确排除或未解析的资源继续记录，不假装已解决；新文件解析失败会阻止发布，需要处理该资源或解析器后重试。失败原因为 `UpdateError` 时，可在 `latest-report.json.failure` 定位 URL，再对照原件排查。

单文件默认20 MB，每次最多200 MB；不是整个历史目录的大小上限。长期开启前，后端应安排磁盘容量与历史快照保留策略；工具不自动删除历史版本。定时增量周期不会保证源站修改后立即可见，正文和附件最迟在各自下一次复查时才发现。

## 产物和读取方式

工作目录内：

| 文件 | 用途 |
| --- | --- |
| `state.json` | URL状态、到期时间和未完成队列 |
| `crawl_log.jsonl` | 追加式逐URL检查历史，含四个新时间/批次字段 |
| `scheduled-runs.jsonl` | 每批运行状态、数量、失败阶段 |
| `latest-report.json` | 最近一次批次的详细结果或失败原因 |
| `runs/<run_id>/raw/` | 本轮新增/变化原件，旧版保留 |
| `runs/<run_id>/clean/` | 完整documents/chunks、逐资源报告、manifest及delta |
| `current.json` | 最近一个校验并发布成功的完整文件快照 |

读取 `current.json.data_dir` 后，再从该固定目录读取两个JSONL，不要猜最新的runs目录。`delta.json` 分别给 added/changed/unchanged；`metadata_changed` 单列正文未变但检查时间、待核验标记等变动的文档，不能只同步前两类而遗漏元数据。`paused` 是预算内正常续跑；`failed` 是本轮失败且旧版未切换；`validated` 只是准备完成，只有 current 指针成功切换后才记 `complete`。`noop` 表示没有资源到期。

## 给后端的定时配置

示例在 `crawler/jiaowu/jiaowu-update.cron.example`，每5分钟调用一次 `--once`。实际联网仍受24/168/720小时到期周期控制，批次锁和进程锁拒绝并发。

后端需确认 checkout/uv 路径、任务用户、可写数据及日志目录，将配置放仓库外（如 `/etc/pkuallinone/jiaowu.env`），再由组长决定启用。日志失败应接后端告警。这里只提供示例，没有安装 cron 或 Windows 计划任务。

仓库可确认有 Docker 部署说明和UI源码；未找到可核实的公网URL或当前服务器部署记录。CI只有测试与规范检查，并不负责部署。请部署负责人提供当前访问地址、部署提交和配置路径，不能把“合入main”当作“已经上线”。

## 数据库与下线接入缺口

本轮采取和 Plib #88一致的文件交付边界。`JIAOWU_AUTO_INGEST=true` 会在抓取前明确报错，不能悄悄改为部分成功入库。

1. `server/retrieval/ingest.py` 当前是整批输入预校验、逐文档事务；中途运行失败不会回滚前面成功的文档，且会重新向量化每份传入文档。尚不满足定时任务的整批失败回滚要求，也不支持只更新 metadata 而跳过 embedding。
2. 契约③的 `retire_documents(domain, keep_doc_ids)` 尚无实现。这里的快照继承 Git 包的限定范围，明确不授权拿它作全域 keep 集合，以免下掉其他本地/共享库资料。
3. 新契约文档提到更新时刻，但当前 documents 数据库字段/入库列尚未接 `updated_at`；本地输出不能等同于分类浏览已能按更新排序。

请 RAG 与后端完成上述接口和域范围校验后，再串行接入“完整快照校验→事务入库→按域下线”；共享环境是否开启仍由组长决定。当前源站撤下内容不会自动从线上库移除，这是明确未完成的跨岗接入事项。

## 本次验证证据

- 教务新增55项离线测试通过，Ruff通过；Windows以UTF-8全量回归为663通过、1失败。唯一失败是已有 `eval/run.py` 使用Windows反斜杠指纹路径，而 `test_eval_coverage.py` 期待 `eval/run.py` 正斜杠键；这两个文件与main一致，本PR未改。另默认GBK下旧测试读中文文件也会失败，因此Windows复跑需 `python -X utf8 -m pytest`；Linux CI结果单独看PR。
- `tests/test_jiaowu_refresh.py`：新链接、到期、分批续跑、未变不重切及不留重复原件、同URL变化替换片段、网络/解析/发布失败保旧、冷却、404候选、锁、崩溃恢复。
- `tests/test_jiaowu_updates.py`：完整快照schema/哈希、旧片段复用、元数据变化、排除项保留、坏原件修复前置条件、下线候选不自动删除。
- `tests/test_jiaowu_schedule.py`：默认禁用、全局开关、配置优先级与非法参数、分批等待、错误退出、日志和自动入库拒绝。
- 真实网络记录：`eval/jiaowu-auto-update-live.json`。两批各8次请求，确认同run续跑；发现相对11月18日基线新增的5个链接，其中4篇通知、1个分类目录。两个批次都按预算暂停，**不是完成全站更新**。
- 另抓取新通知777，生成1份文档/3个片段；再次处理相同内容时 `reused=1, extracted=0`。原件和相对路径checkpoint在 `data/raw/jiaowu-web/dean.pku.edu.cn/2026-12-10-update-demo/`，可用原 `pipeline.jiaowu.corpus` 离线复现。

本轮不修改正式题库，不重跑模型答案；没有新的RAG准确率结论。测试结果和CI见本PR。

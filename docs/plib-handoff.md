# bingo：Plib 课程资料目录交付与复用

交付日期：2026-11-17。分支：`feat/plib-materials`。
这是课程资源目录与介绍的数据交付，不是试卷/讲义正文库，也不是正式开课课表。

## 当前结论与规模

| 检查项 | 本批结果 |
| --- | --- |
| 资料 / document | 各1929条 |
| chunk | 1931条：1927份短记录各1块，2份较长记录各2块 |
| 课程资源分组 | 551组，不等于全校完整课程目录 |
| 缺课程号 | 142条，`course_id=null`；这142条都有课程名称，仍可按名称找资料，但无法可靠地按课程号关联 |
| 缺介绍 | 631条，原始记录`description=""`、MaterialRecord中`extra.description=""`；chunk不添加空的介绍段落，需要抽查区分原站缺失与解析遗漏 |
| schema、ID、来源、原始快照、切片全文重建 | 已通过离线交付校验 |
| 目录覆盖对账 | 未完成：第二轮1928条，第三轮1929条，差异为`plib:1315` |
| RAG召回/重排、Agent最终回答效果 | 尚未评测，不能用格式校验代替效果验收 |

**课程号与课程分组是什么关系？** 课程号是识别一门课程的编号，不是资料ID，
也不是某学期的教学班号。例如本批记录中`00132321`对应“高等代数（I）”。
551个课程分组是把同一课程的资料ID汇总到一起，优先按`course_id`归组，
没有课程号时尝试使用原站课程入口`source_course_url`归组；两者都没有则保留资料记录，
暂不纳入课程分组。不会只凭同名或相似课名合并，也不代表已经覆盖全校所有课程。
缺号的142条仍有`course_name`，后续资料查询可按名称搜索，但需注意同名课程歧义。
本批551组中，484组有课程号，67组仅按原站课程入口归组；
缺课程号的142份资料也已按原站入口归入这67组，因此1929份资料均有课程分组。

**为什么文档与切片数量不同？如何关联和一起检索？**
这里的document是每份资料元数据整理出的知识库记录，不是下载的PDF/Word。
1929份资料对应1929个document；正文按每块600字符拆分，
“生物分子与生物分析技术 期末题回忆”（资料1578，610字符）和
“2025春ljl计组期末梳理”（资料631，1001字符）各拆成2块，因此共有1931个chunk。
同一资料的切片共享`doc_id`和`extra.material_id`，每块有独立`chunk_id`，
`order_in_doc`记录先后顺序；每块文字都重复保留课程名和资料标题，便于独立检索。

**能关联不等于一定同时被召回。** 检索通常按chunk分别评分，可能只命中其中一块。
如果回答需要完整介绍，RAG端应在命中后按`doc_id`获取其余切片，
按`order_in_doc`排序并去除重复的课程/标题前缀；也可直接读取同`doc_id`的document.content。
这是交给RAG同学实现的补全方式，当前采集/切片代码并不保证两块自动一起返回。
空介绍或缺课程号不会导致整个chunk为空，已有的标题、课程名等信息仍保留。

因此本次可交付**格式与关联校验通过的联调数据**，PR标为草稿。
不能声明全站完整采集完成。没有可靠的原站总数/快照机制，未来即使两轮一致，
也只表示本次扫描范围收敛，不保证某个时刻的绝对完整。
原始元数据与四份JSONL合计约5.65 MiB，不含文件、向量、数据库索引和历史批次。

## 提交哪些文件

- `data/raw/plib/2026-11-17/metadata.jsonl`：冻结的1929条白名单元数据快照；
- `data/clean/course/materials.jsonl`：符合MaterialRecord的资料目录；
- `data/clean/course/courses.jsonl`：课程号/原站课程入口到资料ID的聚合中间表；
- `data/clean/course/documents.jsonl`、`chunks.jsonl`：RAG输入；
- `data/clean/course/validation-report.json`：本批规模、校验与覆盖限制；
- `eval/questions.jsonl`中`crs-0001`至`crs-0010`：10道标准题；
- `crawler/plib/`、`pipeline/plib/`、`tests/test_plib*.py`：采集、加工与测试。

本机`.env`、Cookie、进程锁、临时文件、活跃同步检查点不作为PR交付物。
旧的`data/plib-drafts/`是本机预览副本，不是本次交付入口。
离线重建只需要上述已提交的冻结快照，不依赖本机检查点或登录。

## 采集范围与登录

用户已与站方确认仅采资料列表、介绍及出处链接，按出口IP至少20秒一次请求。
程序默认21秒、单并发；下载、预览、文件正文不采，HTML页面不落盘。
不实现账号密码登录、不处理验证码。Cookie只在本机`.env`，不提交、不发到聊天。
新设备重新登录可能使旧Cookie失效。

浏览器正常登录Plib，进入资料广场。F12 → Network → 刷新 → 页面Document请求 →
Headers → Request Headers → Cookie，复制完整值（不含`Cookie:`标签）到本机配置。
资料广场地址取地址栏。请勿分享Cookie或含Cookie的截图。

本机`.env`需具备`PLIB_BASE_URL`、`PLIB_LIST_URL`、`PLIB_COOKIE`，
`PLIB_INTERVAL_SECONDS`默认21且不得小于20。示例见`crawler/plib/README.md`；
本交付文档不提供或保存任何真实凭据。

## 首次采集与恢复

在仓库根目录执行，按项目要求安装Python 3.12+和uv后运行`uv sync`。
Windows优先显式调用项目环境，避免Conda环境混淆：

```powershell
# 小样本：只读取一页中的最多3份新资料，会写data/clean/course，请先保留交付副本
.\.venv\Scripts\python.exe -u -m crawler.plib --limit 3

# 全量同步：固定view=all、sort=newest，去除推荐会话及筛选条件
.\.venv\Scripts\python.exe -u -m crawler.plib --full

# 当前任务第三轮仍有差异，需要增加第四轮核对；不是从头采详情
.\.venv\Scripts\python.exe -u -m crawler.plib --full --max-rounds 4
```

`checked`表示详情已检查，`remaining=0`只表示详情队列清空。
`round/page`表示第几轮目录、第几页；`discovered`是整个任务累计资料ID数。
资料ID按字符串排序，所以最后出现999不代表只采了999份。

Ctrl+C中断后用同一命令恢复，不加`--new-run`，保留`data/raw/plib/sync-state.json`。
已完成详情跳过；未完成目录轮次从第一页回扫，避免分页变动漏项。
403/429、验证码、超时、空页面、重复分页、达到预算或未收敛都会停止，不能一律归因于登录。
查看`sync-report.json`及检查点的`errors`类型；程序不保存网络异常原文或认证信息。
达到页数/轮数上限时提高相应参数，不能盲目重试。终端暂停提示目前比较笼统。

默认预算：每轮1000页、每次进程10000次请求/86400秒、每个任务最多3轮。
可通过`--max-pages`、`--max-requests`、`--max-seconds`、`--max-rounds`调整。
如果列表扫描被预算打断，恢复会回扫，因此请求预算应足以覆盖一轮列表。
同出口IP不要同时运行其他采集任务；本机锁不能协调其他电脑的流量。

## 运行产物与发布

`data/raw/plib/sync-state.json`保存任务与资料，`sync-report.json`记录覆盖统计。
连续两轮完整列表ID一致、待处理详情清空、schema校验通过后才生成完整版本：

`data/plib-batches/<run_id>/course/`及同批`metadata.jsonl`。

最后原子切换`data/raw/plib/current.json`，指针中的`data_dir`是供入库的父目录，
内部`course/`与document.domain一致。失败时上一完整批次保留，不发布半成品。
全量任务不覆盖本次提交的`data/clean/course/`，以免把冻结交付变成实时文件。

本次仍没有完整批次指针，不能执行依赖它的导入命令。
旧资料未再出现时仅标记`pending_verification`，不自动认定下架或删除。
本次交付统一标记`coverage_unverified`；后续需人工抽查与覆盖对账。

## 隔一段时间怎样复用

1. **仅复用现有数据**：clone后离线校验或重建，无需访问Plib、无需Cookie。
2. **未完成任务继续**：保留本机检查点，更新Cookie后执行原命令，适当提高轮数预算。
3. **完整任务完成后再更新**：再次执行`--full`会自动创建新任务，刷新已有资料并发现新资料。
4. **主动重开未完成任务**：使用`--full --new-run`，保留已有记录但重置扫描/详情检查进度。
5. **减少重复详情请求**：可加`--recheck-hours 24`，近期检查过的暂时跳过；默认0，
   每个新任务刷新全部已发现资料。跳过策略会延迟发现资料编辑。

新旧资料通过稳定material_id关联，比较标题、介绍、课程关系、原站展示时间等哈希。
已修改的重建document/chunk；未修改的保持稳定ID。检查时间与原站更新时间分开保存。
旧切片数量减少时必须替换该document的全部切片，现有RAG ingest具备此替换语义。
历史批次不自动删除，定期按团队约定整理，保留至少上一完整版本及其报告。

## 本地检测与离线重建

以下两条不联网、不需要Cookie，不调用模型或数据库：

```powershell
.\.venv\Scripts\python.exe -m pipeline.plib.build --input data/raw/plib/2026-11-17/metadata.jsonl --output data/clean/course
.\.venv\Scripts\python.exe -m pipeline.plib.validate --data-dir data/clean/course
```

校验覆盖material/document/chunk schema、ID唯一性、资料与文档一对一、
chunk外键、顺序连续、每块保留课程和标题、来源详情URL、原始快照可追溯，
并检查拼接切片去掉重复标题后是否完整重建document文本，避免丢字或重复正文。
校验成功不代表原站所有字段都被采到，也不代表缺失介绍一定是原站为空。

```powershell
# 与CI一致的全仓库检查
uv run ruff check .
uv run pytest

# Windows项目解释器下运行Plib专项检查（不依赖真实服务）
.\.venv\Scripts\python.exe -m pytest tests/test_plib.py tests/test_plib_client.py tests/test_plib_data.py tests/test_plib_workflow.py tests/test_plib_sync.py tests/test_plib_validate.py tests/test_contracts.py tests/test_rag_ingest.py -q --basetemp=.pytest-tmp-plib-local
```

测试通过同签名替身、模拟时钟和临时目录检查限速、异常停止、分页重复/循环、
预算、中断恢复、资料变化、新增、缺失、锁、发布失败、schema及切片完整性。
具体结果以本PR验证记录和CI为准，不能把代码测试数量当RAG准确率。

人工验收：从有介绍、无介绍、缺课程号、多切片、同名不同课程中分层抽样，
对照原站标题/介绍/课程/类型/学期，确认没有导航、评论、预览正文混入。
重点复核142条缺号、631条缺介绍和资料1315的目录可见性。
原站访问同样需要遵守20秒/IP约束；不要通过高频人工刷新和脚本并发核对。

## 给RAG、精确查询与Agent同学

- RAG：交documents+chunks，不交向量；统一生成embedding。`domain=course`、
  `source_type=community`。短介绍整份成块，长介绍按600字符拆，稳定ID、doc_id关联。
- 资料精确查询：导入materials，按课程号/名称、院系、类型、学期查询，
  按material_id幂等更新，详情链接由用户自行打开并登录原站。
- 课程精确查询：courses只是资源聚合，不满足要求单一学期的CourseRecord。
  学分、授课教师、课表需教务可信数据补齐；标题中出现老师不等于当前授课事实。
- Agent：仅能回答目录与介绍支持的问题，不能回答未采集的试卷题目或标准答案。
  10道评测题及预期见`eval/plib-sample-review.md`；尚未跑端到端效果基线。

**现有检索接入限制**：当前`search`默认official，并过滤`extra.access_required=true`。
本批保留该标记，表示原站打开需登录。只换成community过滤仍不会命中这些记录。
RAG/Agent需评审“元数据可见性”与“来源链接需登录”的区分和工具接入；
不能通过清除权限标记来假装已接通。此PR不修改检索、Agent或契约。

完整批次准备好、确认本机dev库和模型key后，可手动导入（会调用收费embedding并写库）：

```powershell
$plibCurrent = Get-Content data/raw/plib/current.json | ConvertFrom-Json
.\.venv\Scripts\python.exe -m server.retrieval.ingest --data-dir $plibCurrent.data_dir
```

共享环境破坏性写库仍须显式确认，本PR不执行入库、不部署、不合并main。
跨领地请由课程/相邻数据域负责人、RAG与Agent同学review交接；不擅自改contracts。

## 本次提交前验证记录

- Plib专项、契约与RAG入库相关测试：110项通过；
- 全仓库ruff检查通过；
- 1929份document、1931个chunk的全量离线完整性校验通过；
- 已暂存文件与本机实际密钥/Cookie比对未发现泄露；未暂存.env或运行检查点；
- 全仓库pytest在API的test_health_ok处长时间无进展，已停止，未宣称全套通过；
- 仍需Linux CI确认全套测试，人工来源抽查、RAG/Agent联调及目录覆盖收敛。

同步最新main后，扩展Plib、契约、RAG入库/检索/混合召回/评测回归至156项，全部通过。
回归期间修复Windows临时文件占用导致的原子替换失败：仅有限重试本地文件操作，
持续失败仍保留旧检查点，不改变网络异常不重试的策略。

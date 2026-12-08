# Plib 资料目录同步

当前课程表只有 5 个未命名课程号。本入口先发现一页资料中的有资料课程，
不声称覆盖全站。已核对登录后的页面结构：列表链接剥离追踪参数，
介绍来自详情页的介绍容器，而不是全站通用的 meta description。

## 本地登录入口

自己在浏览器打开 Plib 并登录、完成必要验证。不要把密码或 Cookie 发到聊天。
在浏览器开发者工具 Network 中选择同站页面请求，复制请求头 Cookie 到
仓库根目录已忽略的 `.env`，只在本机编辑：

```dotenv
PLIB_BASE_URL=https://e.pkuhub.cn
PLIB_LIST_URL=浏览器中资料广场的实际URL
PLIB_COOKIE=在本机填写当前会话Cookie
PLIB_INTERVAL_SECONDS=21
```

这里只复用你已登录的本地会话；不提交账号密码登录实现，不保存 Cookie 到数据中。
会话失效时重新在浏览器操作。不要另起登录会话挤掉现有浏览器。
Cookie 具有账号访问能力，不可分享、截图或提交。`.env` 已由仓库忽略。

```powershell
.\.venv\Scripts\python.exe -m crawler.plib --limit 3
```

同出口 IP 只运行一个任务，运行期间避免其他脚本请求 Plib。
请求间隔至少 20 秒；重定向/403/429/验证页面停止，不绕过验证。
不访问下载或预览，不保存原始页面（可能含预览正文及会话字段）。
只保存白名单元数据快照，重复启动跳过已完成资料。

产出 `data/raw/plib/metadata.jsonl` 及 `data/clean/course/` 下
materials/documents/chunks/courses.jsonl。courses 是按来源课程入口聚合的中间列表，
不是已通过 CourseRecord 契约的课程表，未知课程号保留为空。
materials/document/chunk 会进行 schema 校验；不调用数据库或 embedding API。
现有其他域不要写入同一个 course 输出目录；运行前如有同名交付物先另行协调。

## 全量同步

```powershell
.\.venv\Scripts\python.exe -u -m crawler.plib --full
```

固定为 `view=all&sort=newest`，移除原URL中的推荐会话和筛选条件，跟随经过校验的
下一页标记。固定一轮采集加一轮检查；检查轮发现新ID就补采，记录新增/缺席差异，
不要求两轮ID一致，也不自动进入第三轮。详情处理完、产物校验通过即可发布。
检测重复页面、循环/跳页、排序改变、空列表或结构变化时停止。
不把一轮采集加一轮检查视为原站某个时刻的绝对快照，也不宣称覆盖站内未公开或无权限的资料。
原站没有已验证的可靠资料总数字段，报告 `source_total=null`，不伪造对账总数。

每个新任务默认重新读取所有已发现资料详情，比较标题、介绍、课程关联等字段的哈希。
不变化的记录保持原更新时间；`checked_at`单独表示检查时间，
`source_updated_at`原样保留原站展示的时间，不用抓取时间冒充。
可用 `--recheck-hours 24` 跳过近期详情（会延迟发现近期编辑，默认不跳过）。

### 中断和恢复

Ctrl+C、登录失效、403/429或网络故障后，重新运行同一条 `--full` 命令。
完成的详情不重复抓，待处理队列继续；未完成的列表轮次从第一页重新扫描，
避免分页移动漏项。可以刷新本地Cookie后恢复；不自动登录或绕验证码。
`--new-run`会保留已采记录，但放弃未完成扫描进度，重新开启覆盖任务。
已有完整任务之后再次运行，会自动开始新同步。

运行预算：`--max-pages 1000 --max-requests 10000 --max-seconds 86400 --max-rounds 2`。
页数按单轮，请求数/时长按本次进程。预算耗尽不发布半成品。
`--max-rounds`仅为旧命令保留，需>=2，即使设置更大也不增加检查轮次。
达到页数上限后可提高对应参数恢复。
恢复列表扫描会回到第一页，所以请求预算要足以至少走完一轮目录。
时长在请求之间检查；单次网络请求及限速等待可能略超预算。

### 产物及RAG接入

- `data/raw/plib/sync-state.json`：原子保存的元数据和任务进度，不含凭据；
- `data/raw/plib/sync-report.json`：当前任务的覆盖/缺失字段/新增/变更/失败统计；
- `data/raw/plib/current.json`：最近一次完整批次指针；
- `data/plib-batches/<run_id>/metadata.jsonl`：该批次可复现的元数据快照；
- `data/plib-batches/<run_id>/course/`：materials/documents/chunks/courses及报告。

只有完整批次校验通过后才原子切换指针，旧批次保留，便于恢复。
`data/clean/course/`仍是旧小样本目录，不会被全量任务覆盖。
完整同步不会自动删除旧批次，长期运行后需按保留策略人工整理。

读取指针并导入（这会调用embedding并写入配置指定数据库，请先确认环境和key）：

```powershell
$plibCurrent = Get-Content data/raw/plib/current.json | ConvertFrom-Json
.\.venv\Scripts\python.exe -m server.retrieval.ingest --data-dir $plibCurrent.data_dir
```

共享环境写库仍按项目规则使用显式确认，本采集器不执行入库。
课程列表仍为聚合中间产物，不伪造学期、学分或教师以冒充CourseRecord。

未在最后对账轮次发现的旧资料保留，标记 `extra.index_status=pending_verification`，
报告中列出ID；它们不是确认下架。RAG需识别该状态，不把它当作已验证可用链接。
列表曾发现但对账时消失的资料另列 `seen_then_absent`。

所有Plib入口共用本机进程锁，进程退出后由操作系统释放。不能控制其他电脑、
浏览器或其他程序在同一出口IP上的请求；采集期间请避免并行访问。

## 离线验收

见 `eval/plib-code-checks.md`。测试只用合成HTML和临时目录，不读取真实Cookie。

旧策略下已完成第三轮目录、或第三轮中断但已有上一完整检查轮的任务，
重新运行--full会复用已完成扫描，不强迫再扫；待处理详情仍须完成。
报告completion_policy=one_collection_one_check，check_added/check_absent记录检查轮差异。
历史round编号可能保留为3，不代表会再追加第四轮。

## 本机定时更新

在仓库根目录的 PowerShell 运行 `uv run python -m crawler.plib.schedule`。
首次立即同步，每批最多读取 20 条到期或新增详情，暂停 5 分钟后自动续跑；整个版本发布后等待 24 小时再检查。保持电脑开机和终端运行；
Ctrl+C 停止。需要仅执行一小批时加 `--once`。
在根目录 .env 设置 PLIB_SYNC_INTERVAL_HOURS（默认 24）与 PLIB_RECHECK_HOURS
（默认 168）；原有 PLIB_INTERVAL_SECONDS 继续控制单次请求间隔。
新 ID 当轮读取详情，旧 ID 到期再复查；同一内容哈希复用上批切片。
目录缺席的资料保留为待核实。成功批次仍发布到本地 current.json 指向的目录。
每次结果追加到 data/raw/plib/scheduled-runs.jsonl。普通网络超时等待后最多连续重试 3 次，登录失效、限流等错误退出。请检查同步报告、
登录状态及网络，处理后重新启动。此命令只更新本机文件。

PLIB_BATCH_DETAILS、PLIB_BATCH_WAIT_MINUTES、PLIB_TIMEOUT_RETRIES 分别配置上述批量、等待时间和重试上限。目录分页仍整轮扫描。日志 paused 表示正常分批，complete 表示已发布；--once 只运行一小批，暂停时正常退出，超时时返回失败。

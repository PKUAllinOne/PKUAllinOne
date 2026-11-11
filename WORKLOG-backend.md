# 后端工作日志（潘宇辉）

## 规范

每条：`### 日期时间 · WPx · 角色` + 做了什么 / 文件 / 命令 / 遗留。

常驻 **CRITIC** 席：质疑、复现、优化建议；P0 须回 Writer 重走审测。

---

## 2026-11-10

### 环境与仓库
- SSH：`YuanfengPan` 认证成功；Git：`D:\Program Files\Git`；clone → `D:\pkuallinone`（`main` 后切 `feat/backend-phase1-api`）。

### 范围
- 契约④本期 = P0（匿名 chat SSE + health + 部署）；会话持久化后置。
- 误开工草稿冻结，须走写/审/测。

### WP0 · Writer(DOC)
- 新增 `docs/roles/后端服务-Phase1-Agent分工手册.md`（含 CRITIC 常驻席）
- 新增 `docs/roles/后端服务-联调指南.md`

### WP0 · Reviewer → REJECT
- 审查结论 REJECT（P1：graph.py 边界不一致、缺字段总表、缺 POST+SSE 前端说明、session 语义、source_type 澄清）

### WP0 · Writer(DOC) 返工
- 统一 P0-4 / 席位表：`graph.py` 仅 `citation_id` + `source_type`
- 联调指南：附录 A 字段总表；§8 fetch+SSE；Phase1 ephemeral session；source_type；Demo 链接；未启用 404；WP3 第二 QA 定义

### WP4 · Reviewer → PASS
- P0 无；P1：补根目录 `.dockerignore`；README 写明无 `.env` 启动命令

### WP4 · Writer 跟进 P1
- 新增 `.dockerignore`（排除 `.env` / `.git` / node_modules 等）
- `deploy/README.md` 补充无 `.env` 的 compose 命令

### WP0 · Reviewer 复审 → PASS
- P1 五项均已落地；无残留 P0/P1

### WP0 · Tester(QA) → PASS
- 附录 A 可在 15 分钟内对出字段表（minor：code 枚举见 §4.4/OpenAPI）

### WP0 收口
- 文档三角色完成；后续以联调指南 + OpenAPI 为对接权威

### WP1 · Writer → 完成
- 新增 `server/agent/stream.py`（`stream_reply`：status/token/sources/error，不发 done）
- `graph.format_node` 补 `citation_id` + `source_type: official`
- 导出：`server/agent/__init__.py`

### CRITIC · 第一轮挑刺（对照误开工 API/Deploy 草稿）
- **P0（当时）**：无 stream_reply / API 绑 LangGraph；校验 422 非 ApiError；无限流；async 内同步阻塞；断连难取消
- **P1**：session_id null、Source 防御、日志、error 映射、测试过浅等
- **注**：CRITIC 审读时 `stream.py` 尚未存在；WP1 Writer 完成后 **P0-1「无 stream_reply」已过时**，其余 P0 归 WP2/WP5
- 建议失败用例清单留给 WP3 QA

### CRITIC · 二轮 Delta（WP1 后）
- CLOSED：stream_reply；format_node citation_id/source_type；主路径走 stream_reply
- OPEN→WP2：graph 回退/import、422、限流、阻塞、断连
- **NEW-P0**：`sources` 为 `{items:...}` 而 `chat.py` 只认 list → SSE sources 恒空（须 WP2 先修）

### WP4 · Tester → PASS_WITH_ENV_BLOCKED
- `.dockerignore` / README 双路径命令：PASS
- 本机无 Docker CLI：`compose config` / `up api`+curl 未跑；YAML 解析 OK
- WP4 文档与配置收口；运行时冒烟待有 Docker 的环境补测

### WP1 · Reviewer → PASS
- 无 P0；P1：error 码粒度、`request_id` 未进日志、mock 挂载点叙事
- 准许进入 Tester

### WP2 · Writer → 完成
- 修 sources `{items}` 断裂；硬依赖 `stream_reply`（去 graph 回退）
- `session_id` null；校验 → 400 ApiError；token bucket 限流 429
- SSE：`asyncio.to_thread` 逐事件 + 断连检查
- 新增 `server/api/rate_limit.py`

### CRITIC · 三轮（WP2 后）
- CLOSED：sources items；仅 stream_reply；400 ApiError；429；to_thread；session_id null
- OPEN：断连不取消线程内上游；结构化 request_id 日志；Source 必填防御；extra=forbid；测试债
- NEW：全局限流非 per-IP；限流参数 ≠「20 并发用户」语义（WP5 压测）

### WP2 · Reviewer → PASS
- P0 全闭合；P1 留给 WP3（400/429/hello 用例、断连取消、结构化日志）

### WP1 · Tester → PASS
- 无 FastAPI 实跑 `stream_reply`（MOCK）：340 事件；types⊆status/token/sources；无 done；sources 一次且含 citation_id
- 新增并跑通 `tests/test_agent_stream.py`（`py -3.12 -m pytest`）
- **WP1 三角色收口**

### CRITIC · WP1 关闭确认
- Agent 侧遗留 P1（不挡 WP2）：`request_id` 未下传日志；history/user_context 占位；`source_type` 硬编码 official；缺 retrieval_unavailable 映射；MOCK 仍走整图非纯接口回放

### WP2 · Tester → PASS_WITH_ENV_BLOCKED（初轮）
- health/hello/空 message 400 通过；SSE chat 在 3.10 因 `to_thread(next)`+StopIteration 挂起被 skip

### WP2 · Hotfix · StopIteration
- `chat._next_or_end` 哨兵消化 StopIteration；去掉 <3.12 skip
- `py -3.12`：**5 passed**；`python` 3.10：**test_api_sse 4 passed**（含 SSE）
- **WP2 功能收口**

### 迭代提交（用户授权 commit）
- `59ccdba` feat: Phase1 契约④最小交付
- `85a2dad` docs: 对外接口 Phase1 + OpenAPI 实现状态
- `e1dcf5f` test: 扩 API 契约用例
- `79da2eb` chore: 并发冒烟脚本 + 对外文档

### push
- `origin/feat/backend-phase1-api` 已推送（PR 入口见 GitHub new PR 链接）

### 他人分支观察（需否适配）
- `main` 相对我们无新提交（仍停在 `0e0037d`）
- `feat/rag-baseline`：检索升级（SearchHit、RetrievalError、filters）；**合入后** Agent `graph`/`stream_reply` 需映射 `retrieval_unavailable`，并确认 chunk 字段名与 fixtures
- 现有 `web/`：固定 `session_id=demo`，忽略 `status`；类型缺 `citation_id`——后端已兼容，建议前端后续补类型/解析 ApiError
- 其他分支：`docs/stage1-submission`、`chore/data-into-git`、`hli`（偏文档/历史）

### 适配跟进（探查结论落地）
- Source 透传 doc_id/chunk_id/section_path；source_type 可透传否则 official
- stream_reply：request_id 日志 + retrieval_unavailable 映射
- 测试：status 线格式、追溯字段；**未改** `server/retrieval/`（留给 feat/rag-baseline）

### PR / merge 同步
- 已 `merge origin/main`（含 RAG #1）→ `6f43e1b`，重跑 API 相关测试 **18 passed**
- 已开 PR：**https://github.com/PKUAllinOne/PKUAllinOne/pull/2**
- **尚未 merge 进 main**；需至少一人 review 后由有权限同学合并

### 待办派工
- 等 review；RAG 合入后的二次联调可在 PR 评论跟进

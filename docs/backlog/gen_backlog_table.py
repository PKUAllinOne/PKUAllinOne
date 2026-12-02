"""生成 Backlog 表格图（SVG + PNG）。

用法：
    uv run python docs/backlog/gen_backlog_table.py
    rsvg-convert -z 2 docs/backlog/tables/A-数据与知识库.svg -o docs/backlog/tables/A-数据与知识库.png

产物在 docs/backlog/tables/ 下，每个角色组一张表，另有总览与阻塞项两张。
数据源就是下面这份 TASKS，改任务时改这里重跑即可。
"""

from collections import Counter
from pathlib import Path

HERE = Path(__file__).parent
OUT = HERE / "tables"

# ---------- 设计令牌（与 docs/gantt、docs/presentation 同一套） ----------
BG = "#fafaf8"
INK = "#1a1816"
MUTED = "#5c5650"
FAINT = "#9a928a"
LINE = "#d8d5d0"
GRID = "#eae7e2"
ACCENT = "#94070a"  # 北大红
BAND = "#f4f3f0"

P0 = "#b3261e"
P1 = "#b0761a"
P2 = "#6b7280"

FONT = "PingFang SC, Noto Sans SC, Microsoft YaHei, system-ui, sans-serif"

# ---------- 表格几何 ----------
COLS = [
    ("任务", 300, "left"),
    ("优先级", 60, "center"),
    ("规模", 48, "center"),
    ("建议负责", 140, "left"),
    ("依赖", 180, "left"),
    ("完成标准 / 已完成要点", 640, "left"),
    ("状态", 74, "center"),
]
PAD = 10
ROW_PAD_Y = 9
LINE_H = 16
HEADER_H = 34
TITLE_H = 78

W = sum(c[1] for c in COLS) + PAD * 2
TABLE_W = sum(c[1] for c in COLS)


def text_w(s: str, size: float) -> float:
    """粗略估算文本宽度：中文按 1 字宽，英文按 0.55 字宽。"""
    return sum(size if ord(ch) > 0x2E80 else size * 0.55 for ch in s)


def wrap(text: str, size: float, max_w: float) -> list[str]:
    """按可用宽度折行，中英混排均可。"""
    out: list[str] = []
    for para in text.split("\n"):
        if not para:
            out.append("")
            continue
        line = ""
        for ch in para:
            if text_w(line + ch, size) > max_w and line:
                out.append(line)
                line = ch
            else:
                line += ch
        out.append(line)
    return out


# ---------- 数据 ----------
# 第二阶段口径（第三次课堂展示前）：两个数据域（教务 / 课程）、自建账号、ReAct 循环、
# Plib 只索引元数据、树洞不采集。状态以最新 main（cfc2b54）为准。
# (编号, 任务, 优先级, 规模, 建议负责, 依赖, 完成标准[], 状态)
TASKS: list[tuple] = []


def group(title: str, subtitle: str, rows: list[tuple]) -> tuple:
    TASKS.append((title, subtitle, rows))
    return (title, subtitle, rows)


group(
    "H · 已交付基线",
    "已经合并进 main、验收过的能力 ｜ 这一组不用再做，作为后续任务的出发点",
    [
        (
            "BL-B-01",
            "契约体系与人话版文档",
            "P0",
            "M",
            "项目管理",
            "—",
            [
                "contracts/ 5 份 JSON Schema（document/chunk/course_index/course/material）+ openapi.yaml 落库",
                "docs/roles/00–05 五份契约文档 + 五份分工手册成文",
                "契约变更流程写进 00-总览.md（提出→通知→同步落地→告知→验证）",
            ],
            "已完成",
        ),
        (
            "BL-B-02",
            "端到端真实链路跑通",
            "P0",
            "L",
            "全员",
            "—",
            [
                "真爬语料 → 清洗切片 → BGE-M3 向量化 → pgvector 入库 → 检索 → DeepSeek 生成",
                "冒险模式：真 API + 真库，硅基流动 Embedding + DeepSeek 流式生成实测通过",
                "放映模式（MOCK_LLM / MOCK_SEARCH 回放）已退役，不再作为演示路径",
                "当前 main：292 项 pytest 全绿（2026-11-18）",
            ],
            "已完成",
        ),
        (
            "BL-B-03",
            "后端契约④最小实现",
            "P0",
            "M",
            "后端服务",
            "—",
            [
                "POST /api/chat 返回 SSE，事件顺序 status→token→sources→done 固定",
                "GET /api/health 探活不访问数据库；GET /api/health/ready 检查配置与 DB",
                "GET /test/hello 课程验收点；GET / 托管 web/dist 静态站点",
                "错误码按 ApiError 规范返回，429 限流已生效",
            ],
            "已完成",
        ),
        (
            "BL-B-04",
            "Agent 固定流水线骨架",
            "P0",
            "M",
            "Agent 与提示词",
            "—",
            [
                "LangGraph 四节点 rewrite→retrieve→generate→format，已上线",
                "rewrite / retrieve / format 为纯函数，可脱离 Web 服务单测",
                "引用编号由同一份 materials 生成，正文 [N] 与 sources 编号同源",
                "ReAct 升级见「ReAct 循环升级」，本项只保留为可回退基线",
            ],
            "已完成",
        ),
        (
            "BL-B-05",
            "前端聊天页骨架",
            "P0",
            "M",
            "前端",
            "—",
            [
                "流式打字机渲染、来源卡片、localStorage 会话历史、侧边栏",
                "React 19 + Vite + Tailwind 4 + TypeScript，开发代理已配",
                "深空红视觉体系，移动端侧栏抽屉与遮罩已实现",
            ],
            "已完成",
        ),
        (
            "BL-B-06",
            "树洞本地客户端（保留，不接入）",
            "P1",
            "M",
            "数据域负责人",
            "—",
            [
                "login / whoami / logout，搜索、正文、评论、讨论串采集（内存模式，不落盘）",
                "客户端代码保留，后续取得授权可启用",
                "按合规结论本轮不采集、不入库、不接入主链路（见已解决：树洞不采集）",
            ],
            "已完成",
        ),
        (
            "BL-B-07",
            "课程索引指针层与新增契约",
            "P0",
            "S",
            "课程域负责人",
            "—",
            [
                "新增 contracts/course_index.schema.json，只加不改既有契约",
                "courses.csv → HEAD 探测 → course_index.jsonl + manifest.json",
                "只存指针不存外站正文，探测到登录页如实标 requires_login",
            ],
            "已完成",
        ),
        (
            "BL-B-08",
            "测试与 CI 门禁",
            "P0",
            "M",
            "全员",
            "—",
            [
                "292 项 pytest 全绿（2026-11-18），覆盖契约、检索、入库、Agent、SSE、数据域",
                "CI 跑 ruff check + pytest，PR 合并前守门",
                "测试不连真数据库、不调真 API，用 fixtures 与合成响应",
                "PR 模板要求写明是否动了契约",
            ],
            "已完成",
        ),
        (
            "BL-B-09",
            "文档与课堂报告材料",
            "P0",
            "M",
            "项目管理",
            "—",
            [
                "开发计划、需求说明书、UI 设计稿、AI 辅助开发计划已成稿",
                "阶段一课堂报告 HTML + PPTX + 讲稿 + 界面截图齐备",
                "甘特图（SVG + PNG）与阶段一提交目录归档",
            ],
            "已完成",
        ),
        (
            "BL-B-10",
            "教务部全量采集与附件清洗",
            "P0",
            "L",
            "教务域负责人",
            "—",
            [
                "PR #21 已合：列表页自动发现，1808 个资源、1793 个成功",
                "data/clean/jiaowu-web/：1290 份文档 / 47459 个块，含 187 份 PDF 附件",
                "旧 Excel 多工作表、压缩包内嵌资源已处理；crawl_log 与质量报告齐全",
                "清洗后能被检索到并带来源引用（真实检索验收记录已交付）",
            ],
            "已完成",
        ),
        (
            "BL-B-11",
            "课程元数据 + Plib 资料目录索引",
            "P0",
            "M",
            "课程域负责人",
            "—",
            [
                "PR #19 已合：551 组 Plib 课程资源分组（非完整课程目录）+ 1929 条 Plib 资料元数据",
                "只索引元数据（标题/课程/院系/类型/学期/上传者/下载量/更新时间/原站链接）",
                "不下载正文、不入库正文，access_required=true 显式标注",
                "pipeline/plib 构建与校验脚本齐备，含目录差异记录",
            ],
            "已完成",
        ),
        (
            "BL-B-12",
            "混合召回 + BGE 重排 + 一键评测",
            "P0",
            "L",
            "RAG 架构",
            "—",
            [
                "PR #18 已合：dense + keyword 双路，RRF 融合，参数可配置",
                "BGE-reranker 支持硅基流动 API 与本地模型；失败明确报错不静默降级",
                "eval/run.py 一条命令输出 Hit@k / Recall / MRR / 耗时 / 失败原因",
                "教务 11 题实测：来源 Hit@3 88.9%、目标 MRR 72.2%",
            ],
            "已完成",
        ),
        (
            "BL-B-13",
            "两域评测题交付",
            "P0",
            "M",
            "数据域负责人 ×2",
            "—",
            [
                "eval/questions.jsonl 共 23 条：教务 13 + 课程 10，其中拒答 5 条",
                "eval/questions.jiaowu-extended.jsonl 追加 11 条教务题（拒答 2 条）",
                "两域均达到「各 ≥ 10 题」，含换说法与拒答题",
                "课程域尚未补齐 targets 与跑分（见「课程域标注与跑分」）",
            ],
            "已完成",
        ),
        (
            "BL-B-14",
            "环境分档与生产部署骨架",
            "P0",
            "S",
            "后端服务",
            "—",
            [
                "APP_ENV 分档 dev / ci / staging / production，启动期 fail-fast 校验",
                "staging / production 缺 key 或 DATABASE_URL 指向 pku_demo 时拒绝启动",
                "deploy/docker-compose.prod.yml、.env.prod.example、共享环境 README 就位",
                "公网访问地址尚未落实（见「上云部署」）",
            ],
            "已完成",
        ),
    ],
)

group(
    "A · 数据与知识库",
    "领地：crawler/<域>/、pipeline/<域>/ ｜ 两个域：教务（董钰）、课程（张璟怡）｜ 产物遵守契约②",
    [
        (
            "BL-D-01",
            "两域认领落定",
            "P0",
            "S",
            "项目管理",
            "—",
            [
                "已完成：8 人认领表收口，两个数据域已定",
                "已完成：00-总览.md §四认领人列填入董钰（教务）/ 张璟怡（课程）",
                "已完成：树洞不采集、Plib 只索引元数据两条边界写进文档",
            ],
            "已完成",
        ),
        (
            "BL-D-02",
            "教务域：扩到真实可答的规模",
            "P0",
            "M",
            "教务域负责人",
            "BL-D-01",
            [
                "已完成：列表页自动发现，1808 个资源 / 1793 个成功",
                "已完成：清洗后 1290 份文档 / 47459 个块，覆盖选退课、成绩毕业、培养方案、学费奖助、办事流程",
                "已完成：187 份 PDF 附件解析入库，可直接引用正文",
                "已完成：published_at 不拿抓取时间冒充，crawl_log 字段完整",
                "待办：人工抽查 3 chunk/文档，确认条件时间链接未被截断",
            ],
            "进行中",
        ),
        (
            "BL-D-03",
            "课程域：结构化课程记录",
            "P0",
            "M",
            "课程域负责人",
            "BL-D-01",
            [
                "已完成：产出 551 组 Plib 课程资源分组（course_catalog.jsonl，metadata_only）；不满足 CourseRecord 契约（缺学期/教师/学分），正式课程记录待交付",
                "已完成：semester 明确，不混学期",
                "待办：142 条缺 course_id、631 条缺课程简介（validation-report 记录）",
                "待办：抽 20 条与官网核对课号/课名/教师/学分",
                "待办：走 ingest 幂等入库，重复执行不产生重复行",
            ],
            "进行中",
        ),
        (
            "BL-D-04",
            "课程域：数据完整性补齐",
            "P1",
            "M",
            "课程域负责人",
            "BL-D-03",
            [
                "带 course_id 的记录占比提升到 100%，缺课程号条目逐条核对",
                "缺简介的 631 条按 Plib 元数据补 description，不取正文",
                "补齐后用 validation-report 重跑，complete=true 才发布",
            ],
            "未开始",
        ),
        (
            "BL-D-05",
            "数据更新机制（增量重爬）",
            "P2",
            "M",
            "数据域负责人 ×2",
            "BL-D-02/03",
            [
                "重跑采集只处理新增或内容变化的页面（靠 content_hash）",
                "变化文档整篇替换旧 chunk，不留孤儿片段",
                "变更写进日志，能回答「这条信息何时更新」",
            ],
            "未开始",
        ),
    ],
)

group(
    "B · 检索工具链",
    "领地：server/retrieval/、core/embeddings/、core/db/ ｜ 契约③签名不能私自改",
    [
        (
            "BL-R-01",
            "混合检索：向量 + 关键词",
            "P0",
            "M",
            "RAG 架构",
            "—",
            [
                "已完成：关键词检索一路（PG 全文）与向量路并行",
                "已完成：RRF 融合去重，同 chunk 不重复返回，参数可配置",
                "已完成：SearchHit 字段不变，调用方无需改造",
                "已完成：纯向量 vs 混合的 Hit@3 对照写入 eval/results/",
            ],
            "已完成",
        ),
        (
            "BL-R-02",
            "重排（Rerank）",
            "P0",
            "M",
            "RAG 架构",
            "BL-R-01",
            [
                "已完成：BGE-reranker 对初筛候选重排，取 Top-3/5",
                "已完成：支持硅基流动 API 与本地缓存模型；故障抛 RetrievalError，不静默降级",
                "已完成：重排前后 Hit@3、MRR 与耗时写入评测报告",
                "已完成：教务真实数据下重排把目标片段拉回 Top-3",
            ],
            "已完成",
        ),
        (
            "BL-R-03",
            "query_table：结构化精确查询",
            "P0",
            "M",
            "RAG 架构",
            "BL-D-03",
            [
                "按契约签名实现，支持 kind=course / material（contact 不做）",
                "课程支持 semester/course_id/name/teacher/department/credits/day_of_week",
                "未知 kind 或非法条件返回参数错误，不自动降级为语义检索",
                "返回含 columns/rows/sources，每行可追来源；material 只给原站链接",
                "与 search 同签名 fixtures 可用，Agent 不必等真实库",
                "Agent 侧现有临时实现读 data/clean JSONL，正式实现落地后替换",
            ],
            "未开始",
        ),
        (
            "BL-R-04",
            "增量入库",
            "P1",
            "S",
            "RAG 架构",
            "—",
            [
                "已完成：文档级 upsert，同一 doc 重跑整篇替换，不留旧 chunk",
                "待办：按 content_hash 跳过未变化文档，不重复调 embedding",
                "待办：报告能看出「新生成多少向量、跳过多少」",
            ],
            "进行中",
        ),
        (
            "BL-R-05",
            "检索质量信号",
            "P0",
            "S",
            "RAG 架构",
            "BL-R-01",
            [
                "已完成：SearchHit 带 score / source_type / published_at / access_required",
                "已完成：契约③写明「分数不可跨 query 比较，不是正确率」",
                "已完成：search_with_trace 暴露各阶段排名，仅供离线评测",
                "待办：Agent 侧真正用这些信号做检索自检（对接「检索自检与重试」）",
            ],
            "进行中",
        ),
        (
            "BL-R-06",
            "检索性能与容量",
            "P1",
            "S",
            "RAG 架构",
            "BL-D-02/03",
            [
                "教务现库已 47459 块 / 1290 文档，需实测 P95 ≤ 1 秒",
                "索引配置有记录（向量维度、HNSW 参数等），换机器可复现",
            ],
            "未开始",
        ),
    ],
)

group(
    "C · 问答编排",
    "领地：server/agent/、core/llm/ ｜ 依赖方向只准 agent → retrieval → core ｜ 本阶段主链路是 ReAct",
    [
        (
            "BL-A-01",
            "工具注册与工具选择",
            "P0",
            "M",
            "Agent 与提示词",
            "BL-R-03",
            [
                "已完成（hli 分支，待合入）：search 与 query_table 作为工具注册进 LangGraph",
                "已完成（hli 分支）：精确条件→query_table，流程/政策→search，工具描述写清适用场景",
                "待办：query_table 换成 RAG 正式实现（当前临时读 JSONL）",
                "待办：工具调用加总超时上限，超时明确降级",
            ],
            "待评审",
        ),
        (
            "BL-A-02",
            "复合问题拆解",
            "P1",
            "L",
            "Agent 与提示词",
            "BL-A-01",
            [
                "能拆出 ≥ 2 个子问题并各自检索、综合成连贯回答",
                "来源分别对应各子问题",
                "拆解中间结果不直接展示给用户，不引入新幻觉",
                "≥ 5 道多跳题进评测集，有拆解前后对比",
            ],
            "未开始",
        ),
        (
            "BL-A-03",
            "检索自检与重试",
            "P0",
            "M",
            "Agent 与提示词",
            "BL-R-05/01",
            [
                "已完成：拒答时 sources 只返回正文实际引用的来源，无引用则空",
                "已完成：prompt 写明「资料不足就说不知道，不许编造」",
                "待办：检索回来先评估资料能否回答（用「检索质量信号」）",
                "待办：不够时换问法重查（≤ 2 轮），仍不够就明确拒答",
                "待办：拒答时给出建议的官方渠道，并补回归测试",
            ],
            "进行中",
        ),
        (
            "BL-A-04",
            "拒答策略与提示词版本化",
            "P0",
            "S",
            "Agent 与提示词",
            "BL-A-03",
            [
                "已完成：prompt 写清「资料不足就说不知道」「不得编造」「官方优先于社区资料」",
                "已完成：Plib 资料要求写成「学生分享/仅供参考」，不冒充官方依据",
                "待办：prompt 加显式版本标识，改动留版本",
                "待办：同批题在两个版本下跑过，有对比记录",
            ],
            "进行中",
        ),
        (
            "BL-A-05",
            "上下文与多轮",
            "P1",
            "S",
            "Agent 与提示词",
            "—",
            [
                "已完成：多轮改写已上线，改写失败回退原问题",
                "已完成（hli 分支，待合入）：指代消解、上下文继承、话题切换",
                "已完成：历史按最近若干轮截断，长会话不撑爆上下文",
            ],
            "待评审",
        ),
        (
            "BL-A-06",
            "ReAct 循环升级",
            "P0",
            "L",
            "Agent 与提示词",
            "BL-A-01/05",
            [
                "已完成（hli 分支，待合入）：LangGraph 条件边 think → act → observe → plan",
                "已完成：终止条件含「资料够了」与最大步数/时间预算",
                "已完成：固定流水线保留为回退路径，框架不换、代码不重写",
                "待办：开 PR、补 review、合并后替换 main 的四节点图",
            ],
            "待评审",
        ),
        (
            "BL-A-07",
            "过程事件产出",
            "P0",
            "M",
            "Agent 与提示词",
            "BL-A-06",
            [
                "已完成（hli 分支，待合入）：thinking / tool_call / tool_result 增量事件",
                "已完成：tool_call 与 tool_result 按 tool_call_id 配对，只发摘要不发明细",
                "已完成：与契约④ §2 的事件形状对齐",
                "待办：与「SSE 过程事件透传」「过程事件渲染」联调",
            ],
            "待评审",
        ),
    ],
)

group(
    "D · 对外服务",
    "领地：server/api/、deploy/ ｜ 契约④字段只能加不能删改 ｜ 本期自建账号，不接 IAAA",
    [
        (
            "BL-S-01",
            "会话持久化与会话接口",
            "P0",
            "M",
            "后端服务",
            "BL-S-07",
            [
                "已完成（PR #20，待合入）：用户/会话/消息/sources 落库",
                "已完成：会话列表 / 新建 / 历史消息三端点，字段与 openapi.yaml 一致",
                "已完成：chat 传 session_id 时消息写入对应会话，用户隔离",
                "待办：PR 合入后同步对外接口文档与联调指南",
                "待办：前端能从服务端恢复历史（对接「会话历史接后端」）",
            ],
            "待评审",
        ),
        (
            "BL-S-02",
            "分类浏览接口",
            "P2",
            "S",
            "后端服务",
            "BL-D-02",
            [
                "已完成：GET /api/documents 按 department/category/domain 列出文档",
                "已完成：标题关键词 q + limit/offset 分页；GET /api/documents/{doc_id} 详情",
                "已完成：contracts/openapi.yaml 增量路径与 schema；pytest 覆盖鉴权与过滤",
            ],
            "已完成",
        ),
        (
            "BL-S-03",
            "错误处理、日志与可观测性",
            "P1",
            "S",
            "后端服务",
            "—",
            [
                "已完成：ApiError 错误码枚举与 retryable 语义，SSE error 事件收尾",
                "已完成：request_id 贯穿日志与 SSE done/error 事件",
                "已完成：检索层记录 query_hash/命中 ID/耗时/错误码",
                "已完成：超时/取消映射 request_timeout、cancelled，对外友好短句",
                "已完成：日志脱敏核查（见 docs/backend/BL-S-03-可观测与脱敏核查.md）",
            ],
            "已完成",
        ),
        (
            "BL-S-04",
            "限流与并发",
            "P1",
            "S",
            "后端服务",
            "—",
            [
                "已完成：TokenBucket 进程内限流，触发返回 429",
                "已完成：scripts/smoke_concurrent_chat.py 并发冒烟脚本（适配 JWT + 内存会话打桩）",
                "已完成：2026-12-02 跑 20 并发留档，全部 200、无 5xx，p50≈1.37s / max≈1.39s",
                "已完成：结果写入 docs/backend/smoke_concurrent_chat_result.json，并同步对外接口/联调文档",
            ],
            "已完成",
        ),
        (
            "BL-S-05",
            "上云部署",
            "P0",
            "M",
            "后端服务",
            "BL-B-14",
            [
                "已完成：本地/有 Docker 环境可用 compose 一键拉起（make up）",
                "已完成：课服无 Docker 时 micromamba PG + uvicorn 本机监听，配置仓库外",
                "已完成：web/dist 同源托管；监听收紧 127.0.0.1，演示走 SSH 隧道",
                "已完成：2026-12-02 health/ready 探活通过（见 docs/backend/BL-S-05-课服部署核查.md）",
            ],
            "已完成",
        ),
        (
            "BL-S-06",
            "部署文档与运维手册",
            "P1",
            "S",
            "后端服务",
            "BL-S-05",
            [
                "已完成：deploy/README.md 写清 .env 准备、compose 启动、健康检查",
                "已完成：docker-compose 含 db + api，env_file 可选、卷持久化",
                "已完成：Makefile / deploy/dev-up.sh 一键启动；课服 pku-start.example.sh",
                "已完成：课服无 Docker 路径 + 常见故障排查（deploy/README §6–7）",
            ],
            "已完成",
        ),
        (
            "BL-S-07",
            "自建账号体系",
            "P0",
            "M",
            "后端服务",
            "—",
            [
                "已完成（PR #20，待合入）：/api/auth/register、/api/auth/login、/api/me",
                "已完成：JWT 签发与校验、密码哈希存储，不明文落盘",
                "已完成：用户隔离，不能只凭 session_id 取数",
                "待办：PR 与 main 的 uv.lock 冲突需 rebase 后合并",
            ],
            "待评审",
        ),
        (
            "BL-S-08",
            "SSE 过程事件透传",
            "P0",
            "S",
            "后端服务",
            "BL-A-07",
            [
                "已完成（PR #20，待合入）：chat.py 转发 thinking / tool_call / tool_result",
                "已完成：事件形状按契约④ §2，单连接保序",
                "待办：与 Agent 事件、前端渲染三方联调",
            ],
            "待评审",
        ),
        (
            "BL-S-09",
            "环境分档与启动校验",
            "P0",
            "S",
            "后端服务",
            "—",
            [
                "已完成：APP_ENV 分档，staging / production 启动期强制校验",
                "已完成：缺 key、DATABASE_URL 指向开发库时拒绝启动",
                "已完成：共享环境配置放仓库外，compose project 隔离 staging / prod",
            ],
            "已完成",
        ),
    ],
)

group(
    "E · 交互体验",
    "领地：web/ ｜ 前端只认识契约④，不直连内部服务",
    [
        (
            "BL-W-01",
            "来源引用交互做完整",
            "P0",
            "S",
            "前端",
            "—",
            [
                "已完成：正文 [1] 角标锚点跳转来源卡片，展示标题、snippet、原 URL",
                "已完成：access_required 时提示访问原文可能需要登录或权限",
                "待办：Plib 来源标注「学生分享/社区资料」，不呈现为官方依据",
                "待办：课程结构化结果（query_table）与教务正文引用区分呈现",
            ],
            "进行中",
        ),
        (
            "BL-W-02",
            "状态与异常反馈",
            "P0",
            "S",
            "前端",
            "—",
            [
                "已完成：断网/流中断/后端异常兜底文案，不白屏",
                "已完成：错误卡片 + 重新回答按钮，空回复有兜底",
                "待办：429 限流、拒答、无资料的专门 UI",
                "待办：前端解析 ApiError JSON，展示后端 message 而非 HTTP status",
            ],
            "进行中",
        ),
        (
            "BL-W-03",
            "会话历史接后端",
            "P0",
            "M",
            "前端",
            "BL-S-01",
            [
                "会话列表从后端拉取，不再只靠 localStorage",
                "切换会话加载历史消息，切换时取消旧请求避免 token 写错",
                "localStorage 降级为缓存，不是唯一数据源",
            ],
            "未开始",
        ),
        (
            "BL-W-04",
            "分类浏览页",
            "P2",
            "M",
            "前端",
            "BL-S-02",
            [
                "按部门/类别浏览文档列表，点进去看摘要与来源链接",
                "与聊天页导航互通",
            ],
            "未开始",
        ),
        (
            "BL-W-05",
            "移动端与多分辨率适配",
            "P2",
            "M",
            "前端",
            "—",
            [
                "已完成：移动端侧栏抽屉 + 遮罩，md 断点切换",
                "待办：375px 宽下走完完整问答流程并截图存档",
                "待办：长消息、列表、链接在窄屏不错位",
            ],
            "进行中",
        ),
        (
            "BL-W-06",
            "停止生成与重试",
            "P1",
            "S",
            "前端",
            "—",
            [
                "AbortController 中断生成，界面显示「已停止」并回到可提问状态",
                "中断后可重发同一问题，不留半截消息",
                "重试会清掉上一轮 bot 消息，不产生重复",
            ],
            "已完成",
        ),
        (
            "BL-W-07",
            "登录 / 注册 / token 携带",
            "P0",
            "M",
            "前端",
            "BL-S-07",
            [
                "登录页与注册表单，按契约④ /api/auth/* 写类型和 API client",
                "token 携带、退出、登录失效处理",
                "未登录时降级为匿名提问，不白屏",
            ],
            "未开始",
        ),
        (
            "BL-W-08",
            "过程事件渲染",
            "P0",
            "M",
            "前端",
            "BL-S-08",
            [
                "架构：SSE 事件 → parts 归约器 → 渲染器，渲染层只认 parts",
                "状态行（status）步骤链：完成项压暗、当前步骤 spinner + 文案",
                "思考块（thinking）浅灰可折叠，出正文后自动折叠成一行",
                "工具卡（tool_call/tool_result）按 tool_call_id 配对更新，可展开明细",
                "可先用契约④ §2 的 payload mock 驱动 UI，事件到位后换真源",
            ],
            "未开始",
        ),
    ],
)

group(
    "F · 评测与质量",
    "契约⑤ ｜ 评测集是人工标注资产，进 git ｜ 口径变更须通知全部使用方",
    [
        (
            "BL-E-01",
            "评测集交付",
            "P0",
            "M",
            "数据域负责人 ×2",
            "BL-D-02/03",
            [
                "已完成：两域各 ≥ 10 题，共 34 条（教务 24、课程 10），拒答 7 条",
                "已完成：每题来源可点开核对，课程题区分精确题与语义题",
                "已完成：覆盖典型问答、换说法、无资料、时间条件、多来源",
                "待办：补 ≥ 1 条多轮题（带 history）支撑 11/19 演示",
            ],
            "进行中",
        ),
        (
            "BL-E-02",
            "评测脚本与分层评分",
            "P0",
            "M",
            "RAG + Agent",
            "BL-E-01",
            [
                "已完成：eval/run.py 一条命令跑完整套题",
                "已完成：分阶段输出 dense/keyword/merged/重排前/最终结果",
                "已完成：Hit@k、Recall、MRR、耗时、失败原因（没召回到 / 重排丢失 / 工具错误）",
                "已完成：结果写 JSON + Markdown，参数与数据指纹可追溯",
            ],
            "已完成",
        ),
        (
            "BL-E-03",
            "基线记录",
            "P0",
            "S",
            "项目管理",
            "BL-E-02",
            [
                "已完成：demo 3 题与教务 11 题基线入 eval/results/",
                "已完成：每次对照只改一个主要变量，旧结果保留",
                "待办：课程域基线与混合检索后的统一基线（对接「课程域标注与跑分」）",
            ],
            "进行中",
        ),
        (
            "BL-E-04",
            "bad case 回流",
            "P1",
            "S",
            "数据域负责人 + 项目管理",
            "BL-E-02",
            [
                "确认的 bad case 补成新题，旧题不随意删",
                "修正错题写明原因",
                "不靠删难题或改窄口径造提升，口径变了保留旧结果并重跑",
            ],
            "未开始",
        ),
        (
            "BL-E-05",
            "课程域标注与跑分",
            "P0",
            "S",
            "课程域负责人 + RAG",
            "BL-E-01",
            [
                "为课程 10 题补 eval/targets.course.jsonl 目标片段标注",
                "用 eval/run.py 跑出 Hit@3 / MRR 并写入 eval/results/",
                "query_table 题单独标注 required_tools，区分检索失败与工具失败",
            ],
            "未开始",
        ),
    ],
)

group(
    "G · 流程与交付",
    "项目管理 + 机动 ｜ 详见 docs/roles/00-总览.md §3.6",
    [
        (
            "BL-P-01",
            "课堂报告节点（11.19 / 12.10 / 12.22）",
            "P0",
            "M",
            "项目管理",
            "各组进度",
            [
                "11.12 首次课堂报告已交付（HTML + PPTX + 讲稿 + 界面截图）",
                "11.19：至少 60% 核心功能实现并可演示（登录 + 多轮 + 工具选择）",
                "12.10：至少 80% 核心功能实现，展示测试分析",
                "12.22：总体成果展示与总结",
                "每次报告前发一次进度盘点（由 backlog 状态列导出）",
            ],
            "进行中",
        ),
        (
            "BL-P-02",
            "待决断清单收口",
            "P0",
            "S",
            "项目管理",
            "—",
            [
                "已完成：两域划分、树洞不采集、Plib 只索引元数据、LangGraph、query_table、自建账号",
                "待办：00-总览.md §六剩余项给出结论并写回（评测规模、前端打磨程度、域名/HTTPS）",
                "待办：若结论改变契约或目录结构，同 PR 改 contracts/ 与相关文档",
            ],
            "进行中",
        ),
        (
            "BL-P-03",
            "阶段与交付文档",
            "P0",
            "M",
            "项目管理 + 全员",
            "BL-S-05",
            [
                "已完成：开发计划、需求说明书、UI 设计稿、AI 辅助开发计划已成稿",
                "待办：第三次课堂展示 PPT 与进度材料",
                "待办：概要/详细设计、面向对象分析设计文档齐全且与代码一致",
                "待办：测试分析报告、项目开发总结报告、AI 工具使用报告",
                "待办：12.27 前完成网盘提交，含分工说明与 GitHub 链接",
            ],
            "进行中",
        ),
        (
            "BL-P-04",
            "契约与实现同步核查",
            "P0",
            "S",
            "项目管理",
            "各组 PR",
            [
                "已完成：5 份 schema + openapi 落库，契约测试进 CI",
                "待办：main 上 openapi 已声明 auth/sessions 与过程事件，代码仍在 PR #20 / hli，需合入后核对",
                "待办：docs/roles/01–05 与 contracts/ 无冲突",
                "待办：发现不一致开 issue 挂到责任人",
            ],
            "进行中",
        ),
        (
            "BL-P-05",
            "PR 规范执行",
            "P1",
            "S",
            "项目管理",
            "—",
            [
                "已完成：PR 模板写明契约自检与自测项；CI 跑 ruff + pytest",
                "待办：PR #20 已开一天以上，需 24 小时内响应并安排 review",
                "待办：hli 的 ReAct 工作尚无 PR，需补开",
                "待办：合并前至少 1 人 approve",
            ],
            "进行中",
        ),
        (
            "BL-P-06",
            "合规说明文档",
            "P0",
            "S",
            "项目管理",
            "—",
            [
                "树洞不采集：引用《管理规范》第六条（禁止爬虫复制存储、禁止账号出借）",
                "Plib 只索引元数据：引用社区公约「未经允许不得转载他人作品」",
                "写清数据边界、代码保留原因与后续取得授权的启用条件",
                "进 docs/，答辩与评审可直接引用",
            ],
            "未开始",
        ),
    ],
)

BLOCKERS = [
    ("1", "hli 的 ReAct 工作（15 个提交）没有 PR、未评审", "BL-A-01/05/06/07、BL-W-08", "Agent 岗 + 项目管理", "11/19 前"),
    ("2", "PR #20 账号与会话待 review，uv.lock 与 main 冲突需 rebase", "BL-S-01/07/08、BL-W-03/07", "后端 + review 人", "11/19 前"),
    ("3", "query_table 正式实现未落地，Agent 侧临时读 JSONL", "BL-R-03、BL-A-01", "RAG 架构", "11/19 前"),
    ("4", "前端本阶段三项（登录 / 历史 / 过程渲染）未开工", "BL-W-03/07/08", "前端", "依赖 1、2"),
    ("5", "课程域缺 targets 标注，10 题尚未跑分", "BL-E-03/05", "课程域 + RAG", "11/18"),
    ("6", "服务器公网可达性与访问地址仍未确认（原定 11/16）", "BL-S-05", "后端服务", "已逾期"),
    ("7", "合规说明文档未成文，答辩与评审缺依据", "BL-P-06", "项目管理", "11/19 前"),
]

# 已解决、划掉留档
RESOLVED = [
    ("8", "数据域怎么划分", "已定：两个域，教务=董钰、课程=张璟怡"),
    ("9", "树洞数据是否采集入库", "已定：不采集，客户端代码保留待授权"),
    ("10", "Plib 能否入库正文", "已定：只索引元数据、只给原站链接"),
    ("11", "Agent 框架选型", "已定：LangGraph，固定流水线与 ReAct 同图表达"),
    ("12", "精确查询走 query_table 还是扩 filters", "已定：query_table，kind=course/material"),
    ("13", "前端是否要上登录", "已定：本期做自建账号，不接 IAAA"),
    ("14", "放映模式与冒险模式的切换方式", "已定：放映模式退役，只保留真实链路"),
    ("15", "契约与代码同步机制", "已定：变更流程写进 00-总览.md §一"),
]


# 编号只在脚本内部用于解析依赖，不对外展示；对外只显示任务名。
CODE_LABEL = {
    "BL-B-01": "契约文档",
    "BL-B-02": "真实链路",
    "BL-B-03": "后端最小接口",
    "BL-B-04": "固定流水线",
    "BL-B-05": "前端骨架",
    "BL-B-06": "树洞客户端",
    "BL-B-07": "课程索引指针",
    "BL-B-08": "测试与 CI",
    "BL-B-09": "文档与报告",
    "BL-B-10": "教务全量数据",
    "BL-B-11": "课程/Plib 元数据",
    "BL-B-12": "混合检索与重排",
    "BL-B-13": "评测题",
    "BL-B-14": "部署骨架",
    "BL-D-01": "两域认领",
    "BL-D-02": "教务数据",
    "BL-D-03": "课程记录",
    "BL-D-04": "课程数据补齐",
    "BL-D-05": "增量更新",
    "BL-R-01": "混合检索",
    "BL-R-02": "重排",
    "BL-R-03": "query_table",
    "BL-R-04": "增量入库",
    "BL-R-05": "质量信号",
    "BL-R-06": "性能容量",
    "BL-A-01": "工具选择",
    "BL-A-02": "问题拆解",
    "BL-A-03": "检索自检",
    "BL-A-04": "拒答策略",
    "BL-A-05": "多轮上下文",
    "BL-A-06": "ReAct 循环",
    "BL-A-07": "过程事件",
    "BL-S-01": "会话接口",
    "BL-S-02": "分类浏览",
    "BL-S-03": "可观测性",
    "BL-S-04": "限流并发",
    "BL-S-05": "上云部署",
    "BL-S-06": "部署文档",
    "BL-S-07": "账号体系",
    "BL-S-08": "过程事件透传",
    "BL-S-09": "环境分档",
    "BL-W-01": "来源引用",
    "BL-W-02": "异常反馈",
    "BL-W-03": "历史接后端",
    "BL-W-04": "分类浏览页",
    "BL-W-05": "移动端适配",
    "BL-W-06": "停止与重试",
    "BL-W-07": "登录注册",
    "BL-W-08": "过程渲染",
    "BL-E-01": "评测集",
    "BL-E-02": "评测脚本",
    "BL-E-03": "基线记录",
    "BL-E-04": "bad case 回流",
    "BL-E-05": "课程域跑分",
    "BL-P-01": "课堂报告",
    "BL-P-02": "待决断清单",
    "BL-P-03": "交付文档",
    "BL-P-04": "契约同步",
    "BL-P-05": "PR 规范",
    "BL-P-06": "合规文档",
}


def _expand_codes(dep: str) -> list[str]:
    tokens = [t.strip() for t in dep.replace("、", "/").split("/") if t.strip()]
    out: list[str] = []
    prefix = ""
    for token in tokens:
        if token.startswith("BL-"):
            out.append(token)
            prefix = token.rsplit("-", 1)[0]
        elif token.isdigit() and prefix:
            out.append(f"{prefix}-{token}")
        else:
            out.append(token)
    return out


def dep_label(dep: str) -> str:
    """把内部编号依赖转成可读的任务名；无依赖显示 —。"""
    if not dep or dep.strip() in ("—", "-"):
        return "—"
    return " / ".join(CODE_LABEL.get(code, code) for code in _expand_codes(dep))


# ---------- 渲染 ----------
def esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def svg_text(x: float, y: float, s: str, size: float, fill: str,
             weight: str = "400", anchor: str = "start") -> str:
    return (
        f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" font-weight="{weight}" '
        f'fill="{fill}" text-anchor="{anchor}">{esc(s)}</text>'
    )


def render_table(title: str, subtitle: str, rows: list[tuple], note: str = "") -> tuple[str, int, int]:
    """渲染一张表，返回 (svg, width, height)。"""
    out: list[str] = []
    add = out.append

    # 先算每行高度
    body_size = 11
    heights: list[int] = []
    for row in rows:
        _code, name, _pri, _size, owner, dep, cells, status = row
        max_lines = 1
        for text, width in (
            (name, COLS[0][1]),
            (owner, COLS[3][1]),
            (dep_label(dep), COLS[4][1]),
            (status, COLS[6][1]),
        ):
            max_lines = max(max_lines, len(wrap(text, body_size, width - PAD * 2)))
        cell_lines = 0
        for c in cells:
            cell_lines += len(wrap(c, body_size, COLS[5][1] - PAD * 2 - 12))
        max_lines = max(max_lines, cell_lines)
        heights.append(max_lines * LINE_H + ROW_PAD_Y * 2)

    table_h = HEADER_H + sum(heights)
    H = TITLE_H + table_h + (34 if note else 16)

    add(
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" '
        f'viewBox="0 0 {W} {H}" font-family="{FONT}">'
    )
    add(f'<rect width="{W}" height="{H}" fill="{BG}"/>')

    # 标题
    add(svg_text(PAD + 4, 40, title, 21, INK, "700"))
    add(svg_text(PAD + 4, 62, subtitle, 11.5, MUTED))

    # 组内进度小结（右上角）
    counts = Counter(r[7] for r in rows)
    segs = [(label, color) for label, color in
            (("已完成", "#2f7d5c"), ("待评审", "#2b6cb0"), ("进行中", P1), ("未开始", "#d8d5d0"))
            if counts.get(label, 0)]
    seg_w = 30 + text_w("已完成 0", 11)
    seg_x = W - PAD - 4 - len(segs) * seg_w
    for label, color in segs:
        add(f'<circle cx="{seg_x + 5}" cy="{34}" r="5" fill="{color}"/>')
        add(svg_text(seg_x + 15, 38, f"{label} {counts[label]}", 11, MUTED))
        seg_x += seg_w
    add(f'<line x1="{PAD}" y1="{TITLE_H - 14}" x2="{W - PAD}" y2="{TITLE_H - 14}" '
        f'stroke="{ACCENT}" stroke-width="1.4" opacity=".65"/>')

    # 表头
    y = TITLE_H
    add(f'<rect x="{PAD}" y="{y}" width="{TABLE_W}" height="{HEADER_H}" fill="{BAND}"/>')
    x = PAD
    for name, w, align in COLS:
        if align == "center":
            add(svg_text(x + w / 2, y + HEADER_H / 2 + 4, name, 11.5, MUTED, "700", "middle"))
        else:
            add(svg_text(x + PAD, y + HEADER_H / 2 + 4, name, 11.5, MUTED, "700"))
        x += w
    add(f'<line x1="{PAD}" y1="{y + HEADER_H}" x2="{W - PAD}" y2="{y + HEADER_H}" '
        f'stroke="{LINE}" stroke-width="1"/>')

    # 表体
    y += HEADER_H
    for ri, row in enumerate(rows):
        (_code, name, pri, size, owner, dep, cells, status) = row
        h = heights[ri]
        if ri % 2 == 0:
            add(f'<rect x="{PAD}" y="{y}" width="{TABLE_W}" height="{h}" fill="#ffffff" '
                f'opacity=".55" rx="3"/>')

        # 任务名
        add(svg_text(PAD + PAD, y + ROW_PAD_Y + 12, name, 12, INK, "600"))
        # 优先级徽标
        pc = {"P0": P0, "P1": P1, "P2": P2}[pri]
        bx = PAD + COLS[0][1]
        add(f'<rect x="{bx + 9}" y="{y + ROW_PAD_Y + 1}" width="34" height="17" rx="8.5" '
            f'fill="{pc}" opacity=".13"/>')
        add(svg_text(bx + 26, y + ROW_PAD_Y + 13.5, pri, 10, pc, "700", "middle"))
        # 规模
        sx = bx + COLS[1][1]
        add(svg_text(sx + COLS[2][1] / 2, y + ROW_PAD_Y + 13, size, 11, MUTED, "600", "middle"))
        # 负责
        ox = sx + COLS[2][1]
        add(svg_text(ox + PAD, y + ROW_PAD_Y + 13, owner, 11, INK))
        # 依赖
        dx = ox + COLS[3][1]
        dep_text = dep_label(dep)
        dep_size = 10 if text_w(dep_text, 10) <= COLS[4][1] - PAD * 2 else 9
        add(svg_text(dx + PAD, y + ROW_PAD_Y + 13, dep_text, dep_size, FAINT))
        # 完成标准
        cx = dx + COLS[4][1]
        ly = y + ROW_PAD_Y + 11
        for c in cells:
            for j, ln in enumerate(wrap(c, body_size, COLS[5][1] - PAD * 2 - 12)):
                indent = 0 if j == 0 else 12
                add(svg_text(cx + PAD + indent, ly, ("· " if j == 0 else "") + ln, body_size, MUTED))
                ly += LINE_H
        # 状态
        stx = cx + COLS[5][1]
        sc = {"未开始": FAINT, "进行中": P1, "待评审": "#2b6cb0", "已完成": "#2f7d5c"}[status]
        add(svg_text(stx + COLS[6][1] / 2, y + ROW_PAD_Y + 13, status, 11, sc, "600", "middle"))

        y += h
        add(f'<line x1="{PAD}" y1="{y}" x2="{W - PAD}" y2="{y}" stroke="{GRID}" stroke-width="1"/>')

    if note:
        add(svg_text(PAD + 4, H - 12, note, 10.5, FAINT))

    add("</svg>")
    return "\n".join(out), W, H


def render_overview() -> tuple[str, int, int]:
    """总览表：一行一个任务，便于扫读与打印。"""
    out: list[str] = []
    add = out.append
    cols = [
        ("任务", 340, "left"),
        ("分组", 130, "left"),
        ("优先级", 62, "center"),
        ("规模", 50, "center"),
        ("建议负责", 150, "left"),
        ("依赖", 170, "left"),
        ("状态", 78, "center"),
    ]
    w_total = sum(c[1] for c in cols)
    W = w_total + PAD * 2
    row_h = 26
    head_h = 32
    title_h = 140
    rows = []
    for title, subtitle, rows_ in TASKS:
        gname = title.split("·")[1].strip()
        for r in rows_:
            rows.append((r, gname))
    # 排序：已完成 → 待评审 → 进行中 → 未开始；组内保持原顺序
    order = {"已完成": 0, "待评审": 1, "进行中": 2, "未开始": 3}
    rows.sort(key=lambda item: order.get(item[0][7], 9))
    counts = Counter(r[7] for r, _ in rows)
    H = title_h + head_h + len(rows) * row_h + 58

    add(f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" '
        f'viewBox="0 0 {W} {H}" font-family="{FONT}">')
    add(f'<rect width="{W}" height="{H}" fill="{BG}"/>')
    add(svg_text(PAD + 4, 40, "PKUAllinOne Backlog 总览（第二阶段）", 22, INK, "700"))
    add(svg_text(PAD + 4, 62,
                 f"共 {len(rows)} 项任务 ｜ 优先级：P0 = 11.19 课堂展示前必须，P1 = 交付前必须，P2 = 有余量就做",
                 11.5, MUTED))
    add(svg_text(PAD + 4, 80, "规模 S/M/L 指工作体量而非工期；依赖列写前置任务名；状态以最新 main 为准",
                 11.5, MUTED))

    # 进度条：已完成 / 进行中 / 未开始
    bar_y = 96
    bar_h = 14
    segs = [("已完成", "#2f7d5c"), ("待评审", "#2b6cb0"), ("进行中", P1), ("未开始", "#d8d5d0")]
    bx = PAD + 4
    avail = w_total - 8
    for label, color in segs:
        n = counts.get(label, 0)
        if not n:
            continue
        seg_w = avail * n / len(rows)
        add(f'<rect x="{bx}" y="{bar_y}" width="{seg_w:.1f}" height="{bar_h}" fill="{color}"/>')
        if seg_w > 60:
            add(svg_text(bx + seg_w / 2, bar_y + bar_h - 3.5,
                         f"{label} {n}", 10, "#ffffff" if label != "未开始" else MUTED,
                         "700", "middle"))
        bx += seg_w
    done_pct = round(counts.get("已完成", 0) / len(rows) * 100)
    add(svg_text(PAD + 4, bar_y + bar_h + 18,
                 f"整体完成度 {done_pct}%（已完成 {counts.get('已完成', 0)} ｜ "
                 f"待评审 {counts.get('待评审', 0)} ｜ 进行中 {counts.get('进行中', 0)} ｜ "
                 f"未开始 {counts.get('未开始', 0)}）",
                 12, INK, "700"))
    add(f'<line x1="{PAD}" y1="{title_h - 14}" x2="{W - PAD}" y2="{title_h - 14}" '
        f'stroke="{ACCENT}" stroke-width="1.4" opacity=".65"/>')

    y = title_h
    add(f'<rect x="{PAD}" y="{y}" width="{w_total}" height="{head_h}" fill="{BAND}"/>')
    x = PAD
    for name, w, align in cols:
        if align == "center":
            add(svg_text(x + w / 2, y + head_h / 2 + 4, name, 11.5, MUTED, "700", "middle"))
        else:
            add(svg_text(x + PAD, y + head_h / 2 + 4, name, 11.5, MUTED, "700"))
        x += w
    add(f'<line x1="{PAD}" y1="{y + head_h}" x2="{W - PAD}" y2="{y + head_h}" '
        f'stroke="{LINE}" stroke-width="1"/>')
    y += head_h

    for ri, (r, gname) in enumerate(rows):
        _code, name, pri, size, owner, dep, _cells, status = r
        if ri % 2 == 0:
            add(f'<rect x="{PAD}" y="{y}" width="{w_total}" height="{row_h}" fill="#ffffff" '
                f'opacity=".55" rx="3"/>')
        x = PAD
        add(svg_text(x + PAD, y + row_h / 2 + 4, name, 11.5, INK))
        x += cols[0][1]
        add(svg_text(x + PAD, y + row_h / 2 + 4, gname, 11, MUTED))
        x += cols[1][1]
        pc = {"P0": P0, "P1": P1, "P2": P2}[pri]
        add(f'<rect x="{x + 13}" y="{y + row_h / 2 - 8}" width="34" height="16" rx="8" '
            f'fill="{pc}" opacity=".13"/>')
        add(svg_text(x + 30, y + row_h / 2 + 4, pri, 10, pc, "700", "middle"))
        x += cols[2][1]
        add(svg_text(x + cols[3][1] / 2, y + row_h / 2 + 4, size, 11, MUTED, "600", "middle"))
        x += cols[3][1]
        add(svg_text(x + PAD, y + row_h / 2 + 4, owner, 11, INK))
        x += cols[4][1]
        add(svg_text(x + PAD, y + row_h / 2 + 4, dep_label(dep), 9.5, FAINT))
        x += cols[5][1]
        sc = {"未开始": FAINT, "进行中": P1, "待评审": "#2b6cb0", "已完成": "#2f7d5c"}[status]
        add(svg_text(x + cols[6][1] / 2, y + row_h / 2 + 4, status, 11, sc, "600", "middle"))
        y += row_h
        add(f'<line x1="{PAD}" y1="{y}" x2="{W - PAD}" y2="{y}" stroke="{GRID}" stroke-width="1"/>')

    # 底部图例
    ly = y + 28
    add(svg_text(PAD + 4, ly, "图例", 11.5, MUTED, "700"))
    lx = PAD + 40
    for label, color in [("P0 必做", P0), ("P1 应做", P1), ("P2 选做", P2)]:
        add(f'<circle cx="{lx + 6}" cy="{ly - 4}" r="5.5" fill="{color}"/>')
        add(svg_text(lx + 18, ly, label, 11, MUTED))
        lx += 18 + text_w(label, 11) + 22
    add(svg_text(PAD + 4, ly + 20, "数据源：docs/backlog/gen_backlog_table.py ｜ 改任务改脚本重跑，勿手改图片",
                 10.5, FAINT))
    add("</svg>")
    return "\n".join(out), W, H


def render_blockers() -> tuple[str, int, int]:
    out: list[str] = []
    add = out.append
    cols = [
        ("#", 36, "center"),
        ("阻塞内容", 380, "left"),
        ("卡住了谁", 420, "left"),
        ("需要谁拍板", 220, "left"),
        ("建议解决时间", 140, "left"),
    ]
    w_total = sum(c[1] for c in cols)
    W = w_total + PAD * 2
    row_h = 44
    head_h = 32
    title_h = 92
    H = title_h + head_h + (len(BLOCKERS) + len(RESOLVED)) * row_h + 46

    add(f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" '
        f'viewBox="0 0 {W} {H}" font-family="{FONT}">')
    add(f'<rect width="{W}" height="{H}" fill="{BG}"/>')
    add(svg_text(PAD + 4, 40, "阻塞项清单", 22, INK, "700"))
    add(svg_text(PAD + 4, 62, "以下问题不解决，下游任务全部卡住 ｜ 需要拍板而非继续讨论", 11.5, MUTED))
    add(f'<line x1="{PAD}" y1="{title_h - 14}" x2="{W - PAD}" y2="{title_h - 14}" '
        f'stroke="{ACCENT}" stroke-width="1.4" opacity=".65"/>')

    y = title_h
    add(f'<rect x="{PAD}" y="{y}" width="{w_total}" height="{head_h}" fill="{BAND}"/>')
    x = PAD
    for name, w, align in cols:
        if align == "center":
            add(svg_text(x + w / 2, y + head_h / 2 + 4, name, 11.5, MUTED, "700", "middle"))
        else:
            add(svg_text(x + PAD, y + head_h / 2 + 4, name, 11.5, MUTED, "700"))
        x += w
    y += head_h

    for ri, b in enumerate(BLOCKERS):
        if ri % 2 == 0:
            add(f'<rect x="{PAD}" y="{y}" width="{w_total}" height="{row_h}" fill="#ffffff" '
                f'opacity=".55" rx="3"/>')
        add(svg_text(PAD + cols[0][1] / 2, y + row_h / 2 + 4, b[0], 12, ACCENT, "700", "middle"))
        x = PAD + cols[0][1]
        lines = wrap(b[1], 11.5, cols[1][1] - PAD * 2)
        ly = y + (row_h - len(lines) * LINE_H) / 2 + 12
        for ln in lines:
            add(svg_text(x + PAD, ly, ln, 11.5, INK))
            ly += LINE_H
        x += cols[1][1]
        owner_lines = wrap(dep_label(b[2]), 10.5, cols[2][1] - PAD * 2)
        oy = y + (row_h - len(owner_lines) * LINE_H) / 2 + 12
        for ln in owner_lines:
            add(svg_text(x + PAD, oy, ln, 10.5, MUTED))
            oy += LINE_H
        x += cols[2][1]
        add(svg_text(x + PAD, y + row_h / 2 + 4, b[3], 11, MUTED))
        x += cols[3][1]
        add(svg_text(x + PAD, y + row_h / 2 + 4, b[4], 11, "#2b6cb0", "600"))
        y += row_h
        add(f'<line x1="{PAD}" y1="{y}" x2="{W - PAD}" y2="{y}" stroke="{GRID}" stroke-width="1"/>')

    # 已解决，划掉留档
    for ri, b in enumerate(RESOLVED):
        if ri % 2 == 0:
            add(f'<rect x="{PAD}" y="{y}" width="{w_total}" height="{row_h}" fill="#ffffff" '
                f'opacity=".35" rx="3"/>')
        add(svg_text(PAD + cols[0][1] / 2, y + row_h / 2 + 4, b[0], 12, FAINT, "700", "middle"))
        x = PAD + cols[0][1]
        add(f'<text x="{x + PAD}" y="{y + row_h / 2 + 4}" font-size="11.5" fill="{FAINT}" '
            f'text-decoration="line-through">{esc(b[1])}</text>')
        x += cols[1][1]
        add(svg_text(x + PAD, y + row_h / 2 + 4, b[2], 11, "#2f7d5c", "600"))
        x += cols[2][1]
        add(svg_text(x + PAD, y + row_h / 2 + 4, "—", 11, FAINT))
        x += cols[3][1]
        add(svg_text(x + PAD, y + row_h / 2 + 4, "已解决", 11, FAINT))
        y += row_h
        add(f'<line x1="{PAD}" y1="{y}" x2="{W - PAD}" y2="{y}" stroke="{GRID}" stroke-width="1"/>')

    add(svg_text(PAD + 4, H - 14, "数据源：docs/backlog/gen_backlog_table.py", 10.5, FAINT))
    add("</svg>")
    return "\n".join(out), W, H


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    written = []

    svg, w, h = render_overview()
    p = OUT / "00-总览.svg"
    p.write_text(svg, encoding="utf-8")
    written.append((p, w, h))

    for i, (title, subtitle, rows) in enumerate(TASKS, start=1):
        letter = title.split("·")[0].strip()
        svg, w, h = render_table(title, subtitle, rows)
        p = OUT / f"{i:02d}-{letter}-{title.split('·')[1].strip()}.svg"
        p.write_text(svg, encoding="utf-8")
        written.append((p, w, h))

    svg, w, h = render_blockers()
    p = OUT / "99-阻塞项.svg"
    p.write_text(svg, encoding="utf-8")
    written.append((p, w, h))

    for p, w, h in written:
        print(f"{p.name}  {w} x {h}")
    print(f"共 {len(written)} 张，输出目录 {OUT}")


if __name__ == "__main__":
    main()

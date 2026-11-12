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
    ("编号", 88, "left"),
    ("任务", 236, "left"),
    ("优先级", 60, "center"),
    ("规模", 48, "center"),
    ("建议负责", 140, "left"),
    ("依赖", 92, "left"),
    ("完成标准 / 已完成要点", 700, "left"),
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
# (编号, 任务, 优先级, 规模, 建议负责, 依赖, 完成标准[], 状态)
TASKS: list[tuple] = []


def group(title: str, subtitle: str, rows: list[tuple]) -> tuple:
    TASKS.append((title, subtitle, rows))
    return (title, subtitle, rows)


group(
    "H · 已交付基线",
    "已经跑通、验收过的能力 ｜ 这一组不用再做，作为后续任务的出发点",
    [
        (
            "BL-B-01",
            "契约体系与人话版文档",
            "P0",
            "M",
            "项目管理",
            "—",
            [
                "contracts/ 5 份 JSON Schema + openapi.yaml 全部落库",
                "docs/roles/00–05 五份契约文档 + 五份分工手册成文",
                "每份契约开头有「AI 生成、须协商」的统一说明",
                "契约变更流程写进 00-总览.md（提出→通知→同步落地→告知→验证）",
            ],
            "已完成",
        ),
        (
            "BL-B-02",
            "端到端链路跑通（放映 + 冒险双模式）",
            "P0",
            "L",
            "全员",
            "—",
            [
                "真爬语料 → 清洗切片 → BGE-M3 向量化 → pgvector 入库 → 检索 → DeepSeek 生成",
                "放映模式：MOCK_LLM=1/MOCK_SEARCH=1，零 key、零数据库，fixtures 回放",
                "冒险模式：真 API + 真库，硅基流动 Embedding + DeepSeek 流式生成实测通过",
                "record.py 可把真跑三问录成 fixtures，演示稳定复现",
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
                "GET /api/health 探活不访问数据库；GET /test/hello 课程验收点",
                "GET / 托管 web/dist 静态站点，未构建时给出提示页",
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
                "LangGraph 四节点 rewrite→retrieve→generate→format，已编译上线",
                "官方/社区两路检索，工具调用上限结构性受限（一次最多两路）",
                "rewrite/retrieve/format 为纯函数，可脱离 Web 服务单测",
                "引用编号由同一份 materials 生成，正文 [N] 与 sources 编号同源",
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
            "树洞本地登录与内容读取客户端",
            "P0",
            "M",
            "树洞域负责人",
            "—",
            [
                "login / whoami / logout，支持账密、短信与手机令牌",
                "关键词搜索、正文、评论、讨论串采集（内存模式，不落盘）",
                "会话文件在仓库外，Windows DPAPI 加密，其余系统 0600",
                "已有合成认证测试覆盖，不调真实服务",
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
                "137 项 pytest 全绿，覆盖契约、检索、入库、Agent、SSE、树洞",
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
    ],
)

group(
    "A · 数据与知识库",
    "领地：crawler/<域>/、pipeline/<域>/ ｜ 产物格式遵守契约②，只加不改",
    [
        (
            "BL-D-01",
            "三个数据域的具体认领落定",
            "P0",
            "S",
            "项目管理",
            "—",
            [
                "已完成：8 人认领表已收口，三个数据域已定",
                "待办：00-总览.md §四「认领人」列填上具体姓名",
                "待办：开发计划 B1–B3 / C1 负责人列同步",
                "待办：每人认领后 3 天内群里报备",
            ],
            "进行中",
        ),
        (
            "BL-D-02",
            "教务域：扩到真实可答的规模",
            "P0",
            "M",
            "教务域负责人",
            "BL-D-01",
            [
                "已存 10 篇教务部公开页面（2026-10-03 批）+ 3 篇演示批次",
                "待办：扩到 ≥ 30 篇，覆盖 5 类（选退课/成绩毕业/培养方案/学费奖助/办事流程）",
                "待办：≥ 5 份培养方案 PDF 解析入库，回答「某专业要修哪些课」能给出正文出处",
                "已完成：published_at 不拿抓取时间冒充，页面更新/修订时间单独记",
                "已完成：crawl_log.jsonl 字段完整，失败批次不静默跳过",
                "待办：人工抽查 3 chunk/文档，条件时间链接未被截断",
            ],
            "进行中",
        ),
        (
            "BL-D-03",
            "课程域：结构化课程记录入库",
            "P0",
            "M",
            "课程域负责人",
            "BL-D-01",
            [
                "已完成：course_index 指针层与 course_index.schema.json 落地",
                "待办：按 course.schema.json 产出 CourseRecord，通过 schema 校验",
                "待办：覆盖 ≥ 2 个学期，semester 明确，不混学期",
                "待办：course_index 的 name: null 补全率 100%（manifest 里看补全率）",
                "待办：抽 20 条与官网核对课号/课名/教师/学分",
                "待办：走 ingest_courses 幂等入库，重复执行不产生重复行",
            ],
            "进行中",
        ),
        (
            "BL-D-04",
            "课程域：课程介绍正文进知识库",
            "P1",
            "M",
            "课程域负责人",
            "BL-D-03",
            [
                "≥ 30 门课介绍/大纲进 document+chunk，domain=course",
                "「AI 概论讲什么」这类语义问题能检索到",
                "与结构化记录用 course_id 关联，不重复采集元数据",
            ],
            "未开始",
        ),
        (
            "BL-D-05",
            "树洞域：讨论串进知识库（建议拆三块）",
            "P0",
            "L",
            "树洞域负责人",
            "BL-D-01",
            [
                "已完成：树洞登录/搜索/正文/评论客户端，内存模式不落盘",
                "待办 D-05a 采集落盘：进 data/raw/treehole/，沿用契约①字段",
                "待办 D-05b 匿名化清洗：作者/头像/用户名不落库，保留主帖背景与时间戳",
                "待办 D-05c 经验标注：source_type=community，与官方可区分",
                "待办：≥ 50 个讨论串入库，主帖背景在 chunk 可见",
                "待办：全库检索 username/头像 URL 零命中",
                "待办：access_required=true 在回答与 sources 标注需登录",
                "待办：已删除/无权限帖子不入库且不残留旧内容",
                "待办：用「有同学提到」表述，不概括成「大家都认为」",
            ],
            "进行中",
        ),
        (
            "BL-D-06",
            "联系方式类结构化数据（电话/地点）",
            "P1",
            "M",
            "教务域负责人",
            "BL-D-02",
            [
                "整理 ≥ 20 条部门联系方式（部门/电话/地点/来源 URL）",
                "每条可追到来源链接",
                "与文档分开存放，不混进向量库",
            ],
            "未开始",
        ),
        (
            "BL-D-07",
            "数据更新机制（增量重爬）",
            "P2",
            "M",
            "数据域负责人 ×3",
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
                "增加关键词检索一路（PG 全文 / BM25）",
                "两路结果按稳定规则合并去重，同 chunk 不重复返回",
                "融合策略可配置（权重或 RRF），文档写清默认值",
                "SearchHit 字段不变，新增命中方式不破坏调用方",
                "纯向量 vs 混合跑评测集，Hit@3 有数字对比",
            ],
            "未开始",
        ),
        (
            "BL-R-02",
            "重排（Rerank）",
            "P0",
            "M",
            "RAG 架构",
            "BL-R-01",
            [
                "BGE-reranker 对初筛候选重排，取 Top-3/5",
                "重排服务不可用时降级为不重排并记日志，不让检索整体失败",
                "重排前后 Hit@3、来源正确性有对比记录",
                "检索总耗时不明显超标（目标 ≤ 1 秒，超了说明取舍）",
            ],
            "未开始",
        ),
        (
            "BL-R-03",
            "query_table：结构化精确查询",
            "P0",
            "M",
            "RAG 架构",
            "BL-D-03/06",
            [
                "按契约签名实现，支持 kind=contact / course",
                "课程支持 semester/course_id/name/teacher/department/credits/day_of_week",
                "未知 kind 或非法条件返回参数错误，不自动降级为语义检索",
                "返回含 columns/rows/sources，每行可追来源",
                "与 search 同签名的 fixtures 可用，Agent 不必等真实库",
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
                "按 content_hash 判断，已有的 chunk 不重复调 embedding",
                "报告能看出「新生成多少向量、跳过多少」",
                "chunk 内容变更时正确替换，不留旧版本",
            ],
            "未开始",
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
                "待办：融合/重排后给出可比较的分数（对接 BL-R-01/02）",
                "待办：Agent 侧真正用这些信号做自检（对接 BL-A-03）",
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
                "≥ 5000 chunk / ≥ 500 文档下检索 P95 ≤ 1 秒",
                "索引配置有记录（向量维度、HNSW 参数等），换机器可复现",
            ],
            "未开始",
        ),
    ],
)

group(
    "C · 问答编排",
    "领地：server/agent/、core/llm/ ｜ 依赖方向只准 agent → retrieval → core",
    [
        (
            "BL-A-01",
            "工具注册与工具选择",
            "P0",
            "M",
            "Agent 与提示词",
            "BL-R-03",
            [
                "已完成：search 两路调用（官方 + 社区），上限结构性受限",
                "已完成：检索层记录 query_hash/filter_keys/hit_ids/耗时",
                "待办：query_table 作为带描述的工具注册进框架",
                "待办：Agent 自主选路——精确→query_table，流程→search，体验→社区",
                "待办：工具调用加总超时上限",
            ],
            "进行中",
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
                "待办：检索回来先评估资料能否回答（用 BL-R-05 的信号）",
                "待办：不够时换问法重查（≤ 2 轮），仍不够就明确拒答",
                "待办：拒答时给出建议的官方渠道",
                "待办：补齐拒答场景的回归测试",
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
                "已完成：prompt 写清「资料不足就说不知道」「不得编造」「官方优先于社区经验」",
                "已完成：社区经验要求写成「有同学提到」并说明采样范围",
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
                "历史按最近 4 轮截断，长会话不撑爆上下文",
                "改写失败自动回退原问题，不因它搞挂整条问答",
                "多轮改写已上线并有测试覆盖",
            ],
            "已完成",
        ),
    ],
)

group(
    "D · 对外服务",
    "领地：server/api/、deploy/ ｜ 契约④字段只能加不能删改",
    [
        (
            "BL-S-01",
            "会话持久化与会话接口",
            "P0",
            "M",
            "后端服务",
            "—",
            [
                "会话与消息落库，session_id 真实可用",
                "实现会话列表/新建/历史消息三端点，字段与 openapi.yaml 一致",
                "chat 传 session_id 时消息写入对应会话",
                "同步更新 对外接口-Phase1.md 与联调指南",
                "前端能从服务端恢复历史（对接 BL-W-03）",
            ],
            "未开始",
        ),
        (
            "BL-S-02",
            "分类浏览接口",
            "P1",
            "S",
            "后端服务",
            "BL-D-02",
            [
                "按 department/category/domain 列出文档（标题/摘要/来源 URL/时间）",
                "支持关键词过滤与分页",
                "契约④新增路径，同 PR 更新 openapi 与文档",
            ],
            "未开始",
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
                "待办：模型/检索超时异常统一返回友好提示，服务不崩",
                "待办：日志不记 API key，不落树洞正文等敏感内容（需逐条核查）",
            ],
            "进行中",
        ),
        (
            "BL-S-04",
            "限流与并发",
            "P1",
            "S",
            "后端服务",
            "—",
            [
                "已完成：TokenBucket 进程内限流（20 req/s，突发 60），触发返回 429",
                "已完成：scripts/smoke_concurrent_chat.py 并发冒烟脚本",
                "待办：跑 20 并发留档，确认全部 200/429 且无 5xx，记录 p50/max 耗时",
                "待办：并发结果写进文档（性能需求 ≥ 20 人同时使用）",
            ],
            "进行中",
        ),
        (
            "BL-S-05",
            "上云部署",
            "P0",
            "M",
            "后端服务",
            "BL-D-02/01",
            [
                "服务器一条 docker compose up -d 拉起前端/api/db",
                "生产 .env 与本地模板分离，key 不进仓库",
                "数据卷持久化，重启不丢知识库",
                "有访问地址，全组各自验证过一次",
                "deploy/README.md 写清从零部署步骤",
            ],
            "未开始",
        ),
        (
            "BL-S-06",
            "部署文档与安装包",
            "P1",
            "S",
            "后端服务",
            "BL-S-05",
            [
                "已完成：deploy/README.md 写清 .env 准备、compose 启动、健康检查",
                "已完成：docker-compose 含 db + api，env_file 可选、卷持久化",
                "待办：补一键启动脚本或 Makefile 目标",
                "待办：上云后补常见故障排查章节（对接 BL-S-05）",
            ],
            "进行中",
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
                "正文 [1] 角标锚点跳转到对应来源卡片，已实现",
                "来源卡片展示标题、snippet、可点击原 URL",
                "树洞来源标注「社区讨论 / 个人经验，非官方依据」",
                "access_required 时提示访问原文可能需要登录或权限",
            ],
            "已完成",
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
            "P1",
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
            "P1",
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
    ],
)

group(
    "F · 评测与质量",
    "契约⑤ ｜ 评测集是人工标注资产，进 git ｜ 口径变更须通知全部使用方",
    [
        (
            "BL-E-01",
            "评测集扩到 60+ 题",
            "P0",
            "M",
            "数据域 ×3 出题",
            "BL-D-02/03",
            [
                "已完成：3 道 demo 题入 git（正常检索/拒答/换说法）",
                "待办：三域各 ≥ 20 题，总数 ≥ 60",
                "待办：每题 source_urls 真实可访问，答案要点可从来源核出",
                "待办：覆盖典型问答/换说法/无资料/时间条件/多来源",
                "待办：课程题含精确题与语义题；树洞题含经验归属/官方冲突/过度概括/隐私/已删除",
                "待办：拒答题保留 ≥ 3 道",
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
                "一个命令跑完整套题，输出分域/分层分数（Hit@3、要点覆盖、引用正确、服务表现）",
                "失败用例输出可读报告：哪题、命中什么、错在哪（没查到 vs 查到没用好）",
                "不依赖外部服务即可回放（fixtures 或录制检索结果）",
            ],
            "未开始",
        ),
        (
            "BL-E-03",
            "基线记录",
            "P0",
            "S",
            "项目管理",
            "BL-E-02",
            [
                "有一份可复跑基线（eval/results.md 或等价），含评测集版本/模型/参数",
                "每次改切片/检索/prompt 都留对照，一次只改一个主要变量",
            ],
            "未开始",
        ),
        (
            "BL-E-04",
            "bad case 回流",
            "P1",
            "S",
            "张璐怡 + 郭林科",
            "BL-E-02",
            [
                "确认的 bad case 补成新题，旧题不随意删",
                "修正错题写明原因",
                "不靠删难题或改窄口径造提升，口径变了保留旧结果并重跑",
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
                "11.19：至少 60% 核心功能实现并可演示",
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
                "已完成：认领表已收口（8 人到位，三个域已定）",
                "待办：00-总览.md §六 其余 6 条给出结论并写回（含日期与来源）",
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
                "待办：概要/详细设计、面向对象分析设计文档齐全且与代码一致",
                "待办：测试分析报告（含用例清单、覆盖率说明、缺陷统计）",
                "待办：项目开发总结报告、AI 工具使用报告",
                "待办：12.27 前完成网盘提交，含分工说明与 GitHub 链接",
            ],
            "进行中",
        ),
        (
            "BL-P-04",
            "契约与实现同步核查",
            "P1",
            "S",
            "项目管理",
            "各组 PR",
            [
                "已完成：5 份 schema + openapi 落库，契约测试进 CI",
                "待办：逐个抽查 contracts/ 里的 schema/接口，代码都有实现与测试",
                "待办：docs/roles/01–05 与 contracts/ 无冲突",
                "待办：发现不一致开 issue 挂到责任人",
            ],
            "进行中",
        ),
        (
            "BL-P-05",
            "PR 规范执行",
            "P2",
            "S",
            "项目管理",
            "—",
            [
                "已完成：PR 模板写明契约自检与自测项",
                "已完成：CI 跑 ruff + pytest 作为合并守门",
                "待办：PR 24 小时内有人响应；单 PR ≤ 400 行，超了要求拆分",
                "待办：合并前至少 1 人 approve",
            ],
            "进行中",
        ),
    ],
)

BLOCKERS = [
    ("1", "三个数据域各自由谁负责还没定（人已到位，域未分配）", "BL-D-02~06、BL-E-01", "项目管理召集短会", "本周内"),
    ("2", "course.schema.json 的 semester 与 course_index 去重口径冲突", "BL-D-03、BL-R-03", "RAG + 课程域过会", "本周内"),
    ("3", "树洞域合规边界（登录态/匿名化/能否入库）无全组结论", "BL-D-05", "全组讨论（红线）", "本周内"),
    ("4", "精确查询走 query_table 还是先扩 search 的 filters", "BL-R-03、BL-A-01", "RAG + Agent 互审", "11 月中"),
    ("5", "前端是否要上登录（OpenAPI 有鉴权路径，本期是否必须）", "BL-S-01、BL-W-03", "后端 + 前端 + PM", "11 月中"),
    ("6", "演示数据进 git 的策略与数据量增长后的边界", "数据全组", "PM + 数据组", "11 月中"),
]

# 已解决、划掉留档
RESOLVED = [
    ("7", "Agent 框架选型（LangGraph / LlamaIndex / Pydantic AI）", "已定：LangGraph，骨架已上线"),
    ("8", "契约与代码同步机制（谁改契约谁通知）", "已定：变更流程写进 00-总览.md §一"),
    ("9", "演示模式与冒险模式的切换方式", "已定：MOCK_LLM / MOCK_SEARCH 环境变量开关"),
]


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
        max_lines = 1
        for idx in range(len(COLS)):
            col_w = COLS[idx][1]
            if idx == 6:
                lines = []
                for c in row[6]:
                    lines.extend(wrap(c, body_size, col_w - PAD * 2))
            else:
                lines = wrap(str(row[idx]), body_size, col_w - PAD * 2)
            max_lines = max(max_lines, len(lines))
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
            (("已完成", "#2f7d5c"), ("进行中", P1), ("未开始", "#d8d5d0"))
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
        (code, name, pri, size, owner, dep, cells, status) = row
        h = heights[ri]
        if ri % 2 == 0:
            add(f'<rect x="{PAD}" y="{y}" width="{TABLE_W}" height="{h}" fill="#ffffff" '
                f'opacity=".55" rx="3"/>')

        # 编号
        add(svg_text(PAD + PAD, y + ROW_PAD_Y + 12, code, 11, ACCENT, "700"))
        # 任务名
        add(svg_text(PAD + COLS[0][1] + PAD, y + ROW_PAD_Y + 12, name, 12, INK, "600"))
        # 优先级徽标
        pc = {"P0": P0, "P1": P1, "P2": P2}[pri]
        bx = PAD + COLS[0][1] + COLS[1][1]
        add(f'<rect x="{bx + 9}" y="{y + ROW_PAD_Y + 1}" width="34" height="17" rx="8.5" '
            f'fill="{pc}" opacity=".13"/>')
        add(svg_text(bx + 26, y + ROW_PAD_Y + 13.5, pri, 10, pc, "700", "middle"))
        # 规模
        sx = bx + COLS[2][1]
        add(svg_text(sx + COLS[3][1] / 2, y + ROW_PAD_Y + 13, size, 11, MUTED, "600", "middle"))
        # 负责
        ox = sx + COLS[3][1]
        add(svg_text(ox + PAD, y + ROW_PAD_Y + 13, owner, 11, INK))
        # 依赖
        dx = ox + COLS[4][1]
        add(svg_text(dx + PAD, y + ROW_PAD_Y + 13, dep, 10, FAINT))
        # 完成标准
        cx = dx + COLS[5][1]
        ly = y + ROW_PAD_Y + 11
        for c in cells:
            for j, ln in enumerate(wrap(c, body_size, COLS[6][1] - PAD * 2 - 12)):
                indent = 0 if j == 0 else 12
                add(svg_text(cx + PAD + indent, ly, ("· " if j == 0 else "") + ln, body_size, MUTED))
                ly += LINE_H
        # 状态
        stx = cx + COLS[6][1]
        sc = {"未开始": FAINT, "进行中": P1, "待评审": "#2b6cb0", "已完成": "#2f7d5c"}[status]
        add(svg_text(stx + COLS[7][1] / 2, y + ROW_PAD_Y + 13, status, 11, sc, "600", "middle"))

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
        ("编号", 92, "left"),
        ("任务", 300, "left"),
        ("分组", 140, "left"),
        ("优先级", 62, "center"),
        ("规模", 50, "center"),
        ("建议负责", 150, "left"),
        ("依赖", 100, "left"),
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
    # 排序：已完成 → 进行中 → 未开始；组内保持原顺序
    order = {"已完成": 0, "待评审": 1, "进行中": 2, "未开始": 3}
    rows.sort(key=lambda item: (order.get(item[0][7], 9), item[0][0]))
    counts = Counter(r[7] for r, _ in rows)
    H = title_h + head_h + len(rows) * row_h + 58

    add(f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" '
        f'viewBox="0 0 {W} {H}" font-family="{FONT}">')
    add(f'<rect width="{W}" height="{H}" fill="{BG}"/>')
    add(svg_text(PAD + 4, 40, "PKUAllinOne Backlog 总览", 22, INK, "700"))
    add(svg_text(PAD + 4, 62, "共 %d 项任务 ｜ 优先级：P0 = 12.10 课堂报告前必须，P1 = 交付前必须，P2 = 有余量就做" % len(rows),
                 11.5, MUTED))
    add(svg_text(PAD + 4, 80, "规模 S/M/L 指工作体量而非工期；依赖列写前置任务编号", 11.5, MUTED))

    # 进度条：已完成 / 进行中 / 未开始
    bar_y = 96
    bar_h = 14
    segs = [("已完成", "#2f7d5c"), ("进行中", P1), ("未开始", "#d8d5d0")]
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
                 f"进行中 {counts.get('进行中', 0)} ｜ 未开始 {counts.get('未开始', 0)}）",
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
        code, name, pri, size, owner, dep, _cells, status = r
        if ri % 2 == 0:
            add(f'<rect x="{PAD}" y="{y}" width="{w_total}" height="{row_h}" fill="#ffffff" '
                f'opacity=".55" rx="3"/>')
        add(svg_text(PAD + PAD, y + row_h / 2 + 4, code, 11, ACCENT, "700"))
        x = PAD + cols[0][1]
        add(svg_text(x + PAD, y + row_h / 2 + 4, name, 11.5, INK))
        x += cols[1][1]
        add(svg_text(x + PAD, y + row_h / 2 + 4, gname, 11, MUTED))
        x += cols[2][1]
        pc = {"P0": P0, "P1": P1, "P2": P2}[pri]
        add(f'<rect x="{x + 13}" y="{y + row_h / 2 - 8}" width="34" height="16" rx="8" '
            f'fill="{pc}" opacity=".13"/>')
        add(svg_text(x + 30, y + row_h / 2 + 4, pri, 10, pc, "700", "middle"))
        x += cols[3][1]
        add(svg_text(x + cols[4][1] / 2, y + row_h / 2 + 4, size, 11, MUTED, "600", "middle"))
        x += cols[4][1]
        add(svg_text(x + PAD, y + row_h / 2 + 4, owner, 11, INK))
        x += cols[5][1]
        add(svg_text(x + PAD, y + row_h / 2 + 4, dep, 10, FAINT))
        x += cols[6][1]
        sc = {"未开始": FAINT, "进行中": P1, "待评审": "#2b6cb0", "已完成": "#2f7d5c"}[status]
        add(svg_text(x + cols[7][1] / 2, y + row_h / 2 + 4, status, 11, sc, "600", "middle"))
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
        ("阻塞内容", 470, "left"),
        ("卡住了谁", 250, "left"),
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
        add(svg_text(x + PAD, y + row_h / 2 + 4, b[2], 11, MUTED))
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

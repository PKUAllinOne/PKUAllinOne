"""Agent 的工具面（契约③）：带描述的工具注册 + 统一的执行结果。

依赖方向 agent → retrieval → core（AGENTS.md 红线）：模型只能在下面注册的工具里选，
选工具的判据写在描述里，选错由模型在 ReAct 循环里自己纠正。

`query_table` 的正式实现属于 RAG 岗的 BL-R-03（course / material 建表入库）。
在它落地之前，本模块按契约③的签名直接读契约②的 JSONL 产物（`data/clean/course/`），
落库后把 `_query_table` 换成 `from server.retrieval.table import query_table` 即可，
工具描述、事件与测试都不用改。
"""

from __future__ import annotations

import json
import logging
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from time import perf_counter

from core.config import DATA_DIR
from server.agent.sources import group_by_source
from server.retrieval.search import search
from server.retrieval.types import RetrievalError

logger = logging.getLogger("server.agent.tools")

TOP_K = 3  # 单路语义检索条数
MAX_TABLE_ROWS = 10  # 一次目录查询给模型看的行数上限
MAX_TOOL_CALLS = 3  # 结构性上限：含换问法重查，杜绝无界检索（契约③ §5）

# 参数类错误交给模型改道重试；unavailable / timeout 等系统故障必须原样上抛，
# 由 stream_reply 收敛成 retrieval_unavailable，不能伪装成「没有资料」。
PARAMETER_ERROR_CODES = {"invalid_filter", "invalid_input", "invalid_argument", "unknown_kind"}

COURSE_DIR = DATA_DIR / "clean" / "course"

SEARCH_DESCRIPTION = (
    "在知识库里做语义检索，返回原文片段。用于政策、规定、截止日期、办理条件与流程这类"
    "必须看原文的问题，也用于「这门课讲什么内容」的课程介绍。"
    "不要用它回答学分、教师、上课时间等精确条件，也不要用它列某门课的资料清单。"
)
TABLE_DESCRIPTION = (
    "查结构化的课程与资料目录，返回字段表格与原站链接，不返回正文。"
    "kind=course 问课程本身（课程号、开课院系、收录了多少资料）；"
    "kind=material 问「这门课有哪些往年卷、试卷、笔记、课本、答案」。"
    "目录来自学生共享站 Plib，属学生分享资料，不是官方依据，打开原站需登录。"
)

TOOL_SPECS: list[dict] = [
    {
        "type": "function",
        "function": {
            "name": "search",
            "description": SEARCH_DESCRIPTION,
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string",
                              "description": "完整、独立可检索的问题，不要留「它」「这门课」之类指代"},
                    "domain": {"type": "string", "enum": ["jiaowu-web", "course"],
                               "description": "数据域：教务通知填 jiaowu-web，课程介绍填 course；不确定就留空"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_table",
            "description": TABLE_DESCRIPTION,
            "parameters": {
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "enum": ["course", "material"]},
                    "conditions": {
                        "type": "object",
                        "properties": {
                            "course_id": {"type": "string", "description": "8 位课程号，如 00132321"},
                            "name": {"type": "string",
                                     "description": "课程名称：报完整名称（含 I / II / 实验班）时只返回那门课，"
                                                    "只报一部分时按包含匹配，可能带出同名课程"},
                            "department": {"type": "string", "description": "开课院系"},
                            "type": {"type": "string", "description": "资料类型：试卷 / 笔记 / 课本 / 答案"},
                            "semester": {"type": "string", "description": "学期，如 2023-2024学年第一学期"},
                            "keyword": {"type": "string", "description": "资料标题里的关键词"},
                        },
                    },
                    "sort": {"type": "string", "enum": ["updated", "downloads"],
                             "description": "目录排序，默认 updated"},
                    "limit": {"type": "integer", "description": "最多返回几条，默认 10"},
                },
                "required": ["kind"],
            },
        },
    },
]

TOOL_NAMES = {spec["function"]["name"] for spec in TOOL_SPECS}


@dataclass
class ToolOutcome:
    """一次工具调用的结果：给前端的摘要、给模型的观察文本、进 sources 的资料。"""

    ok: bool
    summary: str
    count: int
    detail: str = ""
    materials: list[dict] = field(default_factory=list)

    def as_observation(self) -> str:
        """写回对话的 tool 消息：只给结论和紧凑明细，不灌原文。"""
        return self.detail or self.summary


def run_tool(name: str, args: dict, request_id: str = "") -> ToolOutcome:
    """执行一次工具调用；参数问题变成 ok=False 让模型改道，系统故障继续上抛。"""
    start = perf_counter()
    if name not in TOOL_NAMES:
        return ToolOutcome(False, f"没有注册这个工具：{name}", 0)
    args = args if isinstance(args, dict) else {}
    try:
        outcome = {"search": _run_search, "query_table": _run_query_table}[name](args)
    except RetrievalError as exc:
        if exc.code in PARAMETER_ERROR_CODES:
            logger.info("request_id=%s tool=%s rejected condition_keys=%s code=%s",
                        request_id or "-", name, sorted(args.get("conditions") or args), exc.code)
            return ToolOutcome(False, f"工具参数不被支持：{exc.message}", 0)
        raise
    # 契约③ §5：每次调用的参数、条数和耗时进日志，坏例子能按 request_id 追回来
    logger.info("request_id=%s tool=%s args=%s ok=%s count=%d duration_ms=%.1f",
                request_id or "-", name, json.dumps(args, ensure_ascii=False)[:200],
                outcome.ok, outcome.count, (perf_counter() - start) * 1000)
    return outcome


# ---------- search ----------


def _misplaced_args(args: dict, allowed: set[str], hint: str) -> ToolOutcome | None:
    """顶层多余参数不能静默忽略：条件被丢掉，查询会退化成全表。

    真实事故：模型把 course_id 直接挂在 args 上，conditions 为空，于是"共匹配 1929 条"，
    回答变成了"查不到高等代数（I）的往年卷"。报参数错误它下一轮就会改对。
    """
    extra = sorted(set(args) - allowed)
    if not extra:
        return None
    return ToolOutcome(False, f"参数 {', '.join(extra)} 放错了层级：{hint}", 0)


def _run_search(args: dict) -> ToolOutcome:
    misplaced = _misplaced_args(args, {"query", "domain"},
                                "search 顶层只有 query 和 domain")
    if misplaced:
        return misplaced
    query = str(args.get("query") or "").strip()
    if not query:
        return ToolOutcome(False, "检索问题不能为空", 0)
    domain = str(args.get("domain") or "").strip()
    hits = list(search(query, top_k=TOP_K, filters={"domain": domain} if domain else None))
    materials = group_by_source(hits)
    if not materials:
        hint = "（检索为空：可以换个问法再查一次；问资料清单请改用 query_table）"
        return ToolOutcome(True, "没有找到相关资料", 0, detail=hint)
    listing = "\n".join(f"- {m['label']}《{m['title']}》：{m['snippet']}" for m in materials)
    return ToolOutcome(True, f"查到 {len(materials)} 份资料", len(materials),
                       detail=f"命中的资料：\n{listing}", materials=materials)


# ---------- query_table ----------


def _run_query_table(args: dict) -> ToolOutcome:
    kind = str(args.get("kind") or "").strip()
    fields = "、".join(sorted(CONDITION_FIELDS.get(kind, ())))
    misplaced = _misplaced_args(
        args, {"kind", "conditions", "sort", "limit"},
        f"过滤条件要放进 conditions{'（可用：' + fields + '）' if fields else ''}，"
        "顶层只有 kind/conditions/sort/limit")
    if misplaced:
        return misplaced
    conditions = args.get("conditions") or {}
    if not isinstance(conditions, dict):
        return ToolOutcome(False, "conditions 必须是对象", 0)
    limit = max(1, min(int(args.get("limit") or MAX_TABLE_ROWS), MAX_TABLE_ROWS))
    result = _query_table(kind, conditions, limit=limit, sort=str(args.get("sort") or "updated"))
    rows = result["rows"]
    if not rows:
        return ToolOutcome(True, f"{kind} 目录里没有匹配的记录", 0,
                           detail="（精确查询没有命中：条件可能过窄，或该类数据本期尚未采集）")

    columns = result["columns"]
    table = "\n".join([" | ".join(columns)] +
                      [" | ".join(str(row.get(column) or "") for column in columns) for row in rows])
    label = "份资料" if kind == "material" else "门课程"
    note = ""
    if kind == "material":
        names = {row.get("course_name") for row in rows if row.get("course_name")}
        if result.get("matched") == "fuzzy" and len(names) > 1:
            note = f"，跨 {len(names)} 门同名课程，按 course_name 区分清楚再答"
    return ToolOutcome(True, f"找到 {len(rows)} {label}（共匹配 {result['total']} 条{note}）", len(rows),
                       detail=f"查询结果：\n{table}",
                       materials=[_catalog_material(kind, conditions, result)])


def _catalog_material(kind: str, conditions: dict, result: dict) -> dict:
    """把表格结果拼成一份资料块——正文 [N] 与 sources 同源生成（契约④ §3）。"""
    rows = result["rows"]
    course_name = result.get("course_name") or next(
        (row.get("course_name") or row.get("name") for row in rows
         if row.get("course_name") or row.get("name")), "")
    course_id = result.get("course_id") or next(
        (row.get("course_id") for row in rows if row.get("course_id")), "")
    others = len({row.get("course_name") or row.get("name") or "" for row in rows})
    suffix = f"等 {others} 门课" if result.get("matched") == "fuzzy" and others > 1 else ""
    if kind == "material" and course_name:
        title = f"《{course_name}》{suffix}资料目录（Plib 收录 {result['total']} 条）"
    else:
        title = f"课程目录（{result['total']} 条记录）"
    # 来源链接指向课程页而不是某一条资料：一次目录查询的依据是这份目录本身
    url = (result.get("course_url") or rows[0].get("source_url") or "https://e.pkuhub.cn/") if rows \
        else "https://e.pkuhub.cn/"
    lines = [
        "、".join(filter(None, [
            str(row.get("title") or row.get("name") or ""),
            f"类型 {row.get('type')}" if row.get("type") else "",
            f"学期 {row.get('semester')}" if row.get("semester") else "",
            f"下载 {row.get('downloads')}" if row.get("downloads") is not None else "",
            str(row.get("source_url") or ""),
        ]))
        for row in rows
    ]
    body = "\n".join("- " + line for line in lines if line)
    return {
        "citation_id": "",
        "title": title,
        "url": url,
        "snippet": f"共 {result['total']} 条记录，本次列出 {len(rows)} 条",
        "source_type": "community",
        "label": "学生分享资料",
        "doc_id": f"plib-catalog-{course_id or course_name or kind}",
        "chunk_id": None,  # 目录条目不是 chunk，靠 doc_id + 条件追溯（契约③ §2）
        "section_path": f"Plib > {course_name}" if course_name else "Plib",
        "published_at": None,
        "access_required": True,  # 原站需登录，前端据此提示（契约④ §3）
        "text": (f"查询条件：{json.dumps(conditions, ensure_ascii=False)}\n"
                 f"来源：Plib 学生共享资料站，需登录打开，内容请自行鉴别。\n{body}"),
    }


# ---------- 结构化索引（契约②课程域产物） ----------


def _norm(value) -> str:
    text = unicodedata.normalize("NFKC", str(value or "")).lower()
    return re.sub(r"[\s（）()【】\[\]、,，.。:：;；\-—_/]+", "", text)


def _contains(value, needle) -> bool:
    return _norm(needle) in _norm(value)


def _digits(value) -> str:
    return re.sub(r"\D", "", str(value or ""))


def _semester_matches(value, wanted: str) -> bool:
    """学期写法不统一（2023-2024学年第一学期 / 2023秋），先整体包含，再退到年份集合包含。"""
    if _contains(value, wanted):
        return True
    years = set(re.findall(r"20\d{2}", str(wanted)))
    return bool(years) and years <= set(re.findall(r"20\d{2}", str(value or "")))


class Catalog:
    """课程域 JSONL 的内存索引：551 个课程分组、1929 条资料元数据，读一次后纯内存过滤。

    分组以 `courses.jsonl` 的 `material_ids` 为准，不是以资料上的 course_id 为准：
    Plib 有 67 组（讲座合集、全校课表这类）没有 8 位课程号，按课程号索引会整组丢掉。
    """

    def __init__(self, courses: list[dict], materials: list[dict]):
        self.materials = [row for row in materials if row.get("material_id")]
        self.by_material = {row["material_id"]: row for row in self.materials}
        self.groups: dict[str, dict] = {}
        self.group_of_material: dict[str, str] = {}
        for row in courses:
            key = group_key(row)
            if not key:
                continue
            self.groups[key] = row
            for material_id in row.get("material_ids") or []:
                self.group_of_material.setdefault(material_id, key)

    def rows_of(self, key: str) -> list[dict]:
        listed = self.groups.get(key, {}).get("material_ids") or []
        return [self.by_material[mid] for mid in listed if mid in self.by_material]

    def department_of(self, key: str) -> str:
        for row in self.rows_of(key):
            if row.get("department"):
                return str(row["department"])
        return ""

    def url_of(self, key: str) -> str:
        group = self.groups.get(key, {})
        return group.get("source_course_url") or f"https://e.pkuhub.cn/course/{group.get('course_id') or key}"


def group_key(course: dict) -> str:
    """分组的稳定键：优先 8 位课程号，没有就退回 Plib 课程页链接，再退回名称。"""
    return str(course.get("course_id") or course.get("source_course_url")
               or course.get("name") or "")


def _read_jsonl(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


_catalog: Catalog | None = None


def load_catalog(refresh: bool = False) -> Catalog:
    global _catalog
    if _catalog is None or refresh:
        _catalog = Catalog(_read_jsonl(COURSE_DIR / "courses.jsonl"),
                           _read_jsonl(COURSE_DIR / "materials.jsonl"))
    return _catalog


CONDITION_FIELDS = {
    # 契约③ §2 里的 teacher/credits/day_of_week 等条件等开课数据接入后补进来；
    # 现在课程域产物只有课程号、名称、院系和资料元数据，多余的条件直接报参数错误。
    "course": {"course_id", "name", "department"},
    "material": {"course_id", "name", "department", "type", "semester", "keyword"},
}


def _query_table(kind: str, conditions: dict, limit: int = MAX_TABLE_ROWS,
                 sort: str = "updated") -> dict:
    """契约③ §2 的精确查询：未知 kind / 未知条件报参数错误，绝不降级成语义检索。"""
    if kind not in CONDITION_FIELDS:
        raise RetrievalError("unknown_kind", f"未登记的表类型 {kind!r}，本期只有 course / material")
    unknown = sorted(set(conditions) - CONDITION_FIELDS[kind])
    if unknown:
        raise RetrievalError("invalid_filter", f"{kind} 暂不支持这些条件：{'、'.join(unknown)}")
    if sort not in ("updated", "downloads"):
        raise RetrievalError("invalid_filter", f"不支持的排序 {sort!r}，只能用 updated / downloads")

    catalog = load_catalog()
    return _query_courses(catalog, conditions, limit) if kind == "course" \
        else _query_materials(catalog, conditions, limit, sort)


def _match_course(catalog: Catalog, key: str, conditions: dict) -> bool:
    group = catalog.groups[key]
    if conditions.get("course_id") and str(group.get("course_id") or "") != _digits(conditions["course_id"]):
        return False
    if conditions.get("name") and not _contains(group.get("name"), conditions["name"]):
        return False
    if conditions.get("department"):
        wanted = conditions["department"]
        if not any(_contains(value, wanted) for value in
                   (catalog.department_of(key), group.get("department"))):
            return False
    return True


def _query_courses(catalog: Catalog, conditions: dict, limit: int) -> dict:
    keys = [key for key in catalog.groups if _match_course(catalog, key, conditions)]
    rows = [{
        "course_id": str(catalog.groups[key].get("course_id") or ""),
        "name": str(catalog.groups[key].get("name") or ""),
        "department": catalog.department_of(key),
        "material_count": len(catalog.rows_of(key)),
        "source_url": catalog.url_of(key),
    } for key in keys]
    matched = "fuzzy"
    if conditions.get("name"):
        target = _norm(conditions["name"])
        exact = [row for row in rows if _norm(row["name"]) == target]
        if exact:
            rows, matched = exact, "exact"
    rows.sort(key=lambda row: (-row["material_count"], row["name"]))
    top_id = _dominant([row["course_id"] for row in rows])
    return {"kind": "course",
            "columns": ["course_id", "name", "department", "material_count", "source_url"],
            "rows": rows[:limit], "total": len(rows), "matched": matched,
            "course_name": _dominant([row["name"] for row in rows]),
            "course_id": top_id,
            "course_url": catalog.url_of(top_id) if top_id else ""}


def _dominant(values: list[str]) -> str:
    """命中行里最多的那个值：目录标题和来源链接按它定，不能取排序后的第一行。"""
    counts: dict[str, int] = {}
    for value in values:
        if value:
            counts[value] = counts.get(value, 0) + 1
    return max(counts, key=counts.get) if counts else ""


def _query_materials(catalog: Catalog, conditions: dict, limit: int, sort: str) -> dict:
    course_id = _digits(conditions.get("course_id")) if conditions.get("course_id") else ""
    rows = []
    for row in catalog.materials:
        if course_id and row.get("course_id") != course_id:
            continue
        if conditions.get("name") and not _contains(row.get("course_name"), conditions["name"]):
            continue
        if conditions.get("department") and not _contains(row.get("department"), conditions["department"]):
            continue
        if conditions.get("type") and not _contains(row.get("type"), conditions["type"]):
            continue
        if conditions.get("semester") and not _semester_matches(row.get("semester"), conditions["semester"]):
            continue
        if conditions.get("keyword") and not _contains(row.get("title"), conditions["keyword"]):
            continue
        rows.append(row)

    matched = "fuzzy"
    if conditions.get("name"):
        target = _norm(conditions["name"])
        exact = [row for row in rows if _norm(row.get("course_name")) == target]
        if exact:
            rows, matched = exact, "exact"  # 报了完整课名就只要这门课

    if sort == "downloads":
        rows.sort(key=lambda row: (int(row.get("downloads") or 0), str(row.get("material_id") or "")),
                  reverse=True)
    else:
        rows.sort(key=lambda row: (str(row.get("updated_at") or ""), str(row.get("material_id") or "")),
                  reverse=True)
    columns = ["course_id", "course_name", "title", "type", "semester", "downloads", "source_url"]
    # 标题与来源链接按命中最多的那个课程分组定，不取排序后的第一行：
    # 目录查询的依据是「哪门课的目录」，第一行只是分页的副产品。
    top_key = _dominant([catalog.group_of_material.get(row["material_id"], "") for row in rows])
    top_group = catalog.groups.get(top_key, {})
    return {"kind": "material", "columns": columns,
            "rows": [{column: row.get(column) for column in columns} for row in rows[:limit]],
            "total": len(rows), "matched": matched,
            "course_name": str(top_group.get("name") or ""),
            "course_id": str(top_group.get("course_id") or ""),
            "course_url": catalog.url_of(top_key) if top_key else ""}

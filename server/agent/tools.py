"""Agent 工具适配层：只调用 retrieval 的正式接口，不直接读数据或数据库。"""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass, field
from time import perf_counter

from core import budget
from server.agent.sources import group_by_source
from server.retrieval.search import search
from server.retrieval.table import query_table
from server.retrieval.types import RetrievalError

logger = logging.getLogger("server.agent.tools")
TOP_K = 3
MAX_TABLE_ROWS = 10
MAX_TOOL_CALLS = 3
PARAMETER_ERROR_CODES = {"invalid_filter", "invalid_input", "invalid_argument", "unknown_kind",
                         "invalid_query", "invalid_top_k"}
SEARCH_DESCRIPTION = (
    "在知识库里做语义检索，返回原文片段。用于政策、规定、截止日期、办理条件与流程，"
    "也用于这门课讲什么内容的课程介绍。不要用它回答学分、教师、上课时间等精确条件，"
    "也不要用它列资料清单。课程域默认学生分享元数据，不是官方政策依据。"
)
TABLE_DESCRIPTION = (
    "查结构化课程与资料元数据，返回真实字段与原站链接，不下载资料正文。"
    "kind=course默认查catalog资源目录；含semester/teacher/credits/课表条件时查offering正式开课记录。"
    "目前正式开课数据可能未提供，空结果不能从资料标题猜教师学分学期。"
    "kind=material查往年卷、试卷、笔记、资料介绍。Plib是学生分享，不是官方依据，原站需登录。"
)
CONDITIONS = {
    "course_id": {"type": "string", "description": "课程号，保持前导零"},
    "material_id": {"type": "string", "description": "资料稳定ID，如 plib:2138"},
    "name": {"type": "string", "description": "完整课程名称精确优先，部分名称包含匹配"},
    "department": {"type": "string"}, "type": {"type": "string"},
    "semester": {"type": "string", "description": "明确学期，如2025秋或2025-2026学年第一学期"},
    "teacher": {"type": "string"}, "credits": {"type": "number", "minimum": 0},
    "record_type": {"type": "string", "enum": ["catalog", "offering"]},
    "day_of_week": {"type": "integer", "minimum": 1, "maximum": 7},
    "start_section": {"type": "integer", "minimum": 1},
    "end_section": {"type": "integer", "minimum": 1},
    "keyword": {"type": "string"}, "description": {"type": "string"},
    "include_description": {"type": "boolean"},
}
TOOL_SPECS = [
    {"type": "function", "function": {
        "name": "search", "description": SEARCH_DESCRIPTION,
        "parameters": {"type": "object", "additionalProperties": False,
                       "properties": {"query": {"type": "string"},
                                      "domain": {"type": "string", "enum": ["jiaowu-web", "course"]}},
                       "required": ["query"]}}},
    {"type": "function", "function": {
        "name": "query_table", "description": TABLE_DESCRIPTION,
        "parameters": {"type": "object", "additionalProperties": False,
                       "properties": {"kind": {"type": "string", "enum": ["course", "material"]},
                                      "conditions": {"type": "object", "additionalProperties": False,
                                                     "properties": CONDITIONS},
                                      "sort": {"type": "string", "enum": ["updated", "downloads", "name", "credits"]},
                                      "limit": {"type": "integer", "minimum": 1, "maximum": MAX_TABLE_ROWS}},
                       "required": ["kind"]}}},
]
TOOL_NAMES = {spec["function"]["name"] for spec in TOOL_SPECS}


@dataclass
class ToolOutcome:
    ok: bool
    summary: str
    count: int
    detail: str = ""
    materials: list[dict] = field(default_factory=list)

    def as_observation(self):
        return self.detail or self.summary


def _misplaced_args(args, allowed, hint):
    extra = sorted(set(args) - allowed)
    return ToolOutcome(False, f"参数 {', '.join(extra)} 放错了层级：{hint}", 0) if extra else None


def run_tool(name: str, args: dict, request_id: str = "", *, deadline=None, stop=None,
             status_callback=None):
    start = perf_counter()
    if name not in TOOL_NAMES:
        return ToolOutcome(False, f"没有注册这个工具：{name}", 0)
    if not isinstance(args, dict):
        return ToolOutcome(False, "工具参数必须是对象", 0)
    controls = {"deadline": deadline, "stop": stop}
    try:
        function = (lambda: _run_search(args, **controls, status_callback=status_callback)) if name == "search" else (
            lambda: _run_query_table(args, **controls))
        outcome = budget.call(function, **controls)
    except (TimeoutError, InterruptedError) as exc:
        raise RetrievalError("cancelled" if isinstance(exc, InterruptedError) else "timeout",
                             "工具调用预算已结束", True) from exc
    except RetrievalError as exc:
        if exc.code not in PARAMETER_ERROR_CODES:
            raise
        outcome = ToolOutcome(False, f"工具参数不被支持：{exc.message}", 0)
    logger.info("request_id=%s tool=%s parameter_keys=%s ok=%s count=%d duration_ms=%.1f",
                request_id or "-", name, sorted(args), outcome.ok, outcome.count,
                (perf_counter() - start) * 1000)
    return outcome


def _run_search(args, *, deadline=None, stop=None, status_callback=None):
    misplaced = _misplaced_args(args, {"query", "domain"}, "search 顶层只有 query 和 domain")
    if misplaced:
        return misplaced
    query = args.get("query")
    if not isinstance(query, str) or not query.strip():
        return ToolOutcome(False, "检索问题不能为空", 0)
    domain = args.get("domain")
    if domain is not None and domain not in {"course", "jiaowu-web"}:
        return ToolOutcome(False, "检索域必须为 course / jiaowu-web", 0)
    controls = {"deadline": deadline, "stop": stop} if deadline is not None or stop is not None else {}
    if status_callback is not None:
        controls["status_callback"] = status_callback
    hits = list(search(query, top_k=TOP_K, filters={"domain": domain} if domain else None, **controls))
    materials = group_by_source(hits)
    if not materials:
        return ToolOutcome(True, "没有找到相关资料", 0,
                           "可以换个问法重查；问资料清单请改用 query_table。")
    listing = "\n".join(f"- {m['label']}《{m['title']}》：{m['text']}" for m in materials)
    return ToolOutcome(True, f"查到 {len(materials)} 份资料", len(materials), listing, materials)


def _run_query_table(args, *, deadline=None, stop=None):
    misplaced = _misplaced_args(args, {"kind", "conditions", "sort", "limit"},
                                "过滤条件要放进 conditions")
    if misplaced:
        return misplaced
    kind = args.get("kind")
    conditions = args.get("conditions", {})
    limit = args.get("limit", MAX_TABLE_ROWS)
    if not isinstance(conditions, dict):
        return ToolOutcome(False, "conditions 必须是对象", 0)
    if type(limit) is not int or not 1 <= limit <= MAX_TABLE_ROWS:
        return ToolOutcome(False, f"limit 必须为 1 到 {MAX_TABLE_ROWS} 的整数", 0)
    result = query_table(kind, conditions, limit=limit, sort=args.get("sort"),
                         deadline=deadline, stop=stop)
    rows = result["rows"]
    if not rows:
        return ToolOutcome(True, "没有匹配的结构化记录", 0,
                           f"{result['record_type']} 没有匹配记录，可能条件过窄或尚未采集。"
                           "不能从资料标题推断教师、学分、正式开课学期或试卷正文。")
    table = "\n".join([" | ".join(result["columns"])] + [
        " | ".join(json.dumps(row.get(column), ensure_ascii=False) for column in result["columns"])
        for row in rows])
    names = {r.get("course_name") or r.get("name") for r in rows}
    note = f"，跨 {len(names)} 门同名课程，按 course_name 区分" if len(names) > 1 else ""
    summary = f"找到 {len(rows)} 条{result['record_type']}记录（共匹配 {result['total']} 条{note}）"
    return ToolOutcome(True, summary, len(rows), f"{summary}\n{table}",
                       [_row_material(kind, result["record_type"], row) for row in rows])


_SNIPPET_FIELDS = (("name", "课程"), ("course_name", "课程"), ("department", "院系"), ("type", "类型"),
                   ("course_type", "类型"), ("semester", "学期"), ("teacher", "教师"),
                   ("teachers", "教师"), ("credits", "学分"), ("material_count", "资料数"))


def _row_snippet(row, fallback):
    """来源卡片用可读摘要；字段缺失时不补造，全缺才退回原始 JSON 截断。"""
    parts, seen = [], set()
    for key, label in _SNIPPET_FIELDS:
        value = row.get(key)
        if value in (None, "", []) or label in seen:
            continue
        if isinstance(value, list):
            items = [str(item) for item in value if item not in (None, "")]
            if not items:
                continue
            value = "、".join(items)
        seen.add(label)
        parts.append(f"{label}：{value}")
    return "；".join(parts)[:180] if parts else fallback[:180]


def _row_material(kind, record_type, row):
    """每行引用真实来源，不能将不同课程或来源性质挂到一个代表链接上。"""
    url = row["source_url"]
    identity = row.get("material_id") or row.get("catalog_id") or (
        str(row.get("course_id")) + ":" + str(row.get("semester")))
    source_type = row.get("source_type", "community")
    access_required = bool(row.get("access_required", True))
    text = json.dumps(row, ensure_ascii=False, sort_keys=True)
    title = row.get("title") or row.get("name") or "课程记录"
    return {"citation_id": "", "title": title, "url": url, "snippet": _row_snippet(row, text),
            "source_type": source_type, "published_at": row.get("published_at"),
            "access_required": access_required,
            "doc_id": f"{kind}-{record_type}-{hashlib.sha256(identity.encode()).hexdigest()[:20]}",
            "chunk_id": None, "section_path": f"结构化查询 > {record_type}",
            "text": f"记录类型：{record_type}\n来源：{source_type}；"
                    f"原站{'需登录' if access_required else '公开'}，学生资料请自行鉴别。\n{text}"}

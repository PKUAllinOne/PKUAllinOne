"""结构化元数据查询：在线只读 PostgreSQL，Index 仅供纯过滤和离线测试。"""

from __future__ import annotations

import json
import math
import re
import unicodedata
from collections import Counter
from copy import deepcopy
from dataclasses import asdict, dataclass
from pathlib import Path
from time import monotonic

from jsonschema import Draft202012Validator, FormatChecker, ValidationError

from core.db import connect, init_schema, psycopg
from server.retrieval.types import RetrievalError

CONTRACTS = Path(__file__).resolve().parents[2] / "contracts"
TABLES = {
    "catalog": ("course_catalog", ("catalog_id",), "course-catalog"),
    "offering": ("course_offerings", ("course_id", "semester"), "course"),
    "material": ("material_catalog", ("material_id",), "material"),
}
OFFERING_FIELDS = {"semester", "teacher", "credits", "day_of_week", "start_section", "end_section"}
CONDITION_FIELDS = {
    "course": {"course_id", "name", "department", "record_type"} | OFFERING_FIELDS,
    "material": {"material_id", "course_id", "name", "department", "type", "semester",
                 "keyword", "description", "include_description"},
}
MATERIAL_EXTRA = {
    "provider", "description", "checked_at", "source_updated_at", "content_hash", "index_status",
    "metadata_only", "knowledge_access", "visibility", "deleted", "restricted", "status",
    "catalog_id",
}


def _norm(value):
    return re.sub(r"[\s（）()【】\[\]、,，.。:：;；\-—_/]+", "",
                  unicodedata.normalize("NFKC", str(value or "")).lower())


def normalize_semester(value):
    """学期必须整体匹配；春季按前一年学年归属，绝不只比较年份。"""
    text = unicodedata.normalize("NFKC", str(value or "")).strip().lower()
    text = re.sub(r"\s+", "", text)
    full = re.fullmatch(r"(\d{4})[-—/](\d{4})(?:学年)?(?:第)?([一二三123])学期", text)
    if full:
        year, following, term = full.groups()
        if int(following) != int(year) + 1:
            raise RetrievalError("invalid_filter", "学年必须为相邻年份")
        return f"{year}-{following}:{ {'一': 1, '二': 2, '三': 3}.get(term, term)}"
    season = re.fullmatch(r"(\d{4})[-/]?(秋(?:季)?|春(?:季)?|夏(?:季)?|autumn|fall|spring|summer)", text)
    if season:
        year, part = season.groups()
        autumn = part in {"秋", "秋季", "autumn", "fall"}
        start = int(year) if autumn else int(year) - 1
        term = 1 if autumn else (3 if part in {"夏", "夏季", "summer"} else 2)
        return f"{start}-{start + 1}:{term}"
    raise RetrievalError("invalid_filter", "学期须明确学年和学期，或使用 2025秋 / 2026春")


def _semester_matches(value, wanted):
    try:
        return normalize_semester(value) == normalize_semester(wanted)
    except RetrievalError:
        return False


def _inputs(kind, conditions, limit, sort):
    if not isinstance(kind, str) or kind not in CONDITION_FIELDS:
        raise RetrievalError("unknown_kind", "表类型只能为 course / material")
    if not isinstance(conditions, dict):
        raise RetrievalError("invalid_filter", "conditions 必须为对象")
    if set(conditions) - CONDITION_FIELDS[kind]:
        raise RetrievalError("invalid_filter", "存在不支持的查询条件")
    if type(limit) is not int or not 1 <= limit <= 200:
        raise RetrievalError("invalid_argument", "limit 必须为 1 到 200 的整数")
    sort = sort or "updated"
    allowed_sorts = {"updated", "name"} | ({"downloads"} if kind == "material" else {"credits"})
    if not isinstance(sort, str) or sort not in allowed_sorts:
        raise RetrievalError("invalid_filter", "不支持该排序字段")
    for key, value in conditions.items():
        if key == "include_description":
            if type(value) is not bool:
                raise RetrievalError("invalid_filter", "include_description 必须为布尔值")
        elif key in {"credits", "day_of_week", "start_section", "end_section"}:
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise RetrievalError("invalid_filter", f"{key} 必须为有限数值")
            if key == "credits" and value < 0:
                raise RetrievalError("invalid_filter", "学分不能为负数")
            if key != "credits" and (type(value) is not int or value < 1 or
                                      (key == "day_of_week" and value > 7)):
                raise RetrievalError("invalid_filter", "星期或节次超出有效范围")
        elif not isinstance(value, str) or not value.strip():
            raise RetrievalError("invalid_filter", f"{key} 必须为非空字符串")
    if "semester" in conditions:
        normalize_semester(conditions["semester"])
    if conditions.get("start_section", 1) > conditions.get("end_section", float("inf")):
        raise RetrievalError("invalid_filter", "开始节次不能晚于结束节次")
    record_type = "material" if kind == "material" else conditions.get("record_type")
    if kind == "course":
        if record_type is not None and record_type not in {"catalog", "offering"}:
            raise RetrievalError("invalid_filter", "record_type 只能为 catalog / offering")
        has_offering = bool(OFFERING_FIELDS & conditions.keys())
        if record_type == "catalog" and has_offering:
            raise RetrievalError("invalid_filter", "目录没有开课字段，须查询 offering")
        record_type = record_type or ("offering" if has_offering else "catalog")
        if sort == "credits" and record_type != "offering":
            raise RetrievalError("invalid_filter", "目录没有学分可排序")
    return record_type, sort


def _public(row):
    extra = row.get("extra") or {}
    return (
        row.get("source_type") in {"official", "community"}
        and extra.get("knowledge_access") == "public"
        and row.get("knowledge_access", "public") == "public"
        and all(not part.get("deleted") and not part.get("restricted")
                and part.get("visibility", "public") == "public"
                and part.get("status") not in {"personal", "restricted", "deleted"}
                and part.get("index_status") not in {"personal", "restricted", "deleted", "missing"}
                for part in (row, extra))
    )


def _check_budget(deadline, stop):
    stopped = stop.is_set() if hasattr(stop, "is_set") else stop() if callable(stop) else bool(stop)
    if stopped:
        raise RetrievalError("cancelled", "结构化查询已取消")
    if deadline is not None and monotonic() >= deadline:
        raise RetrievalError("timeout", "结构化查询超时", True)


def _statement_budget(cur, deadline, stop):
    _check_budget(deadline, stop)
    milliseconds = 10000 if deadline is None else max(1, min(10000, int((deadline - monotonic()) * 1000)))
    cur.execute("SELECT set_config('statement_timeout', %s, true)", (str(milliseconds),))


class Index:
    def __init__(self, course_catalog, materials, course_offerings=None):
        self.courses = deepcopy(course_catalog)
        self.materials = deepcopy(materials)
        self.offerings = deepcopy(course_offerings or [])
        self.groups = {row["catalog_id"]: row for row in self.courses}
        self.group_of_material = {mid: row["catalog_id"] for row in self.courses
                                  for mid in row.get("material_ids", [])}

    def query_table(self, kind, conditions, limit=20, sort=None, user_context=None, *, deadline=None, stop=None):
        record_type, sort = _inputs(kind, conditions, limit, sort)
        _check_budget(deadline, stop)
        source = self.materials if kind == "material" else (
            self.offerings if record_type == "offering" else self.courses)
        source = [row for row in source if _public(row)]
        name_field = "course_name" if kind == "material" else "name"
        matched = "exact"
        # 名称精确优先在其他过滤之前确定，不能因精确课无试卷而串到 II 等课程。
        if "name" in conditions:
            exact = [r for r in source if _norm(r.get(name_field)) == _norm(conditions["name"])]
            matched = "exact" if exact else "fuzzy"
            source = exact or [r for r in source if _norm(conditions["name"]) in _norm(r.get(name_field))]
        selected = []
        for row in source:
            _check_budget(deadline, stop)
            if any(str(row.get(key) or "") != conditions[key] for key in ("course_id", "material_id")
                   if key in conditions):
                continue
            if any(_norm(conditions[key]) not in _norm(row.get(key)) for key in ("department", "type")
                   if key in conditions):
                continue
            if "semester" in conditions and not _semester_matches(row.get("semester"), conditions["semester"]):
                continue
            if "teacher" in conditions and not any(_norm(t) == _norm(conditions["teacher"])
                                                    for t in row.get("teachers", [])):
                continue
            if "credits" in conditions and row.get("credits") != conditions["credits"]:
                continue
            schedule = {key: conditions[key] for key in ("day_of_week", "start_section", "end_section")
                        if key in conditions}
            if schedule and not any(all(s.get(k) == v for k, v in schedule.items())
                                    for s in row.get("schedule", [])):
                continue
            if "keyword" in conditions and _norm(conditions["keyword"]) not in _norm(row.get("title")):
                continue
            if "description" in conditions and _norm(conditions["description"]) not in _norm(
                    row.get("extra", {}).get("description")):
                continue
            selected.append(row)
        if sort in {"downloads", "credits"}:
            selected.sort(key=lambda r: (r.get(sort) is not None, r.get(sort) or 0), reverse=True)
        elif sort == "name":
            selected.sort(key=lambda r: (r.get(name_field) or "", r.get("catalog_id", r.get("material_id", ""))))
        else:
            selected.sort(key=lambda r: (r.get("updated_at") or "", r.get("catalog_id", r.get("material_id", ""))), reverse=True)
        base = (["course_id", "course_name", "title", "type", "semester", "downloads", "source_url"]
                if kind == "material" else ["course_id", "name", "department", "source_url"])
        optional = (["material_id", "department", "uploader", "published_at"] if kind == "material" else
                    ["semester", "teachers", "credits", "course_type", "prerequisites", "schedule", "description_url"]
                    if record_type == "offering" else ["catalog_id", "material_ids"])
        optional += ["source_type", "access_required", "updated_at"]
        columns = base + [key for key in optional if any(key in row for row in selected)]
        if kind == "material" and (conditions.get("include_description") or "description" in conditions):
            columns.append("description")
        if record_type == "catalog":
            columns.append("material_count")
        rows = []
        for row in selected[:limit]:
            projected = {key: deepcopy(row[key]) for key in columns if key in row}
            if "description" in columns:
                projected["description"] = row.get("extra", {}).get("description", "")
            if record_type == "catalog":
                public_ids = {m["material_id"] for m in self.materials if _public(m)}
                projected["material_ids"] = [mid for mid in row["material_ids"] if mid in public_ids]
                projected["material_count"] = len(projected["material_ids"])
            rows.append(projected)
        course_name = course_id = course_url = ""
        if selected:
            group_keys = ([self.group_of_material.get(r["material_id"]) for r in selected]
                          if kind == "material" else [r.get("catalog_id") for r in selected])
            keys = [key for key in group_keys if key and _public(self.groups.get(key, {}))]
            group = self.groups[Counter(keys).most_common(1)[0][0]] if keys else None
            if group:
                course_name, course_id, course_url = group["name"], group.get("course_id"), group["source_url"]
            else:
                names = {r.get(name_field) for r in selected}
                ids = {r.get("course_id") for r in selected}
                course_name = next(iter(names)) if len(names) == 1 else ""
                course_id = next(iter(ids)) if len(ids) == 1 else ""
                if kind == "course":
                    course_url = selected[0]["source_url"]
        _check_budget(deadline, stop)
        return {"rows": rows, "columns": columns, "total": len(selected), "kind": kind,
                "record_type": record_type, "matched": matched, "metadata_table": True,
                "course_name": course_name, "course_id": course_id, "course_url": course_url}

    query = query_table


def load_catalog(*, deadline=None, stop=None):
    """每次从数据库读完整小目录，故障抛出，不读仓库 JSONL、不缓存。"""
    _check_budget(deadline, stop)
    tables = {}
    try:
        with (connect(deadline=deadline) if deadline is not None else connect()) as conn, conn.cursor() as cur:
            for kind, (table, _, _) in TABLES.items():
                _statement_budget(cur, deadline, stop)
                cur.execute(f"SELECT record FROM {table}")
                tables[kind] = [row[0] for row in cur.fetchall()]
    except (TimeoutError, psycopg.errors.QueryCanceled, psycopg.errors.ConnectionTimeout) as exc:
        raise RetrievalError("timeout", "结构化数据库读取超时", True) from exc
    except (OSError, ValueError, psycopg.Error) as exc:
        raise RetrievalError("unavailable", "结构化数据库不可用", True) from exc
    _check_budget(deadline, stop)
    return Index(tables["catalog"], tables["material"], tables["offering"])


def query_table(kind, conditions, limit=20, sort=None, user_context=None, *, deadline=None, stop=None):
    _inputs(kind, conditions, limit, sort)
    return load_catalog(deadline=deadline, stop=stop).query_table(
        kind, conditions, limit, sort, user_context, deadline=deadline, stop=stop)


def _prepare(kind, records):
    if not isinstance(records, list):
        raise RetrievalError("invalid_input", "入库记录必须为列表")
    schema = json.loads((CONTRACTS / f"{TABLES[kind][2]}.schema.json").read_text("utf-8"))
    validator = Draft202012Validator(schema, format_checker=FormatChecker())
    result, seen = deepcopy(records), set()
    for row in result:
        try:
            validator.validate(row)
        except ValidationError as exc:
            raise RetrievalError("invalid_input", "结构化记录违反 schema") from exc
        if kind == "material":
            if set(row["extra"]) - MATERIAL_EXTRA:
                raise RetrievalError("invalid_input", "资料扩展字段只允许安全元数据，禁止正文")
            for key, value in row["extra"].items():
                valid = type(value) is bool if key in {"metadata_only", "deleted", "restricted"} else (
                    value is None or isinstance(value, str))
                if not valid or (key == "description" and value is None):
                    raise RetrievalError("invalid_input", "资料扩展字段必须为标量元数据，禁止嵌套正文")
            # 本地审核已允许 Plib 公开安全目录元数据，不授予原站文件访问权限。
            extra = row["extra"]
            extra.setdefault("metadata_only", True)
            if (extra["metadata_only"] is True and row.get("source_type") == "community"
                    and extra.get("provider") == "plib"):
                extra.setdefault("knowledge_access", "public")
        if kind == "offering":
            # CourseRecord 历史字段未含来源性质；只有公开官方开课记录才进入共享表。
            row.setdefault("source_type", "official")
            row.setdefault("access_required", False)
            row["extra"].setdefault("knowledge_access", "restricted" if row["access_required"] else "public")
            if row.get("credits") is not None and not math.isfinite(row["credits"]):
                raise RetrievalError("invalid_input", "开课学分必须为有限数值")
            try:
                row["semester"] = _canonical_semester(row["semester"])
            except RetrievalError as exc:
                raise RetrievalError("invalid_input", "开课学期不明确") from exc
            if any(s["start_section"] > s["end_section"] for s in row.get("schedule", [])):
                raise RetrievalError("invalid_input", "开课节次顺序无效")
        key = tuple(row[field] for field in TABLES[kind][1])
        if key in seen:
            raise RetrievalError("invalid_input", "存在重复结构化唯一键")
        seen.add(key)
    return result


def _canonical_semester(value):
    academic, term = normalize_semester(value).split(":")
    return f"{academic}学年第{ {'1': '一', '2': '二', '3': '三'}[term]}学期"


def _catalog_relations(catalog, materials):
    by_id = {r["material_id"]: r for r in materials}
    linked = set()
    for group in catalog:
        for mid in group["material_ids"]:
            if mid not in by_id or mid in linked:
                raise RetrievalError("invalid_input", "目录引用缺失或重复分组的资料")
            material = by_id[mid]
            if material.get("course_id") != group["course_id"]:
                raise RetrievalError("invalid_input", "资料课程号与目录分组不一致")
            if material.get("course_name") and _norm(material["course_name"]) != _norm(group["name"]):
                raise RetrievalError("invalid_input", "资料课程名与目录分组不一致")
            if material["extra"].get("catalog_id", group["catalog_id"]) != group["catalog_id"]:
                raise RetrievalError("invalid_input", "资料目录键与关联不一致")
            linked.add(mid)
    if linked != set(by_id):
        raise RetrievalError("invalid_input", "目录必须覆盖本批全部资料")


@dataclass
class TableIngestReport:
    catalog_count: int = 0
    offering_count: int = 0
    material_count: int = 0
    succeeded: int = 0
    failed: int = 0

    def to_dict(self):
        return asdict(self)


def _upsert(batches, *, deadline=None, stop=None):
    report = TableIngestReport()
    _check_budget(deadline, stop)
    if not any(batches.values()):
        return report
    try:
        with (connect(deadline=deadline) if deadline is not None else connect()) as conn, conn.cursor() as cur:
            init_schema(conn)
            for kind, records in batches.items():
                table, keys, _ = TABLES[kind]
                sql = (f"INSERT INTO {table} ({', '.join(keys)}, record) VALUES "
                       f"({', '.join(['%s'] * (len(keys) + 1))}) "
                       f"ON CONFLICT ({', '.join(keys)}) DO UPDATE SET record = EXCLUDED.record")
                for row in records:
                    _statement_budget(cur, deadline, stop)
                    cur.execute(sql, tuple(row[key] for key in keys) + (psycopg.types.json.Jsonb(row),))
                setattr(report, f"{kind}_count", len(records))
                report.succeeded += len(records)
            _check_budget(deadline, stop)
    except (TimeoutError, psycopg.errors.QueryCanceled, psycopg.errors.ConnectionTimeout) as exc:
        raise RetrievalError("timeout", "结构化写入超时，整批回滚", True) from exc
    except (OSError, ValueError, psycopg.Error) as exc:
        raise RetrievalError("unavailable", "结构化写入失败，整批回滚", True) from exc
    return report


def ingest_courses(records, *, deadline=None, stop=None):
    return _upsert({"offering": _prepare("offering", records)}, deadline=deadline, stop=stop)


ingest_offerings = ingest_courses


def ingest_materials(records, *, deadline=None, stop=None):
    return _upsert({"material": _prepare("material", records)}, deadline=deadline, stop=stop)


def ingest_course_catalog(records, materials, *, deadline=None, stop=None):
    catalog, materials = _prepare("catalog", records), _prepare("material", materials)
    _catalog_relations(catalog, materials)
    return _upsert({"catalog": catalog}, deadline=deadline, stop=stop)


def ingest_structured_data(course_catalog, materials, course_offerings=None, *, deadline=None, stop=None):
    catalog = _prepare("catalog", course_catalog)
    materials = _prepare("material", materials)
    offerings = _prepare("offering", course_offerings or [])
    _catalog_relations(catalog, materials)
    return _upsert({"catalog": catalog, "material": materials, "offering": offerings},
                   deadline=deadline, stop=stop)


def load_structured_data(root):
    """root 为 clean 根目录或 course 域目录；旧 courses.jsonl 永远不是开课表。"""
    root = Path(root)
    folder = root if root.name == "course" else root / "course"
    result = []
    for filename in ("course_catalog.jsonl", "materials.jsonl", "course_offerings.jsonl"):
        path = folder / filename
        if filename == "course_offerings.jsonl" and not path.exists():
            result.append([])
            continue
        try:
            result.append([json.loads(line) for line in path.read_text("utf-8").splitlines() if line.strip()])
        except (OSError, ValueError) as exc:
            raise RetrievalError("invalid_input", f"无法读取结构化数据 {filename}") from exc
    catalog, materials, offerings = (_prepare(kind, rows) for kind, rows in
                                     zip(("catalog", "material", "offering"), result, strict=True))
    _catalog_relations(catalog, materials)
    return catalog, materials, offerings

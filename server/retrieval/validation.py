"""入库前置校验及真实/回放共用的过滤语义。"""

import json
from datetime import datetime
from urllib.parse import urlparse

from jsonschema import Draft202012Validator

from core.config import CONTRACTS_DIR
from server.retrieval.types import RetrievalError

VALIDATORS = {
    kind: Draft202012Validator(
        json.loads((CONTRACTS_DIR / f"{kind}.schema.json").read_text(encoding="utf-8")),
        format_checker=Draft202012Validator.FORMAT_CHECKER,
    )
    for kind in ("document", "chunk")
}
FILTER_FIELDS = {"domain", "department", "category", "source_type",
                 "published_after", "published_before"}


def parse_time(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError
        return parsed
    except (ValueError, TypeError, AttributeError) as exc:
        raise RetrievalError("invalid_filter", "时间必须为带时区的 ISO 8601 时间") from exc


def validate_search(query: str, top_k: int, filters: dict | None) -> dict:
    if not isinstance(query, str) or not query.strip():
        raise RetrievalError("invalid_query", "query 必须为非空字符串")
    if type(top_k) is not int or not 1 <= top_k <= 50:
        raise RetrievalError("invalid_top_k", "top_k 必须为 1–50 的整数")
    if filters is not None and not isinstance(filters, dict):
        raise RetrievalError("invalid_filter", "filters 必须为字典或 None")
    values = dict(filters or {})
    if values.keys() - FILTER_FIELDS:
        raise RetrievalError("invalid_filter", "包含不支持的过滤字段")
    if any(not isinstance(v, str) or not v.strip() for v in values.values()):
        raise RetrievalError("invalid_filter", "过滤值必须为非空字符串")
    values.setdefault("source_type", "official")
    if values["source_type"] not in {"official", "community"}:
        raise RetrievalError("invalid_filter", "共享检索只支持 official / community")
    after = parse_time(values["published_after"]) if "published_after" in values else None
    before = parse_time(values["published_before"]) if "published_before" in values else None
    if after and before and after > before:
        raise RetrievalError("invalid_filter", "发布时间起点不能晚于终点")
    return values


def validate_record(kind: str, record: dict) -> None:
    try:
        json.dumps(record, allow_nan=False)
    except (ValueError, TypeError) as exc:
        raise RetrievalError("invalid_input", f"{kind} 不是有效的 JSON 数据") from exc
    errors = list(VALIDATORS[kind].iter_errors(record))
    if errors:
        # 不把原始文档/用户内容放进异常文本。
        path = ".".join(str(p) for p in errors[0].absolute_path) or "record"
        raise RetrievalError("invalid_input", f"{kind} schema 校验失败：{path}")
    keys = ("doc_id", "content", "title") if kind == "document" else ("chunk_id", "text")
    if any(not record[k].strip() for k in keys):
        raise RetrievalError("invalid_input", f"{kind} 含有纯空白必填字段")


def normalize_document(document: dict) -> dict:
    validate_record("document", document)
    result = {**document, "extra": dict(document["extra"])}
    if "source_type" not in result:
        # 仅兼容仓库内已知的教务 Demo，其他来源不能被猜成官方。
        if (result["domain"] == "jiaowu-web"
                and urlparse(result["source_url"]).hostname == "dean.pku.edu.cn"):
            result["source_type"] = "official"
        else:
            raise RetrievalError("invalid_input", "新数据必须显式提供 source_type")
    if result["source_type"] == "personal":
        raise RetrievalError("invalid_input", "个人资料不能进入共享知识库")
    for name in ("access_required", "deleted", "restricted"):
        default = name == "access_required" and result["source_type"] == "community"
        value = result["extra"].setdefault(name, default)
        if type(value) is not bool:
            raise RetrievalError("invalid_input", f"extra.{name} 必须为布尔值")
    result.setdefault("published_at", None)
    return result


def matches_filters(hit: dict, filters: dict) -> bool:
    for key, value in filters.items():
        if key in {"published_after", "published_before"}:
            if not hit.get("published_at"):
                return False
            published = parse_time(hit["published_at"])
            bound = parse_time(value)
            if key == "published_after" and published < bound:
                return False
            if key == "published_before" and published > bound:
                return False
        elif hit.get(key) != value:
            return False
    return not any(hit.get(k, False) for k in ("access_required", "deleted", "restricted"))

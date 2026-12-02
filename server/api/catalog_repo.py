"""分类浏览：从 documents 表按部门/类别/域列出文档（契约增量 GET /api/documents）。"""

from __future__ import annotations

from typing import Any

from core.db import connect
from server.api.errors import ApiHTTPError

_SNIPPET_MAX = 200


def _snippet(content: str | None) -> str:
    text = (content or "").strip().replace("\n", " ")
    if len(text) <= _SNIPPET_MAX:
        return text
    return text[:_SNIPPET_MAX].rstrip() + "…"


def _item_from_row(row: tuple) -> dict[str, Any]:
    # doc_id, title, department, category, domain, source_url, content, published_at, source_type
    published = row[7]
    return {
        "doc_id": row[0],
        "title": row[1],
        "department": row[2],
        "category": row[3],
        "domain": row[4],
        "source_url": row[5],
        "snippet": _snippet(row[6]),
        "published_at": published.isoformat() if hasattr(published, "isoformat") else published,
        "source_type": row[8] or "official",
    }


def list_documents(
    *,
    domain: str | None = None,
    department: str | None = None,
    category: str | None = None,
    q: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> dict[str, Any]:
    """分页列出文档元数据；关键词只匹配 title（ILIKE）。"""
    limit = max(1, min(int(limit), 100))
    offset = max(0, int(offset))
    clauses: list[str] = []
    params: list[Any] = []
    for col, value in (
        ("domain", domain),
        ("department", department),
        ("category", category),
    ):
        if value is not None and str(value).strip():
            clauses.append(f"{col} = %s")
            params.append(str(value).strip())
    if q is not None and str(q).strip():
        clauses.append("title ILIKE %s")
        params.append(f"%{str(q).strip()}%")
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    sql_items = f"""
        SELECT doc_id, title, department, category, domain, source_url,
               content, published_at, source_type
        FROM documents
        {where}
        ORDER BY published_at DESC NULLS LAST, title ASC
        LIMIT %s OFFSET %s
    """
    sql_count = f"SELECT COUNT(*) FROM documents{where}"
    try:
        with connect() as conn, conn.cursor() as cur:
            cur.execute(sql_count, params)
            total_row = cur.fetchone()
            total = int(total_row[0]) if total_row else 0
            cur.execute(sql_items, [*params, limit, offset])
            rows = cur.fetchall()
    except Exception as exc:  # noqa: BLE001 — 转统一存储错误
        raise ApiHTTPError(503, "storage_unavailable", "知识库暂不可用", retryable=True) from exc
    return {
        "items": [_item_from_row(r) for r in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


def get_document(doc_id: str) -> dict[str, Any]:
    try:
        with connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT doc_id, title, department, category, domain, source_url,
                       content, published_at, source_type
                FROM documents WHERE doc_id = %s
                """,
                (doc_id,),
            )
            row = cur.fetchone()
    except Exception as exc:  # noqa: BLE001
        raise ApiHTTPError(503, "storage_unavailable", "知识库暂不可用", retryable=True) from exc
    if row is None:
        raise ApiHTTPError(404, "not_found", "文档不存在", retryable=False)
    item = _item_from_row(row)
    item["content"] = (row[6] or "")[:20000]
    return item

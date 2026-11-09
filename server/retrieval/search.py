"""契约③第一阶段：过滤后的精确向量检索 + 同签名 fixtures 回放。"""

import hashlib
import json
import logging
import math
from pathlib import Path
from time import perf_counter

from core.config import mock_search
from core.db import connect, psycopg, vec_str
from core.embeddings import EmbeddingError, embed_texts
from server.retrieval.types import RetrievalError, SearchHit
from server.retrieval.validation import matches_filters, validate_search

logger = logging.getLogger(__name__)
FIXTURES_DIR = Path(__file__).parent / "fixtures" / "search"


def search(query: str, top_k: int = 3, filters: dict | None = None) -> list[SearchHit]:
    """默认 official；社区资料须显式指定 source_type=community。

    仅检索共享且无需额外权限的资料；空结果不表示生成模型必须作答/拒答。
    """
    values = validate_search(query, top_k, filters)
    start = perf_counter()
    try:
        hits = (_search_mock(query, top_k, values) if mock_search()
                else _search_pgvector(query, top_k, values))
    except RetrievalError as exc:
        logger.warning("retrieval_failed code=%s duration_ms=%.1f", exc.code,
                       (perf_counter() - start) * 1000)
        raise
    logger.info("retrieval query_hash=%s filter_keys=%s hit_ids=%s duration_ms=%.1f",
                hashlib.sha256(query.encode()).hexdigest()[:16], sorted(values),
                [hit["chunk_id"] for hit in hits], (perf_counter() - start) * 1000)
    return hits


def _normalize(query: str) -> str:
    return query.strip().rstrip("？！?!。.")


def _search_mock(query: str, top_k: int, filters: dict) -> list[SearchHit]:
    try:
        paths = sorted(FIXTURES_DIR.glob("*.json"))
        if not paths:
            raise RetrievalError("unavailable", "检索 fixtures 不存在")
        for path in paths:
            fixture = json.loads(path.read_text(encoding="utf-8"))
            if _normalize(fixture["question"]) != _normalize(query):
                continue
            hits = fixture["chunks"]
            for hit in hits:
                if SearchHit.__required_keys__ - hit.keys() or not math.isfinite(hit["score"]):
                    raise ValueError("invalid fixture")
            return sorted((h for h in hits if matches_filters(h, filters)),
                          key=lambda h: (-h["score"], h["chunk_id"]))[:top_k]
        return []  # 只有没有对应录制的合法问题才返回空。
    except RetrievalError:
        raise
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise RetrievalError("unavailable", "检索 fixtures 损坏或无法读取") from exc


def _search_pgvector(query: str, top_k: int, filters: dict) -> list[SearchHit]:
    # 所有动态列名来自 validate_search 的白名单；值始终使用 SQL 参数。
    conditions = [
        "c.embedding IS NOT NULL",
        "COALESCE(d.extra->>'deleted', 'false') = 'false'",
        "COALESCE(d.extra->>'restricted', 'false') = 'false'",
        ("COALESCE(d.extra->>'access_required', CASE WHEN d.source_type = 'community' "
         "THEN 'true' ELSE 'false' END) = 'false'"),
    ]
    for name in filters:
        if name == "published_after":
            conditions.append("d.published_at >= %(published_after)s::timestamptz")
        elif name == "published_before":
            conditions.append("d.published_at <= %(published_before)s::timestamptz")
        else:
            conditions.append(f"d.{name} = %({name})s")
    sql = """
        SELECT c.chunk_id, c.doc_id, c.text, c.heading, c.section_path,
               d.title, d.source_url, d.domain, d.department, d.category,
               d.source_type, d.published_at, d.fetched_at, false AS access_required,
               1 - (c.embedding <=> %(q)s::vector) AS score
        FROM chunks c JOIN documents d USING (doc_id)
        WHERE """ + " AND ".join(conditions) + """
        ORDER BY c.embedding <=> %(q)s::vector, c.chunk_id
        LIMIT %(k)s
    """
    try:
        vector = embed_texts([query])[0]
        with connect() as conn, conn.cursor(row_factory=psycopg.rows.dict_row) as cur:
            cur.execute(sql, {**filters, "q": vec_str(vector), "k": top_k})
            rows = cur.fetchall()
    except EmbeddingError as exc:
        raise RetrievalError(exc.code, exc.message, exc.retryable) from exc
    except (TimeoutError, psycopg.errors.QueryCanceled, psycopg.errors.ConnectionTimeout) as exc:
        raise RetrievalError("timeout", "检索超时", True) from exc
    except psycopg.Error as exc:
        raise RetrievalError("unavailable", "检索数据库暂不可用", True) from exc
    except ValueError as exc:
        raise RetrievalError("invalid_config", "数据库连接配置无效") from exc
    for row in rows:
        if row["published_at"] is not None:
            row["published_at"] = row["published_at"].isoformat()
        row["score"] = round(float(row["score"]), 6)
    return rows

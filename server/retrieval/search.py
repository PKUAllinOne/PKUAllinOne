"""契约③：向量 + 中文关键词召回、RRF 合并、BGE 重排。"""

import hashlib
import logging
import re
from contextvars import ContextVar
from time import perf_counter

from core import budget
from core.db import connect, psycopg, vec_str
from core.embeddings import EmbeddingError, embed_texts, last_backend_info
from server.retrieval.rerank import rerank
from server.retrieval.settings import RetrievalSettings
from server.retrieval.types import RetrievalError, SearchHit
from server.retrieval.validation import validate_search

logger = logging.getLogger(__name__)
_CONTROLS = ContextVar("retrieval_controls", default=None)


def search(query: str, top_k: int = 3, filters: dict | None = None, *,
           deadline=None, stop=None, status_callback=None) -> list[SearchHit]:
    """默认 official；社区资料须显式指定 source_type=community。

    仅检索共享且无需额外权限的资料；空结果不表示生成模型必须作答/拒答。
    """
    start = perf_counter()
    try:
        hits = search_with_trace(query, top_k, filters, deadline=deadline, stop=stop,
                                 status_callback=status_callback)["hits"]
    except RetrievalError as exc:
        logger.warning("retrieval_failed code=%s duration_ms=%.1f", exc.code,
                       (perf_counter() - start) * 1000)
        raise
    logger.info("retrieval query_hash=%s filter_keys=%s hit_ids=%s duration_ms=%.1f",
                hashlib.sha256(query.encode()).hexdigest()[:16], sorted(filters or {}),
                [hit["chunk_id"] for hit in hits], (perf_counter() - start) * 1000)
    return hits


def keyword_terms(query: str) -> list[str]:
    """汉字二/三元组及英文/数字词；无需分词库或 PostgreSQL 中文插件。"""
    terms = []
    for word in re.findall(r"[\u3400-\u9fff]+|[a-z0-9]+", query.lower()):
        if re.fullmatch(r"[\u3400-\u9fff]+", word) and len(word) > 1:
            terms.extend(word[i:i + n] for n in (2, 3) for i in range(len(word) - n + 1))
        else:
            terms.append(word)
    return list(dict.fromkeys(terms))[:64]


def fuse(dense: list[SearchHit], keyword: list[SearchHit], rrf_k: int) -> list[SearchHit]:
    scores, hits = {}, {}
    for route in (dense, keyword):
        seen = set()
        for rank, hit in enumerate(route, 1):
            cid = hit["chunk_id"]
            if cid in seen:
                continue
            seen.add(cid)
            hits.setdefault(cid, hit)
            scores[cid] = scores.get(cid, 0) + 1 / (rrf_k + rank)
    return [{**hits[cid], "score": scores[cid]}
            for cid in sorted(hits, key=lambda cid: (-scores[cid], cid))]


def search_with_trace(query: str, top_k: int = 3, filters: dict | None = None, *,
                      settings: RetrievalSettings | None = None, deadline=None,
                      stop=None, status_callback=None) -> dict:
    """中间排名与实际后端可追溯；控制参数不改变原有位置参数签名。"""
    controls = {"deadline": deadline, "stop": stop}
    token = _CONTROLS.set(controls if deadline is not None or stop is not None else {})
    try:
        budget.check(**controls)
        return _search_trace(query, top_k, filters, settings, status_callback)
    except InterruptedError as exc:
        raise RetrievalError("cancelled", "检索已取消") from exc
    except TimeoutError as exc:
        raise RetrievalError("timeout", "检索超时", True) from exc
    finally:
        _CONTROLS.reset(token)


def _search_trace(query, top_k, filters, settings, status_callback):
    values = validate_search(query, top_k, filters)
    settings = settings or RetrievalSettings.from_env()
    count = max(settings.candidate_k, top_k)
    start = perf_counter()
    dense = _search_pgvector(query, count, values)
    dense_ms = (perf_counter() - start) * 1000
    start = perf_counter()
    budget.check(**(_CONTROLS.get() or {}))
    keyword = _search_keywords(query, count, values) if settings.mode == "hybrid" else []
    keyword_ms = (perf_counter() - start) * 1000
    merged = fuse(dense, keyword, settings.rrf_k) if settings.mode == "hybrid" else dense
    candidates = merged[:count]
    start = perf_counter()
    trace = {"dense": dense, "keyword": keyword, "merged": merged, "candidates": candidates,
             "before": candidates[:top_k], "hits": [],
             "timings_ms": {"dense": dense_ms, "keyword": keyword_ms}}
    try:
        budget.check(**(_CONTROLS.get() or {}))
        if status_callback and settings.backend() != "none":
            status_callback("reranking", "正在重排候选资料")
        trace["hits"] = rerank(query, candidates, settings, **(_CONTROLS.get() or {}))[:top_k]
        budget.check(**(_CONTROLS.get() or {}))
        trace["backend"] = {"rerank": settings.backend(), "embedding": last_backend_info()}
    except RetrievalError as exc:
        exc.trace = trace  # 评测保留故障前真实召回；对外仍抛同一种错误。
        raise
    finally:
        trace["timings_ms"]["rerank"] = (perf_counter() - start) * 1000
    return trace


def _search_pgvector(query: str, top_k: int, filters: dict) -> list[SearchHit]:
    return _query_rows(query, top_k, filters, keyword=False)


def _search_keywords(query: str, top_k: int, filters: dict) -> list[SearchHit]:
    if not keyword_terms(query):
        return []
    return _query_rows(query, top_k, filters, keyword=True)


def _query_rows(query: str, top_k: int, filters: dict, *, keyword: bool) -> list[SearchHit]:
    # 所有动态列名来自 validate_search 的白名单；值始终使用 SQL 参数。
    conditions = [
        "COALESCE(d.extra->>'deleted', 'false') = 'false'",
        "COALESCE(d.extra->>'restricted', 'false') = 'false'",
        ("COALESCE(d.extra->>'knowledge_access', CASE WHEN "
         "COALESCE(d.extra->>'access_required', CASE WHEN d.source_type = 'community' "
         "THEN 'true' ELSE 'false' END) = 'false' THEN 'public' ELSE 'restricted' END) = 'public'"),
        "COALESCE(d.extra->>'index_status', 'observed') NOT IN ('deleted', 'restricted', 'missing')",
    ]
    if not keyword:
        conditions.append("c.embedding IS NOT NULL")
    for name in filters:
        if name == "published_after":
            conditions.append("d.published_at >= %(published_after)s::timestamptz")
        elif name == "published_before":
            conditions.append("d.published_at <= %(published_before)s::timestamptz")
        else:
            conditions.append(f"d.{name} = %({name})s")
    if keyword:
        score = """(SELECT SUM(
            CASE WHEN strpos(lower(COALESCE(d.title, '')), term) > 0 THEN 3 ELSE 0 END +
            CASE WHEN strpos(lower(COALESCE(c.heading, '')), term) > 0 THEN 2 ELSE 0 END +
            CASE WHEN strpos(lower(c.text), term) > 0 THEN 1 ELSE 0 END
        )::float / GREATEST(cardinality(%(terms)s::text[]), 1)
        FROM unnest(%(terms)s::text[]) AS t(term))"""
        conditions.append(f"{score} > 0")
        order = "score DESC, c.chunk_id"
    else:
        score = "1 - (c.embedding <=> %(q)s::vector)"
        order = "c.embedding <=> %(q)s::vector, c.chunk_id"
    sql = """
        SELECT c.chunk_id, c.doc_id, c.text, c.heading, c.section_path,
               d.title, d.source_url, d.domain, d.department, d.category,
               d.source_type, d.published_at, d.fetched_at,
               COALESCE(d.extra->>'access_required', CASE WHEN d.source_type = 'community'
                 THEN 'true' ELSE 'false' END)::boolean AS access_required,
               """ + score + """ AS score
        FROM chunks c JOIN documents d USING (doc_id)
        WHERE """ + " AND ".join(conditions) + """
        ORDER BY """ + order + """
        LIMIT %(k)s
    """
    try:
        extra = ({"terms": keyword_terms(query)} if keyword
                 else {"q": vec_str(embed_texts([query], **(_CONTROLS.get() or {}))[0])})
        controls = (_CONTROLS.get() or {})
        budget.check(**controls)
        connection = connect(deadline=controls["deadline"]) if controls.get("deadline") else connect()
        with connection as conn, conn.cursor(row_factory=psycopg.rows.dict_row) as cur:
            cur.execute(sql, {**filters, **extra, "k": top_k})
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

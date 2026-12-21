"""检索的参数校验、SQL 构造与故障语义；数据库与 embedding 打桩，不连外部服务。"""

import importlib
from datetime import UTC, datetime
from unittest.mock import MagicMock

import pytest

from core.db import psycopg
from core.embeddings import EmbeddingError
from server.retrieval.types import RetrievalError, SearchHit
from server.retrieval.visibility import DOCUMENT_VISIBILITY_SQL

retrieval = importlib.import_module("server.retrieval.search")


@pytest.fixture(autouse=True)
def dense_baseline(monkeypatch):
    # 原有单路 SQL/异常测试固定基线；混合召回和重排另有专项测试。
    monkeypatch.setenv("RAG_RETRIEVAL_MODE", "dense")
    monkeypatch.setenv("RAG_RERANK_MODE", "none")
    monkeypatch.setenv("RAG_CANDIDATE_K", "1")


def _stub_db(monkeypatch, rows):
    monkeypatch.setattr(retrieval, "embed_texts", lambda _: [[1.0] + [0.0] * 1023])
    conn, cur = MagicMock(), MagicMock()
    conn.__enter__.return_value = conn
    conn.cursor.return_value.__enter__.return_value = cur
    cur.fetchall.return_value = rows
    monkeypatch.setattr(retrieval, "connect", lambda: conn)
    return cur


_ROW = {
    "chunk_id": "demo-001-c007", "doc_id": "demo-001", "text": "补退选分两个阶段",
    "heading": "选课通知", "section_path": "教务部 > 本科生选课",
    "title": "本科生选课通知", "source_url": "https://dean.pku.edu.cn/web/notice_details.php?id=751",
    "domain": "jiaowu-web", "department": "教务部", "category": "课程",
    "source_type": "official", "published_at": None, "fetched_at": "2026-10-03T00:00:00+00:00",
    "access_required": False, "score": 0.6332,
}


def test_empty_rows_are_legitimate_empty(monkeypatch):
    _stub_db(monkeypatch, [])
    assert retrieval.search("question") == []


def test_hit_carries_contract_fields(monkeypatch):
    _stub_db(monkeypatch, [dict(_ROW)])
    hit = retrieval.search("question", 1)[0]
    assert not (SearchHit.__required_keys__ - hit.keys())
    assert hit["source_type"] == "official"
    assert hit["published_at"] is None


@pytest.mark.parametrize("kwargs,code", [
    ({"query": " "}, "invalid_query"), ({"top_k": True}, "invalid_top_k"),
    ({"top_k": 0}, "invalid_top_k"), ({"top_k": 51}, "invalid_top_k"),
    ({"filters": []}, "invalid_filter"), ({"filters": {"unknown": "x"}}, "invalid_filter"),
    ({"filters": {"source_type": "personal"}}, "invalid_filter"),
    ({"filters": {"published_after": "2026-01-01"}}, "invalid_filter"),
    ({"filters": {"published_after": "2026-01-02T00:00:00Z",
                  "published_before": "2026-01-01T00:00:00Z"}}, "invalid_filter"),
])
def test_bad_parameters_are_explicit(kwargs, code):
    with pytest.raises(RetrievalError) as caught:
        retrieval.search(**({"query": "query"} | kwargs))
    assert caught.value.code == code and not caught.value.retryable


def test_sql_filters_precede_limit_and_values_are_parameters(monkeypatch):
    cur = _stub_db(monkeypatch, [])
    injection = "course' OR 1=1 --"
    assert retrieval.search("question", 2, {"domain": injection}) == []
    sql, params = cur.execute.call_args.args
    assert sql.index("WHERE") < sql.index("ORDER BY") < sql.index("LIMIT")
    assert injection not in sql and params["domain"] == injection
    assert params["source_type"] == "official" and params["k"] == 2


def test_sql_hides_restricted_deleted_and_login_only(monkeypatch):
    """受限、已删除、需登录的资料不进结果（契约③ §1；条件常驻 WHERE，与过滤参数无关）。"""
    cur = _stub_db(monkeypatch, [])
    retrieval.search("question")
    sql, _ = cur.execute.call_args.args
    where = sql[sql.index("WHERE"):sql.index("ORDER BY")]
    assert "deleted" in where and "restricted" in where and "access_required" in where
    # 时间过滤只认 published_at，不能拿抓取时间冒充
    cur.execute.reset_mock()
    retrieval.search("question", filters={"published_after": "2026-01-01T00:00:00Z"})
    sql, params = cur.execute.call_args.args
    assert "d.published_at >=" in sql and params["published_after"] == "2026-01-01T00:00:00Z"


def test_real_hit_serializes_publication_time(monkeypatch):
    _stub_db(monkeypatch, [dict(_ROW, published_at=datetime(2026, 1, 1, tzinfo=UTC))])
    assert retrieval.search("q")[0]["published_at"] == "2026-01-01T00:00:00+00:00"


@pytest.mark.parametrize("error,code", [
    (psycopg.OperationalError("sensitive connection string"), "unavailable"),
    (psycopg.errors.QueryCanceled("cancelled"), "timeout"),
    (psycopg.errors.ConnectionTimeout("connection timed out"), "timeout"),
])
def test_database_failures_are_not_empty(monkeypatch, error, code):
    monkeypatch.setattr(retrieval, "embed_texts", lambda _: [[1.0] * 1024])

    def fail():
        raise error

    monkeypatch.setattr(retrieval, "connect", fail)
    with pytest.raises(RetrievalError) as caught:
        retrieval.search("q")
    assert caught.value.code == code and caught.value.retryable
    assert "sensitive" not in str(caught.value)


def test_embedding_error_is_preserved(monkeypatch):
    def fail(_):
        raise EmbeddingError("unavailable", "embedding unavailable", True)

    monkeypatch.setattr(retrieval, "embed_texts", fail)
    with pytest.raises(RetrievalError) as caught:
        retrieval.search("q")
    assert caught.value.code == "unavailable" and caught.value.retryable


@pytest.mark.parametrize("keyword", [False, True])
def test_search_uses_catalog_visibility_before_limit(monkeypatch, keyword):
    cur = _stub_db(monkeypatch, [])
    retrieval._query_rows("选课通知", 3, {"domain": "jiaowu-web"}, keyword=keyword)
    sql, params = cur.execute.call_args.args
    assert DOCUMENT_VISIBILITY_SQL in sql.split("WHERE", 1)[1].split("ORDER BY", 1)[0]
    assert "c." not in DOCUMENT_VISIBILITY_SQL and "%" not in DOCUMENT_VISIBILITY_SQL
    assert params["domain"] == "jiaowu-web"

"""真实/fixtures 的过滤、来源、边界参数和故障行为；不连接外部服务。"""

import importlib
import json
from datetime import UTC, datetime
from unittest.mock import MagicMock

import pytest

from core.db import psycopg
from core.embeddings import EmbeddingError
from server.retrieval.types import RetrievalError, SearchHit

retrieval = importlib.import_module("server.retrieval.search")


@pytest.fixture(autouse=True)
def use_fixtures(monkeypatch):
    monkeypatch.setenv("MOCK_SEARCH", "1")


def test_existing_fixture_obeys_top_k_and_has_sources():
    hits = retrieval.search("补退选怎么操作？", top_k=1)
    assert len(hits) == 1
    assert not (SearchHit.__required_keys__ - hits[0].keys())
    assert hits[0]["source_type"] == "official"
    assert hits[0]["published_at"] is None


def test_no_matching_fixture_and_refusal_are_empty():
    assert retrieval.search("unknown question") == []
    assert retrieval.search("北大哪家食堂最好吃？") == []


def test_filters_apply_to_fixtures():
    assert retrieval.search("补退选怎么操作？", filters={"domain": "course"}) == []
    assert retrieval.search("补退选怎么操作？", filters={"source_type": "community"}) == []
    assert retrieval.search("补退选怎么操作？", filters={
        "published_after": "2020-01-01T00:00:00Z"}) == []  # 未知时间不能当抓取时间。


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


def test_mock_filters_before_limit_and_hides_restricted(monkeypatch, tmp_path):
    template = retrieval.search("补退选怎么操作？", 1)[0]
    hits = [dict(template, chunk_id=str(i), score=1 - i / 10,
                 domain="course" if i > 0 else "jiaowu-web",
                 published_at="2026-01-01T00:00:00Z", access_required=(i == 1))
            for i in range(3)]
    (tmp_path / "q.json").write_text(json.dumps({"question": "q", "chunks": hits}),
                                   encoding="utf-8")
    monkeypatch.setattr(retrieval, "FIXTURES_DIR", tmp_path)
    assert retrieval.search("q", 1, {"domain": "course",
                                   "published_before": "2026-01-01T08:00:00+08:00"})[0][
                                       "chunk_id"] == "2"


def test_broken_fixture_is_failure_not_empty(monkeypatch, tmp_path):
    (tmp_path / "bad.json").write_text("{bad", encoding="utf-8")
    monkeypatch.setattr(retrieval, "FIXTURES_DIR", tmp_path)
    with pytest.raises(RetrievalError) as caught:
        retrieval.search("query")
    assert caught.value.code == "unavailable"


def test_sql_filters_precede_limit_and_values_are_parameters(monkeypatch):
    monkeypatch.setenv("MOCK_SEARCH", "0")
    monkeypatch.setattr(retrieval, "embed_texts", lambda _: [[1.0] + [0.0] * 1023])
    conn, cur = MagicMock(), MagicMock()
    conn.__enter__.return_value = conn
    conn.cursor.return_value.__enter__.return_value = cur
    monkeypatch.setattr(retrieval, "connect", lambda: conn)
    cur.fetchall.return_value = []
    injection = "course' OR 1=1 --"
    assert retrieval.search("question", 2, {"domain": injection}) == []
    sql, params = cur.execute.call_args.args
    assert sql.index("WHERE") < sql.index("ORDER BY") < sql.index("LIMIT")
    assert injection not in sql and params["domain"] == injection
    assert params["source_type"] == "official" and params["k"] == 2


def test_real_hit_serializes_publication_time(monkeypatch):
    hit = retrieval.search("补退选怎么操作？", 1)[0]
    monkeypatch.setenv("MOCK_SEARCH", "0")
    monkeypatch.setattr(retrieval, "embed_texts", lambda _: [[1.0] * 1024])
    conn = MagicMock()
    conn.__enter__.return_value = conn
    conn.cursor.return_value.__enter__.return_value.fetchall.return_value = [
        dict(hit, published_at=datetime(2026, 1, 1, tzinfo=UTC))]
    monkeypatch.setattr(retrieval, "connect", lambda: conn)
    assert retrieval.search("q")[0]["published_at"] == "2026-01-01T00:00:00+00:00"


@pytest.mark.parametrize("error,code", [
    (psycopg.OperationalError("sensitive connection string"), "unavailable"),
    (psycopg.errors.QueryCanceled("cancelled"), "timeout"),
    (psycopg.errors.ConnectionTimeout("connection timed out"), "timeout"),
])
def test_database_failures_are_not_empty(monkeypatch, error, code):
    monkeypatch.setenv("MOCK_SEARCH", "0")
    monkeypatch.setattr(retrieval, "embed_texts", lambda _: [[1.0] * 1024])

    def fail():
        raise error

    monkeypatch.setattr(retrieval, "connect", fail)
    with pytest.raises(RetrievalError) as caught:
        retrieval.search("q")
    assert caught.value.code == code and caught.value.retryable
    assert "sensitive" not in str(caught.value)


def test_embedding_error_is_preserved(monkeypatch):
    monkeypatch.setenv("MOCK_SEARCH", "0")

    def fail(_):
        raise EmbeddingError("unavailable", "embedding unavailable", True)

    monkeypatch.setattr(retrieval, "embed_texts", fail)
    with pytest.raises(RetrievalError) as caught:
        retrieval.search("q")
    assert caught.value.code == "unavailable" and caught.value.retryable

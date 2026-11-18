"""混合召回与重排的真实边界测试；不连接数据库/模型/API。"""

import importlib
import sys
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx
import pytest

from server.retrieval.rerank import rerank
from server.retrieval.settings import RetrievalSettings
from server.retrieval.types import RetrievalError

retrieval = importlib.import_module("server.retrieval.search")


def hit(cid, score=0.5):
    return {"chunk_id": cid, "doc_id": "d", "text": "正文", "heading": "章节",
            "title": "标题", "source_url": "https://example.org", "score": score}


def test_chinese_keywords_and_deterministic_fusion():
    terms = retrieval.keyword_terms("中期退课 BGE-M3 2026")
    assert {"中期", "退课", "中期退", "期退课", "bge", "m3", "2026"} <= set(terms)
    assert len(retrieval.keyword_terms("中期" * 100)) <= 64
    assert retrieval.keyword_terms(" ？！") == []
    dense, keyword = [hit("a"), hit("b")], [hit("b"), hit("c")]
    fused = retrieval.fuse(dense, keyword, 60)
    assert [h["chunk_id"] for h in fused] == ["b", "a", "c"]
    assert dense[0]["score"] == 0.5
    assert retrieval.fuse(dense, keyword, 60) == fused


@pytest.mark.parametrize("filters,expected", [
    ({"domain": "course"}, {"domain": "course", "source_type": "community"}),
    ({"domain": "course", "source_type": "official"},
     {"domain": "course", "source_type": "official"}),
    ({"domain": "jiaowu-web"}, {"domain": "jiaowu-web", "source_type": "official"}),
    (None, {"source_type": "official"}),
])
def test_trace_and_public_search_use_same_pipeline(monkeypatch, filters, expected):
    dense_calls, keyword_calls = [], []
    original = dict(filters) if filters is not None else None

    def dense(q, k, filters):
        dense_calls.append((k, dict(filters)))
        return [hit("a"), hit("b")]

    def keyword(q, k, filters):
        keyword_calls.append((k, dict(filters)))
        return [hit("b"), hit("c")]

    monkeypatch.setattr(retrieval, "_search_pgvector", dense)
    monkeypatch.setattr(retrieval, "_search_keywords", keyword)
    monkeypatch.setattr(retrieval, "rerank", lambda q, h, s: list(reversed(h)))
    monkeypatch.setenv("RAG_RETRIEVAL_MODE", "hybrid")
    monkeypatch.setenv("RAG_CANDIDATE_K", "3")
    trace = retrieval.search_with_trace("退课", 1, filters)
    assert [h["chunk_id"] for h in trace["before"]] == ["b"]
    assert [h["chunk_id"] for h in trace["hits"]] == ["c"]
    assert retrieval.search("退课", 1, filters) == trace["hits"]
    assert dense_calls == keyword_calls == [(3, expected), (3, expected)]
    assert filters == original  # 默认来源不修改调用方的过滤条件


def test_keyword_sql_reuses_permission_filters_without_embedding(monkeypatch):
    conn, cur = MagicMock(), MagicMock()
    conn.__enter__.return_value = conn
    conn.cursor.return_value.__enter__.return_value = cur
    cur.fetchall.return_value = []
    monkeypatch.setattr(retrieval, "connect", lambda: conn)
    monkeypatch.setattr(retrieval, "embed_texts", lambda _: pytest.fail("关键词不能调用 embedding"))
    filters = {"domain": "course' OR 1=1 --", "source_type": "official",
               "published_after": "2026-01-01T00:00:00Z"}
    assert retrieval._search_keywords("退课 100%_", 7, filters) == []
    sql, params = cur.execute.call_args.args
    assert filters["domain"] not in sql and params["domain"] == filters["domain"]
    assert params["k"] == 7 and "退课" in params["terms"]
    assert "embedding IS NOT NULL" not in sql
    for condition in ("deleted", "restricted", "access_required", "source_type", "published_at >="):
        assert condition in sql[:sql.index("ORDER BY")]


def stub_api(monkeypatch, payload=None, error=None):
    requests = []
    monkeypatch.setenv("SILICONFLOW_API_KEY", "test-secret")

    def handle(request):
        requests.append(request)
        if error:
            raise error
        return httpx.Response(200, json=payload)

    client_type = httpx.Client
    monkeypatch.setattr("server.retrieval.rerank.httpx.Client",
                        lambda **kw: client_type(transport=httpx.MockTransport(handle), **kw))
    return requests


def test_rerank_preserves_metadata_and_maps_by_index(monkeypatch):
    requests = stub_api(monkeypatch, {"results": [
        {"index": 1, "relevance_score": 0.9}, {"index": 0, "relevance_score": 0.1}]})
    original = [hit("a"), hit("b")]
    ranked = rerank("退课", original, RetrievalSettings())
    assert ranked == [{**original[1], "score": 0.9}, {**original[0], "score": 0.1}]
    assert original[0]["score"] == 0.5
    assert requests[0].url.path == "/v1/rerank"
    assert b'"top_n":2' in requests[0].content
    assert requests[0].headers["Authorization"] == "Bearer test-secret"


@pytest.mark.parametrize("results", [
    [], [{"index": 0, "relevance_score": 0.1}] * 2,
    [{"index": 2, "relevance_score": 0.1}, {"index": 0, "relevance_score": 0.2}],
    [{"index": True, "relevance_score": 0.1}, {"index": 0, "relevance_score": 0.2}],
    [{"index": 1, "relevance_score": "nan"}, {"index": 0, "relevance_score": 0.2}],
])
def test_malformed_rerank_is_not_silently_used(monkeypatch, results):
    stub_api(monkeypatch, {"results": results})
    with pytest.raises(RetrievalError, match="重排响应"):
        rerank("q", [hit("a"), hit("b")], RetrievalSettings())


def test_timeout_and_missing_key_are_explicit(monkeypatch):
    stub_api(monkeypatch, error=httpx.ReadTimeout("sensitive body"))
    with pytest.raises(RetrievalError) as caught:
        rerank("q", [hit("a")], replace(RetrievalSettings(), rerank_mode="api"))
    assert caught.value.code == "timeout" and caught.value.retryable
    assert "sensitive" not in str(caught.value)
    monkeypatch.delenv("SILICONFLOW_API_KEY")
    with pytest.raises(RetrievalError) as caught:
        rerank("q", [hit("a")], replace(RetrievalSettings(), rerank_mode="api"))
    assert caught.value.code == "invalid_config"
    assert rerank("q", [], RetrievalSettings()) == []
    assert rerank("q", [hit("a")], replace(RetrievalSettings(), rerank_mode="none")) == [hit("a")]


@pytest.mark.parametrize("key,value", [
    ("RAG_CANDIDATE_K", "0"), ("RAG_RRF_K", "bad"), ("RAG_RERANK_TIMEOUT", "nan"),
    ("RAG_RETRIEVAL_MODE", "unknown"), ("RAG_RERANK_MODE", "bad"),
])
def test_invalid_settings(monkeypatch, key, value):
    monkeypatch.setenv(key, value)
    with pytest.raises(RetrievalError) as caught:
        RetrievalSettings.from_env()
    assert caught.value.code == "invalid_config"


def test_local_rerank_uses_existing_model_and_normalized_scores(monkeypatch):
    module = importlib.import_module("server.retrieval.rerank")
    calls = []

    class Model:
        def predict(self, pairs, **kwargs):
            calls.append((pairs, kwargs))
            return [0.1, 0.9]

    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(nn=SimpleNamespace(Sigmoid=lambda: None)))
    monkeypatch.setattr(module, "_load_local_model", lambda *args: Model())
    monkeypatch.delenv("SILICONFLOW_API_KEY", raising=False)
    ranked = rerank("退课", [hit("a"), hit("b")], RetrievalSettings())
    assert [h["chunk_id"] for h in ranked] == ["b", "a"]
    assert calls[0][0][0][0] == "退课"
    assert calls[0][1]["batch_size"] == 4

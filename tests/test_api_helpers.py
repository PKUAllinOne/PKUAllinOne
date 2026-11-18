"""API 辅助函数与限流单元测试（无外网）。"""

from server.api.agent_events import extract_sources_items
from server.api.rate_limit import TokenBucket


def test_extract_sources_items_from_dict_items() -> None:
    items = [{"citation_id": "1", "title": "t", "url": "https://example.com", "snippet": "s"}]
    assert extract_sources_items({"type": "sources", "items": items}) == items


def test_extract_sources_items_from_list() -> None:
    items = [{"citation_id": "1"}]
    assert extract_sources_items(items) == items


def test_extract_sources_items_empty() -> None:
    assert extract_sources_items(None) == []
    assert extract_sources_items({}) == []


def test_token_bucket_rejects_when_empty() -> None:
    bucket = TokenBucket(rate=0.0, capacity=1.0)
    assert bucket.consume() is True
    assert bucket.consume() is False


def test_auth_limiter_independent_keys_bounded_ttl(monkeypatch):
    from types import SimpleNamespace

    from server.api.rate_limit import AuthLimiter
    now = [0.0]
    monkeypatch.setattr("server.api.rate_limit.time", SimpleNamespace(monotonic=lambda: now[0]))
    limiter = AuthLimiter(limit=1, ttl=10, max_entries=4)
    assert limiter.consume("ip-a", "account-a")
    assert not limiter.consume("ip-b", "account-a")
    assert not limiter.consume("ip-a", "account-b")
    assert limiter.consume("ip-b", "account-b")
    assert not limiter.consume("ip-c", "account-c")
    assert len(limiter.entries) == 4
    now[0] = 10
    assert limiter.consume("ip-c", "account-c")
    assert len(limiter.entries) == 2
    assert not any("account-a" in key for key in limiter.entries)

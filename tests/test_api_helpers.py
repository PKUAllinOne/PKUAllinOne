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

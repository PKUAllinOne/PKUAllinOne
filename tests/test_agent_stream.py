"""P0：stream_reply 不经 FastAPI（MOCK_LLM / MOCK_SEARCH）。"""

from __future__ import annotations

import pytest

from server.agent.stream import stream_reply

_ALLOWED_TYPES = frozenset({"status", "token", "sources", "error"})
_DEMO_QUESTION = "补退选怎么操作？"


@pytest.fixture(autouse=True)
def _mock_fixtures(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MOCK_LLM", "1")
    monkeypatch.setenv("MOCK_SEARCH", "1")


def test_stream_reply_event_contract() -> None:
    events = list(stream_reply(_DEMO_QUESTION, [], "r-test"))
    types = {e.get("type") for e in events}

    assert types <= _ALLOWED_TYPES
    assert "done" not in types
    assert events[0] == {
        "type": "status",
        "step": "retrieving",
        "message": "正在查找相关资料",
    }

    statuses = [e for e in events if e.get("type") == "status"]
    assert any(e.get("step") == "generating" for e in statuses)

    sources_events = [e for e in events if e.get("type") == "sources"]
    assert len(sources_events) == 1
    items = sources_events[0]["items"]
    assert isinstance(items, list)
    assert items
    for item in items:
        assert item.get("citation_id")

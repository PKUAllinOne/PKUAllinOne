"""P0：stream_reply 不经 FastAPI 的事件契约（检索、工具决策、生成各自打桩，不连外部服务）。"""

from __future__ import annotations

import pytest

from server.agent.sources import group_by_source
from server.agent.stream import stream_reply
from server.agent.tools import ToolOutcome

_ALLOWED_TYPES = frozenset({"status", "thinking", "tool_call", "tool_result", "token",
                            "sources", "usage", "error"})
_DEMO_QUESTION = "补退选怎么操作？"
_URL = "https://dean.pku.edu.cn/web/notice_details.php?id=751"


def _fake_search(query, top_k=3, filters=None, *, deadline=None, stop=None,
                 status_callback=None):
    if status_callback is not None:
        status_callback("reranking", "正在重排候选资料")
    return [{
        "text": "补退选分两个阶段：第一阶段候补抽签，第二阶段先到先得。",
        "chunk_id": "demo-001-c007", "doc_id": "demo-001",
        "heading": "2026-2027学年第一学期本科生选课通知",
        "title": "2026-2027学年第一学期本科生选课通知", "source_url": _URL,
        "section_path": "教务部 > 本科生选课", "score": 0.6332, "domain": "jiaowu-web",
        "department": "教务部", "category": "课程", "source_type": "official",
        "published_at": None, "fetched_at": "2026-10-03T14:42:19+00:00",
        "access_required": False,
    }]


def _fake_stream(messages, *, deadline=None, stop=None, usage=None):
    yield from ["补退选分两个阶段[1]。"]


def _fake_planner(messages, tools, *, deadline=None, stop=None, usage=None):
    """查一轮就够：第一轮点 search，看到工具返回后收口去生成。"""
    if any(message.get("role") == "tool" for message in messages):
        return {"content": "", "tool_calls": []}
    return {"content": "", "tool_calls": [{"id": "tc_1", "name": "search",
                                          "args": {"query": _DEMO_QUESTION}}]}


@pytest.fixture(autouse=True)
def _stub_dependencies(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_tool(name, args, request_id="", *, deadline=None, stop=None, status_callback=None):
        assert name == "search" and callable(status_callback)
        return ToolOutcome(True, "查到 1 份资料", 1,
                           materials=group_by_source(_fake_search(
                               args["query"], deadline=deadline, stop=stop,
                               status_callback=status_callback)))

    monkeypatch.setattr("server.agent.graph.run_tool", fake_tool)
    monkeypatch.setattr("server.agent.graph.chat_tools", _fake_planner)
    monkeypatch.setattr("server.agent.graph.chat_stream", _fake_stream)


def test_stream_reply_event_contract() -> None:
    events = list(stream_reply(_DEMO_QUESTION, [], "r-test"))
    types = {e.get("type") for e in events}

    assert types <= _ALLOWED_TYPES
    assert "done" not in types
    assert events[0]["type"] == "status"  # 图里第一个事件一定是进度
    assert {"type": "status", "step": "retrieving",
            "message": "正在查找相关资料"} in events

    statuses = [e for e in events if e.get("type") == "status"]
    assert {e["step"] for e in statuses} == {"thinking", "retrieving", "reranking", "generating"}
    reranking = {"type": "status", "step": "reranking", "message": "正在重排候选资料"}
    types_in_order = [e["type"] for e in events]
    assert (types_in_order.index("tool_call") < events.index(reranking)
            < types_in_order.index("tool_result") < types_in_order.index("token"))
    call = next(e for e in events if e["type"] == "tool_call")
    result = next(e for e in events if e["type"] == "tool_result")
    assert call["tool_call_id"] == result["tool_call_id"]
    assert result["ok"] is True and result["count"] == 1
    assert "error" not in types and types_in_order[-1] == "usage"
    assert types_in_order[-2] == "sources"

    sources_events = [e for e in events if e.get("type") == "sources"]
    assert len(sources_events) == 1
    items = sources_events[0]["items"]
    assert isinstance(items, list)
    assert items
    for item in items:
        assert item.get("citation_id")

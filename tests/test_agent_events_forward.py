"""API 层事件转发（契约④ §2）：ReAct 的过程事件不能被当成未知事件。

单独立一个文件，是为了让这处白名单改动不跟 PR #20 里同名的 SSE 测试抢同一行——
两边各自演进时，转发这件事始终有人看着。
"""

import pytest
from fastapi.testclient import TestClient

from server.api.agent_events import iter_agent_events
from server.api.main import app

_HIT = {
    "text": "补退选分两个阶段：第一阶段候补抽签。", "chunk_id": "demo-001-c007",
    "doc_id": "demo-001", "heading": "选课通知", "title": "选课通知",
    "source_url": "https://dean.pku.edu.cn/web/notice_details.php?id=751",
    "section_path": "教务部", "score": 0.6, "domain": "jiaowu-web", "department": "教务部",
    "category": "课程", "source_type": "official", "published_at": None,
    "fetched_at": None, "access_required": False,
}


def collect(monkeypatch, events):
    monkeypatch.setattr("server.api.agent_events.stream_reply", lambda *a, **k: iter(events))
    return list(iter_agent_events("高等代数（I）有哪些往年卷", [], "r-1"))


def test_process_events_reach_the_sse_layer(monkeypatch):
    """真事故：白名单少了三行，/api/chat 会在 tool_call 那一步断流。"""
    events = [
        {"type": "status", "step": "thinking", "message": "正在规划检索"},
        {"type": "thinking", "text": "先查一次目录"},
        {"type": "tool_call", "tool_call_id": "tc_1", "name": "query_table", "args": {"kind": "material"}},
        {"type": "tool_result", "tool_call_id": "tc_1", "ok": True, "summary": "找到 12 条", "count": 12},
        {"type": "token", "text": "有这些卷子"},
        {"type": "sources", "items": [{"citation_id": "1", "title": "目录"}]},
    ]

    forwarded = collect(monkeypatch, events)
    kinds = [kind for kind, _ in forwarded]

    assert kinds == ["status", "thinking", "tool_call", "tool_result", "token", "sources"]
    assert forwarded[2][1]["name"] == "query_table"  # 参数原样带过去，前端才拼得出调用行


def test_unknown_event_still_becomes_an_error(monkeypatch):
    """白名单是加宽不是拆掉：不认识的形状照样按 internal_error 收口。"""
    kinds = [kind for kind, _ in collect(monkeypatch, [{"type": "mystery"}])]

    assert kinds == ["error"]


# ---------- 真正给浏览器的那一层 ----------


def _refuse_db():
    raise OSError("tests must not touch a real database")


@pytest.fixture()
def sse_client(monkeypatch):
    def fake_search(query, top_k=3, filters=None):
        return [_HIT]

    def fake_planner(messages, tools):
        if any(message.get("role") == "tool" for message in messages):
            return {"content": "", "tool_calls": []}
        return {"content": "先查一次选课通知",
                "tool_calls": [{"id": "tc_1", "name": "search",
                               "args": {"query": "补退选怎么操作"}}]}

    def fake_stream(messages):
        yield from ["补退选分两个阶段[1]。"]

    monkeypatch.setattr("server.agent.tools.search", fake_search)
    monkeypatch.setattr("server.agent.graph.chat_tools", fake_planner)
    monkeypatch.setattr("server.agent.graph.chat_stream", fake_stream)
    monkeypatch.setattr("server.api.main.db_connect", _refuse_db)
    with TestClient(app) as client:
        yield client


def test_sse_body_carries_process_events(sse_client):
    """内部转发对了还不算：浏览器收到的 SSE 里必须真有点名事件。

    真实事故是 chat.py 自己还有一道白名单，把三类过程事件静默丢掉，
    前端只剩 status + token + sources，看着就像没做 ReAct。
    """
    body = sse_client.post("/api/chat", json={"message": "补退选怎么操作？"}).text

    for name in ("event: thinking", "event: tool_call", "event: tool_result"):
        assert name in body
    assert "未知事件" not in body
    assert body.index("event: tool_result") < body.index("event: token")

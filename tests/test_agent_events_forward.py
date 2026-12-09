"""API 层事件转发（契约④ §2）：ReAct 的过程事件不能被当成未知事件。

单独立一个文件，是为了让这处白名单改动不跟 `test_api_sse.py` 抢同一行。
这里只验证"API 层原样转发"，所以 Agent 用 `stream_reply` 打桩喂事件，
不依赖当前这一侧 Agent 是不是 ReAct——两边合到一起时结论仍然成立。
"""

import pytest
from fastapi.testclient import TestClient

from server.api.agent_events import iter_agent_events
from server.api.main import app
from tests.auth_fakes import MemoryStore


def collect(monkeypatch, events):
    monkeypatch.setattr("server.api.agent_events.stream_reply", lambda *a, **k: iter(events))
    return list(iter_agent_events("高等代数（I）有哪些往年卷", [], "r-1"))


def test_process_events_reach_the_sse_layer(monkeypatch):
    """真事故：白名单少了三行，/api/chat 会在 tool_call 那一步断流。"""
    events = [
        {"type": "status", "step": "thinking", "message": "正在规划检索"},
        {"type": "thinking", "text": "先查一次目录"},
        {"type": "tool_call", "tool_call_id": "tc_1", "name": "query_table",
         "args": {"kind": "material"}},
        {"type": "tool_result", "tool_call_id": "tc_1", "ok": True,
         "summary": "找到 12 条", "count": 12},
        {"type": "token", "text": "有这些卷子"},
        {"type": "sources", "items": [{"citation_id": "1", "title": "目录"}]},
        {"type": "usage", "prompt_tokens": 90, "completion_tokens": 10,
         "total_tokens": 100, "estimated": False},
    ]

    forwarded = collect(monkeypatch, events)

    assert [kind for kind, _ in forwarded] == [
        "status", "thinking", "tool_call", "tool_result", "token", "sources", "usage"]
    assert forwarded[2][1]["name"] == "query_table"  # 参数原样带过去，前端才拼得出调用行


def test_unknown_event_still_becomes_an_error(monkeypatch):
    """白名单是加宽不是拆掉：不认识的形状照样按 internal_error 收口。"""
    assert [kind for kind, _ in collect(monkeypatch, [{"type": "mystery"}])] == ["error"]
    assert [kind for kind, _ in collect(monkeypatch, [("mystery", {})])] == ["error"]


# ---------- 真正给浏览器的那一层（chat 现需 Bearer） ----------


PROCESS_EVENTS = [
    {"type": "status", "step": "thinking", "message": "正在规划检索"},
    {"type": "thinking", "text": "先查一次目录"},
    {"type": "tool_call", "tool_call_id": "tc_1", "name": "query_table",
     "args": {"kind": "material"}},
    {"type": "tool_result", "tool_call_id": "tc_1", "ok": True,
     "summary": "找到 12 条", "count": 12},
    {"type": "token", "text": "有这些卷子[1]。"},
    {"type": "sources", "items": [{"citation_id": "1", "title": "目录"}]},
]


def _refuse_db():
    raise OSError("tests must not touch a real database")


def _auth_headers(client: TestClient, account: str = "sse-forward-user") -> dict[str, str]:
    res = client.post("/api/auth/register",
                      json={"account": account, "password": "password1"})
    if res.status_code == 409:
        res = client.post("/api/auth/login",
                          json={"account": account, "password": "password1"})
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


@pytest.fixture()
def sse_client(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "test-jwt-secret-at-least-32-bytes!!")
    monkeypatch.setattr("server.api.main.db_connect", _refuse_db)
    MemoryStore().install(monkeypatch)
    monkeypatch.setattr("server.api.agent_events.stream_reply",
                        lambda *a, **k: iter(PROCESS_EVENTS))
    with TestClient(app) as client:
        yield client


def test_sse_body_carries_process_events(sse_client):
    """内部转发对了还不算：浏览器收到的 SSE 里必须真有点名事件。

    真实事故是 chat.py 自己还有一道白名单，把三类过程事件静默丢掉，
    前端只剩 status + token + sources，看着就像没做 ReAct。
    """
    body = sse_client.post(
        "/api/chat",
        json={"message": "高等代数（I）有哪些往年卷？"},
        headers=_auth_headers(sse_client),
    ).text

    for name in ("event: thinking", "event: tool_call", "event: tool_result"):
        assert name in body
    assert "未知事件" not in body
    assert body.index("event: tool_result") < body.index("event: token")


def test_deadline_and_stop_forwarded_and_nested_close(monkeypatch):
    from threading import Event
    from time import monotonic
    stop = Event()
    deadline = monotonic() + 1
    captured, closed = {}, []
    def stream(message, history, request_id, user_context=None, *, deadline=None, stop=None):
        captured.update(deadline=deadline, stop=stop)
        try:
            yield {"type": "token", "text": "t"}
        finally:
            closed.append(True)
    monkeypatch.setattr("server.api.agent_events.stream_reply", stream)
    gen = iter_agent_events("问题", [], "r", deadline=deadline, stop=stop)
    assert next(gen) == ("token", {"text": "t"})
    gen.close()
    assert captured == {"deadline": deadline, "stop": stop}
    assert closed == [True]

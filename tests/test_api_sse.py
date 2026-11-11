"""契约④ P0：/api/health 与 /api/chat SSE（不连真 DB/API）。"""

import json

import pytest
from fastapi.testclient import TestClient

from server.api.main import app


@pytest.fixture(autouse=True)
def _mock_agent_dependencies(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MOCK_LLM", "1")
    monkeypatch.setenv("MOCK_SEARCH", "1")


def _parse_sse(body: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for block in body.strip().split("\n\n"):
        if not block.strip():
            continue
        event_name = "message"
        data_line = ""
        for line in block.split("\n"):
            if line.startswith("event: "):
                event_name = line[7:].strip()
            elif line.startswith("data: "):
                data_line = line[6:]
        if data_line:
            events.append((event_name, json.loads(data_line)))
    return events


def test_health_ok() -> None:
    with TestClient(app) as client:
        res = client.get("/api/health")
    assert res.status_code == 200
    assert res.json() == {"status": "ok"}


def test_test_hello() -> None:
    with TestClient(app) as client:
        res = client.get("/test/hello")
    assert res.status_code == 200
    assert res.text == "hello world"


def test_chat_empty_message_returns_api_error() -> None:
    with TestClient(app) as client:
        res = client.post("/api/chat", json={"message": ""})
    assert res.status_code == 400
    body = res.json()
    assert body["code"] == "invalid_request"
    assert body["message"] == "请输入有效的问题内容"
    assert body["retryable"] is False
    assert body.get("request_id")


def test_chat_sse_done_and_sources() -> None:
    client_request_id = "test-req-001"
    with TestClient(app) as client:
        res = client.post(
            "/api/chat",
            json={"message": "补退选怎么操作？", "client_request_id": client_request_id},
        )
    assert res.status_code == 200
    assert "text/event-stream" in res.headers.get("content-type", "")

    events = _parse_sse(res.text)
    kinds = [name for name, _ in events]
    assert "sources" in kinds
    assert "done" in kinds
    assert kinds.index("sources") < kinds.index("done")

    _, sources_payload = next(item for item in events if item[0] == "sources")
    assert "items" in sources_payload
    assert isinstance(sources_payload["items"], list)
    for item in sources_payload["items"]:
        assert item.get("citation_id")

    _, done_payload = next(item for item in events if item[0] == "done")
    assert done_payload.get("request_id") == client_request_id
    assert done_payload.get("message_id")
    assert done_payload.get("session_id")
    assert sources_payload["items"]


def test_chat_session_id_null_echoed_in_done() -> None:
    with TestClient(app) as client:
        res = client.post(
            "/api/chat",
            json={"message": "补退选怎么操作？", "session_id": None},
        )
    assert res.status_code == 200
    events = _parse_sse(res.text)
    _, done_payload = next(item for item in events if item[0] == "done")
    assert done_payload.get("session_id")
    assert isinstance(done_payload["session_id"], str)


def test_chat_rate_limited_returns_429(monkeypatch: pytest.MonkeyPatch) -> None:
    from server.api import main as api_main
    from server.api.rate_limit import TokenBucket

    monkeypatch.setattr(api_main, "CHAT_RATE_LIMITER", TokenBucket(rate=0.0, capacity=0.0))
    with TestClient(app) as client:
        res = client.post("/api/chat", json={"message": "补退选怎么操作？"})
    assert res.status_code == 429
    body = res.json()
    assert body["code"] == "rate_limited"
    assert body["retryable"] is True
    assert body.get("request_id")


def test_chat_whitespace_message_returns_400() -> None:
    with TestClient(app) as client:
        res = client.post("/api/chat", json={"message": "   "})
    assert res.status_code == 400
    assert res.json()["code"] == "invalid_request"


def test_chat_frontend_demo_session_compatible() -> None:
    """对齐现有 web/src/api/chat.ts：固定 session_id=demo、无 client_request_id。"""
    with TestClient(app) as client:
        res = client.post(
            "/api/chat",
            json={"session_id": "demo", "message": "补退选怎么操作？"},
        )
    assert res.status_code == 200
    events = _parse_sse(res.text)
    kinds = [name for name, _ in events]
    assert "token" in kinds
    assert "sources" in kinds
    assert "done" in kinds
    # 前端当前忽略 status；后端仍可发送，但不能缺核心三件
    assert kinds.index("sources") < kinds.index("done")
    _, done = next(item for item in events if item[0] == "done")
    assert done["session_id"] == "demo"


def test_chat_agent_error_becomes_sse_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def _boom(*_args, **_kwargs):
        yield {
            "type": "error",
            "code": "model_unavailable",
            "message": "回答生成失败，请重试",
            "retryable": True,
        }

    monkeypatch.setattr("server.api.agent_events.stream_reply", _boom)
    with TestClient(app) as client:
        res = client.post("/api/chat", json={"message": "任意问题"})
    assert res.status_code == 200
    events = _parse_sse(res.text)
    assert any(name == "error" for name, _ in events)
    assert not any(name == "done" for name, _ in events)
    _, err = next(item for item in events if item[0] == "error")
    assert err["code"] == "model_unavailable"
    assert err.get("request_id")


def test_chat_empty_sources_still_emits_sources_event(monkeypatch: pytest.MonkeyPatch) -> None:
    def _empty_sources(*_args, **_kwargs):
        yield {"type": "status", "step": "retrieving", "message": "正在查找相关资料"}
        yield {"type": "token", "text": "知识库里没有相关资料。"}
        yield {"type": "sources", "items": []}

    monkeypatch.setattr("server.api.agent_events.stream_reply", _empty_sources)
    with TestClient(app) as client:
        res = client.post("/api/chat", json={"message": "北大哪家食堂最好吃？"})
    events = _parse_sse(res.text)
    sources_events = [p for n, p in events if n == "sources"]
    assert len(sources_events) == 1
    assert sources_events[0]["items"] == []
    assert any(n == "done" for n, _ in events)


def test_unimplemented_sessions_returns_404() -> None:
    with TestClient(app) as client:
        res = client.get("/api/sessions")
    assert res.status_code == 404


def test_chat_status_sse_wire_format() -> None:
    """OpenAPI/联调：status data 为 {step,message}，不含内部 type 字段。"""
    with TestClient(app) as client:
        res = client.post("/api/chat", json={"message": "补退选怎么操作？"})
    events = _parse_sse(res.text)
    status_events = [p for n, p in events if n == "status"]
    assert status_events
    for payload in status_events:
        assert "type" not in payload
        assert payload.get("step") in {"retrieving", "generating"}
        assert isinstance(payload.get("message"), str)


def test_chat_sources_include_trace_fields() -> None:
    with TestClient(app) as client:
        res = client.post("/api/chat", json={"message": "补退选怎么操作？"})
    _, sources_payload = next(item for item in _parse_sse(res.text) if item[0] == "sources")
    assert sources_payload["items"]
    first = sources_payload["items"][0]
    assert first.get("citation_id")
    assert first.get("source_type")
    # fixtures 含 doc_id/chunk_id/section_path，应透传到 SSE
    assert first.get("doc_id")
    assert first.get("chunk_id")

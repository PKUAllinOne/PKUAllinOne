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

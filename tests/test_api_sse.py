"""契约④ P0：/api/health 与 /api/chat SSE（检索、工具决策、生成各自打桩，不连真 DB/API）。

chat 现需 Bearer；本文件用内存假用户/会话落库。
"""

import json

import pytest
from fastapi.testclient import TestClient

from server.api.main import app
from tests.auth_fakes import MemoryStore

_URL_A = "https://dean.pku.edu.cn/web/notice_details.php?id=751"
_URL_B = "https://dean.pku.edu.cn/web/notice_details.php?id=703"


def _fake_search(query, top_k=3, filters=None, *, deadline=None, stop=None,
                 status_callback=None):
    assert deadline is not None and callable(stop) and callable(status_callback)
    status_callback("reranking", "正在重排候选资料")
    return [
        {
            "text": "补退选分两个阶段：第一阶段候补抽签，第二阶段先到先得。",
            "chunk_id": "demo-001-c007", "doc_id": "demo-001",
            "heading": "选课通知", "title": "2026-2027学年第一学期本科生选课通知",
            "source_url": _URL_A, "section_path": "教务部 > 本科生选课",
            "score": 0.6332, "domain": "jiaowu-web", "department": "教务部",
            "category": "课程", "source_type": "official", "published_at": None,
            "fetched_at": "2026-10-03T14:42:19+00:00", "access_required": False,
        },
        {
            "text": "中期退课时间为第八周周一早9:00至第九周周五中午12:00。",
            "chunk_id": "demo-002-c001", "doc_id": "demo-002",
            "heading": "中期退课通知", "title": "本科生中期退课通知",
            "source_url": _URL_B, "section_path": "教务部 > 退课",
            "score": 0.51, "domain": "jiaowu-web", "department": "教务部",
            "category": "办事流程", "source_type": "official", "published_at": None,
            "fetched_at": "2026-10-03T14:42:19+00:00", "access_required": False,
        },
    ]


def _fake_stream(messages, *, deadline=None, stop=None, usage=None):
    yield from ["补退选分两个阶段[1]，退课时间见通知[2]。"]


def _refuse_db():
    raise OSError("tests must not touch a real database")


def _fake_planner(messages, tools, *, deadline=None, stop=None, usage=None):
    """ReAct 循环打桩：第一轮点 search，看到工具返回后收口去生成。"""
    if any(message.get("role") == "tool" for message in messages):
        return {"content": "", "tool_calls": []}
    return {"content": "", "tool_calls": [{"id": "tc_1", "name": "search",
                                          "args": {"query": "补退选怎么操作？"}}]}


@pytest.fixture(autouse=True)
def _stub_agent_dependencies(monkeypatch: pytest.MonkeyPatch) -> MemoryStore:
    monkeypatch.setenv("JWT_SECRET", "test-jwt-secret-at-least-32-bytes!!")
    monkeypatch.setattr("server.agent.tools.search", _fake_search)
    monkeypatch.setattr("server.agent.graph.chat_tools", _fake_planner)
    monkeypatch.setattr("server.agent.graph.chat_stream", _fake_stream)
    # lifespan 的启动建表也不能碰真库（AGENTS.md「测试」）；用例需要时自行覆盖本桩
    monkeypatch.setattr("server.api.main.db_connect", _refuse_db)
    store = MemoryStore()
    store.install(monkeypatch)
    return store


def _auth_headers(client: TestClient, account: str = "sse-user") -> dict[str, str]:
    res = client.post(
        "/api/auth/register",
        json={"account": account, "password": "password1"},
    )
    if res.status_code == 409:
        res = client.post(
            "/api/auth/login",
            json={"account": account, "password": "password1"},
        )
    token = res.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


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
        headers = _auth_headers(client, "empty-msg")
        res = client.post("/api/chat", headers=headers, json={"message": ""})
    assert res.status_code == 400
    body = res.json()
    assert body["code"] == "invalid_request"
    assert body["message"] == "请输入有效的问题内容"
    assert body["retryable"] is False
    assert body.get("request_id")


def test_chat_unauthorized_without_token() -> None:
    with TestClient(app) as client:
        res = client.post("/api/chat", json={"message": "补退选怎么操作？"})
    assert res.status_code == 401
    assert res.json()["code"] == "unauthorized"


def test_chat_sse_done_and_sources() -> None:
    client_request_id = "test-req-001"
    with TestClient(app) as client:
        headers = _auth_headers(client, "sse-done")
        res = client.post(
            "/api/chat",
            headers=headers,
            json={"message": "补退选怎么操作？", "client_request_id": client_request_id},
        )
    assert res.status_code == 200
    assert "text/event-stream" in res.headers.get("content-type", "")

    events = _parse_sse(res.text)
    kinds = [name for name, _ in events]
    assert "sources" in kinds
    assert "done" in kinds and "error" not in kinds
    assert kinds.count("sources") == kinds.count("done") == 1
    assert kinds.index("sources") < kinds.index("done")
    reranking = next(index for index, (name, payload) in enumerate(events)
                     if name == "status" and payload["step"] == "reranking")
    assert events[reranking][1] == {"step": "reranking", "message": "正在重排候选资料"}
    assert kinds.index("tool_call") < reranking < kinds.index("tool_result") < kinds.index("token")
    call = next(payload for name, payload in events if name == "tool_call")
    result = next(payload for name, payload in events if name == "tool_result")
    assert call["name"] == "search" and call["tool_call_id"] == result["tool_call_id"]
    assert result["ok"] is True and result["count"] == 2

    _, sources_payload = next(item for item in events if item[0] == "sources")
    assert "items" in sources_payload
    assert isinstance(sources_payload["items"], list)
    for item in sources_payload["items"]:
        assert item.get("citation_id")

    _, done_payload = next(item for item in events if item[0] == "done")
    assert done_payload.get("request_id") == client_request_id
    assert done_payload.get("message_id")
    assert done_payload.get("session_id")
    assert [item["citation_id"] for item in sources_payload["items"]] == ["1", "2"]
    assert [item["url"] for item in sources_payload["items"]] == [_URL_A, _URL_B]


def test_chat_session_id_null_creates_persisted_session() -> None:
    with TestClient(app) as client:
        headers = _auth_headers(client, "null-sid")
        res = client.post(
            "/api/chat",
            headers=headers,
            json={"message": "补退选怎么操作？", "session_id": None},
        )
    assert res.status_code == 200
    events = _parse_sse(res.text)
    _, done_payload = next(item for item in events if item[0] == "done")
    assert done_payload.get("session_id")
    assert isinstance(done_payload["session_id"], str)
    assert done_payload["session_id"].startswith("s-")


def test_chat_rate_limited_returns_429(monkeypatch: pytest.MonkeyPatch) -> None:
    from server.api import main as api_main
    from server.api.rate_limit import TokenBucket

    monkeypatch.setattr(api_main, "CHAT_RATE_LIMITER", TokenBucket(rate=0.0, capacity=0.0))
    with TestClient(app) as client:
        headers = _auth_headers(client, "rate-user")
        res = client.post("/api/chat", headers=headers, json={"message": "补退选怎么操作？"})
    assert res.status_code == 429
    body = res.json()
    assert body["code"] == "rate_limited"
    assert body["retryable"] is True
    assert body.get("request_id")


def test_chat_whitespace_message_returns_400() -> None:
    with TestClient(app) as client:
        headers = _auth_headers(client, "ws-msg")
        res = client.post("/api/chat", headers=headers, json={"message": "   "})
    assert res.status_code == 400
    assert res.json()["code"] == "invalid_request"


def test_chat_oversized_message_returns_400() -> None:
    with TestClient(app) as client:
        headers = _auth_headers(client, "big-msg")
        res = client.post("/api/chat", headers=headers, json={"message": "问" * 20001})
    assert res.status_code == 400
    assert res.json()["code"] == "invalid_request"


def test_chat_known_session_id_echoed_in_done(_stub_agent_dependencies: MemoryStore) -> None:
    with TestClient(app) as client:
        headers = _auth_headers(client, "known-sid")
        sid = client.post("/api/sessions", headers=headers, json={"title": "demo"}).json()["id"]
        res = client.post(
            "/api/chat",
            headers=headers,
            json={"session_id": sid, "message": "补退选怎么操作？"},
        )
    assert res.status_code == 200
    events = _parse_sse(res.text)
    kinds = [name for name, _ in events]
    assert "token" in kinds
    assert "sources" in kinds
    assert "done" in kinds
    assert kinds.index("sources") < kinds.index("done")
    _, done = next(item for item in events if item[0] == "done")
    assert done["session_id"] == sid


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
        headers = _auth_headers(client, "err-user")
        res = client.post("/api/chat", headers=headers, json={"message": "任意问题"})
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
        headers = _auth_headers(client, "empty-src")
        res = client.post("/api/chat", headers=headers, json={"message": "北大哪家食堂最好吃？"})
    events = _parse_sse(res.text)
    sources_events = [p for n, p in events if n == "sources"]
    assert len(sources_events) == 1
    assert sources_events[0]["items"] == []
    assert any(n == "done" for n, _ in events)


def test_sessions_requires_auth() -> None:
    with TestClient(app) as client:
        res = client.get("/api/sessions")
    assert res.status_code == 401
    assert res.json()["code"] == "unauthorized"


def test_chat_status_sse_wire_format() -> None:
    """OpenAPI/联调：status data 为 {step,message}，不含内部 type 字段。"""
    with TestClient(app) as client:
        headers = _auth_headers(client, "status-fmt")
        res = client.post("/api/chat", headers=headers, json={"message": "补退选怎么操作？"})
    events = _parse_sse(res.text)
    status_events = [p for n, p in events if n == "status"]
    assert status_events
    for payload in status_events:
        assert "type" not in payload
        assert payload.get("step") in {"thinking", "retrieving", "reranking", "querying",
                                       "generating"}  # 契约④ §2 的进度枚举
        assert isinstance(payload.get("message"), str)


def test_chat_sources_include_trace_fields() -> None:
    with TestClient(app) as client:
        headers = _auth_headers(client, "trace-src")
        res = client.post("/api/chat", headers=headers, json={"message": "补退选怎么操作？"})
    _, sources_payload = next(item for item in _parse_sse(res.text) if item[0] == "sources")
    assert sources_payload["items"]
    first = sources_payload["items"][0]
    assert first.get("citation_id")
    assert first.get("source_type")
    # 打桩命中带 doc_id/chunk_id/section_path，应透传到 SSE
    assert first.get("doc_id")
    assert first.get("chunk_id")


class _FakeConn:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def cursor(self):
        return self

    def execute(self, sql):
        return None

    def commit(self):
        return None


def test_ready_ok_when_config_and_db_reachable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("server.api.main.db_connect", lambda: _FakeConn())
    with TestClient(app) as client:
        res = client.get("/api/health/ready")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert body["checks"] == {"config": "ok", "db": "ok"}
    assert body["env"] in {"dev", "ci", "staging", "production"}


def test_ready_503_when_db_unreachable(monkeypatch: pytest.MonkeyPatch) -> None:
    def _fail():
        raise OSError("connection refused")

    monkeypatch.setattr("server.api.main.db_connect", _fail)
    with TestClient(app) as client:
        res = client.get("/api/health/ready")
    assert res.status_code == 503
    body = res.json()
    assert body["status"] == "degraded"
    assert body["checks"]["db"] == "unavailable"


def test_ready_503_when_shared_env_config_invalid(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("server.api.main.db_connect", lambda: _FakeConn())
    with TestClient(app) as client:
        # 先正常启动（lifespan 的启动校验只在 boot 时跑），再把环境调成不合法，
        # 验证 ready 端点自身的配置检查会给出 503 与缺项说明。
        monkeypatch.setenv("APP_ENV", "production")
        monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
        res = client.get("/api/health/ready")
    assert res.status_code == 503
    assert "DEEPSEEK_API_KEY" in res.json()["checks"]["config"]


def test_startup_rejects_bad_shared_env_config(monkeypatch: pytest.MonkeyPatch) -> None:
    """共享环境配置非法时启动即拒绝（fail-fast），而不是带着坏配置静默跑。"""
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="启动配置不合法"), TestClient(app):
        pass


def test_health_stays_light_without_db(monkeypatch: pytest.MonkeyPatch) -> None:
    """/api/health 是轻量探活，不碰 DB（契约④约定）。"""
    def _fail():
        raise OSError("connection refused")

    monkeypatch.setattr("server.api.main.db_connect", _fail)
    with TestClient(app) as client:
        res = client.get("/api/health")
    assert res.status_code == 200
    assert res.json() == {"status": "ok"}


def test_startup_init_schema_runs_idempotent_migration(monkeypatch: pytest.MonkeyPatch) -> None:
    """启动时建表（幂等 DDL）；users/sessions 表从同一入口进。"""
    called = []
    monkeypatch.setattr("server.api.main.init_schema", lambda conn: called.append(conn))
    monkeypatch.setattr("server.api.main.db_connect", lambda: _FakeConn())
    with TestClient(app):
        pass
    assert called


def test_startup_schema_failure_degrades_in_dev(monkeypatch: pytest.MonkeyPatch) -> None:
    """dev 没起 pgvector 时启动告警继续，方便先起 API 看页面。"""
    def _fail():
        raise OSError("connection refused")

    monkeypatch.setenv("APP_ENV", "dev")
    monkeypatch.setattr("server.api.main.db_connect", _fail)
    with TestClient(app):
        pass  # 不抛即通过


def test_startup_schema_failure_rejects_shared_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """共享环境建不了表必须拒启，不能空着库对外服务。"""
    def _fail():
        raise OSError("connection refused")

    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "k")
    monkeypatch.setenv("SILICONFLOW_API_KEY", "k")
    import secrets
    monkeypatch.setenv("JWT_SECRET", secrets.token_urlsafe(32))
    monkeypatch.setenv("DATABASE_URL", "postgresql://pku:pku@db:5432/pku_prod")
    monkeypatch.setattr("server.api.main.db_connect", _fail)
    with pytest.raises(RuntimeError, match="数据库建表失败"), TestClient(app):
        pass

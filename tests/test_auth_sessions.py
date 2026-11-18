"""自建账号 + 会话隔离 + chat 带历史（打桩，不连真库 / 不打 IAAA）。"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from server.api.auth_passwords import hash_password, verify_password
from server.api.auth_tokens import create_access_token, decode_access_token
from server.api.main import app
from tests.auth_fakes import MemoryStore


def _refuse_db():
    raise OSError("tests must not touch a real database")


@pytest.fixture(autouse=True)
def _stub_db_and_store(monkeypatch: pytest.MonkeyPatch) -> MemoryStore:
    monkeypatch.setenv("JWT_SECRET", "test-jwt-secret-at-least-32-bytes!!")
    monkeypatch.setattr("server.api.main.db_connect", _refuse_db)
    store = MemoryStore()
    store.install(monkeypatch)
    return store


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


def test_password_hash_roundtrip() -> None:
    digest = hash_password("secret-password")
    assert digest != "secret-password"
    assert verify_password("secret-password", digest)
    assert not verify_password("wrong-password", digest)


def test_jwt_roundtrip(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JWT_SECRET", "test-jwt-secret-at-least-32-bytes!!")
    token = create_access_token("u-abc")
    payload = decode_access_token(token)
    assert payload["sub"] == "u-abc"
    assert "exp" in payload


def test_register_login_me_flow(_stub_db_and_store: MemoryStore) -> None:
    with TestClient(app) as client:
        res = client.post(
            "/api/auth/register",
            json={"account": "alice", "password": "password1"},
        )
        assert res.status_code == 201
        body = res.json()
        assert body["token_type"] == "bearer"
        assert body["user"]["account"] == "alice"
        token = body["access_token"]

        me = client.get("/api/me", headers={"Authorization": f"Bearer {token}"})
        assert me.status_code == 200
        assert me.json() == {"id": body["user"]["id"], "account": "alice"}

        login = client.post(
            "/api/auth/login",
            json={"account": "alice", "password": "password1"},
        )
        assert login.status_code == 200
        assert login.json()["user"]["account"] == "alice"


def test_register_conflict(_stub_db_and_store: MemoryStore) -> None:
    with TestClient(app) as client:
        client.post("/api/auth/register", json={"account": "bob", "password": "password1"})
        res = client.post("/api/auth/register", json={"account": "bob", "password": "password2"})
    assert res.status_code == 409
    assert res.json()["code"] == "invalid_request"


def test_login_wrong_password_401(_stub_db_and_store: MemoryStore) -> None:
    with TestClient(app) as client:
        client.post("/api/auth/register", json={"account": "carol", "password": "password1"})
        res = client.post(
            "/api/auth/login",
            json={"account": "carol", "password": "passwordX"},
        )
    assert res.status_code == 401
    assert res.json()["code"] == "unauthorized"


def test_me_requires_bearer(_stub_db_and_store: MemoryStore) -> None:
    with TestClient(app) as client:
        assert client.get("/api/me").status_code == 401
        assert client.get("/api/me", headers={"Authorization": "Bearer bad"}).status_code == 401


def _register(client: TestClient, account: str) -> tuple[str, str]:
    res = client.post(
        "/api/auth/register",
        json={"account": account, "password": "password1"},
    )
    body = res.json()
    return body["access_token"], body["user"]["id"]


def test_sessions_user_isolation(_stub_db_and_store: MemoryStore) -> None:
    with TestClient(app) as client:
        token_a, _ = _register(client, "user-a")
        token_b, _ = _register(client, "user-b")
        created = client.post(
            "/api/sessions",
            headers={"Authorization": f"Bearer {token_a}"},
            json={"title": "A 的会话"},
        )
        assert created.status_code == 201
        session_id = created.json()["id"]

        list_b = client.get("/api/sessions", headers={"Authorization": f"Bearer {token_b}"})
        assert list_b.status_code == 200
        assert list_b.json()["items"] == []

        msgs_b = client.get(
            f"/api/sessions/{session_id}/messages",
            headers={"Authorization": f"Bearer {token_b}"},
        )
        assert msgs_b.status_code == 404

        list_a = client.get("/api/sessions", headers={"Authorization": f"Bearer {token_a}"})
        assert len(list_a.json()["items"]) == 1
        assert list_a.json()["items"][0]["id"] == session_id


def test_chat_requires_auth(_stub_db_and_store: MemoryStore) -> None:
    with TestClient(app) as client:
        res = client.post("/api/chat", json={"message": "你好"})
    assert res.status_code == 401
    assert res.json()["code"] == "unauthorized"


def test_chat_passes_history_to_stream_reply(
    monkeypatch: pytest.MonkeyPatch, _stub_db_and_store: MemoryStore
) -> None:
    captured: dict = {}

    def _fake_stream(message, history=None, request_id="", user_context=None, *,
                     deadline=None, stop=None):
        captured["history"] = list(history or [])
        captured["message"] = message
        yield {"type": "status", "step": "generating", "message": "正在组织回答"}
        yield {"type": "token", "text": "第二轮回答"}
        yield {"type": "sources", "items": []}

    monkeypatch.setattr("server.api.agent_events.stream_reply", _fake_stream)

    with TestClient(app) as client:
        token, _ = _register(client, "hist-user")
        headers = {"Authorization": f"Bearer {token}"}
        # 先建会话并写入一轮已完成历史
        session = client.post("/api/sessions", headers=headers, json={"title": "多轮"}).json()
        sid = session["id"]
        from server.api import sessions_repo

        sessions_repo.insert_message(sid, role="user", content="第一问", status="completed")
        sessions_repo.insert_message(sid, role="assistant", content="第一答", status="completed")

        res = client.post(
            "/api/chat",
            headers=headers,
            json={"session_id": sid, "message": "第二问", "client_request_id": "hist-1"},
        )
    assert res.status_code == 200
    assert captured["message"] == "第二问"
    assert captured["history"] == [
        {"role": "user", "content": "第一问"},
        {"role": "assistant", "content": "第一答"},
    ]
    events = _parse_sse(res.text)
    assert any(n == "done" for n, _ in events)
    _, done = next(item for item in events if item[0] == "done")
    assert done["session_id"] == sid

    # 助手消息已落库
    msgs = _stub_db_and_store.messages[sid]
    assert msgs[-1].role == "assistant"
    assert msgs[-1].status == "completed"
    assert msgs[-1].content == "第二轮回答"


def test_chat_foreign_session_404(_stub_db_and_store: MemoryStore) -> None:
    with TestClient(app) as client:
        token_a, _ = _register(client, "owner")
        token_b, _ = _register(client, "intruder")
        sid = client.post(
            "/api/sessions",
            headers={"Authorization": f"Bearer {token_a}"},
            json={},
        ).json()["id"]
        res = client.post(
            "/api/chat",
            headers={"Authorization": f"Bearer {token_b}"},
            json={"session_id": sid, "message": "偷听"},
        )
    assert res.status_code == 404
    assert res.json()["code"] == "not_found"


@pytest.mark.parametrize("password", ["a" * 73, "中" * 25, "短密码", "1234567"])
@pytest.mark.parametrize("path", ["register", "login"])
def test_invalid_password_explicit_400(password, path):
    with TestClient(app) as client:
        res = client.post(f"/api/auth/{path}", json={"account": "length-user", "password": password})
    assert res.status_code == 400
    assert res.json()["message"] == "密码至少 8 字符且 UTF-8 编码不超过 72 字节"
    assert password not in res.text
    with pytest.raises(ValueError):
        hash_password(password)


@pytest.mark.parametrize("password", ["a" * 72, "中" * 24, "中英混合abcd"])
def test_password_utf8_boundary_not_truncated(password):
    with TestClient(app) as client:
        registered = client.post("/api/auth/register",
                                 json={"account": "boundary", "password": password})
        assert registered.status_code == 201
        login = client.post("/api/auth/login", json={"account": "boundary", "password": password})
    assert login.status_code == 200
    digest = hash_password(password)
    assert verify_password(password, digest)
    assert not verify_password(password + "x", digest)


@pytest.mark.parametrize("account", ["", " ", "a" * 65, "中" * 65])
def test_account_length_400(account):
    with TestClient(app) as client:
        res = client.post("/api/auth/register", json={"account": account, "password": "password1"})
    assert res.status_code == 400
    assert res.json()["message"] == "账号须为 1 至 64 字符"


def test_unknown_account_uses_dummy_hash_and_same_message(monkeypatch, _stub_db_and_store):
    from server.api.auth_passwords import DUMMY_HASH
    calls = []
    def verify(password, digest):
        calls.append(digest)
        return False
    _stub_db_and_store.create_user("known", "stored-test-digest")
    monkeypatch.setattr("server.api.auth_routes.verify_password", verify)
    with TestClient(app) as client:
        known = client.post("/api/auth/login", json={"account": "known", "password": "password1"})
        unknown = client.post("/api/auth/login", json={"account": "absent", "password": "password1"})
    assert calls == ["stored-test-digest", DUMMY_HASH]
    assert known.status_code == unknown.status_code == 401
    assert known.json() == unknown.json()


def test_auth_rate_limit_ip_and_account_ttl(monkeypatch):
    from server.api.rate_limit import AuthLimiter
    now = [100.0]
    from types import SimpleNamespace
    monkeypatch.setattr("server.api.rate_limit.time", SimpleNamespace(monotonic=lambda: now[0]))
    monkeypatch.setattr("server.api.auth_routes.AUTH_RATE_LIMITER", AuthLimiter(limit=1, ttl=10))
    # 不在TestClient内部改变monotonic时间，避免影响事件循环计时。
    with TestClient(app) as client:
        first = client.post("/api/auth/login", json={"account": "absent", "password": "password1"})
        limited = client.post("/api/auth/login", json={"account": "another", "password": "password1"})
    assert first.status_code == 401 and limited.status_code == 429
    now[0] += 11
    with TestClient(app) as client:
        reset = client.post("/api/auth/login", json={"account": "absent", "password": "password1"})
    assert reset.status_code == 401

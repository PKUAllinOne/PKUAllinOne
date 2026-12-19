"""POST /api/attachments 与 /api/chat 附件校验（契约④第四阶段）。

数据库用内存假实现，文件落 tmp_path，不连真库、不调真模型。
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from server.api.main import app
from tests.auth_fakes import MemoryStore

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
JPEG = b"\xff\xd8\xff" + b"\x00" * 16
GIF = b"GIF89a" + b"\x00" * 16
WEBP = b"RIFF" + b"\x00\x00\x00\x00" + b"WEBP" + b"\x00" * 16


class FakeAttachments:
    def __init__(self):
        self.rows = {}

    def create_attachment(self, user_id, attachment_id, *, filename, mime, size, expires_at):
        from server.api.attachments_routes import AttachmentRow

        row = AttachmentRow(attachment_id, user_id, filename, mime, size,
                            datetime.now(UTC), expires_at, None)
        self.rows[attachment_id] = row
        return row

    def get_attachment(self, attachment_id):
        return self.rows.get(attachment_id)


def _refuse_db():
    raise OSError("tests must not touch a real database")


@pytest.fixture()
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("JWT_SECRET", "test-jwt-secret-at-least-32-bytes!!")
    monkeypatch.setattr("server.api.main.db_connect", _refuse_db)
    monkeypatch.setenv("ATTACHMENT_STORAGE_DIR", str(tmp_path / "attachments"))
    monkeypatch.setenv("ATTACHMENT_MAX_BYTES", "1000")
    monkeypatch.setenv("ATTACHMENT_MAX_PER_MESSAGE", "2")
    monkeypatch.setenv("ATTACHMENT_RETENTION_HOURS", "24")
    MemoryStore().install(monkeypatch)
    fake = FakeAttachments()
    monkeypatch.setattr("server.api.attachments_routes.create_attachment", fake.create_attachment)
    monkeypatch.setattr("server.api.attachments_routes.get_attachment", fake.get_attachment)
    with TestClient(app) as client:
        yield client, fake, tmp_path / "attachments"

def _auth(client: TestClient, account: str) -> dict[str, str]:
    res = client.post("/api/auth/register",
                      json={"account": account, "password": "password1"})
    assert res.status_code == 201
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


@pytest.mark.parametrize("data,expected_mime", [
    (PNG, "image/png"), (JPEG, "image/jpeg"), (GIF, "image/gif"), (WEBP, "image/webp")])
def test_upload_accepts_supported_images_by_content(env, data, expected_mime):
    client, fake, root = env
    res = client.post("/api/attachments",
                      files={"file": ("picture.bin", data, "application/octet-stream")},
                      headers=_auth(client, "upload-ok"))
    assert res.status_code == 201
    body = res.json()
    assert body["mime"] == expected_mime
    assert body["size"] == len(data) and body["expired"] is False
    assert set(body) >= {"id", "mime", "size", "created_at", "expires_at", "expired"}
    assert (root / body["id"]).read_bytes() == data
    assert body["id"] in fake.rows


def test_upload_rejects_non_image_content_regardless_of_declared_mime(env):
    client, _, _ = env
    res = client.post("/api/attachments",
                      files={"file": ("fake.png", b"not an image", "image/png")},
                      headers=_auth(client, "upload-bad"))
    assert res.status_code == 415
    assert res.json()["code"] == "unsupported_media_type"


def test_upload_rejects_empty_file(env):
    client, _, _ = env
    res = client.post("/api/attachments", files={"file": ("empty.png", b"", "image/png")},
                      headers=_auth(client, "upload-empty"))
    assert res.status_code == 415
    assert res.json()["code"] == "unsupported_media_type"


def test_upload_rejects_oversized_file(env):
    client, fake, root = env
    big = PNG + b"\x00" * 2000
    res = client.post("/api/attachments", files={"file": ("big.png", big, "image/png")},
                      headers=_auth(client, "upload-big"))
    assert res.status_code == 413
    assert res.json()["code"] == "attachment_too_large"
    assert fake.rows == {}
    assert not root.exists() or list(root.iterdir()) == []


def test_upload_strips_path_from_filename(env):
    client, _, root = env
    res = client.post("/api/attachments",
                      files={"file": ("..\\..\\evil.png", PNG, "image/png")},
                      headers=_auth(client, "upload-name"))
    assert res.status_code == 201
    assert res.json()["filename"] == "evil.png"
    assert not (root / "evil.png").exists()


def test_upload_requires_auth(env):
    client, _, _ = env
    res = client.post("/api/attachments", files={"file": ("a.png", PNG, "image/png")})
    assert res.status_code == 401


def _stream_stub(captured: dict):
    def stream(message, history, request_id, user_context=None, *,
               attachments=None, deadline=None, stop=None):
        captured["attachments"] = attachments
        yield {"type": "token", "text": "收到图片"}
        yield {"type": "sources", "items": []}
        yield {"type": "usage", "prompt_tokens": 1, "completion_tokens": 1,
               "total_tokens": 2, "estimated": False}

    return stream


def test_chat_passes_owned_attachment_bytes_to_agent(env, monkeypatch):
    client, _, _ = env
    captured: dict = {}
    monkeypatch.setattr("server.api.agent_events.stream_reply", _stream_stub(captured))
    headers = _auth(client, "chat-owner")
    uploaded = client.post("/api/attachments", files={"file": ("a.png", PNG, "image/png")},
                           headers=headers).json()

    res = client.post("/api/chat", json={"message": "图里写了什么", "attachments": [uploaded["id"]]},
                      headers=headers)

    assert res.status_code == 200
    assert "event: error" not in res.text
    assert captured["attachments"] == [
        {"id": uploaded["id"], "mime": "image/png", "data": PNG}]


def test_session_messages_backfill_attachment_metadata(env, monkeypatch):
    client, fake, _ = env
    captured: dict = {}
    monkeypatch.setattr("server.api.agent_events.stream_reply", _stream_stub(captured))
    headers = _auth(client, "history-owner")
    first = client.post("/api/attachments", files={"file": ("a.png", PNG, "image/png")},
                        headers=headers).json()
    second = client.post("/api/attachments", files={"file": ("b.png", PNG, "image/png")},
                         headers=headers).json()

    res = client.post(
        "/api/chat",
        json={"message": "图里写了什么", "attachments": [first["id"], second["id"]]},
        headers=headers)
    assert res.status_code == 200 and "event: done" in res.text
    sid = client.get("/api/sessions", headers=headers).json()["items"][0]["id"]

    messages = client.get(f"/api/sessions/{sid}/messages", headers=headers).json()["items"]
    assert [m["role"] for m in messages] == ["user", "assistant"]
    keys = ("id", "filename", "mime", "size", "created_at", "expires_at", "expired")
    assert messages[0]["attachments"] == [
        {k: first[k] for k in keys}, {k: second[k] for k in keys}]
    assert messages[1]["attachments"] == []

    row = fake.rows[second["id"]]
    fake.rows[second["id"]] = replace(row, expires_at=datetime.now(UTC) - timedelta(seconds=1))
    expired = client.get(f"/api/sessions/{sid}/messages", headers=headers).json()["items"]
    assert [a["expired"] for a in expired[0]["attachments"]] == [False, True]
    assert [a["id"] for a in expired[0]["attachments"]] == [first["id"], second["id"]]
    assert all("data" not in a for a in expired[0]["attachments"])

    follow_up = client.post("/api/chat", json={"message": "继续", "session_id": sid},
                            headers=headers)
    assert follow_up.status_code == 200
    messages = client.get(f"/api/sessions/{sid}/messages", headers=headers).json()["items"]
    assert [m["role"] for m in messages] == ["user", "assistant", "user", "assistant"]
    assert messages[0]["attachments"] and messages[2]["attachments"] == []


def test_chat_rejects_other_users_attachment(env, monkeypatch):
    client, _, _ = env
    captured: dict = {}
    monkeypatch.setattr("server.api.agent_events.stream_reply", _stream_stub(captured))
    owner = _auth(client, "att-owner")
    other = _auth(client, "att-other")
    uploaded = client.post("/api/attachments", files={"file": ("a.png", PNG, "image/png")},
                           headers=owner).json()

    res = client.post("/api/chat", json={"message": "看图", "attachments": [uploaded["id"]]},
                      headers=other)

    assert res.status_code == 400
    assert res.json()["code"] == "invalid_request"
    assert captured == {}


def test_chat_rejects_expired_attachment(env, monkeypatch):
    client, fake, _ = env
    captured: dict = {}
    monkeypatch.setattr("server.api.agent_events.stream_reply", _stream_stub(captured))
    headers = _auth(client, "att-expired")
    uploaded = client.post("/api/attachments", files={"file": ("a.png", PNG, "image/png")},
                           headers=headers).json()
    row = fake.rows[uploaded["id"]]
    fake.rows[uploaded["id"]] = replace(row, expires_at=datetime.now(UTC) - timedelta(seconds=1))

    res = client.post("/api/chat", json={"message": "看图", "attachments": [uploaded["id"]]},
                      headers=headers)

    assert res.status_code == 400
    assert res.json()["code"] == "invalid_request"
    assert captured == {}


def test_chat_rejects_unknown_attachment_and_too_many(env, monkeypatch):
    client, _, _ = env
    captured: dict = {}
    monkeypatch.setattr("server.api.agent_events.stream_reply", _stream_stub(captured))
    headers = _auth(client, "att-limits")

    unknown = client.post("/api/chat", json={"message": "看图", "attachments": ["att-missing"]},
                          headers=headers)
    assert unknown.status_code == 400 and unknown.json()["code"] == "invalid_request"

    too_many_env = client.post(
        "/api/chat", json={"message": "看图", "attachments": ["a", "b", "c"]}, headers=headers)
    assert too_many_env.status_code == 400 and too_many_env.json()["code"] == "invalid_request"

    too_many_contract = client.post(
        "/api/chat", json={"message": "看图", "attachments": [str(i) for i in range(9)]},
        headers=headers)
    assert too_many_contract.status_code == 400
    assert too_many_contract.json()["code"] == "invalid_request"
    assert captured == {}

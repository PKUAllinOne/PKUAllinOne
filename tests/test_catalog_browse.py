"""BL-S-02 分类浏览：契约增量路径，不连真库。"""

from __future__ import annotations

import secrets

import pytest
from fastapi.testclient import TestClient

from server.api.auth_tokens import create_access_token
from server.api.errors import ApiHTTPError
from server.api.main import app
from tests.auth_fakes import MemoryStore


def _refuse_db():
    raise OSError("禁止连接真实数据库")


@pytest.fixture
def store(monkeypatch):
    monkeypatch.setenv("APP_ENV", "ci")
    monkeypatch.setenv("JWT_SECRET", secrets.token_urlsafe(32))
    for target in (
        "server.api.main.db_connect",
        "server.api.sessions_repo.connect",
        "server.api.users_repo.connect",
        "core.db.connect",
        "server.api.catalog_repo.connect",
    ):
        monkeypatch.setattr(target, _refuse_db)
    memory = MemoryStore()
    memory.install(monkeypatch)
    return memory


def _headers(store, account="alice"):
    user = store.create_user(account, "unused-hash")
    return {"Authorization": "Bearer " + create_access_token(user.id)}


def test_list_documents_filters_and_pagination(monkeypatch, store):
    docs = [
        {
            "doc_id": "d1",
            "title": "本科生选课通知",
            "department": "教务部",
            "category": "课程",
            "domain": "jiaowu-web",
            "source_url": "https://example.com/1",
            "snippet": "补退选",
            "published_at": None,
            "source_type": "official",
        },
        {
            "doc_id": "d2",
            "title": "图书馆开放时间",
            "department": "图书馆",
            "category": "办事流程",
            "domain": "lib",
            "source_url": "https://example.com/2",
            "snippet": "开放",
            "published_at": None,
            "source_type": "official",
        },
    ]

    def fake_list(**kwargs):
        items = docs
        if kwargs.get("department"):
            items = [d for d in items if d["department"] == kwargs["department"]]
        if kwargs.get("q"):
            items = [d for d in items if kwargs["q"] in d["title"]]
        return {"items": items, "total": len(items), "limit": kwargs["limit"], "offset": kwargs["offset"]}

    monkeypatch.setattr("server.api.catalog_routes.catalog_repo.list_documents", fake_list)
    headers = _headers(store)
    with TestClient(app) as client:
        assert client.get("/api/documents").status_code == 401
        res = client.get("/api/documents", headers=headers, params={"department": "教务部"})
        assert res.status_code == 200
        body = res.json()
        assert body["total"] == 1 and body["items"][0]["doc_id"] == "d1"
        res2 = client.get("/api/documents", headers=headers, params={"q": "图书馆"})
        assert res2.json()["items"][0]["title"] == "图书馆开放时间"


def test_get_document_not_found_and_ok(monkeypatch, store):
    headers = _headers(store)

    def missing(doc_id: str):
        raise ApiHTTPError(404, "not_found", "文档不存在", retryable=False)

    monkeypatch.setattr("server.api.catalog_routes.catalog_repo.get_document", missing)
    with TestClient(app) as client:
        res = client.get("/api/documents/nope", headers=headers)
        assert res.status_code == 404
        assert res.json()["code"] == "not_found"

    monkeypatch.setattr(
        "server.api.catalog_routes.catalog_repo.get_document",
        lambda doc_id: {
            "doc_id": doc_id,
            "title": "t",
            "department": "教务部",
            "category": "课程",
            "domain": "jiaowu-web",
            "source_url": "https://example.com/x",
            "snippet": "s",
            "published_at": None,
            "source_type": "official",
            "content": "正文",
        },
    )
    with TestClient(app) as client:
        res = client.get("/api/documents/d1", headers=headers)
        assert res.status_code == 200
        assert res.json()["content"] == "正文"

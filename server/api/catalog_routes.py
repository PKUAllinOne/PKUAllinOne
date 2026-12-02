"""分类浏览 API：GET /api/documents、GET /api/documents/{doc_id}。"""

from __future__ import annotations

from fastapi import APIRouter, Query

from server.api import catalog_repo
from server.api.deps import RequireUser

router = APIRouter()


@router.get("/api/documents")
def list_documents(
    user: RequireUser,
    domain: str | None = Query(default=None),
    department: str | None = Query(default=None),
    category: str | None = Query(default=None),
    q: str | None = Query(default=None, description="按标题关键词过滤"),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict:
    _ = user
    return catalog_repo.list_documents(
        domain=domain,
        department=department,
        category=category,
        q=q,
        limit=limit,
        offset=offset,
    )


@router.get("/api/documents/{doc_id}")
def get_document(doc_id: str, user: RequireUser) -> dict:
    _ = user
    return catalog_repo.get_document(doc_id)

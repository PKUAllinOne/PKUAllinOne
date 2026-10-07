"""契约③ search 工具雏形：真实现查 pgvector / mock 读 fixtures（同签名，MOCK_SEARCH 切换）。

契约纪律（docs/roles/03）：
- 结果必须带齐 text / chunk_id / doc_id / title / source_url / section_path / score；
- 失败要响亮地失败——不许静默返回空结果；
- Demo 只有向量检索；混合检索（语义+关键词）、重排、filters 是正式版 TODO（签名先按契约占位）。
"""

import json
from pathlib import Path

from core.config import mock_search
from core.db import connect, vec_str
from core.embeddings import embed_texts

FIXTURES_DIR = Path(__file__).parent / "fixtures" / "search"


def search(query: str, top_k: int = 3, filters: dict | None = None) -> list[dict]:
    """契约③：混合检索 + 重排一步到位（Demo 雏形 = 仅向量检索）。

    filters（domain/department/category 过滤）是正式版 TODO，签名先按契约占位。
    """
    if mock_search():
        return _search_mock(query)
    return _search_pgvector(query, top_k)


# ---------- mock：同签名的假实现，读"问题 → chunks"映射文件 ----------
# mock 纪律（docs/demo/Demo示范实现指南 §二）：接口签名零私货；fixtures 录制自真实运行后覆盖。


def _normalize(q: str) -> str:
    return q.strip().rstrip("？！?!。.")


def _search_mock(query: str) -> list[dict]:
    target = _normalize(query)
    for path in sorted(FIXTURES_DIR.glob("*.json")):
        fixture = json.loads(path.read_text(encoding="utf-8"))
        if "_meta" in fixture and _normalize(fixture.get("question", "")) == target:
            return fixture["chunks"]
    # 未知问题：放映模式没有对应录制——返回空，让 prompt 规则 2 走拒答链路
    print(f"[mock search] 无匹配 fixture（问题：{query!r}）→ 返回空 → 拒答链路")
    return []


# ---------- 真实现：BGE-M3 向量化 + pgvector ----------


def _search_pgvector(query: str, top_k: int) -> list[dict]:
    sql = """
        SELECT c.chunk_id, c.doc_id, c.text, c.heading, c.section_path,
               d.title, d.source_url,
               1 - (c.embedding <=> %(q)s::vector) AS score
        FROM chunks c
        JOIN documents d USING (doc_id)
        ORDER BY c.embedding <=> %(q)s::vector
        LIMIT %(k)s
    """
    try:
        vec = embed_texts([query])[0]
        with connect() as conn, conn.cursor() as cur:
            cur.execute(sql, {"q": vec_str(vec), "k": top_k})
            rows = cur.fetchall()
    except Exception as e:
        # 契约③纪律：响亮失败，不许静默返回空——Agent 拿到空会以为"知识库里没有"
        raise RuntimeError(f"检索失败：{e}") from e

    return [
        {
            "chunk_id": r[0],
            "doc_id": r[1],
            "text": r[2],
            "heading": r[3],
            "section_path": r[4],
            "title": r[5],
            "source_url": r[6],
            "score": round(float(r[7]), 4),
        }
        for r in rows
    ]

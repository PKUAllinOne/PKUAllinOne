"""契约③ ingest 工具雏形：data/clean/*.jsonl → BGE-M3 向量化 → pgvector。

用法：uv run python -m server.retrieval.ingest
前置：docker compose -f deploy/docker-compose.yml up -d；.env 配好 SILICONFLOW_API_KEY；
     已跑过 pipeline.clean（产出已通过 contracts/ schema 校验）。

契约③的设计：数据域负责人将来不碰数据库，只调这个工具完成"数据就位"；
向量化模型全局只有一份（core/embeddings），离线入库与在线查询天然一致。
"""

import json

from core.config import DATA_DIR
from core.db import connect, init_schema, vec_str
from core.embeddings import embed_texts

CLEAN_DIR = DATA_DIR / "clean"


def main() -> None:
    docs_path = CLEAN_DIR / "documents.jsonl"
    chunks_path = CLEAN_DIR / "chunks.jsonl"
    if not docs_path.exists() or not chunks_path.exists():
        raise SystemExit("data/clean/ 下没有数据——先手工收集页面并跑 pipeline.clean（见其文件头说明）")

    docs = [json.loads(l) for l in docs_path.read_text(encoding="utf-8").splitlines() if l.strip()]
    chunks = [json.loads(l) for l in chunks_path.read_text(encoding="utf-8").splitlines() if l.strip()]

    print(f"向量化 {len(chunks)} 个 chunk（BGE-M3 @ 硅基流动）…")
    vectors = embed_texts([c["text"] for c in chunks])

    with connect() as conn:
        init_schema(conn)
        with conn.cursor() as cur:
            cur.executemany(
                """
                INSERT INTO documents (doc_id, domain, source_url, department, category,
                                       title, content, raw_path, fetched_at, cleaned_at, extra)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (doc_id) DO UPDATE
                    SET content = EXCLUDED.content, cleaned_at = EXCLUDED.cleaned_at
                """,
                [
                    (
                        d["doc_id"], d["domain"], d["source_url"], d["department"],
                        d["category"], d["title"], d["content"], d.get("raw_path"),
                        d.get("fetched_at"), d.get("cleaned_at"),
                        json.dumps(d.get("extra", {}), ensure_ascii=False),
                    )
                    for d in docs
                ],
            )
            cur.executemany(
                """
                INSERT INTO chunks (chunk_id, doc_id, text, heading, section_path,
                                    order_in_doc, embedding)
                VALUES (%s,%s,%s,%s,%s,%s,%s::vector)
                ON CONFLICT (chunk_id) DO UPDATE
                    SET text = EXCLUDED.text, embedding = EXCLUDED.embedding
                """,
                [
                    (
                        c["chunk_id"], c["doc_id"], c["text"], c.get("heading"),
                        c.get("section_path"), c.get("order_in_doc"), vec_str(v),
                    )
                    for c, v in zip(chunks, vectors)
                ],
            )

    # 契约③：ingest 返回入库报告
    print(f"入库完成：{len(docs)} 份 document、{len(chunks)} 个 chunk → pgvector")
    print("下一步：uv run python record.py 录制三问的 fixtures")


if __name__ == "__main__":
    main()

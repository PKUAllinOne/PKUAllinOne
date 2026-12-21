"""契约③入库：全批预校验，按文档向量化，事务内替换该文档的全部 chunks。"""

import argparse
import hashlib
import json
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

from core.config import DATA_DIR, app_env, is_shared_env
from core.db import connect, init_schema, psycopg, vec_str
from core.embeddings import MODEL_NAME, EmbeddingError, embed_texts
from server.retrieval.chunking import DEFAULT_CHUNKING, chunk_document
from server.retrieval.types import IngestReport, RetrievalError
from server.retrieval.validation import normalize_document, validate_record

CLEAN_DIR = DATA_DIR / "clean"
DOCUMENT_COLUMNS = (
    "doc_id", "domain", "source_url", "department", "category", "title", "content",
    "raw_path", "fetched_at", "cleaned_at", "extra", "source_type", "published_at", "content_hash",
)
UPSERT_DOCUMENT = (
    f"INSERT INTO documents ({','.join(DOCUMENT_COLUMNS)}) "
    f"VALUES ({','.join(['%s'] * len(DOCUMENT_COLUMNS))}) ON CONFLICT (doc_id) DO UPDATE SET "
    + ",".join(f"{key}=EXCLUDED.{key}" for key in DOCUMENT_COLUMNS if key != "doc_id")
)


def _prepare(documents: list[dict], chunks: list[dict] | None):
    if not isinstance(documents, list) or (chunks is not None and not isinstance(chunks, list)):
        raise RetrievalError("invalid_input", "documents/chunks 必须为列表")
    docs = [normalize_document(d) for d in documents]
    ids = [d["doc_id"] for d in docs]
    if len(ids) != len(set(ids)):
        raise RetrievalError("invalid_input", "存在重复 doc_id")
    actual = chunks if chunks is not None else [c for d in docs for c in chunk_document(d)]
    grouped, chunk_ids, positions = defaultdict(list), set(), set()
    for chunk in actual:
        validate_record("chunk", chunk)
        position = (chunk["doc_id"], chunk["order_in_doc"])
        if chunk["chunk_id"] in chunk_ids or position in positions:
            raise RetrievalError("invalid_input", "存在重复 chunk_id 或文档内顺序")
        if chunk["doc_id"] not in ids:
            raise RetrievalError("invalid_input", "chunk 引用不存在于本批的 document")
        chunk_ids.add(chunk["chunk_id"])
        positions.add(position)
        grouped[chunk["doc_id"]].append(chunk)
    if any(not grouped[doc_id] for doc_id in ids):
        raise RetrievalError("invalid_input", "每份 document 至少需要一个非空 chunk")
    return docs, grouped


def _replace_document(document: dict, chunks: list[dict], vectors: list[list[float]]) -> None:
    if len(chunks) != len(vectors):
        raise RetrievalError("invalid_response", "向量数量与 chunk 数量不一致")
    values = {**document,
              "content_hash": hashlib.sha256(document["content"].encode()).hexdigest(),
              "extra": psycopg.types.json.Jsonb(document["extra"])}
    # connect 上下文提交/回滚整个文档；upsert 获得文档行锁，序列化同一文档的更新。
    with connect() as conn, conn.cursor() as cur:
        cur.execute(UPSERT_DOCUMENT, [values[key] for key in DOCUMENT_COLUMNS])
        cur.execute(
            "SELECT chunk_id FROM chunks WHERE chunk_id = ANY(%s) AND doc_id <> %s LIMIT 1",
            ([c["chunk_id"] for c in chunks], document["doc_id"]),
        )
        if cur.fetchone():
            raise RetrievalError("invalid_input", "chunk_id 已属于其他文档")
        cur.execute("DELETE FROM chunks WHERE doc_id = %s", (document["doc_id"],))
        cur.executemany(
            """INSERT INTO chunks
               (chunk_id, doc_id, text, heading, section_path, order_in_doc, extra, embedding)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s::vector)""",
            [(c["chunk_id"], c["doc_id"], c["text"], c["heading"], c["section_path"],
              c["order_in_doc"], psycopg.types.json.Jsonb(c["extra"]), vec_str(v))
             for c, v in zip(chunks, vectors, strict=True)],
        )


def ingest(documents: list[dict], chunks: list[dict] | None = None) -> IngestReport:
    """无效输入整批拒绝且不写库；运行期失败逐文档报告，保留该文档旧版本。"""
    docs, grouped = _prepare(documents, chunks)
    report = IngestReport(
        document_count=len(docs), input_chunk_count=len(chunks) if chunks is not None else 0,
        chunking={"mode": "default", **DEFAULT_CHUNKING} if chunks is None else {
            "mode": "supplied", "configurations": [json.loads(value) for value in sorted({
                json.dumps({k: c["extra"][k] for k in DEFAULT_CHUNKING if k in c["extra"]},
                           sort_keys=True) for c in chunks
            })],
        },
        embedding_model=MODEL_NAME, ingested_at=datetime.now(UTC).isoformat(),
    )
    if not docs:
        return report
    try:
        with connect() as conn:
            init_schema(conn)
    except (psycopg.errors.ConnectionTimeout, psycopg.errors.QueryCanceled) as exc:
        raise RetrievalError("timeout", "数据库初始化超时", True) from exc
    except psycopg.Error as exc:
        raise RetrievalError("unavailable", "数据库初始化失败", True) from exc
    except ValueError as exc:
        raise RetrievalError("invalid_config", "数据库连接配置无效") from exc
    for document in docs:
        doc_chunks = sorted(grouped[document["doc_id"]], key=lambda c: c["order_in_doc"])
        try:
            vectors = embed_texts([c["text"] for c in doc_chunks])
            _replace_document(document, doc_chunks, vectors)
        except (EmbeddingError, RetrievalError, psycopg.Error, TimeoutError) as exc:
            if isinstance(exc, (TimeoutError, psycopg.errors.QueryCanceled,
                                psycopg.errors.ConnectionTimeout)):
                exc = RetrievalError("timeout", "文档写入超时，旧版本已保留", True)
            elif isinstance(exc, psycopg.IntegrityError):
                exc = RetrievalError("invalid_input", "文档数据违反数据库约束")
            report.failed += 1
            report.failures.append({
                "doc_id": document["doc_id"], "code": getattr(exc, "code", "unavailable"),
                "message": getattr(exc, "message", "文档写入失败，旧版本已保留"),
                "retryable": getattr(exc, "retryable", True),
            })
        else:
            report.succeeded += 1
            report.chunk_count += len(doc_chunks)
    return report


def retire_documents(domain: str, keep_doc_ids: set[str], *, force: bool = False) -> IngestReport:
    """仅传入该域完整快照。空集合会下线整个域，共享环境需显式确认。"""
    if not isinstance(domain, str) or not domain.strip() or domain != domain.strip():
        raise RetrievalError("invalid_input", "domain 必须为非空域名且首尾无空白")
    if not isinstance(keep_doc_ids, set) or any(
        not isinstance(key, str) or not key.strip() or key != key.strip() for key in keep_doc_ids
    ):
        raise RetrievalError("invalid_input", "keep_doc_ids 必须为非空白文档 ID 的集合")
    if is_shared_env() and force is not True:
        raise RetrievalError("confirm_required", "共享环境下线文档须显式确认 force=True")

    now = datetime.now(UTC).isoformat()
    report = IngestReport(document_count=0, input_chunk_count=0, ingested_at=now,
                          chunking={"mode": "retire"}, embedding_model="")
    # UPDATE 获得行锁，直到删除切片后一起提交，避免与同一文档的 upsert 交错。
    try:
        with connect() as conn, conn.cursor() as cur:
            cur.execute(
                """UPDATE documents AS d
                   SET extra = COALESCE(d.extra, '{}'::jsonb) || %s
                   WHERE d.domain = %s AND NOT (d.doc_id = ANY(%s::text[]))
                     AND (NOT COALESCE(d.extra @> '{"deleted":true,"index_status":"deleted"}', false)
                          OR EXISTS (SELECT 1 FROM chunks c WHERE c.doc_id = d.doc_id))
                   RETURNING d.doc_id""",
                (psycopg.types.json.Jsonb({"deleted": True, "index_status": "deleted",
                                           "retired_at": now}), domain, sorted(keep_doc_ids)),
            )
            retired = sorted(row[0] for row in cur.fetchall())
            if retired:
                cur.execute("DELETE FROM chunks WHERE doc_id = ANY(%s)", (retired,))
    except (TimeoutError, psycopg.errors.ConnectionTimeout, psycopg.errors.QueryCanceled) as exc:
        raise RetrievalError("timeout", "文档下线超时", True) from exc
    except psycopg.Error as exc:
        raise RetrievalError("unavailable", "文档下线失败", True) from exc
    except ValueError as exc:
        raise RetrievalError("invalid_config", "数据库连接配置无效") from exc

    report.retired_doc_ids = retired
    report.document_count = report.succeeded = len(retired)
    return report


def _read_jsonl(path: Path) -> list[dict]:
    try:
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
                if line.strip()]
    except (OSError, ValueError) as exc:
        raise RetrievalError("invalid_input", f"无法读取 JSONL：{path.name}") from exc


def load_clean_data(root: Path = CLEAN_DIR) -> tuple[list[dict], list[dict]]:
    """分域目录优先；仅没有任何分域产物时读取旧 Demo，避免重复导入。"""
    domains = sorted(p for p in root.iterdir() if p.is_dir()) if root.is_dir() else []
    folders = [p for p in domains if (p / "documents.jsonl").exists()
               or (p / "chunks.jsonl").exists()]
    if not folders:
        folders = [root]
    documents, chunks = [], []
    for folder in folders:
        domain_docs = _read_jsonl(folder / "documents.jsonl")
        if folder != root and any(not isinstance(d, dict) or d.get("domain") != folder.name
                                  for d in domain_docs):
            raise RetrievalError("invalid_input", "目录名与 document.domain 不一致")
        documents.extend(domain_docs)
        chunks.extend(_read_jsonl(folder / "chunks.jsonl"))
    return documents, chunks


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=CLEAN_DIR)
    parser.add_argument("--structured-only", action="store_true",
                        help="仅导入课程目录/资料元数据/已有开课记录，不调用 embedding")
    parser.add_argument("--with-structured", action="store_true",
                        help="同时预校验并导入课程结构化元数据")
    parser.add_argument("--validate-only", action="store_true", help="只做本地校验，不连接模型或数据库")
    parser.add_argument(
        "--force", action="store_true",
        help="共享环境（staging/production）写库前必须显式确认：ingest 是事务内替换文档全部 chunks 的破坏性写入",
    )
    args = parser.parse_args()
    if is_shared_env() and not args.force and not args.validate_only:
        print(json.dumps({
            "code": "confirm_required",
            "message": f"当前 APP_ENV={app_env()} 是共享环境；"
                       "ingest 会替换目标库中已有文档的全部 chunks，确认无误后加 --force 重跑",
            "retryable": False,
        }, ensure_ascii=False))
        raise SystemExit(2)
    try:
        structured = None
        if args.structured_only or args.with_structured:
            from server.retrieval.table import ingest_structured_data, load_structured_data
            structured = load_structured_data(args.data_dir)
        data = None if args.structured_only else load_clean_data(args.data_dir)
        if data is not None:
            _prepare(*data)  # 任一输入不合格时，避免先写结构化表再失败。
        if args.validate_only:
            print(json.dumps({"validation": "passed", "database_written": False,
                              "model_called": False,
                              "documents": len(data[0]) if data else 0,
                              "chunks": len(data[1]) if data else 0,
                              "structured_counts": [len(rows) for rows in structured] if structured else []},
                             ensure_ascii=False))
            return
        if structured is not None:
            print(json.dumps({"structured": ingest_structured_data(*structured).to_dict()}, ensure_ascii=False))
        if args.structured_only:
            return
        report = ingest(*data)
    except RetrievalError as exc:
        print(json.dumps({"code": exc.code, "message": exc.message,
                          "retryable": exc.retryable}, ensure_ascii=False))
        raise SystemExit(1) from exc
    print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    if report.failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()

"""入库预校验、失败隔离、事务边界和数据交接；测试不使用真实数据库。"""

import copy
import importlib
import json
from unittest.mock import MagicMock

import pytest

from core.db import psycopg
from core.embeddings import EmbeddingError
from server.retrieval.chunking import chunk_document
from server.retrieval.types import RetrievalError

ingestion = importlib.import_module("server.retrieval.ingest")


@pytest.fixture
def document():
    return {
        "doc_id": "official-1", "domain": "jiaowu-web", "source_type": "official",
        "source_url": "https://dean.pku.edu.cn/web/notice_details.php?id=1",
        "department": "教务部", "category": "流程", "title": "退课通知",
        "content": "# 退课通知\n\n## 办理\n\n到校内门户提交申请。",
        "raw_path": "data/raw/sample.html", "fetched_at": "2026-01-01T00:00:00Z",
        "cleaned_at": "2026-01-02T00:00:00Z", "published_at": None, "extra": {},
    }


def connection(monkeypatch):
    conn = MagicMock()
    conn.__enter__.return_value = conn
    monkeypatch.setattr(ingestion, "connect", lambda: conn)
    monkeypatch.setattr(ingestion, "init_schema", lambda _: None)
    return conn


def test_default_chunking_is_reproducible_and_preserves_table_code(document):
    document["content"] = (
        "# 退课通知\n\n## 表格\n\n|条件|操作|\n|---|---|\n|本科生|申请|\n\n"
        "## 示例\n\n```text\n第一行\n\n# 这不是标题\n第二行\n```"
    )
    chunks = chunk_document(document, 12, 2)
    assert chunks == chunk_document(document, 12, 2)
    assert len(chunks) == 2
    assert "|条件|操作|\n|---|---|\n|本科生|申请|" in chunks[0]["text"]
    assert "第一行\n\n# 这不是标题\n第二行" in chunks[1]["text"]
    assert chunks[1]["section_path"] == "教务部 > 退课通知 > 示例"


def test_long_text_chunks_have_no_empty_text_or_duplicate_ids(document):
    document["content"] = "## 规则\n\n" + "办理申请需要提交材料。" * 100
    chunks = chunk_document(document)
    assert len(chunks) > 1 and all(c["text"].strip() for c in chunks)
    assert len({c["chunk_id"] for c in chunks}) == len(chunks)
    assert all(len(c["text"]) <= 400 for c in chunks)


def test_default_ingest_report_and_no_input_mutation(monkeypatch, document):
    original = copy.deepcopy(document)
    connection(monkeypatch)
    stored = []
    monkeypatch.setattr(ingestion, "embed_texts", lambda texts: [[1.0] * 1024] * len(texts))
    monkeypatch.setattr(ingestion, "_replace_document", lambda *args: stored.append(args))
    report = ingestion.ingest([document])
    assert report.succeeded == 1 and report.failed == 0 and report.chunk_count == 1
    assert report.to_dict()["embedding_model"] == "BAAI/bge-m3"
    assert report.chunking["mode"] == "default"
    assert stored[0][0]["source_type"] == "official" and document == original


@pytest.mark.parametrize("bad", ["duplicate_document", "duplicate_chunk", "orphan", "blank",
                               "missing_source_type", "personal", "no_chunks"])
def test_bad_input_is_rejected_before_any_external_call(monkeypatch, document, bad):
    monkeypatch.setattr(ingestion, "connect", lambda: pytest.fail("database called"))
    monkeypatch.setattr(ingestion, "embed_texts", lambda _: pytest.fail("embedding called"))
    docs, chunks = [document], chunk_document(document)
    if bad == "duplicate_document":
        docs.append(document)
    elif bad == "duplicate_chunk":
        chunks.append(chunks[0])
    elif bad == "orphan":
        chunks[0]["doc_id"] = "missing"
    elif bad == "blank":
        chunks[0]["text"] = " "
    elif bad == "missing_source_type":
        document.pop("source_type")
        document["source_url"] = "https://unknown.example/"
    elif bad == "personal":
        document["source_type"] = "personal"
    else:
        chunks = []
    with pytest.raises(RetrievalError) as caught:
        ingestion.ingest(docs, chunks)
    assert caught.value.code == "invalid_input"


def test_legacy_demo_source_type_and_unknown_publication_are_preserved(document):
    document.pop("source_type")
    docs, _ = ingestion._prepare([document], None)
    assert docs[0]["source_type"] == "official"
    assert docs[0]["published_at"] is None


def test_community_defaults_to_requiring_permission(document):
    document["source_type"] = "community"
    docs, _ = ingestion._prepare([document], None)
    assert docs[0]["extra"]["access_required"] is True


def test_failed_embedding_never_replaces_old_document_and_reports(monkeypatch, document):
    connection(monkeypatch)
    replaced = []
    second = dict(document, doc_id="official-2")

    def embed(texts):
        if "broken" in texts[0]:
            raise EmbeddingError("unavailable", "模型不可用", True)
        return [[1.0] * 1024] * len(texts)

    document["content"] = "broken"
    monkeypatch.setattr(ingestion, "embed_texts", embed)
    monkeypatch.setattr(ingestion, "_replace_document", lambda d, *args: replaced.append(d["doc_id"]))
    report = ingestion.ingest([document, second])
    assert report.failed == report.succeeded == 1
    assert report.failures[0] == {"doc_id": "official-1", "code": "unavailable",
                                 "message": "模型不可用", "retryable": True}
    assert replaced == ["official-2"]


def test_write_failure_rolls_back_and_only_deletes_target_document(monkeypatch, document):
    conn = connection(monkeypatch)
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.return_value = None
    cur.executemany.side_effect = psycopg.OperationalError("simulated write failure")
    chunks = chunk_document(document)
    with pytest.raises(psycopg.OperationalError):
        ingestion._replace_document(document, chunks, [[1.0] * 1024])
    delete = [(sql, args) for sql, args in (c.args for c in cur.execute.call_args_list)
              if sql.startswith("DELETE")]
    assert delete == [("DELETE FROM chunks WHERE doc_id = %s", (document["doc_id"],))]
    assert conn.__exit__.call_args.args[0] is psycopg.OperationalError


def test_chunk_id_cannot_be_reassigned_to_another_document(monkeypatch, document):
    conn = connection(monkeypatch)
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.return_value = ("owned-chunk",)
    with pytest.raises(RetrievalError) as caught:
        ingestion._replace_document(document, chunk_document(document), [[1.0] * 1024])
    assert caught.value.code == "invalid_input"
    assert not any(c.args[0].startswith("DELETE") for c in cur.execute.call_args_list)


def test_empty_ingest_needs_no_database(monkeypatch):
    monkeypatch.setattr(ingestion, "connect", lambda: pytest.fail("database called"))
    assert ingestion.ingest([]).succeeded == 0


def test_domain_directories_take_precedence_over_legacy_demo(tmp_path, document):
    def write(folder, docs, chunks):
        folder.mkdir(exist_ok=True)
        for name, records in (("documents", docs), ("chunks", chunks)):
            (folder / f"{name}.jsonl").write_text(
                "\n".join(json.dumps(r) for r in records), encoding="utf-8")

    write(tmp_path, [dict(document, doc_id="legacy")], [])
    write(tmp_path / "jiaowu-web", [document], chunk_document(document))
    docs, chunks = ingestion.load_clean_data(tmp_path)
    assert [d["doc_id"] for d in docs] == [document["doc_id"]]
    assert chunks[0]["doc_id"] == document["doc_id"]


def test_domain_directory_requires_complete_pair(tmp_path):
    domain = tmp_path / "course"
    domain.mkdir()
    (domain / "documents.jsonl").write_text("", encoding="utf-8")
    with pytest.raises(RetrievalError) as caught:
        ingestion.load_clean_data(tmp_path)
    assert caught.value.code == "invalid_input"


def test_shared_env_ingest_requires_explicit_force(monkeypatch, capsys):
    """共享环境写库是破坏性替换，必须显式 --force 确认（防呆）。"""
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setattr(ingestion, "ingest", lambda *args: pytest.fail("ingest called"))
    monkeypatch.setattr("sys.argv", ["ingest"])
    with pytest.raises(SystemExit) as caught:
        ingestion.main()
    assert caught.value.code == 2
    assert "confirm_required" in capsys.readouterr().out


def test_dev_env_ingest_needs_no_force(monkeypatch):
    monkeypatch.setenv("APP_ENV", "dev")
    monkeypatch.setattr(ingestion, "load_clean_data", lambda root: ([], []))
    monkeypatch.setattr(ingestion, "ingest", lambda docs, chunks: ingestion.IngestReport(
        document_count=0, input_chunk_count=0))
    monkeypatch.setattr("sys.argv", ["ingest"])
    ingestion.main()  # 不抛即通过


def test_retire_scopes_update_and_only_removes_returned_chunks(monkeypatch):
    monkeypatch.setenv("APP_ENV", "ci")
    conn = connection(monkeypatch)
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchall.side_effect = [[("old-b",), ("old-a",)], []]
    report = ingestion.retire_documents("jiaowu-web", {"keep"})
    assert report.to_dict()["retired_doc_ids"] == ["old-a", "old-b"]
    assert report.document_count == report.succeeded == 2
    update, delete = cur.execute.call_args_list
    sql, (patch, domain, keep) = update.args
    assert "WHERE d.domain = %s AND NOT (d.doc_id = ANY(%s::text[]))" in sql
    assert (domain, keep) == ("jiaowu-web", ["keep"])
    assert "COALESCE(d.extra, '{}'::jsonb) ||" in sql
    assert patch.obj == {"deleted": True, "index_status": "deleted", "retired_at": report.ingested_at}
    assert "RETURNING d.doc_id" in sql
    assert delete.args == ("DELETE FROM chunks WHERE doc_id = ANY(%s)", (["old-a", "old-b"],))
    assert conn.__exit__.call_args.args[0] is None

    # 已下线且没有残留切片的文档不再更新或计数。
    assert """NOT COALESCE(d.extra @> '{"deleted":true,"index_status":"deleted"}'""" in sql
    again = ingestion.retire_documents("jiaowu-web", {"keep"})
    assert again.retired_doc_ids == [] and again.succeeded == 0
    assert cur.execute.call_count == 3


def test_retire_chunk_failure_aborts_entire_batch(monkeypatch):
    monkeypatch.setenv("APP_ENV", "dev")
    conn = connection(monkeypatch)
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchall.return_value = [("a",), ("b",)]
    cur.execute.side_effect = [None, psycopg.OperationalError("delete failed")]
    with pytest.raises(RetrievalError) as caught:
        ingestion.retire_documents("jiaowu-web", set())
    assert caught.value.code == "unavailable"
    assert conn.__exit__.call_args.args[0] is psycopg.OperationalError
    assert cur.execute.call_args_list[0].args[1][1:] == ("jiaowu-web", [])


@pytest.mark.parametrize("domain, keep", [(" ", set()), ("x", None), ("x", ["a"]),
                                          ("x", {""}), ("x", {" a"}), ("x", {1})])
def test_retire_rejects_invalid_snapshot_before_connect(monkeypatch, domain, keep):
    monkeypatch.setattr(ingestion, "connect", lambda: pytest.fail("database called"))
    with pytest.raises(RetrievalError) as caught:
        ingestion.retire_documents(domain, keep)
    assert caught.value.code == "invalid_input"


def test_retire_requires_shared_confirmation(monkeypatch):
    monkeypatch.setenv("APP_ENV", "staging")
    conn = connection(monkeypatch)
    with pytest.raises(RetrievalError) as caught:
        ingestion.retire_documents("jiaowu-web", {"keep"})
    assert caught.value.code == "confirm_required"
    conn.__enter__.assert_not_called()
    ingestion.retire_documents("jiaowu-web", {"keep"}, force=True)
    conn.__enter__.assert_called_once()

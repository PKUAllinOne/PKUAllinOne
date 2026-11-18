"""Offline regression tests for crawling boundaries, resumption and attachment extraction."""
import hashlib
import json
from pathlib import Path
from unittest.mock import Mock

import pymupdf
import pytest

from crawler.jiaowu import sync
from crawler.jiaowu.site import canonical, discover
from pipeline.jiaowu.corpus import build, extract_record, jsonl_line, make_chunks, pieces
from pipeline.jiaowu.extract import attachment_sections


def record(path, url="https://dean.pku.edu.cn/web/notice_details.php?id=770", kind="article"):
    return {"url": url, "kind": kind, "status": "success", "saved_path": str(path),
            "content_hash": "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest(),
            "fetched_at": "2026-11-18T00:00:00+08:00", "title": "Sample", "parents": []}


def test_unicode_line_boundaries_survive_existing_rag_reader(tmp_path):
    from server.retrieval.ingest import _read_jsonl

    rows = [{"content": "第一段\u0085第二段\u2028第三段\u2029第四段\n末段"},
            {"content": "下一份资料"}]
    path = tmp_path / "documents.jsonl"
    path.write_text("".join(jsonl_line(row) for row in rows), encoding="utf-8")
    assert _read_jsonl(path) == rows


@pytest.mark.parametrize("href", ["https://evil.example/a.pdf", "/web/iaaa_login.php",
                                  "/service/web/courseSearch.php", "javascript:void(0)",
                                  "/web/notice_details.php?id=1&secret=2"])
def test_private_external_and_unknown_routes_excluded(href):
    assert canonical("https://dean.pku.edu.cn/web/notice.php", href) is None


def test_discovery_pagination_and_download_metadata():
    base = "https://dean.pku.edu.cn/web/download.php"
    raw = '''<div class="load_item"><div class="load_top">手册</div>
      <a href="download_down.php?type=down&amp;id=225">立即下载</a>
      <span>更新日期：2026-08-16</span></div><a href="download.php?page=13">尾页</a>'''
    rows = discover(raw, base)
    assert rows[0]["title"] == "手册" and rows[0]["list_date"] == "2026-08-16"
    assert rows[1]["kind"] == "list"
    assert canonical(base, "http://dean.pku.edu.cn/web/notice.php?type=0&page=1") == (
        "https://dean.pku.edu.cn/web/notice.php")


def test_resume_does_not_refetch_success_and_repairs_corruption(monkeypatch, tmp_path):
    url = "https://dean.pku.edu.cn/web/notice_details.php?id=1"
    monkeypatch.setattr(sync, "SEEDS", [url])
    def fake_fetch(url, output, limit):
        p = output / "page.html"
        p.write_text("<html>public</html>")
        return {"saved_path": str(p), "bytes": p.stat().st_size,
                "content_hash": "sha256:" + hashlib.sha256(p.read_bytes()).hexdigest()}
    fetch = Mock(side_effect=fake_fetch)
    monkeypatch.setattr(sync, "fetch", fetch)
    sync.run(tmp_path)
    sync.run(tmp_path)
    assert fetch.call_count == 1
    (tmp_path / "raw/page.html").write_text("corrupt")
    sync.run(tmp_path)
    assert fetch.call_count == 2


def test_redirect_to_login_stops_before_follow():
    with pytest.raises(ValueError, match="outside public"):
        sync.PublicRedirects().redirect_request(
            Mock(full_url="https://dean.pku.edu.cn/web/notice.php"), None, 302, "", {},
            "https://iaaa.pku.edu.cn/login")


def test_html_date_table_and_link_preserved(tmp_path):
    p = tmp_path / "notice.html"
    p.write_text('''<nav>不得进入正文</nav><div class="newsinfo_box"><h1>中期退课</h1>
      <span>2026-10-21</span><p>一般不得低于14学分，毕业不足的除外。</p>
      <table><tr><th>课程</th><th>限制</th></tr><tr><td>体育</td><td>线下办理</td></tr></table>
      <a href="/userfiles/form.pdf">申请表</a><div class="share_ds">分享到</div></div>''', "utf-8")
    row = record(p)
    doc, chunks = extract_record(row, {row["url"]: row})
    assert doc["published_at"] == "2026-10-21T00:00:00+08:00"
    assert "体育 | 线下办理" in doc["content"]
    assert "不得进入正文" not in doc["content"] and "分享到" not in doc["content"]
    assert any("14学分，毕业不足的除外" in c["text"] for c in chunks)
    assert doc["extra"]["links"][0]["url"].endswith("/userfiles/form.pdf")


def test_pdf_page_provenance_and_empty_page_flag(tmp_path):
    p = tmp_path / "file.pdf"
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((70, 70), "Official policy: minimum 14 credits.")
        pdf.new_page()
        pdf.save(p)
    row = record(p, "https://dean.pku.edu.cn/web/download_down.php?type=down&id=1", "attachment")
    row.update(parents=["https://dean.pku.edu.cn/web/notice_details.php?id=770"])
    doc, chunks = extract_record(row, {row["parents"][0]: {"kind": "article"}})
    assert doc["extra"]["page_count"] == 2 and doc["extra"]["low_text_pages"] == [2]
    assert chunks[0]["extra"]["page"] == 1 and doc["extra"]["attachment_of"]
    assert doc["published_at"] is None


def test_xlsx_cells_and_sheet_names(tmp_path):
    from openpyxl import Workbook
    p = tmp_path / "file.bin"
    book = Workbook()
    book.active.title = "不可退课"
    book.active.append(["课程号", "课程名"])
    book.active.append(["001", "实验课"])
    book.save(p)
    sections, extra = attachment_sections(p)
    assert extra["format"] == "xlsx" and sections[1]["text"] == "001 | 实验课"
    assert sections[1]["heading"] == "不可退课"


def test_long_text_coverage_and_stable_chunks():
    text = "".join(f"第{i}条规定，附条件。" for i in range(300))
    parts = list(pieces(text))
    assert max(map(len, parts)) <= 650
    for i in range(300):
        assert f"第{i}条规定，附条件。" in "\n".join(parts)
    doc = {"doc_id": "test", "title": "条款", "extra": {}}
    sections = [{"heading": "规则", "text": text}]
    assert make_chunks(doc, sections) == make_chunks(doc, sections)


def test_failed_parse_reported_and_missing_hash_not_published(tmp_path):
    p = tmp_path / "good.html"
    p.write_text('<div class="main_con"><h1>规则</h1><p>本规则适用于本科学生。</p></div>', "utf-8")
    good = record(p)
    bad = {**good, "url": good["url"] + "9", "content_hash": "wrong"}
    checkpoint = tmp_path / "checkpoint.json"
    checkpoint.write_text(json.dumps({"records": {good["url"]: good, bad["url"]: bad}}))
    docs, chunks, report = build(checkpoint, tmp_path / "out")
    assert len(docs) == 1 and chunks and report["outcomes"]["parse_failed"] == 1
    assert Path(docs[0]["raw_path"]).is_file()


def test_docx_paragraph_and_table(tmp_path):
    from zipfile import ZipFile
    p = tmp_path / "form.bin"
    with ZipFile(p, "w") as z:
        z.writestr("word/document.xml", '''<w:document
          xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>
          <w:p><w:r><w:t>申请须签字</w:t></w:r></w:p>
          <w:tbl><w:tr><w:tc><w:p><w:r><w:t>姓名</w:t></w:r></w:p></w:tc>
          <w:tc><w:p><w:r><w:t>学号</w:t></w:r></w:p></w:tc></w:tr></w:tbl>
          </w:body></w:document>''')
    sections, extra = attachment_sections(p)
    assert extra["format"] == "docx"
    assert sections[0]["text"] == "申请须签字" and sections[1]["text"] == "姓名 | 学号"


def test_merge_keeps_page_and_sheet_row_boundaries():
    doc = {"doc_id": "test", "title": "条款", "extra": {}}
    chunks = make_chunks(doc, [
        {"heading": "规则", "text": "条件", "page": 1},
        {"heading": "规则", "text": "例外", "page": 1},
        {"heading": "规则", "text": "下页", "page": 2},
        {"heading": "清单", "text": "001 | 课程", "row": 1},
        {"heading": "清单", "text": "002 | 课程", "row": 2}])
    assert len(chunks) == 4 and "条件\n\n例外" in chunks[0]["text"]
    assert chunks[1]["extra"]["page"] == 2 and chunks[-1]["extra"]["row"] == 2


def test_circuit_breaker_records_failures_and_retry(monkeypatch, tmp_path):
    from urllib.error import HTTPError
    urls = [f"https://dean.pku.edu.cn/web/notice_details.php?id={i}" for i in range(1, 8)]
    monkeypatch.setattr(sync, "SEEDS", urls)
    monkeypatch.setattr(sync.time, "sleep", lambda _: None)
    fetch = Mock(side_effect=HTTPError(urls[0], 502, "unavailable", {}, None))
    monkeypatch.setattr(sync, "fetch", fetch)
    summary = sync.run(tmp_path)
    assert fetch.call_count == 5 and summary["status"] == {"failed": 5, "pending": 2}
    sync.run(tmp_path, max_requests=1, retry_failed=True)
    assert fetch.call_count == 6
    # Lock was released after both runs; a fresh run is not blocked.


def test_portable_package_hashes_and_budget(monkeypatch, tmp_path):
    import pipeline.jiaowu.package as exporter
    from pipeline.jiaowu import corpus
    monkeypatch.setattr(exporter, "ROOT", tmp_path)
    monkeypatch.setattr(corpus, "ROOT", tmp_path)
    p = tmp_path / "source.html"
    p.write_text('<div class="main_con"><h1>规则</h1><p>全部学分必须符合要求。</p></div>', "utf-8")
    good = record(p)
    big_path = tmp_path / "big.bin"
    big_path.write_bytes(b"x" * 1000)
    big = record(big_path, "https://dean.pku.edu.cn/web/download_down.php?type=down&id=1", "attachment")
    checkpoint = tmp_path / "input.json"
    checkpoint.write_text(json.dumps({"records": {r["url"]: r for r in [good, big]}}))
    docs, chunks, report = exporter.package(checkpoint, tmp_path / "data/raw", tmp_path / "clean",
                                            max_file_bytes=500)
    assert not Path(docs[0]["raw_path"]).is_absolute()
    assert (tmp_path / docs[0]["raw_path"]).read_bytes() == p.read_bytes()
    assert report["outcomes"]["partial"] == 1 and len(docs) == 1
    rebuilt, again, _ = build(tmp_path / "data/raw/checkpoint.json", tmp_path / "rebuilt")
    assert chunks == again and rebuilt[0]["content_hash"] == docs[0]["content_hash"]


def test_concurrent_writer_is_rejected_and_lock_released(monkeypatch, tmp_path):
    def inner(*args, **kwargs):
        with pytest.raises(OSError):
            sync.run(tmp_path)
        raise ValueError("interrupted")
    monkeypatch.setattr(sync, "_run", inner)
    with pytest.raises(ValueError, match="interrupted"):
        sync.run(tmp_path)
    monkeypatch.setattr(sync, "_run", lambda *a, **kw: "released")
    assert sync.run(tmp_path) == "released"


def test_verification_checks_real_chunk_anchors(monkeypatch, tmp_path):
    from pipeline.jiaowu.verify import verify
    p = tmp_path / "source.html"
    p.write_text('<div class="main_con"><h1>规则</h1><p>必须在截止日前办理。</p></div>', "utf-8")
    row = record(p)
    checkpoint = tmp_path / "checkpoint.json"
    checkpoint.write_text(json.dumps({"records": {row["url"]: row}}))
    build(checkpoint, tmp_path / "clean")
    questions, anchors = [], []
    for n in range(1, 11):
        qid = f"jww-{n:04d}"
        questions.append({"qid": qid, "expected_behavior": "answer" if n < 9 else "refusal",
                          "source_urls": [row["url"]], "tags": ["paraphrase"]})
        if n < 9:
            anchors.append({"qid": qid, "targets": [{"source_url": row["url"], "text": "截止日前"}]})
    qp, tp = tmp_path / "questions.jsonl", tmp_path / "targets.jsonl"
    qp.write_text("\n".join(map(json.dumps, questions)))
    tp.write_text("\n".join(map(json.dumps, anchors)))
    report, _docs, _chunks = verify(tmp_path / "clean", qp, tp)
    assert len(report["anchors"]) == 8 and report["database_retrieval"] == "not_run"
    anchors[0]["targets"][0]["text"] = "不存在的政策"
    tp.write_text("\n".join(map(json.dumps, anchors)))
    with pytest.raises(AssertionError, match="missing evidence"):
        verify(tmp_path / "clean", qp, tp)


def test_damaged_pdf_is_not_silently_published(tmp_path):
    p = tmp_path / "broken.pdf"
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((70, 70), "A policy with a broken cross-reference table.")
        raw = pdf.tobytes()
    p.write_bytes(raw[:raw.index(b"xref")])
    with pytest.raises(ValueError, match="damaged PDF"):
        attachment_sections(p)


def test_size_budget_does_not_trigger_network_circuit(monkeypatch, tmp_path):
    urls = [f"https://dean.pku.edu.cn/web/download_down.php?type=down&id={i}" for i in range(1, 8)]
    monkeypatch.setattr(sync, "SEEDS", urls)
    monkeypatch.setattr(sync.time, "sleep", lambda _: None)
    fetch = Mock(side_effect=sync.DownloadLimit("large"))
    monkeypatch.setattr(sync, "fetch", fetch)
    report = sync.run(tmp_path)
    assert fetch.call_count == 7 and report["status"] == {"partial": 7}


def test_validation_sample_keeps_full_documents(tmp_path):
    from eval.jiaowu_sample import prepare
    data = tmp_path / "data"
    data.mkdir()
    docs = [{"doc_id": name, "source_url": f"https://example.com/{name}",
             "content_hash": "sha256:sample", "title": "退课通知"} for name in ("answer", "old")]
    chunks = [{"doc_id": name, "chunk_id": f"{name}-{n}"}
              for name in ("answer", "old") for n in range(3)]
    questions = [{"qid": "jww-0001", "source_urls": [docs[0]["source_url"]]}]
    for name, rows in (("documents", docs), ("chunks", chunks), ("questions", questions)):
        (data / f"{name}.jsonl").write_text("\n".join(map(json.dumps, rows)))
    report = prepare(data, data / "questions.jsonl", tmp_path / "sample", max_chunks=6)
    assert report["documents"] == 2 and report["chunks"] == 6
    with pytest.raises(ValueError, match="budget"):
        prepare(data, data / "questions.jsonl", tmp_path / "too-small", max_chunks=2)


def test_extended_questions_preserve_canonical_domain_examples():
    from eval.jiaowu_sample import read
    canonical_questions = [q for q in read("eval/questions.jsonl") if q["qid"].startswith("jww-")]
    extended = read("eval/questions.jiaowu-extended.jsonl")
    assert len(canonical_questions) == 10 and len(extended) == 11
    assert extended[:10] == canonical_questions


def test_download_saves_exact_bytes_and_rejects_truncation(monkeypatch, tmp_path):
    from email.message import Message
    from io import BytesIO
    response = BytesIO(b"%PDF-test")
    response.headers = Message()
    response.headers["Content-Length"] = "9"
    response.headers["Content-Type"] = "application/pdf"
    response.url = "https://dean.pku.edu.cn/userfiles/test.pdf"
    monkeypatch.setattr(sync, "build_opener", lambda *a: Mock(open=Mock(return_value=response)))
    saved = sync.fetch(response.url, tmp_path, 100)
    assert Path(saved["saved_path"]).read_bytes() == b"%PDF-test"
    assert saved["content_hash"] == "sha256:" + hashlib.sha256(b"%PDF-test").hexdigest()
    truncated = BytesIO(b"short")
    truncated.headers = Message()
    truncated.headers["Content-Length"] = "10"
    monkeypatch.setattr(sync, "build_opener", lambda *a: Mock(open=Mock(return_value=truncated)))
    with pytest.raises(ValueError, match="incomplete response"):
        sync.fetch(response.url, tmp_path, 100)


def test_xls_multiple_sheets_use_their_own_rows(monkeypatch, tmp_path):
    import xlrd
    p = tmp_path / "two-sheets.bin"
    p.write_bytes(bytes.fromhex("D0CF11E0A1B11AE1") + b"fixture")
    first = Mock(name="first")
    first.name, first.nrows = "专业", 2
    first.row_values.side_effect = lambda i: [["001", "数学"], ["002", "物理"]][i]
    second = Mock(name="second")
    second.name, second.nrows = "备注", 1
    second.row_values.side_effect = lambda i: [["核对年级"]][i]
    monkeypatch.setattr(xlrd, "open_workbook", lambda **kw: Mock(sheets=lambda: [first, second]))
    sections, extra = attachment_sections(p)
    assert extra["format"] == "xls"
    assert [s["text"] for s in sections] == ["001 | 数学", "002 | 物理", "核对年级"]
    assert [s["heading"] for s in sections] == ["专业", "专业", "备注"]

"""Refresh safety: reuse, provenance, all-or-nothing build and explicit exclusions."""
import hashlib
import json
from copy import deepcopy
from pathlib import Path
from unittest.mock import Mock
from zipfile import ZipFile

import pytest

from pipeline.jiaowu import updates
from pipeline.jiaowu.corpus import build, doc_id

EARLIER = "2026-11-18T04:00:00+08:00"
LATER = "2026-12-10T04:00:00+08:00"
URL = "https://dean.pku.edu.cn/web/notice_details.php?id=770"


def read(path):
    with Path(path).open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def make_row(tmp_path, text="本科生适用这份规定。", *, url=URL, filename="page.html"):
    path = tmp_path / filename
    path.write_text(f'<div class="newsinfo_box"><h1>规定</h1>'
                    f'<span>2026-10-21</span><p>{text}</p></div>', encoding="utf-8")
    return {"url": url, "kind": "article", "status": "success", "title": "规定",
            "saved_path": str(path), "parents": [], "fetched_at": EARLIER,
            "content_hash": "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest(),
            "checked_at": EARLIER, "last_changed_at": EARLIER, "recheck_hours": 24}


def baseline(tmp_path, rows):
    checkpoint = tmp_path / "checkpoint.json"
    checkpoint.write_text(json.dumps({"records": {r["url"]: r for r in rows}}), "utf-8")
    previous = tmp_path / "previous"
    build(checkpoint, previous)
    return previous


def test_bootstrap_unchanged_skips_extract_and_preserves_cleaning_and_publication(tmp_path, monkeypatch):
    row = make_row(tmp_path)
    previous = baseline(tmp_path, [row])
    old = read(previous / "documents.jsonl")[0]
    old_chunks = (previous / "chunks.jsonl").read_text("utf-8")
    row.update(checked_at=LATER)
    parser = Mock(side_effect=AssertionError("unchanged raw must not be parsed"))
    monkeypatch.setattr(updates, "extract_record", parser)
    output = tmp_path / "next"
    report = updates.build_update({URL: row}, previous, output)
    result = read(output / "documents.jsonl")[0]
    assert report["unchanged"] == report["reused"] == 1 and report["extracted"] == 0
    assert result["cleaned_at"] == old["cleaned_at"] and "updated_at" not in result
    assert result["published_at"] == "2026-10-21T00:00:00+08:00"
    assert result["extra"]["checked_at"] == LATER
    assert (output / "chunks.jsonl").read_text("utf-8") == old_chunks
    assert read(previous / "documents.jsonl")[0] == old
    parser.assert_not_called()


def test_changed_document_replaces_old_chunks_and_retains_missing_documents(tmp_path):
    row = make_row(tmp_path, "原条款内容。" * 300)
    other = make_row(tmp_path, url=URL + "1", filename="other.html")
    previous = baseline(tmp_path, [row, other])
    changed = make_row(tmp_path, "新条款只需两学分。", filename="new.html")
    changed.update(fetched_at=LATER, checked_at=LATER, last_changed_at=LATER)
    output = tmp_path / "next"
    report = updates.build_update({URL: changed}, previous, output)
    docs = {d["source_url"]: d for d in read(output / "documents.jsonl")}
    chunks = [c for c in read(output / "chunks.jsonl") if c["doc_id"] == doc_id(URL)]
    assert report["changed"] == 1 and report["unchanged"] == 1
    assert report["retirement_safe"] is False and len(docs) == 2
    assert len(chunks) == 1 and "新条款只需两学分" in chunks[0]["text"]
    assert docs[URL]["updated_at"] == LATER
    assert docs[URL]["published_at"] == "2026-10-21T00:00:00+08:00"


def test_raw_only_change_preserves_cleaned_and_updated_dates(tmp_path):
    row = make_row(tmp_path)
    first = tmp_path / "first"
    updates.build_update({URL: row}, None, first)
    old = read(first / "documents.jsonl")[0]
    changed = deepcopy(row)
    path = tmp_path / "new.html"
    path.write_bytes(Path(row["saved_path"]).read_bytes() + b"<!-- nav update -->")
    changed.update(saved_path=str(path), content_hash=updates._raw_hash(path),
                   fetched_at=LATER, checked_at=LATER, last_changed_at=LATER)
    output = tmp_path / "next"
    report = updates.build_update({URL: changed}, first, output)
    new = read(output / "documents.jsonl")[0]
    assert report["extracted"] == 1 and report["unchanged"] == 1
    assert new["cleaned_at"] == old["cleaned_at"] and new["updated_at"] == EARLIER
    assert new["extra"]["last_changed_at"] == LATER and new["fetched_at"] == LATER


def test_attachment_metadata_change_reextracts_and_keeps_text_date(tmp_path, monkeypatch):
    path = tmp_path / "attachment.docx"
    with ZipFile(path, "w") as archive:
        archive.writestr("word/document.xml", '<w:document '
                         'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                         '<w:body><w:p><w:r><w:t>课程申请须签字</w:t></w:r></w:p></w:body></w:document>')
    row = {"url": "https://dean.pku.edu.cn/web/download_down.php?type=down&id=9",
           "kind": "attachment", "status": "success", "title": "申请表",
           "saved_path": str(path), "content_hash": updates._raw_hash(path),
           "fetched_at": EARLIER, "checked_at": EARLIER, "last_changed_at": EARLIER,
           "parents": [], "list_date": "2026-11-18", "recheck_hours": 168}
    previous = tmp_path / "first"
    updates.build_update({row["url"]: row}, None, previous)
    old = read(previous / "documents.jsonl")[0]
    parser = Mock(wraps=updates.extract_record)
    monkeypatch.setattr(updates, "extract_record", parser)
    row.update(list_date="2026-12-10", checked_at=LATER)
    output = tmp_path / "next"
    report = updates.build_update({row["url"]: row}, previous, output)
    result = read(output / "documents.jsonl")[0]
    assert report["changed"] == 0 and report["metadata_changed"] == 1 and parser.call_count == 1
    assert result["extra"]["catalogue_update_date"] == "2026-12-10"
    assert result["published_at"] is None and result["cleaned_at"] == old["cleaned_at"]


def test_baseline_exclusion_reused_only_for_the_same_raw(tmp_path, monkeypatch):
    good = make_row(tmp_path)
    bad_path = tmp_path / "old.doc"
    bad_path.write_bytes(b"unsupported old file")
    bad = {**good, "url": "https://dean.pku.edu.cn/web/download_down.php?type=down&id=9",
           "kind": "attachment", "saved_path": str(bad_path), "title": "旧附件",
           "content_hash": updates._raw_hash(bad_path)}
    bad["baseline_excluded_hash"] = bad["content_hash"]
    output = tmp_path / "first"
    report = updates.build_update({good["url"]: good, bad["url"]: bad}, None, output)
    assert report["excluded"] == 1 and report["documents"] == 1
    bad.pop("baseline_excluded_hash")
    parser = Mock(side_effect=AssertionError("retained exclusion must not be parsed"))
    monkeypatch.setattr(updates, "extract_record", parser)
    second = tmp_path / "second"
    assert updates.build_update({good["url"]: good, bad["url"]: bad}, output, second)["excluded"] == 1
    parser.assert_not_called()
    bad_path.write_bytes(b"a new unsupported version")
    bad["content_hash"] = updates._raw_hash(bad_path)
    with pytest.raises(updates.UpdateError, match="extraction/validation") as error:
        updates.build_update({bad["url"]: bad}, second, tmp_path / "third")
    assert error.value.url == bad["url"]


def test_new_bad_attachment_aborts_before_writing_snapshot(tmp_path):
    good = make_row(tmp_path)
    previous = baseline(tmp_path, [good])
    before = (previous / "documents.jsonl").read_bytes()
    path = tmp_path / "unknown.bin"
    path.write_bytes(b"not a supported document")
    bad = {**good, "url": "https://dean.pku.edu.cn/web/download_down.php?type=down&id=9",
           "kind": "attachment", "saved_path": str(path), "content_hash": updates._raw_hash(path)}
    output = tmp_path / "failed"
    with pytest.raises(updates.UpdateError) as error:
        updates.build_update({good["url"]: good, bad["url"]: bad}, previous, output)
    assert error.value.url == bad["url"]
    assert not (output / "documents.jsonl").exists()
    assert (previous / "documents.jsonl").read_bytes() == before


def test_missing_marks_pending_and_reappearance_clears_it(tmp_path):
    row = make_row(tmp_path)
    first = tmp_path / "first"
    updates.build_update({URL: row}, None, first)
    row.update(check_status="missing", missing_count=2, checked_at=LATER)
    second = tmp_path / "second"
    report = updates.build_update({URL: row}, first, second)
    assert report["retirement_candidates"] == [doc_id(URL)] and not report["retirement_safe"]
    assert read(second / "documents.jsonl")[0]["extra"]["index_status"] == "pending_verification"
    row.update(check_status="success", missing_count=0)
    third = tmp_path / "third"
    updates.build_update({URL: row}, second, third)
    assert "index_status" not in read(third / "documents.jsonl")[0]["extra"]


def test_hash_mismatch_and_cross_domain_previous_rejected(tmp_path):
    row = make_row(tmp_path)
    with pytest.raises(ValueError, match="raw hash mismatch"):
        updates.build_update({URL: {**row, "content_hash": "sha256:wrong"}}, None, tmp_path / "bad")
    previous = baseline(tmp_path, [row])
    doc = read(previous / "documents.jsonl")[0]
    doc["domain"] = "course"
    (previous / "documents.jsonl").write_text(json.dumps(doc) + "\n", "utf-8")
    with pytest.raises(ValueError, match="different domain"):
        updates.build_update({}, previous, tmp_path / "other")


def test_old_partial_without_raw_is_explicitly_excluded(tmp_path):
    row = make_row(tmp_path)
    other = {"url": URL + "1", "kind": "attachment", "status": "partial",
             "note": "previous size limit"}
    report = updates.build_update({URL: row, other["url"]: other}, None, tmp_path / "new")
    assert report["excluded"] == 1 and report["documents"] == 1
    assert report["outcomes"]["partial"] == 1


def test_previous_manifest_detects_overwritten_raw_instead_of_reusing_stale_text(tmp_path):
    row = make_row(tmp_path)
    previous = tmp_path / "first"
    updates.build_update({URL: row}, None, previous)
    Path(row["saved_path"]).write_text('<div class="newsinfo_box"><h1>规定</h1>'
                                      '<p>完全不同的正文。</p></div>', encoding="utf-8")
    row["content_hash"] = updates._raw_hash(row["saved_path"])
    with pytest.raises(updates.UpdateError, match="previous snapshot raw hash"):
        updates.build_update({URL: row}, previous, tmp_path / "next")


def test_directory_discovery_is_not_published_as_a_document(tmp_path):
    row = make_row(tmp_path)
    path = tmp_path / "directory.html"
    path.write_text('<html><a href="notice_details.php?id=770">通知</a></html>', "utf-8")
    directory = {**row, "url": "https://dean.pku.edu.cn/web/notice.php", "kind": "list",
                 "saved_path": str(path), "content_hash": updates._raw_hash(path)}
    report = updates.build_update({URL: row, directory["url"]: directory}, None, tmp_path / "next")
    assert report["documents"] == 1 and report["outcomes"]["discovery_only"] == 1


def test_empty_run_keeps_previous_exclusion_manifest(tmp_path, monkeypatch):
    row = make_row(tmp_path)
    path = tmp_path / "old.doc"
    path.write_bytes(b"unsupported old file")
    excluded = {**row, "url": "https://dean.pku.edu.cn/web/download_down.php?type=down&id=9",
                "kind": "attachment", "saved_path": str(path), "title": "旧附件",
                "content_hash": updates._raw_hash(path),
                "baseline_excluded_hash": updates._raw_hash(path)}
    first, second, third = (tmp_path / name for name in ("first", "second", "third"))
    updates.build_update({URL: row, excluded["url"]: excluded}, None, first)
    assert updates.build_update({}, first, second)["excluded"] == 1
    excluded.pop("baseline_excluded_hash")
    parser = Mock(side_effect=AssertionError("unchanged exclusion must be retained"))
    monkeypatch.setattr(updates, "extract_record", parser)
    report = updates.build_update({excluded["url"]: excluded}, second, third)
    assert report["excluded"] == report["documents"] == 1
    parser.assert_not_called()


def test_metadata_delta_tracks_freshness_and_pending_status_without_content_change(tmp_path, monkeypatch):
    row = make_row(tmp_path)
    first, second, third = (tmp_path / name for name in ("first", "second", "third"))
    updates.build_update({URL: row}, None, first)
    parser = Mock(side_effect=AssertionError("metadata-only change must not re-extract"))
    monkeypatch.setattr(updates, "extract_record", parser)
    row.update(checked_at=LATER, check_status="missing", missing_count=1)
    report = updates.build_update({URL: row}, first, second)
    delta = json.loads((second / "delta.json").read_text("utf-8"))
    assert report["changed"] == 0 and report["metadata_changed"] == 1
    assert delta["metadata_changed"] == delta["unchanged"] == [doc_id(URL)]
    assert delta["added"] == delta["changed"] == []
    row.update(check_status="success", missing_count=0, fetched_at=LATER)
    report = updates.build_update({URL: row}, second, third)
    assert report["metadata_changed"] == 1 and report["extracted"] == 0
    final = tmp_path / "fourth"
    assert updates.build_update({URL: row}, third, final)["metadata_changed"] == 0
    parser.assert_not_called()


@pytest.mark.parametrize("damage", ["missing", "corrupt"])
def test_verified_new_raw_recovers_old_cache_without_recleaning(tmp_path, monkeypatch, damage):
    row = make_row(tmp_path)
    original = Path(row["saved_path"]).read_bytes()
    previous = tmp_path / "first"
    updates.build_update({URL: row}, None, previous)
    old = read(previous / "documents.jsonl")[0]
    if damage == "missing":
        Path(row["saved_path"]).unlink()
    else:
        Path(row["saved_path"]).write_bytes(b"broken cache bytes")
    recovered = tmp_path / "recovered.html"
    recovered.write_bytes(original)
    row.update(saved_path=str(recovered), fetched_at=LATER, checked_at=LATER,
               check_status="success")
    parser = Mock(side_effect=AssertionError("verified recovery must reuse clean data"))
    monkeypatch.setattr(updates, "extract_record", parser)
    output = tmp_path / "next"
    report = updates.build_update({URL: row}, previous, output)
    doc = read(output / "documents.jsonl")[0]
    assert report["reused"] == 1 and report["extracted"] == 0
    assert doc["raw_path"] == str(recovered)
    assert doc["content"] == old["content"] and doc["cleaned_at"] == old["cleaned_at"]
    assert doc["updated_at"] == old["updated_at"] and doc["fetched_at"] == LATER
    assert json.loads((output / "manifest.json").read_text("utf-8"))["records"][URL][
        "raw_hash"] == updates._raw_hash(recovered)
    parser.assert_not_called()


def test_missing_baseline_raw_cannot_be_reused_without_hash_manifest(tmp_path):
    row = make_row(tmp_path)
    previous = baseline(tmp_path, [row])
    recovered = tmp_path / "recovered.html"
    recovered.write_bytes(Path(row["saved_path"]).read_bytes())
    Path(row["saved_path"]).unlink()
    row["saved_path"] = str(recovered)
    with pytest.raises(updates.UpdateError, match="recovery unverified") as error:
        updates.build_update({URL: row}, previous, tmp_path / "next")
    assert error.value.url == URL


def test_changed_recovery_hash_cannot_validate_missing_previous_raw(tmp_path):
    row = make_row(tmp_path)
    previous = tmp_path / "first"
    updates.build_update({URL: row}, None, previous)
    Path(row["saved_path"]).unlink()
    changed = make_row(tmp_path, "不同的来源正文。", filename="fresh.html")
    with pytest.raises(updates.UpdateError, match="recovery unverified"):
        updates.build_update({URL: changed}, previous, tmp_path / "next")


def test_missing_from_run_does_not_bypass_previous_raw_integrity(tmp_path):
    row = make_row(tmp_path)
    previous = tmp_path / "first"
    updates.build_update({URL: row}, None, previous)
    Path(row["saved_path"]).write_bytes(b"overwritten")
    with pytest.raises(updates.UpdateError, match="previous snapshot raw hash"):
        updates.build_update({}, previous, tmp_path / "next")

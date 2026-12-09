"""Incremental refresh behavior with synthetic public pages and no network."""
import hashlib
import json
from pathlib import Path
from urllib.error import HTTPError, URLError

import pytest

from crawler.jiaowu import refresh
from pipeline.jiaowu import updates

LIST = "https://dean.pku.edu.cn/web/notice.php"
ARTICLE = "https://dean.pku.edu.cn/web/notice_details.php?id=1"
SECOND = "https://dean.pku.edu.cn/web/notice_details.php?id=2"


def article(text="本学期需要在规定时间提交申请，不得逾期。"):
    return f'<div class="newsinfo_box"><h1>测试通知</h1><span>2026-12-10</span><p>{text}</p></div>'


def listing(*ids):
    return "".join(f'<a href="notice_details.php?id={i}">通知{i}</a>' for i in ids)


@pytest.fixture
def source(monkeypatch):
    pages = {LIST: listing(1), ARTICLE: article()}
    calls = []
    monkeypatch.setattr(refresh, "SEEDS", [LIST])
    monkeypatch.setattr(refresh.time, "sleep", lambda _: None)

    def fetch(url, output, limit):
        calls.append(url)
        content = pages[url]
        if isinstance(content, Exception):
            raise content
        data = content.encode()
        if len(data) > limit:
            raise refresh.DownloadLimit("configured download budget exhausted")
        digest = "sha256:" + hashlib.sha256(data).hexdigest()
        path = output / f"{len(calls)}.html"
        path.write_bytes(data)
        return {"saved_path": str(path), "content_hash": digest, "bytes": len(data),
                "content_type": "text/html", "final_url": url}

    monkeypatch.setattr(refresh, "fetch", fetch)
    return pages, calls


def expire(workspace, urls=None):
    state = refresh.read(workspace / "state.json")
    for url, row in state["records"].items():
        if urls is None or url in urls:
            row["checked_at"] = "2000-01-01T00:00:00+00:00"
    refresh.save(workspace / "state.json", state)


def current(workspace):
    return refresh.read(workspace / "current.json")


def test_new_page_discovery_resume_and_unchanged_reuse(tmp_path, source, monkeypatch):
    pages, calls = source
    assert refresh.run(tmp_path, max_requests=1)["status"] == "paused"
    assert not (tmp_path / "current.json").exists()
    initial = refresh.run(tmp_path)
    assert initial["status"] == "complete" and calls == [LIST, ARTICLE]
    assert refresh.run(tmp_path)["status"] == "noop"
    pages[LIST] = listing(1, 2)
    pages[SECOND] = article("新增第二份通知，说明本学期的办理步骤和适用条件。")
    expire(tmp_path)
    real_extract = updates.extract_record
    parsed = []

    def observe(row, records):
        parsed.append(row["url"])
        return real_extract(row, records)

    monkeypatch.setattr(updates, "extract_record", observe)
    result = refresh.run(tmp_path)
    assert result["status"] == "complete"
    assert result["publication"]["documents"] == 2
    assert ARTICLE not in parsed and SECOND in parsed
    assert result["publication"]["added"] == 1
    entries = [json.loads(line) for line in
               (tmp_path / "crawl_log.jsonl").read_text("utf-8").splitlines()]
    unchanged = [r for r in entries if r["url"] == ARTICLE][-1]
    assert unchanged["note"] == "unchanged"
    assert all(key in unchanged for key in ("checked_at", "last_changed_at", "recheck_hours", "run_id"))


def test_same_url_update_keeps_id_and_replaces_chunks(tmp_path, source):
    pages, _ = source
    pages[ARTICLE] = article("原始长段落。" * 400)
    first = refresh.run(tmp_path)
    old = Path(first["data_dir"])
    old_docs = [json.loads(l) for l in (old / "documents.jsonl").read_text("utf-8").splitlines()]
    pages[ARTICLE] = article("这次修订缩短了办理说明，请按本通知完成材料提交。")
    expire(tmp_path, [ARTICLE])
    result = refresh.run(tmp_path)
    new = Path(result["data_dir"])
    docs = [json.loads(l) for l in (new / "documents.jsonl").read_text("utf-8").splitlines()]
    assert docs[0]["doc_id"] == old_docs[0]["doc_id"]
    assert result["publication"]["changed"] == 1
    assert result["publication"]["chunks"] < first["publication"]["chunks"]
    assert old.exists()


@pytest.mark.parametrize("error", [URLError("timeout"), HTTPError(ARTICLE, 429, "slow", {}, None),
                                  HTTPError(ARTICLE, 403, "restricted", {}, None)])
def test_network_error_never_changes_published_pointer(tmp_path, source, error):
    pages, _ = source
    refresh.run(tmp_path)
    before = current(tmp_path)
    pages[ARTICLE] = error
    expire(tmp_path, [ARTICLE])
    failed = refresh.run(tmp_path)
    assert failed["status"] == "failed" and current(tmp_path) == before
    assert refresh.read(tmp_path / "state.json")["records"][ARTICLE]["status"] == "success"
    pages[ARTICLE] = article("恢复后的通知可以重新采集和校验，不覆盖其他资料。")
    assert refresh.run(tmp_path)["status"] == "paused"
    expire(tmp_path, [ARTICLE])
    assert refresh.run(tmp_path)["status"] == "complete"


def test_parse_failure_preserves_snapshot_and_refetches_fixed_source(tmp_path, source):
    pages, _ = source
    refresh.run(tmp_path)
    before = current(tmp_path)
    pages[ARTICLE] = "<html>网站维护中</html>"
    expire(tmp_path, [ARTICLE])
    assert refresh.run(tmp_path)["status"] == "failed"
    assert current(tmp_path) == before
    pages[ARTICLE] = article("维护恢复，新的正文仍有完整来源和具体办理条件。")
    expire(tmp_path, [ARTICLE])
    assert refresh.run(tmp_path)["status"] == "complete"


def test_404_is_logged_and_not_a_global_retirement(tmp_path, source):
    pages, _ = source
    refresh.run(tmp_path)
    pages[ARTICLE] = HTTPError(ARTICLE, 404, "missing", {}, None)
    for _ in range(2):
        expire(tmp_path, [ARTICLE])
        result = refresh.run(tmp_path)
        assert result["status"] == "complete"
    assert result["retirement_safe"] is False
    assert result["publication"]["documents"] == 1
    assert len(result["publication"]["retirement_candidates"]) == 1
    assert result["database_written"] is False


def test_empty_directory_and_budget_failure_preserve_previous(tmp_path, source):
    pages, _ = source
    refresh.run(tmp_path)
    before = current(tmp_path)
    pages[LIST] = "<html>Login or maintenance</html>"
    expire(tmp_path, [LIST])
    assert refresh.run(tmp_path)["status"] == "failed"
    assert current(tmp_path) == before
    pages[LIST] = listing(1)
    expire(tmp_path, [LIST])
    assert refresh.run(tmp_path, max_bytes=1)["status"] == "failed"
    assert current(tmp_path) == before


def test_lock_and_invalid_config(tmp_path):
    with (refresh.process_lock(tmp_path / "collector.lock"),
          pytest.raises(RuntimeError, match="已在运行")):
        refresh.run(tmp_path)
    with pytest.raises(ValueError):
        refresh.run(tmp_path, list_recheck_hours=float("nan"))


def test_unchanged_raw_does_not_leave_duplicate_files(tmp_path, source):
    refresh.run(tmp_path)
    files = {p: p.stat().st_mtime_ns for p in tmp_path.glob("runs/*/raw/*.html")}
    expire(tmp_path)
    assert refresh.run(tmp_path)["status"] == "complete"
    assert {p: p.stat().st_mtime_ns for p in tmp_path.glob("runs/*/raw/*.html")} == files


def test_recover_after_pointer_commit_before_state_cleanup(tmp_path, source, monkeypatch):
    save = refresh.save
    crashed = False

    def crash_after_pointer(path, value):
        nonlocal crashed
        if Path(path).name == "current.json" and not crashed:
            save(path, value)
            crashed = True
            raise OSError("simulated process interruption")
        save(path, value)

    monkeypatch.setattr(refresh, "save", crash_after_pointer)
    with pytest.raises(OSError):
        refresh.run(tmp_path)
    before = current(tmp_path)
    snapshot = Path(before["data_dir"]) / "documents.jsonl"
    mtime = snapshot.stat().st_mtime_ns
    recovered = refresh.run(tmp_path)
    assert recovered["recovered_publication"]
    assert refresh.read(snapshot.parent.parent / "report.json")["status"] == "complete"
    assert current(tmp_path) == before and snapshot.stat().st_mtime_ns == mtime
    assert refresh.run(tmp_path)["status"] == "noop"


def test_failed_pointer_write_is_not_reported_as_complete(tmp_path, source, monkeypatch):
    save = refresh.save

    def fail_pointer(path, value):
        if Path(path).name == "current.json":
            raise OSError("simulated disk failure")
        save(path, value)

    monkeypatch.setattr(refresh, "save", fail_pointer)
    with pytest.raises(OSError):
        refresh.run(tmp_path)
    assert not (tmp_path / "current.json").exists()
    assert refresh.read(tmp_path / "latest-report.json")["status"] == "validated"

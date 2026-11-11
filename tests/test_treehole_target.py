"""目标数量、分页、去重和停止条件；不请求外部服务。"""

from types import SimpleNamespace

import pytest

from scripts.treehole_demo import run


def setup(monkeypatch, drop_all=False):
    calls = []

    def search(keyword, page, limit):
        calls.append(page)
        return {"items": [{"pid": page}], "total": 100}

    client = SimpleNamespace(base="https://example.test", status=lambda: {"success": True},
                             search=search)
    monkeypatch.setattr("scripts.treehole_demo.Client", lambda: client)
    monkeypatch.setattr("scripts.treehole_demo.load_session", lambda _: "fake")
    monkeypatch.setattr("scripts.treehole_demo.session_path", lambda: None)

    def get_thread(client, pid, max_comments):
        return {"pid": pid, "post": {"text": f"校园网连接设置经验{pid}", "timestamp": 1700000000},
                "comments": {"items": [{"text": f"检查连接步骤{pid}"}],
                             "complete": True, "reason": None}}

    monkeypatch.setattr("scripts.treehole_demo.thread", get_thread)

    def reviewer(doc):
        return {"decision": "drop" if drop_all or doc["extra"]["thread_id"] == 1 else "keep",
                "reasons": ["fixture"]}

    reviewer.model = "fixture"
    monkeypatch.setattr("scripts.treehole_demo.Reviewer", lambda: reviewer)
    return calls


def test_paginate_after_drop_and_stop_exactly(monkeypatch, tmp_path):
    calls = setup(monkeypatch)
    result = run(tmp_path / "demo", ["校园网"], review=True, target_chunks=1)
    assert calls == [1, 2]
    assert result["chunks"] == 1
    assert result["target_reached"] is True
    assert result["progress"]["stop_reason"] == "target_reached"


def test_max_posts_when_everything_rejected(monkeypatch, tmp_path):
    setup(monkeypatch, drop_all=True)
    result = run(tmp_path / "demo", ["校园网"], review=True, target_chunks=2, max_posts=2)
    assert result["chunks"] == 0
    assert result["target_reached"] is False
    assert result["progress"]["scanned_posts"] == 2
    assert result["progress"]["stop_reason"] == "max_posts"


def test_page_limit_with_duplicates(monkeypatch, tmp_path):
    setup(monkeypatch, drop_all=True)
    result = run(tmp_path / "demo", ["校园网", "断网"], review=True, target_chunks=2, max_pages=2)
    assert result["progress"]["scanned_posts"] == 2
    assert result["progress"]["stop_reason"] == "page_limit"


def test_source_exhausted(monkeypatch, tmp_path):
    setup(monkeypatch, drop_all=True)
    result = run(tmp_path / "demo", ["校园网"], synthetic=True, review=True, target_chunks=5)
    assert result["progress"]["stop_reason"] == "source_exhausted"
    assert result["target_reached"] is False


def test_reject_target_without_review(tmp_path):
    with pytest.raises(ValueError, match="review"):
        run(tmp_path / "demo", ["校园网"], synthetic=True, target_chunks=1)


@pytest.mark.parametrize("decision", ["drop", "error"])
def test_document_keep_cannot_bypass_chunk_review(monkeypatch, tmp_path, decision):
    setup(monkeypatch)

    def reviewer(doc):
        return {"decision": "keep" if doc["content"].startswith("# ") else decision,
                "reasons": ["fixture"]}

    reviewer.model = "fixture"
    monkeypatch.setattr("scripts.treehole_demo.Reviewer", lambda: reviewer)
    report = run(tmp_path / "demo", ["校园网"], review=True, target_chunks=1, max_pages=1)
    assert report["documents"] == 0
    assert report["chunks"] == 0
    assert report["target_reached"] is False

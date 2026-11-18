"""使用临时目录模拟限量、停止、重跑；不访问原站、不读取本机配置。"""
import json
import sys

import pytest

from crawler.plib import __main__ as module
from crawler.plib.client import StopCollection

LISTING = '<a href="/material/1?source=plaza">1</a><a href="/material/2">2</a>'


def detail(mid):
    return (f'<h1 class="material-detail__title">资料{mid}</h1>'
            '<a href="/course/00132321">课程</a><a href="/department/1">院系</a>'
            '<dl class="material-detail__meta"><dt>学期</dt><dd>未填写</dd></dl>'
            '<div class="material-detail__section"><div class="prose">介绍</div></div>')


@pytest.fixture
def run_local(tmp_path, monkeypatch):
    monkeypatch.setattr(module, "__file__", str(tmp_path / "crawler" / "plib" / "__main__.py"))
    monkeypatch.setattr(module, "load_dotenv", lambda path: None)
    monkeypatch.setenv("PLIB_LIST_URL", "https://example.org/materials")
    calls = []
    pages = {"https://example.org/materials": LISTING,
             "https://example.org/material/1": detail(1),
             "https://example.org/material/2": detail(2)}

    class FakeClient:
        base = "https://example.org"

        def get(self, url):
            calls.append(url)
            value = pages[url]
            if isinstance(value, Exception):
                raise value
            return value

    monkeypatch.setattr(module, "Client", FakeClient)

    def run(limit=3):
        monkeypatch.setattr(sys, "argv", ["plib", "--limit", str(limit)])
        module.main()

    return run, pages, calls, tmp_path


def read_rows(root, name):
    return [json.loads(line) for line in (root / name).read_text("utf-8").splitlines()]


def test_limit_then_resume_and_idempotent(run_local):
    run, _, calls, root = run_local
    run(1)
    assert calls == ["https://example.org/materials", "https://example.org/material/1"]
    run(1)
    assert calls[-2:] == ["https://example.org/materials", "https://example.org/material/2"]
    run(1)
    assert calls[-1] == "https://example.org/materials"
    records = read_rows(root, "data/raw/plib/metadata.jsonl")
    assert len(records) == 2
    assert all(r["semester"] is None for r in records)
    assert len(read_rows(root, "data/clean/course/materials.jsonl")) == 2
    report = json.loads((root / "data/raw/plib/report.json").read_text("utf-8"))
    # 当前没有分页实现，必须明确标为非完整全站采集。
    assert report["complete"] is False
    assert report["newly_collected"] == 0


def test_failure_saves_completed_then_resume(run_local):
    run, pages, calls, root = run_local
    pages["https://example.org/material/2"] = StopCollection("HTTP 429")
    with pytest.raises(StopCollection):
        run()
    assert len(read_rows(root, "data/raw/plib/metadata.jsonl")) == 1
    assert calls.count("https://example.org/material/2") == 1
    pages["https://example.org/material/2"] = detail(2)
    calls.clear()
    run()
    assert "https://example.org/material/1" not in calls
    assert len(read_rows(root, "data/clean/course/materials.jsonl")) == 2


@pytest.mark.parametrize("html", ["<h1>用户登录</h1>", "<p>结构改变</p>"])
def test_invalid_detail_never_saved(run_local, html):
    run, pages, _, root = run_local
    pages["https://example.org/material/1"] = html
    with pytest.raises(StopCollection):
        run()
    assert not (root / "data/raw/plib/metadata.jsonl").exists()


def test_empty_listing_stops_without_claiming_complete(run_local):
    run, pages, calls, root = run_local
    pages["https://example.org/materials"] = "<h1>暂无资料或结构改变</h1>"
    with pytest.raises(StopCollection):
        run()
    assert len(calls) == 1
    assert not (root / "data/raw/plib/report.json").exists()


@pytest.mark.parametrize("limit", [0, -1, 11])
def test_invalid_limit_no_requests(run_local, limit):
    run, _, calls, _ = run_local
    with pytest.raises(SystemExit):
        run(limit)
    assert calls == []


def test_corrupt_checkpoint_stops_and_preserves_original(run_local):
    run, _, calls, root = run_local
    path = root / "data/raw/plib/metadata.jsonl"
    path.parent.mkdir(parents=True)
    path.write_text('{"material_id":', "utf-8")
    before = path.read_bytes()
    with pytest.raises(json.JSONDecodeError):
        run()
    assert calls == []
    assert path.read_bytes() == before


def test_cli_full_dispatches_without_running_sample(run_local, monkeypatch):
    from crawler.plib import sync
    _, _, calls, root = run_local
    captured = {}

    def fake_sync(client, url, target_root, **options):
        captured.update(options)
        assert target_root == root
        return {"complete": False}

    monkeypatch.setattr(sync, "synchronize", fake_sync)
    monkeypatch.setattr(sys, "argv", ["plib", "--full", "--max-requests", "5"])
    module.main()
    assert captured["max_requests"] == 5
    assert calls == []


def test_sample_workflow_writes_separate_catalog_without_fabricated_offering(run_local):
    run, _, _, root = run_local
    run(2)
    catalog = read_rows(root, "data/clean/course/course_catalog.jsonl")
    old_groups = read_rows(root, "data/clean/course/courses.jsonl")
    assert len(catalog) == len(old_groups) == 1
    assert catalog[0]["material_ids"] == ["plib:1", "plib:2"]
    assert catalog[0]["catalog_id"] == "plib:00132321"
    assert not {"semester", "teachers", "credits", "schedule"} & catalog[0].keys()
    assert not (root / "data/clean/course/course_offerings.jsonl").exists()
    report = json.loads((root / "data/raw/plib/report.json").read_text("utf-8"))
    assert report["courses"] == len(catalog) and report["materials"] == 2
    assert report["complete"] is False

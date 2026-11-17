import json

import pytest

from crawler.plib.__main__ import MetadataParser
from crawler.plib.client import Client, StopCollection
from pipeline.plib.build import build


def test_client_limits(monkeypatch):
    monkeypatch.setenv("PLIB_BASE_URL", "https://example.org")
    monkeypatch.setenv("PLIB_COOKIE", "session=synthetic")
    monkeypatch.setenv("PLIB_INTERVAL_SECONDS", "19")
    with pytest.raises(ValueError):
        Client()
    monkeypatch.setenv("PLIB_INTERVAL_SECONDS", "21")
    client = Client()
    for url in ("https://other.org/material/1", "https://example.org/download/1"):
        with pytest.raises(StopCollection):
            client.get(url)


def test_metadata_and_outputs(tmp_path):
    page = MetadataParser()
    page.feed('<h1 class="material-detail__title">线代笔记</h1>'
              '<div class="material-detail__section"><div class="prose">矩阵复习提纲</div></div>'
              '<a href="/course/7">线性代数</a><a href="/material/9">笔记</a>'
              '<iframe src="/preview/9">不要采集</iframe>')
    assert page.title == "线代笔记"
    assert page.course_name == "线性代数"
    record = {"material_id": "plib:9", "title": page.title, "description": page.description,
                  "course_name": page.course_name, "source_course_url": "https://example.org/course/7",
                  "source_url": "https://example.org/material/9", "raw_path": "data/raw/plib/test.jsonl",
                  "fetched_at": "2026-11-16T00:00:00Z", "updated_at": "2026-11-16T00:00:00Z"}
    assert build([record], tmp_path) == {"materials": 1, "courses": 1, "chunks": 1}
    doc = json.loads((tmp_path / "documents.jsonl").read_text("utf-8"))
    chunk = json.loads((tmp_path / "chunks.jsonl").read_text("utf-8"))
    assert chunk["doc_id"] == doc["doc_id"]
    assert "矩阵复习提纲" in chunk["text"]
    assert "不要采集" not in doc["content"]
    with pytest.raises(ValueError, match="重复"):
        build([record, record], tmp_path)

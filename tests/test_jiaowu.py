"""真实页面离线回放；无网络、模型或数据库依赖。"""
import hashlib
import importlib
import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from crawler.jiaowu.__main__ import collect
from pipeline.jiaowu.__main__ import build, chunks_for, clean

LOG = Path("data/raw/jiaowu-web/dean.pku.edu.cn/2026-11-11-demo/crawl_log.jsonl")


@pytest.fixture
def records():
    return [json.loads(line) for line in LOG.read_text("utf-8").splitlines()]


def test_real_pages_and_links(tmp_path):
    docs, chunks = build(LOG, tmp_path)
    assert len(docs) == 3
    selection, program, policy = docs
    assert "2021-09-01" in selection["extra"]["page_update_label"]
    assert all(d["published_at"] is None for d in docs)
    downloads = [x for x in program["extra"]["links"] if x["kind"] == "相关下载"]
    assert len(downloads) == 17
    assert downloads[0]["url"].endswith("download_down.php?type=down&id=216")
    assert all(x["status"] == "link_only" for x in downloads)
    assert "14－25学分" in policy["content"] and "2025年6月" in policy["content"]
    assert all("分享到" not in d["content"] and "Copyright" not in d["content"] for d in docs)
    assert any("四、本规则于2025年6月起执行" in c["text"] for c in chunks)
    assert len({c["chunk_id"] for c in chunks}) == len(chunks)
    assert chunks == [c for d in docs for c in chunks_for(d)]
    assert (tmp_path / "preview.html").is_file()


def test_changed_or_unrecognized_source_rejected(records, tmp_path):
    row = records[0].copy()
    row["content_hash"] = "wrong"
    with pytest.raises(ValueError, match="哈希"):
        clean(row)
    raw = b"<html><h1>login</h1></html>"
    path = tmp_path / "bad.html"
    path.write_bytes(raw)
    row.update(saved_path=str(path), content_hash="sha256:" + hashlib.sha256(raw).hexdigest())
    with pytest.raises(ValueError, match="正文区"):
        clean(row)


def test_failed_batch_does_not_overwrite(tmp_path):
    log = tmp_path / "log.jsonl"
    log.write_text('{"url":"x","status":"failed"}', "utf-8")
    output = tmp_path / "documents.jsonl"
    output.write_text("previous", "utf-8")
    with pytest.raises(ValueError, match="抓取失败"):
        build(log, tmp_path)
    assert output.read_text() == "previous"


def test_collector_scope_and_failure(monkeypatch, tmp_path):
    with pytest.raises(ValueError):
        collect(["https://dean.pku.edu.cn/service/private"], tmp_path)
    module = importlib.import_module("crawler.jiaowu.__main__")
    monkeypatch.setattr(module, "urlopen", MagicMock(side_effect=OSError("offline")))
    assert collect(["https://dean.pku.edu.cn/web/student_info.php?id=15"], tmp_path) == 1
    assert json.loads((tmp_path / "crawl_log.jsonl").read_text("utf-8"))["status"] == "failed"


def test_collector_saves_exact_response(monkeypatch, tmp_path):
    module = importlib.import_module("crawler.jiaowu.__main__")
    url = "https://dean.pku.edu.cn/web/student_info.php?id=15"
    response = MagicMock()
    response.url = url
    response.headers.get_content_type.return_value = "text/html"
    response.read.return_value = b"<html>raw\r\nbytes</html>"
    response.__enter__.return_value = response
    monkeypatch.setattr(module, "urlopen", lambda *a, **kw: response)
    assert collect([url], tmp_path) == 0
    row = json.loads((tmp_path / "crawl_log.jsonl").read_text("utf-8"))
    assert Path(row["saved_path"]).read_bytes() == response.read.return_value
    assert row["content_hash"] == "sha256:" + hashlib.sha256(response.read.return_value).hexdigest()


def test_existing_rag_ingest_accepts_real_outputs(monkeypatch, tmp_path):
    ingestion = importlib.import_module("server.retrieval.ingest")
    docs, chunks = build(LOG, tmp_path)
    monkeypatch.setattr(ingestion, "connect", MagicMock())
    monkeypatch.setattr(ingestion, "init_schema", lambda _: None)
    monkeypatch.setattr(ingestion, "embed_texts", lambda texts: [[1.0] * 1024] * len(texts))
    saved = []
    monkeypatch.setattr(ingestion, "_replace_document", lambda *args: saved.append(args))
    report = ingestion.ingest(docs, chunks)
    assert report.succeeded == 3 and report.failed == 0
    assert report.chunk_count == len(chunks) and len(saved) == 3

"""合成演示验证，不使用账号、外部模型或数据库。"""

from pipeline.treehole.clean import clean_text, make_document
from scripts.treehole_chunks import prepare_chunks
from server.retrieval.ingest import _prepare


def test_basic_redaction():
    text = '<p>联系13812345678 a@example.test 学号1234567890</p><script>secret</script>'
    result = clean_text(text)
    assert "secret" not in result
    assert "13812345678" not in result
    assert "a@example.test" not in result
    assert "1234567890" not in result


def test_document_and_context_chunks():
    item = {"pid": 123, "post": {"text": "校园网断线怎么办？", "timestamp": None},
            "comments": {"items": [{"text": "重连试试。" * 80, "name": "不应保留"}],
                         "complete": False, "reason": "limit"}}
    doc = make_document(item, "校园网", "raw.json", "https://example.test/", "2026-11-11T00:00:00Z")
    chunks = prepare_chunks(doc)
    _prepare([doc], chunks)
    assert doc["published_at"] is None
    assert doc["extra"]["comments_complete"] is False
    assert "不应保留" not in doc["content"]
    assert all("校园网断线" in c["text"] for c in chunks if c["extra"]["chunk_kind"] == "comments")
    assert chunks == prepare_chunks(doc)



"""向量生成入口使用同签名合成回放，不请求收费服务。"""

import json

import pytest

from scripts.treehole_embed import generate


def test_embedding_file_preserves_ids(tmp_path, monkeypatch):
    chunk = {"chunk_id": "c1", "doc_id": "d1", "text": "校园网经验",
             "heading": "主帖", "section_path": "主帖", "order_in_doc": 1, "extra": {}}
    source = tmp_path / "chunks.jsonl"
    source.write_text(json.dumps(chunk), encoding="utf-8")

    def embed(texts):
        assert texts == ["校园网经验"]
        return [[1.0] + [0.0] * 1023]

    monkeypatch.setattr("scripts.treehole_embed.embed_texts", embed)
    output = tmp_path / "embeddings.jsonl"
    result = generate(source, output)
    record = json.loads(output.read_text(encoding="utf-8"))
    assert result["dimension"] == 1024
    assert record["chunk_id"] == "c1" and record["doc_id"] == "d1"
    assert "text" not in record
    with pytest.raises(ValueError, match="不存在"):
        generate(source, output)


def test_empty_chunks_do_not_call_model(tmp_path, monkeypatch):
    source = tmp_path / "chunks.jsonl"
    source.write_text("", encoding="utf-8")
    monkeypatch.setattr("scripts.treehole_embed.embed_texts", lambda _: pytest.fail("不应调用"))
    with pytest.raises(ValueError, match="为空"):
        generate(source, tmp_path / "vectors.jsonl")

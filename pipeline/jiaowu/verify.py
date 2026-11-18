"""Verify source files, schemas and question anchors without network or database access."""
import argparse
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

from pipeline.jiaowu.corpus import ROOT, VALIDATORS


def read(path):
    return [json.loads(line) for line in Path(path).read_text("utf-8").splitlines() if line.strip()]


def verify(data_dir, questions, targets):
    data_dir = Path(data_dir)
    docs, chunks = read(data_dir / "documents.jsonl"), read(data_dir / "chunks.jsonl")
    by_id = {d["doc_id"]: d for d in docs}
    assert len(by_id) == len(docs), "duplicate document ID"
    assert len({c["chunk_id"] for c in chunks}) == len(chunks), "duplicate chunk ID"
    for doc in docs:
        VALIDATORS["document"].validate(doc)
        assert doc["content_hash"] == "sha256:" + hashlib.sha256(doc["content"].encode()).hexdigest()
        path = Path(doc["raw_path"])
        assert (path if path.is_absolute() else ROOT / path).is_file(), "missing raw file"
    for chunk in chunks:
        VALIDATORS["chunk"].validate(chunk)
        assert chunk["doc_id"] in by_id, "orphan chunk"
    questions = [q for q in read(questions) if q["qid"].startswith("jww-")]
    anchors = {r["qid"]: r for r in read(targets)}
    assert len({q['qid'] for q in questions}) == len(questions) >= 10
    assert sum(q["expected_behavior"] == "refusal" for q in questions) >= 2
    assert any("paraphrase" in q["tags"] for q in questions)
    checks = []
    for q in questions:
        if q["expected_behavior"] != "answer":
            continue
        annotation = anchors[q["qid"]]
        assert annotation["targets"], "answer without evidence anchor"
        if q.get("history"):
            assert annotation.get("query"), "history needs a standalone retrieval query"
        for target in annotation["targets"]:
            assert target["source_url"] in q["source_urls"]
            matches = [c["chunk_id"] for c in chunks
                       if by_id[c["doc_id"]]["source_url"] == target["source_url"]
                       and target["text"] in c["text"]]
            assert matches, f"missing evidence: {q['qid']}"
            checks.append({"qid": q["qid"], "source_url": target["source_url"], "chunk_ids": matches})
    return {"created_at": datetime.now(UTC).isoformat(), "documents": len(docs),
            "chunks": len(chunks), "questions": len(questions), "anchors": checks,
            "data_sha256": {name: hashlib.sha256((data_dir / name).read_bytes()).hexdigest()
                            for name in ("documents.jsonl", "chunks.jsonl")},
            "database_ingest": "not_run", "database_retrieval": "not_run",
            "agent_answers": "not_run"}, docs, chunks


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data/clean/jiaowu-web")
    parser.add_argument("--questions", type=Path, default=ROOT / "eval/questions.jiaowu-extended.jsonl")
    parser.add_argument("--targets", type=Path, default=ROOT / "eval/targets.jiaowu.jsonl")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report, docs, chunks = verify(args.data_dir, args.questions, args.targets)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", "utf-8")
    print(json.dumps({k: v for k, v in report.items() if k not in {"anchors", "data_sha256"}},
                     ensure_ascii=False))

"""Prepare a bounded real-ingest sample, preserving full documents and all their chunks."""
import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path


def read(path):
    return [json.loads(line) for line in Path(path).read_text("utf-8").splitlines() if line.strip()]


def prepare(data_dir, questions, output, *, max_chunks=600, distractors=12):
    data_dir, output = Path(data_dir), Path(output)
    docs, chunks = read(data_dir / "documents.jsonl"), read(data_dir / "chunks.jsonl")
    questions = [q for q in read(questions) if q["qid"].startswith("jww-")]
    urls = {u for q in questions for u in q["source_urls"]}
    selected = [d for d in docs if d["source_url"] in urls]
    if {d["source_url"] for d in selected} != urls:
        raise ValueError("answer source missing from corpus")
    counts = Counter(c["doc_id"] for c in chunks)
    total = sum(counts[d["doc_id"]] for d in selected)
    if total > max_chunks:
        raise ValueError("required full documents exceed sample budget")
    # Earlier withdrawal notices make date/term confusion visible. Do not cherry-pick chunks.
    candidates = sorted([d for d in docs if "退课" in d["title"] and d["source_url"] not in urls],
                        key=lambda d: (d.get("published_at") or "", d["doc_id"]), reverse=True)
    added = 0
    for doc in candidates:
        if added >= distractors:
            break
        if total + counts[doc["doc_id"]] <= max_chunks:
            selected.append(doc)
            total += counts[doc["doc_id"]]
            added += 1
    ids = {d["doc_id"] for d in selected}
    selected_chunks = [c for c in chunks if c["doc_id"] in ids]
    output.mkdir(parents=True, exist_ok=True)
    for name, rows in (("documents", selected), ("chunks", selected_chunks), ("questions", questions)):
        (output / f"{name}.jsonl").write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), "utf-8")
    manifest = {"scope": "bounded full-document integration sample; NOT full-corpus quality score",
                "documents": len(selected), "chunks": len(selected_chunks),
                "distractor_documents": added, "max_chunks": max_chunks,
                "source_corpus_sha256": {name: hashlib.sha256((data_dir / name).read_bytes()).hexdigest()
                                         for name in ("documents.jsonl", "chunks.jsonl")},
                "sample_sha256": {name: hashlib.sha256((output / name).read_bytes()).hexdigest()
                                  for name in ("documents.jsonl", "chunks.jsonl", "questions.jsonl")},
                "sources": [{"doc_id": d["doc_id"], "source_url": d["source_url"],
                             "content_hash": d["content_hash"], "chunks": counts[d["doc_id"]]}
                            for d in selected]}
    (output / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), "utf-8")
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=Path("data/clean/jiaowu-web"))
    parser.add_argument("--questions", type=Path, default=Path("eval/questions.jiaowu-extended.jsonl"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = prepare(**vars(args))
    print(json.dumps({k: report[k] for k in ("scope", "documents", "chunks", "distractor_documents")}))

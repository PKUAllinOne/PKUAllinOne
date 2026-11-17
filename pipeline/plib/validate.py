"""离线交付校验：schema、关联、来源、原始快照与切片文本完整性。"""
import argparse
import json
from pathlib import Path
from urllib.parse import urlsplit

from jsonschema import Draft202012Validator, FormatChecker


def read_rows(path):
    return [json.loads(line) for line in Path(path).read_text("utf-8").splitlines() if line.strip()]


def validate(folder, root=None):
    root = Path(root) if root else Path(__file__).resolve().parents[2]
    folder = Path(folder)
    tables = {}
    for kind, plural, key in (("material", "materials", "material_id"),
                              ("document", "documents", "doc_id"),
                              ("chunk", "chunks", "chunk_id")):
        rows = read_rows(folder / f"{plural}.jsonl")
        schema = json.loads((Path(__file__).resolve().parents[2] / "contracts" /
                             f"{kind}.schema.json").read_text("utf-8"))
        validator = Draft202012Validator(schema, format_checker=FormatChecker())
        for row in rows:
            validator.validate(row)
        if len({r[key] for r in rows}) != len(rows):
            raise ValueError(f"{plural}: duplicate ID")
        tables[plural] = rows
    materials = {r["material_id"]: r for r in tables["materials"]}
    documents = {r["doc_id"]: r for r in tables["documents"]}
    if not materials or len(materials) != len(documents):
        raise ValueError("materials/documents counts mismatch or empty")
    grouped = {key: [] for key in documents}
    for chunk in tables["chunks"]:
        if chunk["doc_id"] not in grouped:
            raise ValueError("chunk references missing document")
        grouped[chunk["doc_id"]].append(chunk)
    snapshot_cache = {}
    associated = set()
    for doc_id, doc in documents.items():
        mid = doc["extra"]["material_id"]
        if mid not in materials or mid in associated:
            raise ValueError("invalid material/document association")
        associated.add(mid)
        material = materials[mid]
        url = urlsplit(doc["source_url"])
        if (url.scheme != "https" or url.query or url.fragment or url.username or url.password
                or url.hostname != "e.pkuhub.cn"
                or url.path != "/material/" + mid.removeprefix("plib:")
                or doc["source_url"] != material["source_url"]):
            raise ValueError("invalid canonical source URL")
        if (doc["source_type"] != "community" or not doc["extra"].get("metadata_only")
                or material["source_type"] != "community"):
            raise ValueError("missing community/metadata-only provenance")
        path = (root / doc["raw_path"]).resolve()
        if not path.is_relative_to(root.resolve()):
            raise ValueError("raw_path leaves repository")
        if path not in snapshot_cache:
            snapshot_cache[path] = {r["material_id"]: r for r in read_rows(path)}
        raw = snapshot_cache[path].get(mid)
        if raw is None or raw["title"] != doc["title"] or raw["source_url"] != doc["source_url"]:
            raise ValueError("raw snapshot missing or inconsistent")
        expected = "\n".join(f"{label}：{raw[key]}" for label, key in (
            ("课程", "course_name"), ("资料标题", "title"), ("类型", "type"),
            ("学期", "semester"), ("资料介绍", "description")) if raw.get(key))
        if doc["content"] != expected:
            raise ValueError("document differs from metadata snapshot")
        prefix = f"课程：{material.get('course_name') or '未标注'}\n资料：{material['title']}\n"
        chunks = sorted(grouped[doc_id], key=lambda c: c["order_in_doc"])
        if not chunks or [c["order_in_doc"] for c in chunks] != list(range(1, len(chunks)+1)):
            raise ValueError("missing/duplicate chunk positions")
        if any(not c["text"].startswith(prefix) or c["extra"].get("material_id") != mid
               for c in chunks):
            raise ValueError("chunk loses title/course/material association")
        if "".join(c["text"][len(prefix):] for c in chunks) != doc["content"]:
            raise ValueError("chunks lose or duplicate document text")
    return {"materials": len(materials), "documents": len(documents),
            "chunks": len(tables["chunks"]), "schema_and_integrity": "passed",
            "coverage": "not_evaluated", "retrieval_quality": "not_evaluated"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=Path("data/clean/course"))
    args = parser.parse_args()
    print(json.dumps(validate(args.data_dir), ensure_ascii=False))


if __name__ == "__main__":
    main()

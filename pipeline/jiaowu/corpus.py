"""Build validated documents/chunks from a crawl checkpoint, without network access."""
import argparse
import hashlib
import html
import json
import re
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from jsonschema import Draft202012Validator

from pipeline.jiaowu.extract import attachment_sections, html_sections

ROOT = Path(__file__).resolve().parents[2]
VALIDATORS = {name: Draft202012Validator(
    json.loads((ROOT / "contracts" / f"{name}.schema.json").read_text("utf-8")),
    format_checker=Draft202012Validator.FORMAT_CHECKER) for name in ("document", "chunk")}


def doc_id(url):
    return "jiaowu-web-" + hashlib.sha256(url.encode()).hexdigest()[:16]


def jsonl_line(row):
    """Escape Unicode line boundaries for existing splitlines-based consumers."""
    text = json.dumps(row, ensure_ascii=False)
    for char in ("\u0085", "\u2028", "\u2029"):
        text = text.replace(char, f"\\u{ord(char):04x}")
    return text + "\n"


def pieces(text, limit=650, overlap=70):
    """Bound long passages; preserve every character and overlap at split boundaries."""
    text = text.strip()
    while len(text) > limit:
        end = max(text.rfind(mark, limit // 2, limit) for mark in ("。", "；", "\n"))
        end = end + 1 if end >= limit // 2 else limit
        yield text[:end]
        text = text[max(1, end - overlap):]
    if text:
        yield text


def make_chunks(doc, sections):
    chunks = []
    date = doc.get("published_at") or doc["extra"].get("revision_label") or "原文未标明发布日期"
    grouped = []
    for section in sections:
        if (grouped and section["heading"] == grouped[-1]["heading"]
                and section.get("page") == grouped[-1].get("page")
                and "row" not in section and "row" not in grouped[-1]
                and len(grouped[-1]["text"]) + len(section["text"]) + 2 <= 650):
            grouped[-1]["text"] += "\n\n" + section["text"]
        else:
            grouped.append(dict(section))
    for section in grouped:
        for text in pieces(section["text"]):
            order = len(chunks) + 1
            heading = section["heading"]
            chunks.append({"chunk_id": f"{doc['doc_id']}-c{order:05d}", "doc_id": doc["doc_id"],
                           "text": f"{doc['title']}｜{date}｜{heading}\n{text}",
                           "heading": heading, "section_path": f"教务部 > {doc['title']} > {heading}",
                           "order_in_doc": order,
                           "extra": {"strategy": "section_length_v2", "target_chars": 650,
                                     "overlap_chars": 70, **{k: section[k] for k in ("page", "row")
                                                            if k in section}}})
    return chunks


def extract_record(row, records):
    path = Path(row["saved_path"])
    if not path.is_absolute():
        path = ROOT / path
    raw = path.read_bytes()
    if "sha256:" + hashlib.sha256(raw).hexdigest() != row["content_hash"]:
        raise ValueError("raw hash mismatch")
    date = None
    if row["kind"] == "attachment":
        sections, extra = attachment_sections(path)
        title = row.get("title") or path.name
        parents = [doc_id(p) for p in row.get("parents", []) if p in records
                   and (records[p]["kind"] == "article" or "/download.php" in p)]
        extra.update(attachment_of=parents[0] if parents else None,
                     attachment_parents=parents, source_pages=row.get("parents", []),
                     catalogue_update_date=row.get("list_date"))
    else:
        result = html_sections(raw, row)
        if result is None:
            return None
        title, sections, date, extra = result
        # HTML headings and paragraphs become independently retrievable units.
        heading, split_sections = title, []
        for block in sections[0]["text"].split("\n\n"):
            if re.match(r"^#{1,4} ", block):
                heading = block.lstrip("# ").strip() or title
            elif block.strip():
                split_sections.append({"heading": heading, "text": block.strip()})
        sections = split_sections
    if not sections:
        raise ValueError("no extractable text; OCR or manual review required")
    content = "\n\n".join(f"## {s['heading']}\n{s['text']}" for s in sections)
    doc = {"doc_id": doc_id(row["url"]), "domain": "jiaowu-web", "source_url": row["url"],
           "source_type": "official", "department": "教务部", "category": {
               "attachment": "下载附件", "list": "下载目录"}.get(row["kind"], "通知与办事指南"),
           "title": title, "content": content, "raw_path": row["saved_path"],
           "fetched_at": row["fetched_at"], "published_at": date + "T00:00:00+08:00" if date else None,
           "cleaned_at": datetime.now(UTC).isoformat(),
           "content_hash": "sha256:" + hashlib.sha256(content.encode()).hexdigest(),
           "extra": {"access_required": False, "published_precision": "day" if date else None,
                     "source_kind": row["kind"], **extra}}
    return doc, make_chunks(doc, sections)


def build(checkpoint, output):
    state = json.loads(Path(checkpoint).read_text("utf-8"))
    records, documents, chunks, outcomes = state["records"], [], [], []
    for row in records.values():
        status = row["status"]
        if status != "success":
            outcomes.append({"url": row["url"], "status": status, "note": row.get("note", "")})
            continue
        try:
            result = extract_record(row, records)
            if result is None:
                outcomes.append({"url": row["url"], "status": "discovery_only"})
                continue
            doc, blocks = result
            VALIDATORS["document"].validate(doc)
            for block in blocks:
                VALIDATORS["chunk"].validate(block)
            documents.append(doc)
            chunks.extend(blocks)
            outcomes.append({"url": row["url"], "status": "parsed", "doc_id": doc["doc_id"]})
        except Exception as exc:  # noqa: BLE001 -- file isolation, recorded in quality report
            # Per-resource isolation; failures remain explicit and are never converted to content.
            outcomes.append({"url": row["url"], "status": "parse_failed",
                             "note": f"{type(exc).__name__}: {exc}"[:500]})
    if not documents:
        raise ValueError("no valid documents; previous outputs preserved")
    ids = {d["doc_id"] for d in documents}
    if len(ids) != len(documents) or len({c["chunk_id"] for c in chunks}) != len(chunks):
        raise ValueError("duplicate IDs")
    for d in documents:
        if d["extra"].get("attachment_of") not in ids | {None}:
            d["extra"]["attachment_parent_missing"] = True
    report = {"documents": len(documents), "chunks": len(chunks),
              "unique_content_hashes": len({d["content_hash"] for d in documents}),
              "document_kinds": dict(Counter(d["extra"]["source_kind"] for d in documents)),
              "formats": dict(Counter(d["extra"].get("format", "html") for d in documents)),
              "outcomes": dict(Counter(r["status"] for r in outcomes)), "resources": outcomes}
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    for name, rows in (("documents", documents), ("chunks", chunks)):
        path = output / f"{name}.jsonl"
        tmp = path.with_suffix(".tmp")
        tmp.write_text("".join(jsonl_line(r) for r in rows), "utf-8")
        tmp.replace(path)
    (output / "quality-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), "utf-8")
    def preview_text(doc):
        return html.escape("\n".join(line.rstrip() for line in doc["content"].splitlines()))

    cards = "".join(f'<details><summary>{html.escape(d["title"])}</summary><a href="'
                    f'{html.escape(d["source_url"], quote=True)}">官方原文</a><pre>'
                    f'{preview_text(d)}</pre></details>' for d in documents)
    (output / "preview.html").write_text(
        '<!doctype html><meta charset="utf-8"><title>教务采集审查</title>'
        '<style>body{max-width:1100px;margin:30px auto;font:16px/1.7 sans-serif}'
        'details{margin:12px 0;border:1px solid #ddd;padding:12px}pre{white-space:pre-wrap;'
        'font:inherit}summary{cursor:pointer}</style><h1>教务资料审查</h1>'
        f'<p>{len(documents)} 篇资料 / {len(chunks)} 个片段。历史资料不代表当前政策；'
        'PDF文本抽取不等于复杂表格、图片或扫描件已校验。</p>' + cards, "utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "resources"}, ensure_ascii=False))
    return documents, chunks, report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    build(**vars(parser.parse_args()))

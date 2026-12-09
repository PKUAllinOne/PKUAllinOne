"""Build a complete refresh snapshot without publishing it or touching a database."""
import hashlib
import json
from collections import Counter, defaultdict
from copy import deepcopy
from pathlib import Path

from pipeline.jiaowu.corpus import ROOT, VALIDATORS, doc_id, extract_record, jsonl_line


class UpdateError(ValueError):
    """A resource needs another fetch/inspection before a new snapshot is published."""

    def __init__(self, url, message):
        self.url = url
        super().__init__(f"{message}: {url}")


def _read_json(path, default=None):
    return json.loads(path.read_text("utf-8")) if path.exists() else default


def _read_jsonl(path):
    with path.open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def _raw_hash(path):
    path = Path(path)
    if not path.is_absolute():
        path = ROOT / path
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(128 * 1024):
            digest.update(block)
    return "sha256:" + digest.hexdigest()


def _metadata(row):
    value = {"kind": row["kind"]}
    if row["kind"] == "attachment":
        value.update(title=row.get("title") or Path(row["saved_path"]).name,
                     list_date=row.get("list_date"), parents=sorted(row.get("parents", [])))
    return value


def _old_metadata(doc):
    extra = doc["extra"]
    value = {"kind": extra.get("source_kind", "article")}
    if value["kind"] == "attachment":
        value.update(title=doc["title"], list_date=extra.get("catalogue_update_date"),
                     parents=sorted(extra.get("source_pages", [])))
    return value


def _validate(documents, chunks, *, verify_raw=True, raw_hashes=None):
    by_id, by_url, chunk_ids, orders = {}, set(), set(), defaultdict(set)
    for doc in documents:
        VALIDATORS["document"].validate(doc)
        if doc["domain"] != "jiaowu-web":
            raise ValueError("refresh snapshot contains a different domain")
        if doc["doc_id"] != doc_id(doc["source_url"]):
            raise ValueError("document ID does not match its source URL")
        if doc["doc_id"] in by_id or doc["source_url"] in by_url:
            raise ValueError("duplicate document ID or source URL")
        expected = "sha256:" + hashlib.sha256(doc["content"].encode()).hexdigest()
        if doc.get("content_hash") != expected:
            raise ValueError("document content hash mismatch")
        if verify_raw:
            try:
                raw_hash = _raw_hash(doc["raw_path"])
            except OSError as exc:
                raise UpdateError(doc["source_url"], "missing or unreadable snapshot raw file") from exc
            if raw_hashes is not None and raw_hashes.get(doc["source_url"]) != raw_hash:
                raise UpdateError(doc["source_url"], "snapshot raw hash mismatch")
        by_id[doc["doc_id"]] = doc
        by_url.add(doc["source_url"])
    for chunk in chunks:
        VALIDATORS["chunk"].validate(chunk)
        if chunk["doc_id"] not in by_id or chunk["chunk_id"] in chunk_ids:
            raise ValueError("orphan or duplicate chunk")
        positions = orders[chunk["doc_id"]]
        if chunk["order_in_doc"] in positions:
            raise ValueError("duplicate chunk position")
        positions.add(chunk["order_in_doc"])
        chunk_ids.add(chunk["chunk_id"])
    for document_id in by_id:
        positions = orders[document_id]
        if not positions or positions != set(range(1, len(positions) + 1)):
            raise ValueError("document chunks must have consecutive positions")


def _previous_raw_hash(doc, entry, recovered_hash=None):
    """A failed old path can be replaced only by bytes matching its stored hash."""
    expected = entry.get("raw_hash")
    try:
        actual = _raw_hash(doc["raw_path"])
    except OSError as exc:
        if expected is not None and recovered_hash == expected:
            return expected
        raise UpdateError(doc["source_url"], "previous snapshot raw unavailable; recovery unverified") from exc
    if expected is not None and actual != expected:
        if recovered_hash == expected:
            return expected
        raise UpdateError(doc["source_url"], "previous snapshot raw hash mismatch")
    return actual


def _refresh_metadata(doc, row, previous, content_changed):
    doc = deepcopy(doc)
    for name in ("checked_at", "recheck_hours", "last_changed_at"):
        if row.get(name) is not None:
            doc["extra"][name] = row[name]
    if row.get("check_status") == "missing":
        doc["extra"]["index_status"] = "pending_verification"
    elif (row.get("check_status") == "success"
          and doc["extra"].get("index_status") == "pending_verification"):
        doc["extra"].pop("index_status")
    if not content_changed and previous is not None:
        doc["cleaned_at"] = previous["cleaned_at"]
        if "updated_at" in previous:
            doc["updated_at"] = previous["updated_at"]
        else:
            doc.pop("updated_at", None)
    elif row.get("last_changed_at") is not None:
        doc["updated_at"] = row["last_changed_at"]
    return doc


def build_update(records: dict, previous_dir: Path | None, output: Path) -> dict:
    """Reuse unchanged documents; raise on new parse failures; retain missing sources.

    The caller owns run locking, due-time checks, publication and ingestion. A returned
    snapshot is complete for this domain, but never authorizes automatic retirement.
    """
    output = Path(output)
    previous_dir = Path(previous_dir) if previous_dir is not None else None
    if previous_dir is not None and output.resolve() == previous_dir.resolve():
        raise ValueError("refresh output must differ from the previous snapshot")
    old_documents, old_chunks, old_manifest, old_quality = [], [], {}, {}
    if previous_dir is not None:
        old_documents = _read_jsonl(previous_dir / "documents.jsonl")
        old_chunks = _read_jsonl(previous_dir / "chunks.jsonl")
        # Validate clean structure first. A verified fresh raw copy can recover a lost
        # or corrupt old cache path later without throwing away unchanged clean text.
        _validate(old_documents, old_chunks, verify_raw=False)
        old_manifest = _read_json(previous_dir / "manifest.json", {}).get("records", {})
        old_quality = {item["url"]: item for item in _read_json(
            previous_dir / "quality-report.json", {}).get("resources", [])}
    previous = {d["source_url"]: d for d in old_documents}
    grouped = defaultdict(list)
    for chunk in old_chunks:
        grouped[chunk["doc_id"]].append(chunk)
    documents, chunks, resources = [], [], []
    manifest = deepcopy(old_manifest)
    delta = {name: [] for name in ("added", "changed", "unchanged", "metadata_changed")}
    handled, extracted, reused, excluded = set(), 0, 0, 0
    retirement_candidates = []
    for url, row in records.items():
        if row.get("url") != url:
            raise ValueError("record key does not match source URL")
        old = previous.get(url)
        if row.get("status") != "success" and old is None:
            excluded += 1
            resources.append({"url": url, "status": row.get("status", "excluded"),
                              "note": row.get("note", "no successful raw version")})
            manifest[url] = {"raw_hash": row.get("content_hash"),
                             "status": row.get("status", "excluded")}
            continue
        try:
            raw_hash = _raw_hash(row["saved_path"])
        except (OSError, KeyError) as exc:
            raise UpdateError(url, "missing or unreadable raw file") from exc
        if raw_hash != row.get("content_hash"):
            raise UpdateError(url, "raw hash mismatch")
        metadata = _metadata(row)
        if old and row.get("check_status") == "missing" and row.get("missing_count", 0) >= 2:
            retirement_candidates.append(old["doc_id"])
        entry = old_manifest.get(url, {})
        prior_exclusion = old_quality.get(url, {}).get("status") == "parse_failed"
        baseline_exclusion = row.get("baseline_excluded_hash") == raw_hash
        if old is None and (baseline_exclusion or (
                prior_exclusion and entry.get("raw_hash") == raw_hash
                and entry.get("metadata") == metadata)):
            excluded += 1
            resources.append({"url": url, "status": "parse_failed", "retained_exclusion": True,
                              "note": old_quality.get(url, {}).get("note", "baseline exclusion")})
            manifest[url] = {"raw_hash": raw_hash, "metadata": metadata,
                             "status": "parse_failed"}
            continue
        old_raw_hash = _previous_raw_hash(old, entry, raw_hash) if old else None
        old_metadata = entry.get("metadata", _old_metadata(old)) if old else None
        if old and raw_hash == old_raw_hash and metadata == old_metadata:
            doc, blocks = deepcopy(old), deepcopy(grouped[old["doc_id"]])
            # A cached raw copy may live in a new run directory; keep provenance accurate.
            doc["raw_path"] = row["saved_path"]
            doc["fetched_at"] = row["fetched_at"]
            reused += 1
        else:
            # Do not turn a new extraction failure into a partial, publishable snapshot.
            try:
                result = extract_record(row, records)
                if result is not None:
                    _validate([result[0]], result[1])
            except Exception as exc:
                raise UpdateError(url, f"extraction/validation failed ({type(exc).__name__})") from exc
            if result is None:
                if old is not None:
                    raise UpdateError(url, "previous document became discovery-only")
                resources.append({"url": url, "status": "discovery_only"})
                manifest[url] = {"raw_hash": raw_hash, "metadata": metadata,
                                 "status": "discovery_only"}
                continue
            doc, blocks = result
            extracted += 1
        content_changed = old is None or doc["content_hash"] != old["content_hash"]
        doc = _refresh_metadata(doc, row, old, content_changed)
        change = "added" if old is None else "changed" if (
            content_changed or blocks != grouped[old["doc_id"]]) else "unchanged"
        delta[change].append(doc["doc_id"])
        if old is not None and change == "unchanged" and doc != old:
            delta["metadata_changed"].append(doc["doc_id"])
        documents.append(doc)
        chunks.extend(blocks)
        handled.add(url)
        resources.append({"url": url, "status": "parsed", "doc_id": doc["doc_id"],
                          "change": change})
        manifest[url] = {"raw_hash": raw_hash, "metadata": metadata,
                         "status": "parsed", "doc_id": doc["doc_id"]}
    for url, old in previous.items():
        if url in handled:
            continue
        old_raw_hash = _previous_raw_hash(old, old_manifest.get(url, {}))
        documents.append(deepcopy(old))
        chunks.extend(deepcopy(grouped[old["doc_id"]]))
        delta["unchanged"].append(old["doc_id"])
        manifest.setdefault(url, {"raw_hash": old_raw_hash,
                                  "metadata": _old_metadata(old), "status": "parsed",
                                  "doc_id": old["doc_id"]})
        resources.append({"url": url, "status": "parsed", "doc_id": old["doc_id"],
                          "change": "unchanged", "retained_missing": True})
    for url, old in old_quality.items():
        if url not in records and url not in previous and old.get("status") == "parse_failed":
            resources.append(deepcopy(old))
            excluded += 1
    _validate(documents, chunks, raw_hashes={url: entry.get("raw_hash")
                                           for url, entry in manifest.items()})
    report = {"documents": len(documents), "count": len(documents), "chunks": len(chunks),
              "added": len(delta["added"]), "changed": len(delta["changed"]),
              "unchanged": len(delta["unchanged"]), "excluded": excluded,
              "metadata_changed": len(delta["metadata_changed"]),
              "extracted": extracted, "reused": reused, "retirement_safe": False,
              "retirement_candidates": retirement_candidates,
              "outcomes": dict(Counter(r["status"] for r in resources)), "resources": resources}
    output.mkdir(parents=True, exist_ok=True)
    payloads = {"documents.jsonl": "".join(map(jsonl_line, documents)),
                "chunks.jsonl": "".join(map(jsonl_line, chunks)),
                "manifest.json": json.dumps({"version": 1, "domain": "jiaowu-web",
                                             "records": manifest}, ensure_ascii=False, indent=2),
                "quality-report.json": json.dumps(report, ensure_ascii=False, indent=2),
                "delta.json": json.dumps(delta, ensure_ascii=False, indent=2)}
    for filename, text in payloads.items():
        temporary = output / (filename + ".tmp")
        temporary.write_text(text, "utf-8")
        temporary.replace(output / filename)
    return report

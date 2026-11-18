"""Resumable public-site crawl: python -m crawler.jiaowu.sync --output BATCH."""
import argparse
import hashlib
import json
import os
import time
from collections import Counter
from datetime import UTC, datetime
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from crawler.jiaowu.site import SEEDS, canonical, discover, kind


def stamp():
    return datetime.now(UTC).isoformat()


def atomic_json(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), "utf-8")
    tmp.replace(path)


class PublicRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not canonical(req.full_url, newurl):
            raise ValueError("redirect outside public crawl scope")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class DownloadLimit(ValueError):
    """A declared size budget is not a transient network outage."""


def fetch(url, output, max_bytes):
    request = Request(url, headers={"User-Agent": "PKUAllinOne-Academic-Collector/0.3"})
    opener = build_opener(PublicRedirects())
    with opener.open(request, timeout=45) as response:
        expected = response.headers.get("Content-Length")
        if expected and int(expected) > max_bytes:
            raise DownloadLimit("file exceeds configured size limit")
        tmp = output / "download.partial"
        digest, size = hashlib.sha256(), 0
        with tmp.open("wb") as f:
            while block := response.read(128 * 1024):
                size += len(block)
                if size > max_bytes:
                    raise DownloadLimit("file exceeds configured size limit")
                f.write(block)
                digest.update(block)
        if expected and size != int(expected):
            raise ValueError("incomplete response")
        with tmp.open("rb") as f:
            prefix = f.read(512)
        mime = response.headers.get_content_type()
        extension = "pdf" if prefix.startswith(b"%PDF") else (
            "html" if mime == "text/html" or b"<html" in prefix.lower() else "bin")
        filename = hashlib.sha256(url.encode()).hexdigest()[:16] + "-" + digest.hexdigest()[:12]
        path = output / f"{filename}.{extension}"
        tmp.replace(path)
        return {"saved_path": path.as_posix(), "content_hash": "sha256:" + digest.hexdigest(),
                "bytes": size, "content_type": mime, "final_url": response.url,
                "content_disposition": response.headers.get("Content-Disposition", "")}


def _run(output, *, delay=1.0, max_requests=2000, max_bytes=150_000_000,
        max_total_bytes=4_000_000_000, retry_failed=False):
    if delay < 1 or max_requests < 1 or max_bytes < 1:
        raise ValueError("delay >= 1 second; positive limits required")
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    (output / "raw").mkdir(exist_ok=True)
    checkpoint = output / "checkpoint.json"
    state = json.loads(checkpoint.read_text("utf-8")) if checkpoint.exists() else {
        "started_at": stamp(), "records": {}}
    records = state["records"]

    def add(item):
        url = item["url"]
        record = records.setdefault(url, {"url": url, "kind": kind(url), "status": "pending",
                                          "parents": [], "title": item.get("title", "")})
        if item.get("parent") and item["parent"] not in record["parents"]:
            record["parents"].append(item["parent"])
        for key in ("title", "list_date"):
            if item.get(key) and not record.get(key):
                record[key] = item[key]

    for url in SEEDS:
        add({"url": url})
    for row in records.values():
        if retry_failed and row["status"] == "failed":
            row["status"] = "pending"
        if row["status"] == "success":
            p = Path(row["saved_path"])
            if not p.is_file() or "sha256:" + hashlib.sha256(p.read_bytes()).hexdigest() != row["content_hash"]:
                row["status"] = "pending"
    requests, consecutive_failures = 0, 0
    total_bytes = sum(r.get("bytes", 0) for r in records.values())
    with (output / "crawl_log.jsonl").open("a", encoding="utf-8") as log:
        while requests < max_requests and total_bytes < max_total_bytes:
            pending = [r for r in records.values() if r["status"] == "pending"]
            if not pending:
                break
            # Finish directory discovery before articles and large attachments.
            row = min(pending, key=lambda r: {"list": 0, "article": 1, "attachment": 2}[r["kind"]])
            if requests:
                time.sleep(delay)
            requests += 1
            row["fetched_at"] = stamp()
            try:
                previous_bytes = row.get("bytes", 0)
                row.update(fetch(row["url"], output / "raw", min(max_bytes, max_total_bytes-total_bytes)))
                total_bytes -= previous_bytes
                total_bytes += row["bytes"]
                row.update(status="success", note="anonymous public response")
                if row["saved_path"].endswith(".html"):
                    raw = Path(row["saved_path"]).read_bytes()
                    if row["kind"] == "attachment":
                        row.update(status="partial", note="attachment returned HTML; review required")
                    else:
                        for item in discover(raw, row["url"]):
                            add(item)
                consecutive_failures = 0
            except (OSError, ValueError, HTTPException) as exc:
                row.update(status="failed", note=f"{type(exc).__name__}: {exc}")
                consecutive_failures += 1
                if isinstance(exc, DownloadLimit):
                    row.update(status="partial", note="file exceeds configured size limit; not downloaded")
                    consecutive_failures = 0
                if isinstance(exc, HTTPError) and exc.code in {401, 403}:
                    row.update(status="restricted", note=f"HTTP {exc.code}; no login attempted")
                if isinstance(exc, HTTPError) and exc.code == 429:
                    consecutive_failures = 5
            log_row = dict(row)
            if log_row["status"] == "restricted":
                log_row.update(status="failed", access_required=True)
            log.write(json.dumps(log_row, ensure_ascii=False) + "\n")
            log.flush()
            state["updated_at"] = stamp()
            atomic_json(checkpoint, state)
            if requests % 20 == 0 or row["status"] != "success":
                print(json.dumps({"requests": requests, "counts": dict(Counter(
                    r["status"] for r in records.values())), "bytes": total_bytes}), flush=True)
            if consecutive_failures >= 5:
                break
    summary = {"updated_at": stamp(), "discovered": len(records),
               "status": dict(Counter(r["status"] for r in records.values())),
               "kinds": dict(Counter(r["kind"] for r in records.values())), "bytes": total_bytes,
               "scope": "anonymous linked resources in notice/rules/student/download; not login-only content"}
    atomic_json(output / "summary.json", summary)
    print(json.dumps(summary, ensure_ascii=False), flush=True)
    return summary


def run(output, **kwargs):
    """OS lock releases on interruption; the lock file itself is not a stale-PID lock."""
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    with (output / "collector.lock").open("a+b") as lock:
        if lock.tell() == 0:
            lock.write(b"0")
            lock.flush()
        lock.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            return _run(output, **kwargs)
        finally:
            lock.seek(0)
            if os.name == "nt":
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(lock, fcntl.LOCK_UN)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--delay", type=float, default=1.0)
    parser.add_argument("--max-requests", type=int, default=2000)
    parser.add_argument("--max-bytes", type=int, default=20_000_000,
                        help="Per-file download budget; larger originals remain explicitly failed")
    parser.add_argument("--max-total-bytes", type=int, default=4_000_000_000)
    parser.add_argument("--retry-failed", action="store_true")
    args = parser.parse_args()
    run(**vars(args))

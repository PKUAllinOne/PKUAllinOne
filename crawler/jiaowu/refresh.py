"""Due-only public-site refresh with resumable runs and immutable file snapshots.

This collector never writes a database. current.json changes only after validation.
"""
import hashlib
import json
import math
import os
import time
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError

from crawler.jiaowu.site import SEEDS, canonical, discover, kind
from crawler.jiaowu.sync import DownloadLimit, fetch
from pipeline.jiaowu.corpus import ROOT, jsonl_line
from pipeline.jiaowu.updates import build_update


def stamp():
    return datetime.now(UTC).isoformat()


def save(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)


def read(path):
    return json.loads(Path(path).read_text("utf-8"))


@contextmanager
def process_lock(path):
    """OS-held lock; process termination releases it, even if the file remains."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as stream:
        if stream.tell() == 0:
            stream.write(b"0")
            stream.flush()
        stream.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise RuntimeError("教务更新任务已在运行") from exc
        try:
            yield
        finally:
            stream.seek(0)
            if os.name == "nt":
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream, fcntl.LOCK_UN)


def _due(row, now, hours):
    checked = row.get("checked_at") or row.get("fetched_at")
    if not checked:
        return True
    checked = datetime.fromisoformat(checked)
    if checked.tzinfo is None:
        raise ValueError("checkpoint dates must include timezone")
    return now >= checked + timedelta(hours=hours)


def _valid_raw(row):
    path = Path(row.get("saved_path") or "")
    return (path.is_file() and "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()
            == row.get("content_hash"))


def _bootstrap(workspace, checkpoint, clean):
    if bool(checkpoint) != bool(clean):
        raise ValueError("bootstrap checkpoint and clean directory must be provided together")
    state = {"version": 1, "records": {}, "active": None}
    if checkpoint:
        state["records"] = read(checkpoint)["records"]
        quality = Path(clean) / "quality-report.json"
        excluded = {r["url"] for r in read(quality).get("resources", [])
                    if r["status"] == "parse_failed"} if quality.exists() else set()
        for url, row in state["records"].items():
            if canonical(url, url) != url:
                raise ValueError("bootstrap URL outside public scope")
            row["checked_at"] = row.get("checked_at") or row.get("fetched_at")
            row["last_changed_at"] = row.get("last_changed_at") or row.get("fetched_at")
            if row.get("saved_path"):
                path = Path(row["saved_path"])
                row["saved_path"] = str(path if path.is_absolute() else ROOT / path)
            if url in excluded:
                row["baseline_excluded_hash"] = row.get("content_hash")
        output = workspace / "runs" / ("bootstrap-" + uuid.uuid4().hex[:12]) / "clean"
        report = build_update(state["records"], Path(clean), output)
        save(workspace / "current.json", {"run_id": output.parent.name,
             "data_dir": str(output.resolve()), "report": report, "published_at": stamp()})
    save(workspace / "state.json", state)
    return state


def _log(workspace, row, run_id, status, note):
    entry = {key: row.get(key) for key in ("url", "fetched_at", "saved_path", "content_hash",
              "checked_at", "last_changed_at", "recheck_hours")}
    entry.update(run_id=run_id, status=status, note=note)
    with (workspace / "crawl_log.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(jsonl_line(entry))
        stream.flush()
        os.fsync(stream.fileno())


def _result(workspace, active, status, requests, network_bytes, **extra):
    report = {"status": status, "run_id": active["run_id"], "checked_at": stamp(),
              "requests_this_batch": requests, "bytes_this_batch": network_bytes,
              "pending": len(active["queue"]), "database_written": False,
              "retirement_safe": False, **extra}
    save(workspace / "runs" / active["run_id"] / "report.json", report)
    save(workspace / "latest-report.json", report)
    return report


def run(workspace, *, bootstrap_checkpoint=None, bootstrap_clean=None, delay=1.0,
        max_requests=200, max_bytes=20_000_000, max_total_bytes=200_000_000,
        list_recheck_hours=24, article_recheck_hours=168, attachment_recheck_hours=720,
        retry_hours=1):
    values = [delay, max_requests, max_bytes, max_total_bytes, list_recheck_hours,
              article_recheck_hours, attachment_recheck_hours, retry_hours]
    if any(not math.isfinite(v) or v <= 0 for v in values) or delay < 1:
        raise ValueError("positive finite limits and delay >= 1 second required")
    workspace = Path(workspace).resolve()
    workspace.mkdir(parents=True, exist_ok=True)
    with process_lock(workspace / "collector.lock"):
        return _run(workspace, bootstrap_checkpoint, bootstrap_clean, delay, max_requests,
                    max_bytes, max_total_bytes,
                    {"list": list_recheck_hours, "article": article_recheck_hours,
                     "attachment": attachment_recheck_hours}, retry_hours)


def _run(workspace, checkpoint, clean, delay, max_requests, max_bytes, total_budget,
         intervals, retry_hours):
    state_file = workspace / "state.json"
    state = read(state_file) if state_file.exists() else _bootstrap(workspace, checkpoint, clean)
    current_path = workspace / "current.json"
    if state.get("active") and current_path.exists():
        published = read(current_path)
        if published["run_id"] == state["active"]["run_id"]:
            # Commit succeeded before interruption; never overwrite a published snapshot.
            for name, expected in published.get("snapshot_sha256", {}).items():
                path = Path(published["data_dir"]) / name
                if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
                    raise ValueError("published snapshot hash mismatch during recovery")
            state["active"] = None
            save(state_file, state)
            recovered = dict(published["report"], recovered_publication=True, status="complete")
            save(Path(published["data_dir"]).parent / "report.json", recovered)
            save(workspace / "latest-report.json", recovered)
            return recovered
    records = state["records"]
    for url in SEEDS:
        records.setdefault(url, {"url": url, "kind": kind(url), "status": "pending",
                                 "parents": [], "title": ""})
    now = datetime.now(UTC)
    if not state["active"]:
        queue = []
        for url, row in records.items():
            row["recheck_hours"] = intervals[row["kind"]]
            hours = retry_hours if row.get("check_status") in {"failed", "missing"} else row["recheck_hours"]
            if _due(row, now, hours):
                queue.append(url)
        if not queue:
            save(state_file, state)
            return {"status": "noop", "pending": 0, "database_written": False,
                    "checked_at": stamp(), "retirement_safe": False}
        state["active"] = {"run_id": now.strftime("%Y%m%dT%H%M%SZ-") + uuid.uuid4().hex[:8],
                           "queue": queue, "done": [], "missing": [], "started_at": stamp()}
        save(state_file, state)
    active = state["active"]
    if active.get("retry_url"):
        retry_url = active.pop("retry_url")
        if retry_url not in active["queue"]:
            active["queue"].insert(0, retry_url)
    blocked = [records[url] for url in active["queue"]
               if records[url].get("check_status") == "failed"
               and not _due(records[url], now, retry_hours)]
    if blocked:
        return _result(workspace, active, "paused", 0, 0, note="failure retry cooldown",
                       retry_after_hours=retry_hours)
    run_dir = workspace / "runs" / active["run_id"]
    raw_dir = run_dir / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    count = downloaded = 0
    while active["queue"] and count < max_requests and downloaded < total_budget:
        active["queue"].sort(key=lambda url: {"list": 0, "article": 1, "attachment": 2}[
            records[url]["kind"]])
        url = active["queue"][0]
        row = records[url]
        # Preserve pacing across process/batch boundaries as well as within a batch.
        if state.get("last_request_at"):
            elapsed = (datetime.now(UTC) - datetime.fromisoformat(state["last_request_at"])).total_seconds()
            time.sleep(max(0, delay - elapsed))
        state["last_request_at"] = stamp()
        save(state_file, state)
        count += 1
        checked = stamp()
        row.update(checked_at=checked, recheck_hours=intervals[row["kind"]])
        try:
            fresh = fetch(url, raw_dir, min(max_bytes, total_budget - downloaded))
            downloaded += fresh["bytes"]
            if row["kind"] == "attachment" and fresh["saved_path"].endswith(".html"):
                raise ValueError("attachment returned HTML; access or source format needs review")
            links = []
            if fresh["saved_path"].endswith(".html"):
                links = discover(Path(fresh["saved_path"]).read_bytes(), url)
                if row["kind"] == "list" and not links:
                    raise ValueError("empty/unrecognized directory; retaining previous version")
            unchanged = fresh["content_hash"] == row.get("content_hash")
            cached_valid = _valid_raw(row) if unchanged else False
            if unchanged and cached_valid:
                duplicate = Path(fresh["saved_path"]).resolve()
                if duplicate != Path(row["saved_path"]).resolve():
                    if not duplicate.is_relative_to(raw_dir.resolve()):
                        raise ValueError("fresh file is outside this run's raw directory")
                    duplicate.unlink()
            else:
                row.update(fresh, fetched_at=checked)
            if not unchanged:
                row["last_changed_at"] = checked
                row.pop("baseline_excluded_hash", None)
            row.update(status="success", check_status="success", missing_count=0,
                       note="unchanged" if unchanged else "content changed or new")
            for item in links:
                target = item["url"]
                new = target not in records
                child = records.setdefault(target, {"url": target, "kind": kind(target),
                           "status": "pending", "parents": [], "title": ""})
                if url not in child["parents"]:
                    child["parents"].append(url)
                # Plain navigation links must not erase a catalogue's meaningful title/date.
                for key in ("title", "list_date"):
                    if item.get(key) and (not child.get(key) or item.get("list_date")):
                        child[key] = item[key]
                child["recheck_hours"] = intervals[child["kind"]]
                if new and target not in active["queue"]:
                    active["queue"].append(target)
            _log(workspace, row, active["run_id"], "success", row["note"])
        except HTTPError as exc:
            row.update(check_status="missing" if exc.code in {404, 410} else "failed",
                       note=f"HTTP {exc.code}")
            _log(workspace, row, active["run_id"], "failed", row["note"])
            if exc.code in {404, 410}:
                row["missing_count"] = row.get("missing_count", 0) + 1
                if url not in active["missing"]:
                    active["missing"].append(url)
            else:
                save(state_file, state)
                return _result(workspace, active, "failed", count, downloaded,
                               failure={"url": url, "reason": row["note"]})
        except (OSError, ValueError, HTTPException) as exc:
            row.update(check_status="failed", note=f"{type(exc).__name__}: {exc}")
            _log(workspace, row, active["run_id"],
                 "partial" if isinstance(exc, DownloadLimit) else "failed", row["note"])
            save(state_file, state)
            return _result(workspace, active, "failed", count, downloaded,
                           failure={"url": url, "reason": row["note"]})
        active["queue"].remove(url)
        active["done"].append(url)
        save(state_file, state)
    if active["queue"]:
        return _result(workspace, active, "paused", count, downloaded)
    previous = Path(read(current_path)["data_dir"]) if current_path.exists() else None
    output = run_dir / "clean"
    try:
        publication = build_update(records, previous, output)
    except Exception as exc:  # noqa: BLE001 -- fail closed; the old pointer stays intact
        if getattr(exc, "url", None) in records:
            active["retry_url"] = exc.url
            records[exc.url].update(check_status="failed", checked_at=stamp())
            save(state_file, state)
        return _result(workspace, active, "failed", count, downloaded,
                       failure={"phase": "clean_validate", "reason": f"{type(exc).__name__}: {exc}"})
    result = _result(workspace, active, "validated", count, downloaded,
                     data_dir=str(output), publication=publication, missing=active["missing"])
    result["status"] = "complete"
    checksums = {name: hashlib.sha256((output / name).read_bytes()).hexdigest()
                 for name in ("documents.jsonl", "chunks.jsonl", "manifest.json")}
    save(current_path, {"run_id": active["run_id"], "data_dir": str(output),
                        "published_at": stamp(), "snapshot_sha256": checksums, "report": result})
    save(run_dir / "report.json", result)
    save(workspace / "latest-report.json", result)
    state["active"] = None
    save(state_file, state)
    return result

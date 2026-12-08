"""分页同步：一轮采集、一轮检查；补采新增并记录差异，不要求ID完全一致。"""
import hashlib
import json
import math
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit
from uuid import uuid4

from jsonschema import ValidationError

from crawler.plib.client import StopCollection
from crawler.plib.parsing import MetadataParser
from crawler.plib.storage import process_lock, save_json
from pipeline.plib.build import build


def stamp():
    return datetime.now(UTC).isoformat()


class ListingParser(MetadataParser):
    def __init__(self):
        super().__init__()
        self.next_pages = []
        self.page_links = []
        self.recognized = False

    def handle_starttag(self, tag, attrs):
        super().handle_starttag(tag, attrs)
        attrs = dict(attrs)
        if "plaza-switcher__title" in attrs.get("class", "").split():
            self.recognized = True
        if tag == "a" and "next" in attrs.get("rel", "").split():
            self.next_pages.append(attrs.get("href", ""))
        if tag == "a" and "page" in parse_qs(urlsplit(attrs.get("href", "")).query):
            self.page_links.append(attrs["href"])


def listing_url(url, page):
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or not parsed.netloc or parsed.username or parsed.password
            or parsed.fragment):
        raise ValueError("列表URL必须是有效HTTPS地址")
    # 全量范围固定为所有资料，主动移除推荐会话和所有搜索/院系筛选。
    return parsed._replace(query=urlencode({"view": "all", "sort": "newest", "page": page})).geturl()


def parse_listing(html, url, page):
    parsed = ListingParser()
    parsed.feed(html)
    if not parsed.recognized or not parsed.links:
        raise StopCollection("列表为空或结构变化，无法确认覆盖")
    if len(parsed.next_pages) > 1:
        raise StopCollection("发现多个下一页入口")
    next_page = None
    if parsed.next_pages:
        candidate = urlsplit(urljoin(url, parsed.next_pages[0]))
        expected = urlsplit(url)
        query = parse_qs(candidate.query)
        if (candidate.scheme != expected.scheme or candidate.netloc != expected.netloc
                or candidate.path != expected.path or query.get("page") != [str(page+1)]
                or query.get("sort") != ["newest"] or query.get("view") != ["all"]):
            raise StopCollection("下一页链接不连续或排序/范围变化")
        next_page = page + 1
    else:
        for link in parsed.page_links:
            candidate = urlsplit(urljoin(url, link))
            values = parse_qs(candidate.query).get("page", [])
            if (candidate.path == urlsplit(url).path and len(values) == 1
                    and values[0].isdigit() and int(values[0]) > page):
                raise StopCollection("存在后续页码但缺少下一页标记，拒绝误判为末页")
    return ["plib:" + href.rsplit("/", 1)[1] for href in parsed.links], next_page


def detail_record(html, mid, base, raw_path):
    page = MetadataParser()
    page.feed(html)
    if not page.title.strip():
        raise StopCollection("详情缺少资料标题，可能是登录或结构变化")
    now = stamp()
    semester = page.fields.get("学期", "").strip()
    record = {
        "material_id": mid, "title": page.title.strip(), "description": page.description.strip(),
        "course_id": None, "course_name": (page.course_name or "").strip() or None,
        "source_course_url": urljoin(base, page.course_url) if page.course_url else None,
        "department": (page.department or "").strip() or None,
        "semester": semester if semester not in {"", "未填写", "未标注", "暂无"} else None,
        "type": page.fields.get("资料类型", page.fields.get("类型", "")).strip() or None,
        "source_url": base.rstrip("/") + "/material/" + mid.split(":")[1],
        "fetched_at": now, "checked_at": now, "updated_at": now, "raw_path": raw_path,
        "source_updated_at": page.fields.get("更新时间") or page.fields.get("上传时间"),
    }
    downloads = re.search(r"[0-9][0-9,]*", page.fields.get("下载", ""))
    record["downloads"] = int(downloads[0].replace(",", "")) if downloads else None
    if page.course_url and len(page.course_url.rsplit("/", 1)[1]) == 8:
        candidate = page.course_url.rsplit("/", 1)[1]
        if candidate.isdigit():
            record["course_id"] = candidate
    content = {k: record[k] for k in ("title", "description", "course_id", "course_name",
                                     "source_course_url", "department", "semester", "type",
                                     "source_updated_at")}
    record["content_hash"] = hashlib.sha256(
        json.dumps(content, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    return record


def _seed(raw):
    path = raw / "metadata.jsonl"
    rows = [json.loads(line) for line in path.read_text("utf-8").splitlines()
            if line.strip()] if path.exists() else []
    if len({r["material_id"] for r in rows}) != len(rows):
        raise ValueError("旧快照存在重复ID")
    return {r["material_id"]: r for r in rows}


def synchronize(client, url, root, *, max_pages=1000, max_requests=10000,
                max_seconds=86400, max_rounds=2, recheck_hours=0, new_run=False, detail_limit=None):
    """预算按本次进程计；默认逐条刷新。失败只存检查点，不切换完整产物指针。"""
    if (min(max_pages, max_requests, max_seconds) <= 0 or max_rounds < 2
            or (detail_limit is not None and detail_limit < 1)
            or not math.isfinite(recheck_hours) or recheck_hours < 0):
        raise ValueError("运行预算必须为正，需允许一轮采集和一轮检查")
    root = Path(root)
    raw = root / "data" / "raw" / "plib"
    canonical = listing_url(url, 1)
    with process_lock(raw / "collector.lock"):
        return _synchronize(client, canonical, root, raw, max_pages, max_requests,
                            max_seconds, max_rounds, recheck_hours, new_run, detail_limit)


def _synchronize(client, url, root, raw, max_pages, max_requests, max_seconds,
                 max_rounds, recheck_hours, new_run, detail_limit):
    checkpoint = raw / "sync-state.json"
    old = json.loads(checkpoint.read_text("utf-8")) if checkpoint.exists() else None
    if old and old["listing_url"] != url:
        raise ValueError("检查点的数据源不同，请使用独立数据目录")
    if old and not old["complete"] and not new_run:
        state = old
        # 老策略可能已进入第三轮；上一次完整扫描足以作为检查轮，不再追加扫描。
        if state["round"] > 2 and state["phase"] == "scan" and state["previous_seen"] is not None:
            state["seen"] = state["previous_seen"]
            state["pending"] = sorted(set(state["discovered"])-set(state["checked"]))
            state["phase"] = "details"
        # 从第一页重扫未完成的这一轮，避免中断后分页移动造成漏项。
        if state["phase"] == "scan":
            state.update(page=1, seen=[], page_signatures=[])
    else:
        records = old["records"] if old else _seed(raw)
        state = {"run_id": uuid4().hex, "listing_url": url, "complete": False, "phase": "scan",
                     "round": 1, "page": 1, "records": records, "seen": [], "previous_seen": None,
                     "page_signatures": [], "baseline": sorted(records), "pending": [], "checked": [],
                     "discovered": [], "added": [], "changed": [], "unchanged": [], "skipped_recent": [],
                     "pages_scanned": 0, "started_at": stamp(), "errors": [],
                     "collection_seen": None}
    state.setdefault("collection_seen", state["previous_seen"])
    state["completion_policy"] = "one_collection_one_check"
    details_read = 0
    requests = 0
    started = time.monotonic()

    def save():
        save_json(checkpoint, state)

    def get(target):
        nonlocal requests
        if requests >= max_requests or time.monotonic()-started >= max_seconds:
            raise StopCollection("达到本次运行的请求或时间预算")
        requests += 1
        return client.get(target)

    def report(reason=None):
        found = set(state["discovered"])
        return {"run_id": state["run_id"], "complete": state["complete"],
                    "scope": "all_materials_newest", "absolute_snapshot_guaranteed": False,
                    "completion_policy": "one_collection_one_check",
                    "check_added": sorted(set(state["seen"])-set(state["collection_seen"] or []))
                    if state["round"] >= 2 else [],
                    "check_absent": sorted(set(state["collection_seen"] or [])-set(state["seen"]))
                    if state["round"] >= 2 else [],
                    "reason": reason, "round": state["round"], "pages_scanned": state["pages_scanned"],
                    "requests_this_invocation": requests, "discovered": len(found),
                    "fetched": len(found & state["records"].keys()), "pending": len(state["pending"]),
                    "previous_error_count": len(state["errors"]),
                    "failed": 1 if reason else 0, "added": state["added"], "changed": state["changed"],
                    "unchanged": state["unchanged"], "skipped_recent": state["skipped_recent"],
                    "reconciled_visible": len(state["seen"]),
                    "not_seen_pending_verification": sorted(set(state["baseline"])-set(state["seen"])),
                    "seen_then_absent": sorted(found-set(state["seen"])),
                    "missing_course": sum(not state["records"][m].get("course_id")
                                       for m in found if m in state["records"]),
                    "missing_description": sum(not state["records"][m].get("description")
                                            for m in found if m in state["records"]),
                    "source_total": None, "finished_at": stamp()}

    save()
    save_json(raw / "sync-report.json", report())
    try:
        while not state["complete"]:
            if state["phase"] == "scan":
                page = state["page"]
                if page > max_pages:
                    raise StopCollection("达到单轮页数上限")
                ids, next_page = parse_listing(get(listing_url(url, page)), url, page)
                signature = hashlib.sha256(json.dumps(sorted(ids)).encode()).hexdigest()
                if signature in state["page_signatures"]:
                    raise StopCollection("分页内容重复，无法确认覆盖")
                state["page_signatures"].append(signature)
                state["seen"] = sorted(set(state["seen"]) | set(ids))
                state["discovered"] = sorted(set(state["discovered"]) | set(ids))
                state["pages_scanned"] += 1
                print(json.dumps({"round": state["round"], "page": page,
                                  "discovered": len(state["discovered"])}), flush=True)
                if next_page:
                    state["page"] = next_page
                else:
                    state["pending"] = sorted(set(state["seen"])-set(state["checked"]))
                    state["phase"] = "details"
                save()
                continue
            while state["pending"]:
                mid = state["pending"][0]
                previous = state["records"].get(mid)
                recent = previous.get("checked_at") if previous else None
                if recent and recheck_hours and (
                        datetime.now(UTC)-datetime.fromisoformat(recent)).total_seconds() < recheck_hours*3600:
                    state["skipped_recent"].append(mid)
                else:
                    if details_read == detail_limit:
                        result = report()
                        result["paused"] = True
                        save_json(raw / "sync-report.json", result)
                        return result
                    details_read += 1
                    target = client.base.rstrip("/") + "/material/" + mid.split(":")[1]
                    record = detail_record(get(target), mid, client.base,
                                           checkpoint.relative_to(root).as_posix())
                    status = "added" if previous is None else (
                        "unchanged" if previous.get("content_hash") == record["content_hash"] else "changed")
                    if status != "unchanged":
                        from tempfile import TemporaryDirectory
                        with TemporaryDirectory(dir=raw) as temporary:
                            build([record], Path(temporary))
                    state[status].append(mid)
                    if status == "unchanged":
                        record["updated_at"] = previous["updated_at"]
                    state["records"][mid] = record
                state["checked"].append(mid)
                state["pending"].pop(0)
                save()
                print(json.dumps({"checked": mid, "remaining": len(state["pending"]) }), flush=True)
            if state["round"] >= 2:
                state["phase"] = "publish"
                save()
                break
            state["collection_seen"] = list(state["seen"])
            state.update(previous_seen=state["seen"], seen=[], page=1,
                         page_signatures=[], phase="scan", round=state["round"]+1)
            save()
        _publish(root, raw, state, report)
        save()
        result = report()
        save_json(raw / "sync-report.json", result)
        return result
    except (StopCollection, OSError, ValueError, RuntimeError, ValidationError, KeyboardInterrupt) as exc:
        # 仅记录类型和当前工作项，不持久化网络异常字符串、URL查询或认证信息。
        state["errors"].append({"type": type(exc).__name__, "page": state["page"],
                                    "material_id": state["pending"][0] if state["pending"] else None})
        state["complete"] = False
        save()
        save_json(raw / "sync-report.json", report(type(exc).__name__))
        raise


def _publish(root, raw, state, report):
    # 版本目录不可变；消费者使用current.json指定的完整目录，避免读取混合批次。
    pointer = raw / "current.json"
    if pointer.exists() and json.loads(pointer.read_text("utf-8"))["run_id"] == state["run_id"]:
        state.update(complete=True, phase="done")
        return
    version = root / "data" / "plib-batches" / state["run_id"] / "course"
    snapshot = version.parent / "metadata.jsonl"
    rows = [{**state["records"][mid], "raw_path": snapshot.relative_to(root).as_posix(),
             "index_status": "observed" if mid in state["seen"] else "pending_verification"}
            for mid in sorted(state["records"])]
    # 指针切换之前的文件写入失败不会影响上一版本。
    snapshot.parent.mkdir(parents=True, exist_ok=True)
    snapshot.write_text("".join(json.dumps(row, ensure_ascii=False)+"\n" for row in rows), "utf-8")
    previous = None
    if pointer.exists():
        prior = json.loads(pointer.read_text("utf-8"))["run_id"]
        previous = root / "data" / "plib-batches" / prior / "course"
    build(rows, version, previous=previous)
    result = report()
    result.update(complete=True, publication="complete_batch",
                  retained_unseen="kept_pending_verification")
    save_json(version / "report.json", result)
    save_json(raw / "current.json", {"run_id": state["run_id"],
                                    "data_dir": version.parent.relative_to(root).as_posix()})
    state.update(complete=True, phase="done")

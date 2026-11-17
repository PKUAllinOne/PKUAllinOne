"""Plib本地会话采集：默认单页样本，--full开启分页同步及覆盖对账。"""
import argparse
import json
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urljoin

from dotenv import load_dotenv

from crawler.plib.client import Client, StopCollection
from crawler.plib.parsing import MetadataParser
from pipeline.plib.build import build


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=3)
    parser.add_argument("--full", action="store_true", help="分页同步并对账，完成后发布版本批次")
    parser.add_argument("--new-run", action="store_true", help="保留已采记录，重新开始覆盖扫描")
    parser.add_argument("--max-pages", type=int, default=1000)
    parser.add_argument("--max-requests", type=int, default=10000)
    parser.add_argument("--max-seconds", type=int, default=86400)
    parser.add_argument("--max-rounds", type=int, default=2,
                        help="兼容旧命令，需>=2；实际固定一轮采集加一轮检查，不追加轮次")
    parser.add_argument("--recheck-hours", type=float, default=0,
                        help="跳过最近检查的资料；默认0表示每个新任务刷新全部详情")
    args = parser.parse_args()
    if not 1 <= args.limit <= 10:
        parser.error("小样本 limit 必须为 1–10")
    root = Path(__file__).resolve().parents[2]
    load_dotenv(root / ".env")
    if args.full:
        from crawler.plib.sync import synchronize
        report = synchronize(Client(), os.environ["PLIB_LIST_URL"], root,
                             max_pages=args.max_pages, max_requests=args.max_requests,
                             max_seconds=args.max_seconds, max_rounds=args.max_rounds,
                             recheck_hours=args.recheck_hours, new_run=args.new_run)
        print(json.dumps(report, ensure_ascii=False))
        return
    from crawler.plib.storage import process_lock
    with process_lock(root / "data" / "raw" / "plib" / "collector.lock"):
        _sample(root, args)


def _sample(root, args):
    raw_dir = root / "data" / "raw" / "plib"
    raw_dir.mkdir(parents=True, exist_ok=True)
    snapshot = raw_dir / "metadata.jsonl"
    records = [json.loads(line) for line in snapshot.read_text("utf-8").splitlines()
               if line.strip()] if snapshot.exists() else []
    seen = {row["material_id"] for row in records}
    client = Client()
    listing_url = os.environ["PLIB_LIST_URL"]
    listing = MetadataParser()
    listing.feed(client.get(listing_url))
    if not listing.links:
        raise StopCollection("未找到资料详情入口；需核对登录状态及页面结构")
    count = 0
    for href in listing.links:
        mid = "plib:" + href.rsplit("/", 1)[1]
        if mid in seen:
            continue
        url = urljoin(client.base + "/", href)
        page = MetadataParser()
        page.feed(client.get(url))
        if not page.title.strip():
            raise StopCollection("未识别详情标题，停止，不能将异常页面当资料保存")
        now = datetime.now(UTC).isoformat()
        record = {"material_id": mid, "title": page.title.strip(), "description": page.description,
                      "course_id": (page.course_url.rsplit("/", 1)[1]
                                    if page.course_url and re.fullmatch(r"/course/\d{8}", page.course_url)
                                    else None), "course_name": (page.course_name or "").strip() or None,
                      "source_course_url": urljoin(client.base, page.course_url)
                      if page.course_url else None,
                      "source_url": url, "updated_at": now, "fetched_at": now,
                      "raw_path": snapshot.relative_to(root).as_posix()}
        record["department"] = (page.department or "").strip() or None
        record["type"] = page.fields.get("资料类型", page.fields.get("类型", "")).strip() or None
        record["semester"] = page.fields.get("学期", "").strip() or None
        if record["semester"] in {"未填写", "未标注", "暂无"}:
            record["semester"] = None
        record["description_status"] = "extracted" if page.description.strip() else "missing"
        record["description"] = page.description.strip()
        print(json.dumps({"collected": mid, "has_description": bool(record["description"]),
                          "metadata_labels": list(page.fields)}, ensure_ascii=True), flush=True)
        with snapshot.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(record, ensure_ascii=False) + "\n")
        records.append(record)
        seen.add(mid)
        count += 1
        if count >= args.limit:
            break
    report = build(records, root / "data" / "clean" / "course")
    report.update(scope="single_listing_page_sample", complete=False,
                  descriptions_verified=True, newly_collected=count)
    report["descriptions_present"] = sum(bool(r.get("description")) for r in records)
    (raw_dir / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), "utf-8")
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except (StopCollection, KeyError, OSError, ValueError, RuntimeError, KeyboardInterrupt):
        # 不输出 HTTP 对象/配置异常，避免 Cookie 等凭据进入日志。
        raise SystemExit("采集已暂停：请检查本地配置、浏览器登录或页面结构；不会自动重试。")

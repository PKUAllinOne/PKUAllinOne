"""本地定时同步。首次立即运行，每轮结束后按配置等待。"""
import argparse
import json
import os
import time
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import URLError

from dotenv import load_dotenv
from jsonschema import ValidationError

from crawler.plib.client import Client, StopCollection
from crawler.plib.storage import process_lock
from crawler.plib.sync import synchronize


def run_once(root, recheck_hours, detail_limit):
    raw = root / "data/raw/plib"
    raw.mkdir(parents=True, exist_ok=True)
    entry = {"started_at": datetime.now(UTC).isoformat()}
    try:
        report = synchronize(Client(), os.environ["PLIB_LIST_URL"], root,
                             recheck_hours=recheck_hours, detail_limit=detail_limit)
        entry.update(status="complete" if report["complete"] else "paused",
                     pending=report["pending"], run_id=report["run_id"],
                     added=len(report["added"]), changed=len(report["changed"]),
                     pending_verification=len(report["not_seen_pending_verification"]))
    except (TimeoutError, URLError) as exc:
        timeout = isinstance(exc, TimeoutError) or isinstance(getattr(exc, "reason", None), TimeoutError)
        entry.update(status="timeout" if timeout else "failed", reason=type(exc).__name__)
    except (StopCollection, OSError, KeyError, ValueError, RuntimeError, ValidationError) as exc:
        entry.update(status="failed", reason=type(exc).__name__)
    entry["finished_at"] = datetime.now(UTC).isoformat()
    line = json.dumps(entry, ensure_ascii=False)
    with (raw / "scheduled-runs.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(line + "\n")
    print(line, flush=True)
    return entry["status"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true", help="只执行一轮")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    raw = root / "data/raw/plib"
    raw.mkdir(parents=True, exist_ok=True)
    load_dotenv(root / ".env")
    interval = int(os.environ.get("PLIB_SYNC_INTERVAL_HOURS", "24"))
    recheck = int(os.environ.get("PLIB_RECHECK_HOURS", "168"))
    limit = int(os.environ.get("PLIB_BATCH_DETAILS", "20"))
    pause = int(os.environ.get("PLIB_BATCH_WAIT_MINUTES", "5"))
    retries = int(os.environ.get("PLIB_TIMEOUT_RETRIES", "3"))
    if min(limit, pause) < 1 or retries < 0:
        parser.error("批量和等待分钟数须为正整数，超时重试次数不能为负数")
    if interval < 1 or recheck < 1:
        parser.error("同步间隔与复查周期必须为正整数小时")
    with process_lock(raw / "scheduler.lock"):
        timeouts = 0
        while True:
            status = run_once(root, recheck, limit)
            timeouts = timeouts + 1 if status == "timeout" else 0
            if status == "failed" or timeouts > retries:
                return 1
            if args.once:
                return int(status == "timeout")
            time.sleep(interval * 3600 if status == "complete" else pause * 60)


if __name__ == "__main__":
    raise SystemExit(main())

"""Run bounded academic-data refresh batches locally or from a server cron job."""
import argparse
import json
import math
import os
import re
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
AUTOMATIC_INGEST_UNAVAILABLE = (
    "教务自动入库尚未启用：共享层缺少整批事务入库及 retire_documents 接口；"
    "请保持 JIAOWU_AUTO_INGEST=false，由 RAG/后端完成接口后再接入。"
)


def _flag(env, name, default=False):
    text = env.get(name, str(default)).strip().lower()
    if text not in {"true", "false", "1", "0"}:
        raise ValueError(f"{name} 必须为 true/false 或 1/0")
    return text in {"true", "1"}


def _number(env, name, default, *, integer=False, minimum=0):
    try:
        value = int(env.get(name, default)) if integer else float(env.get(name, default))
    except (TypeError, ValueError):
        raise ValueError(f"{name} 必须为有效{'整数' if integer else '数值'}") from None
    if not math.isfinite(value) or value <= 0 or value < minimum:
        raise ValueError(f"{name} 必须是有限正数，且不小于 {minimum}")
    return value


def _path(env, name, default, root):
    path = Path(env.get(name) or default).expanduser()
    return path.resolve() if path.is_absolute() else (root / path).resolve()


@dataclass(frozen=True)
class Config:
    workspace: Path
    bootstrap_checkpoint: Path
    bootstrap_clean: Path
    enabled: bool = False
    auto_ingest: bool = False
    interval_hours: float = 24
    batch_wait_minutes: float = 5
    delay: float = 1
    max_requests: int = 200
    max_bytes: int = 20_000_000
    max_total_bytes: int = 200_000_000
    list_recheck_hours: float = 24
    article_recheck_hours: float = 168
    attachment_recheck_hours: float = 720
    retry_hours: float = 1

    @classmethod
    def from_env(cls, env=None, root=ROOT):
        env = os.environ if env is None else env
        root = Path(root)
        domain_enabled = _flag(env, "JIAOWU_SYNC_ENABLED")
        global_enabled = _flag(env, "CRAWL_SCHEDULE_ENABLED", default=True)
        values = {
            "workspace": _path(env, "JIAOWU_STATE_DIR",
                               root.parent / "教务资料库/auto-update", root),
            "bootstrap_checkpoint": _path(env, "JIAOWU_BOOTSTRAP_CHECKPOINT",
                root / "data/raw/jiaowu-web/dean.pku.edu.cn/2026-11-18/checkpoint.json", root),
            "bootstrap_clean": _path(env, "JIAOWU_BOOTSTRAP_CLEAN",
                                     root / "data/clean/jiaowu-web", root),
            "enabled": domain_enabled and global_enabled,
            "auto_ingest": _flag(env, "JIAOWU_AUTO_INGEST"),
        }
        for field, key, default, integer, minimum in (
            ("interval_hours", "JIAOWU_SYNC_INTERVAL_HOURS", 24, False, 0),
            ("batch_wait_minutes", "JIAOWU_BATCH_WAIT_MINUTES", 5, False, 0),
            ("delay", "JIAOWU_INTERVAL_SECONDS", 1, False, 1),
            ("max_requests", "JIAOWU_BATCH_REQUESTS", 200, True, 1),
            ("max_bytes", "JIAOWU_MAX_FILE_BYTES", 20_000_000, True, 1),
            ("max_total_bytes", "JIAOWU_MAX_BATCH_BYTES", 200_000_000, True, 1),
            ("list_recheck_hours", "JIAOWU_LIST_RECHECK_HOURS", 24, False, 0),
            ("article_recheck_hours", "JIAOWU_ARTICLE_RECHECK_HOURS", 168, False, 0),
            ("attachment_recheck_hours", "JIAOWU_ATTACHMENT_RECHECK_HOURS", 720, False, 0),
            ("retry_hours", "JIAOWU_RETRY_HOURS", 1, False, 0),
        ):
            values[field] = _number(env, key, default, integer=integer, minimum=minimum)
        return cls(**values)


def _refresh(config):
    from crawler.jiaowu.refresh import run

    return run(config.workspace, bootstrap_checkpoint=config.bootstrap_checkpoint,
               bootstrap_clean=config.bootstrap_clean, delay=config.delay,
               max_requests=config.max_requests, max_bytes=config.max_bytes,
               max_total_bytes=config.max_total_bytes,
               list_recheck_hours=config.list_recheck_hours,
               article_recheck_hours=config.article_recheck_hours,
               attachment_recheck_hours=config.attachment_recheck_hours,
               retry_hours=config.retry_hours)


def scheduler_lock(workspace):
    from crawler.jiaowu.refresh import process_lock

    return process_lock(workspace / "scheduler.lock")


def run_once(config):
    """Refresh at most one bounded batch; log only allowlisted operational fields."""
    if config.auto_ingest:
        raise ValueError(AUTOMATIC_INGEST_UNAVAILABLE)
    if not config.enabled:
        print(json.dumps({"status": "disabled", "note":
                          "JIAOWU_SYNC_ENABLED 未开启，或 CRAWL_SCHEDULE_ENABLED=false"},
                         ensure_ascii=False))
        return "disabled"
    entry = {"started_at": datetime.now(UTC).isoformat()}
    try:
        report = _refresh(config)
        status = report.get("status")
        if status not in {"complete", "paused", "failed", "noop"}:
            raise ValueError("unknown refresh status")
        entry.update(status=status)
        for name in ("run_id", "data_dir", "requests_this_batch", "bytes_this_batch", "pending"):
            value = report.get(name)
            if isinstance(value, (str, int, float)) and not isinstance(value, bool):
                entry[name] = value
        publication = report.get("publication", {})
        if isinstance(publication, dict):
            for name in ("added", "changed", "unchanged", "metadata_changed"):
                value = publication.get(name)
                if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                    entry[name] = value
        if status == "failed":
            failure = report.get("failure", {})
            phase = failure.get("phase", "fetch" if failure.get("url") else "refresh")
            entry["phase"] = phase if phase in {
                "fetch", "clean_validate", "bootstrap", "publish", "refresh"} else "refresh"
            reason = str(failure.get("reason", "RefreshError")).split(":", 1)[0]
            entry["reason"] = ("HTTPError" if re.fullmatch(r"HTTP \d{3}", reason) else reason
                               if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]{0,63}", reason)
                               else "RefreshError")
    except Exception as exc:  # noqa: BLE001 -- record failure, stop loop, keep old published version
        entry.update(status="failed", phase="refresh", reason=type(exc).__name__)
    if entry["status"] == "failed":
        entry["note"] = "未提交新版本；检查工作目录 latest-report.json 的 failure 与 state.json"
    entry["finished_at"] = datetime.now(UTC).isoformat()
    config.workspace.mkdir(parents=True, exist_ok=True)
    line = json.dumps(entry, ensure_ascii=False)
    with (config.workspace / "scheduled-runs.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(line + "\n")
    print(line, flush=True)
    return entry["status"]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, help="配置文件，默认读取仓库根目录 .env")
    parser.add_argument("--once", action="store_true", help="只运行一批，供 cron 调用")
    args = parser.parse_args(argv)
    if args.env_file and not args.env_file.is_file():
        parser.error("指定的配置文件不存在")
    load_dotenv(args.env_file or ROOT / ".env", override=False)
    try:
        config = Config.from_env()
        if config.auto_ingest:
            raise ValueError(AUTOMATIC_INGEST_UNAVAILABLE)
    except ValueError as exc:
        parser.error(str(exc))
    if not config.enabled:
        run_once(config)
        return 0
    try:
        with scheduler_lock(config.workspace):
            while True:
                status = run_once(config)
                if status == "failed":
                    return 1
                if args.once:
                    return 0
                wait = (config.batch_wait_minutes * 60 if status == "paused"
                        else config.interval_hours * 3600)
                time.sleep(wait)
    except (OSError, RuntimeError) as exc:
        print(json.dumps({"status": "failed", "reason": type(exc).__name__}), flush=True)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())

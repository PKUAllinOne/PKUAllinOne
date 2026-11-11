"""crawler/course_index —— 课程索引层。

职责：把「课程号」与「外部资源入口」关联起来，产物符合
contracts/course_index.schema.json。

数据边界（硬约束）：
    - 只存指向信息，不下载、不保存任何外站正文、资料文件、评论内容；
    - 只发 HEAD 探测链接可达性，不取页面内容；
    - 不登录、不处理验证码、不绕任何访问控制。

用法：
    uv run python -m crawler.course_index                 # 全量：读 CSV → 探测 → 产出
    uv run python -m crawler.course_index --no-probe      # 不联网，只生成索引
    uv run python -m crawler.course_index --out x.jsonl   # 指定输出
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

BASE = Path(__file__).resolve().parent
ROOT = BASE.parents[1]
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)
# 契约①的礼貌规矩：请求间隔 >= 2 秒
DELAY = 2.0
TZ = timezone(timedelta(hours=8))


def load_providers(path: Path) -> list[dict]:
    providers = json.loads(path.read_text(encoding="utf-8"))
    return [p for p in providers if p.get("enabled", True)]


def load_courses(path: Path) -> list[dict]:
    """读取课程表。字段：course_id / name / department / credits / source_url。"""
    with open(path, encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))

    seen: set[str] = set()
    courses: list[dict] = []
    for row in rows:
        course_id = (row.get("course_id") or "").strip()
        if not course_id or course_id in seen:
            continue
        seen.add(course_id)
        credits = (row.get("credits") or "").strip()
        courses.append(
            {
                "course_id": course_id,
                "name": (row.get("name") or "").strip() or None,
                "department": (row.get("department") or "").strip() or None,
                "credits": float(credits) if credits else None,
                "source_url": (row.get("source_url") or "").strip() or None,
            }
        )
    return courses


def head(url: str) -> tuple[int | None, str]:
    """只发 HEAD，不取正文。返回 (状态码, 最终 URL)。"""
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status, resp.geturl()
    except urllib.error.HTTPError as exc:
        return exc.code, url
    except (urllib.error.URLError, TimeoutError, OSError):  # 网络异常，标记未知
        return None, url


def build_links(course_id: str, providers: list[dict], probe: bool) -> list[dict]:
    links = []
    for provider in providers:
        url = provider["url"].format(course_id=course_id)
        status, final_url = head(url) if probe else (None, url)
        links.append(
            {
                "provider": provider["key"],
                "label": provider["label"],
                "url": url,
                "requires_login": ("/login" in final_url) if probe else None,
                "status": status,
                "final_url": final_url if probe else None,
                "checked_at": datetime.now(TZ).date().isoformat(),
            }
        )
        if probe:
            time.sleep(DELAY + random.uniform(0, 0.4))
    return links


def build_record(course: dict, providers: list[dict], probe: bool) -> dict:
    links = build_links(course["course_id"], providers, probe)
    return {
        "course_id": course["course_id"],
        "name": course["name"],
        "department": course["department"],
        "teachers": [],
        "credits": course["credits"],
        "semesters": [],
        "links": links,
        "source_url": course["source_url"] or links[0]["url"],
        "updated_at": datetime.now(TZ).isoformat(timespec="seconds"),
        "extra": {"generated_by": "crawler/course_index"},
    }


def main() -> None:
    parser = argparse.ArgumentParser(prog="crawler.course_index")
    parser.add_argument("--courses", default=str(BASE / "courses.csv"))
    parser.add_argument("--providers", default=str(BASE / "providers.json"))
    parser.add_argument("--out", default=None)
    parser.add_argument("--no-probe", action="store_true", help="不联网，只生成索引")
    args = parser.parse_args()

    providers = load_providers(Path(args.providers))
    courses = load_courses(Path(args.courses))
    probe = not args.no_probe

    out_path = (
        Path(args.out)
        if args.out
        else ROOT
        / "data"
        / "raw"
        / "course_index"
        / datetime.now(TZ).date().isoformat()
        / "course_index.jsonl"
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)

    records = []
    for course in courses:
        record = build_record(course, providers, probe)
        records.append(record)
        state = "未探测"
        if probe:
            link = record["links"][0]
            state = "需登录" if link["requires_login"] else f"HTTP {link['status']}"
        print(f"  [{state}] {record['course_id']}")

    with open(out_path, "w", encoding="utf-8") as f:
        for record in records:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")

    named = sum(1 for r in records if r["name"])
    manifest = {
        "domain": "course_index",
        "generated_at": datetime.now(TZ).isoformat(timespec="seconds"),
        "courses": len(records),
        "named": named,
        "links": sum(len(r["links"]) for r in records),
        "requires_login": sum(1 for r in records for link in r["links"] if link["requires_login"]),
        "providers": [p["key"] for p in providers],
    }
    out_path.with_name("manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    print(f"已写入 {out_path}")
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

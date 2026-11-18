"""教务部课程查询采集：按学期抓取公开课程/教学班列表，产出契约 course 的开课记录。

    uv run python -m crawler.jiaowu.courses                 # 采集页面标注的当前学期
    uv run python -m crawler.jiaowu.courses --term 26-27-1
    uv run python -m crawler.jiaowu.courses --no-fetch      # 只用已下载的原始页重建开课表

只访问 dean.pku.edu.cn 的公开课程查询接口，不登录、不下载附件；请求间隔默认 2 秒。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

BASE = "https://dean.pku.edu.cn/service/web"
LIST_PAGE = f"{BASE}/courseSearch.php"
SEARCH_URL = f"{BASE}/courseSearch_do.php"
DETAIL_URL = f"{BASE}/courseDetail.php?flag=1&zxjhbh="
UA = "PKUAllinOne-Academic-Collector/0.3"
PAGE_SIZE = 10
TERM_NAMES = {"1": "一", "2": "二", "3": "三"}
DAYS = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "日": 7, "天": 7}
ROOT = Path(__file__).resolve().parents[2]
RAW_ROOT = ROOT / "data/raw/jiaowu-course/dean.pku.edu.cn"
CLEAN_FILE = ROOT / "data/clean/course/course_offerings.jsonl"


def stamp() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds")


def _request(url: str, data: bytes | None = None, timeout: int = 30) -> bytes:
    request = Request(url, data=data, headers={
        "User-Agent": UA, "Referer": LIST_PAGE, "X-Requested-With": "XMLHttpRequest"})
    with urlopen(request, timeout=timeout) as response:
        raw = response.read(4_000_001)
    if len(raw) > 4_000_000:
        raise ValueError("响应超过 4 MB 上限")
    return raw


def terms() -> tuple[list[str], str | None]:
    """课程查询页标注的学期列表，以及默认选中（ctActive）的学期。"""
    html = _request(LIST_PAGE).decode("utf-8", "replace")
    active = re.search(r'class="[^"]*\bctActive\b[^"]*"[^>]*data="([^"]+)"', html)
    found = re.findall(r'class="[^"]*\byearandseme\b[^"]*"[^>]*data="([^"]+)"', html)
    return found, active.group(1) if active else (found[0] if found else None)


def fetch_page(term: str, startrow: int) -> dict:
    payload = urlencode({"coursename": "", "teachername": "", "yearandseme": term,
                         "coursetype": "", "yuanxi": "", "startrow": startrow}).encode()
    raw = _request(SEARCH_URL, data=payload)
    try:
        data = json.loads(raw.decode("utf-8"))
    except ValueError as exc:
        raise ValueError("响应不是 JSON（可能被拦截），已停止") from exc
    if data.get("status") != "ok":
        raise ValueError(f"接口返回异常状态：{data.get('status')}")
    return data


def _count(data: dict) -> int:
    """接口的 count 有时是字符串，统一转成整数。"""
    try:
        return int(str(data.get("count", 0)).strip())
    except ValueError:
        return 0


def collect(term: str, output: Path, *, delay: float = 2.0, max_pages: int | None = None,
            fetch=fetch_page) -> dict:
    """按 startrow 翻页保存原始 JSON；checkpoint 记录已完成的页，可中断续跑。"""
    if delay < 1:
        raise ValueError("请求间隔至少 1 秒")
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    checkpoint_path = output / "checkpoint.json"
    state = json.loads(checkpoint_path.read_text("utf-8")) if checkpoint_path.exists() else {}
    if state.get("term") != term:
        state = {"term": term, "started_at": stamp(), "pages": {}, "count": None}
    pages = state["pages"]
    log_path = output / "crawl_log.jsonl"
    requests = 0

    def save_checkpoint():
        state["updated_at"] = stamp()
        tmp = checkpoint_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), "utf-8")
        tmp.replace(checkpoint_path)

    def fetch_and_save(startrow: int) -> int:
        nonlocal requests
        data = fetch(term, startrow)
        body = json.dumps(data, ensure_ascii=False, sort_keys=True).encode("utf-8")
        name = f"page_{startrow:06d}.json"
        path = output / name
        path.write_bytes(body)
        pages[str(startrow)] = name
        count = _count(data)
        state["count"] = count
        with log_path.open("a", encoding="utf-8") as log:
            log.write(json.dumps({
                "url": f"{SEARCH_URL}?yearandseme={term}&startrow={startrow}",
                "fetched_at": stamp(), "status": "success", "saved_path": path.as_posix(),
                "content_hash": "sha256:" + hashlib.sha256(body).hexdigest(),
                "note": f"term={term} startrow={startrow} items={len(data.get('courselist', []))}",
            }, ensure_ascii=False) + "\n")
        requests += 1
        return count

    if "0" not in pages or not (output / pages["0"]).is_file():
        count = fetch_and_save(0)
        save_checkpoint()
    else:
        count = int(state.get("count") or 0)
    startrow = 0
    while startrow < count and (max_pages is None or requests < max_pages):
        startrow += PAGE_SIZE
        if startrow >= count:
            break
        if str(startrow) in pages and (output / pages[str(startrow)]).is_file():
            continue
        if requests:
            time.sleep(delay)
        failures = 0
        while True:
            try:
                count = fetch_and_save(startrow) or count
                break
            except (OSError, ValueError) as exc:
                failures += 1
                if failures >= 3:
                    raise SystemExit(f"startrow={startrow} 连续失败 3 次：{exc}") from exc
                time.sleep(min(30, delay * (2 ** failures)))
        save_checkpoint()
        if requests % 20 == 0:
            print(json.dumps({"term": term, "startrow": startrow, "count": count,
                              "pages": len(pages)}, ensure_ascii=False), flush=True)
    state["finished_at"] = stamp()
    save_checkpoint()
    return {"term": term, "count": state.get("count"), "pages": len(pages),
            "requests": requests, "output": output.as_posix()}


def _text(fragment: str) -> str:
    return re.sub(r"<[^>]+>", "\n", fragment or "")


def parse_teachers(fragment: str) -> list[str]:
    names = re.split(r"[\s、,，/]+", _text(fragment))
    return list(dict.fromkeys(name for name in (n.strip() for n in names) if name))


def semester_label(term: str) -> str:
    match = re.fullmatch(r"(\d{2})-(\d{2})-([123])", term.strip())
    if not match:
        raise ValueError(f"学期格式应为 26-27-1，收到 {term}")
    start, end, part = match.groups()
    return f"20{start}-20{end}学年第{TERM_NAMES[part]}学期"


def parse_schedule(fragment: str, weeks: str | None = None,
                   location: str | None = None) -> list[dict]:
    """把 “<p>星期三(第7节-第8节)</p><p>星期五(第5节-第6节)(单)</p>” 拆成结构化节次。"""
    blocks = re.findall(r"<p[^>]*>(.*?)</p>", fragment or "", re.DOTALL) or [fragment or ""]
    result = []
    for block in blocks:
        text = re.sub(r"<[^>]+>", " ", block)
        for match in re.finditer(
                r"星期([一二三四五六日天])\s*[（(]\s*第\s*(\d+)\s*节\s*-\s*第\s*(\d+)\s*节\s*[)）]"
                r"\s*(?:[（(](单|双)[)）])?", text):
            day, start, end, parity = match.groups()
            result.append({"day_of_week": DAYS[day], "start_section": int(start),
                           "end_section": int(end),
                           "weeks": f"{weeks}({parity})" if weeks and parity else weeks,
                           "location": location})
    return result


def _location(remark: str) -> str | None:
    match = re.search(r"(?:上课)?教室[：:]\s*([^，,；;]+)", remark or "")
    return match.group(1).strip() if match else None


def aggregate(rows: list[dict], term: str, updated_at: str | None = None) -> list[dict]:
    """教学班行按课程号合并成一条 offering（契约限制 course_id+semester 唯一）。"""
    updated_at = updated_at or stamp()
    semester = semester_label(term)
    grouped: dict[str, list[dict]] = {}
    for row in rows:
        grouped.setdefault(row["kch"], []).append(row)
    offerings = []
    for course_id, sections in grouped.items():
        head = sections[0]
        teachers, schedule, detail_sections = [], [], []
        for row in sections:
            location = _location(row.get("bz", ""))
            blocks = parse_schedule(row.get("sksj", ""), row.get("qzz"), location)
            for name in parse_teachers(row.get("teacher", "")):
                if name not in teachers:
                    teachers.append(name)
            for block in blocks:
                if block not in schedule:
                    schedule.append(block)
            detail_sections.append({
                "teaching_class_id": row["zxjhbh"], "class_no": row.get("jxbh"),
                "teachers": parse_teachers(row.get("teacher", "")),
                "schedule": blocks, "location": location, "remark": row.get("bz") or None,
            })
        detail_url = DETAIL_URL + head["zxjhbh"]
        offerings.append({
            "course_id": course_id,
            "semester": semester,
            "name": head["kcmc"].strip(),
            "department": (head.get("kkxsmc") or "").strip() or None,
            "teachers": teachers,
            "credits": _number(head.get("xf")),
            "course_type": (head.get("kctxm") or "").strip() or None,
            "prerequisites": None,
            "schedule": schedule,
            "description_url": detail_url,
            "source_url": detail_url,
            "updated_at": updated_at,
            "source_type": "official",
            "access_required": False,
            "extra": {"provider": "dean-course-search", "term": term,
                      "knowledge_access": "public", "sections": detail_sections},
        })
    return sorted(offerings, key=lambda row: row["course_id"])


def _number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return int(number) if number.is_integer() else number


def load_rows(output: Path) -> list[dict]:
    output = Path(output)
    state = json.loads((output / "checkpoint.json").read_text("utf-8"))
    rows, seen = [], set()
    for startrow in sorted(state["pages"], key=int):
        page = json.loads((output / state["pages"][startrow]).read_text("utf-8"))
        for row in page.get("courselist", []):
            if row["zxjhbh"] not in seen:
                seen.add(row["zxjhbh"])
                rows.append(row)
    return rows


def write_offerings(offerings: list[dict], path: Path) -> dict:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in offerings), "utf-8")
    return {"offerings": len(offerings), "clean": path.as_posix()}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--term", help="学年学期，如 26-27-1；默认取页面当前选中项")
    parser.add_argument("--output", type=Path,
                        default=RAW_ROOT / datetime.now(timezone(timedelta(hours=8))).date().isoformat(),
                        help="原始页目录")
    parser.add_argument("--clean", type=Path, default=CLEAN_FILE, help="开课记录输出文件")
    parser.add_argument("--delay", type=float, default=2.0, help="请求间隔秒数，至少 1")
    parser.add_argument("--max-pages", type=int, default=None, help="本次最多请求页数")
    parser.add_argument("--no-fetch", action="store_true", help="跳过联网，只用已有原始页")
    args = parser.parse_args(argv)

    term = args.term
    if not term and not args.no_fetch:
        _, term = terms()
    if not term:
        term = json.loads((args.output / "checkpoint.json").read_text("utf-8"))["term"]
    if args.no_fetch:
        rows = load_rows(args.output)
        summary = {"term": term, "rows": len(rows), "dry_run": True}
    else:
        summary = collect(term, args.output, delay=args.delay, max_pages=args.max_pages)
        rows = load_rows(args.output)
    offerings = aggregate(rows, term)
    summary.update(write_offerings(offerings, args.clean))
    print(json.dumps(summary, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

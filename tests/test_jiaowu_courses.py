"""教务部课程采集的离线测试：解析、聚合与断点续跑，全部不联网。"""
import json
from datetime import UTC, datetime

import pytest
from jsonschema import Draft202012Validator, FormatChecker

from core.config import CONTRACTS_DIR
from crawler.jiaowu import courses

VALIDATOR = Draft202012Validator(
    json.loads((CONTRACTS_DIR / "course.schema.json").read_text(encoding="utf-8")),
    format_checker=FormatChecker(),
)
NOW = datetime.now(UTC).isoformat(timespec="seconds")


def row(section="1", course="00130201", name="高等数学 (B) (一)", schedule="<p>星期二(第1节-第2节)</p>",
        teacher="<p>唐林</p>", remark="研本合上，上课教室：理教106"):
    return {"xh": 1, "kch": course, "kcmc": name, "kctxm": "专业必修", "kkxsmc": "数学科学学院",
            "jxbh": section, "xf": "5", "zxjhbh": f"BZ2627{course}_{section}", "qzz": "1-16",
            "sksj": schedule, "teacher": teacher, "bz": remark}


def test_schedule_parses_parity_and_location():
    schedule = courses.parse_schedule(
        "<p>星期三(第7节-第8节)</p><p>星期五(第5节-第6节)(单)</p>", "1-16", "三教206")
    assert schedule == [
        {"day_of_week": 3, "start_section": 7, "end_section": 8, "weeks": "1-16", "location": "三教206"},
        {"day_of_week": 5, "start_section": 5, "end_section": 6, "weeks": "1-16(单)", "location": "三教206"},
    ]


def test_teachers_are_deduplicated():
    assert courses.parse_teachers("<p>唐林</p>") == ["唐林"]
    assert courses.parse_teachers("<p>张三</p><p>李四、张三</p>") == ["张三", "李四"]


def test_semester_label():
    assert courses.semester_label("26-27-1") == "2026-2027学年第一学期"
    assert courses.semester_label("25-26-3") == "2025-2026学年第三学期"
    with pytest.raises(ValueError):
        courses.semester_label("2026-autumn")


def test_aggregate_merges_sections_and_passes_schema():
    rows = [row("1"), row("2", teacher="<p>吴金彪</p>", remark="上课教室：二教101")]
    offerings = courses.aggregate(rows, "26-27-1", updated_at=NOW)
    assert len(offerings) == 1
    offering = offerings[0]
    assert offering["semester"] == "2026-2027学年第一学期"
    assert offering["teachers"] == ["唐林", "吴金彪"]
    assert len(offering["extra"]["sections"]) == 2
    assert [item["location"] for item in offering["schedule"]] == ["理教106", "二教101"]
    VALIDATOR.validate(offering)


def test_collect_pages_and_resumes(tmp_path):
    pages = {0: 10, 10: 10, 20: 5}

    def fake_fetch(term, startrow):
        size = pages[startrow]
        items = [dict(row(section=str(startrow + i + 1))) for i in range(size)]
        return {"status": "ok", "count": 25, "courselist": items}

    summary = courses.collect("26-27-1", tmp_path, delay=1, fetch=fake_fetch)
    assert summary["pages"] == 3 and summary["count"] == 25
    assert len(courses.load_rows(tmp_path)) == 25
    assert (tmp_path / "crawl_log.jsonl").read_text("utf-8").count("success") == 3

    def boom(term, startrow):
        raise AssertionError("续跑不应重新请求已完成的页")

    assert courses.collect("26-27-1", tmp_path, delay=1, fetch=boom)["requests"] == 0

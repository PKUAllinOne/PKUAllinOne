"""工具面（契约③）：注册描述、精确查询与参数错误语义。

`query_table` 读仓库内的课程域产物（AGENTS.md 红线 #4 保证 clone 下来就有），
`search` 一律打桩——测试不连数据库、不调真 API。
"""

import pytest

from server.agent.tools import (
    MAX_TABLE_ROWS,
    TOOL_NAMES,
    TOOL_SPECS,
    _query_table,
    load_catalog,
    run_tool,
)
from server.retrieval.types import RetrievalError

URL_A = "https://dean.pku.edu.cn/web/notice_details.php?id=751"
COURSE_WITH_MATERIALS = "00132321"  # 高等代数（I），Plib 收录 20 条


def spec(name):
    return next(tool["function"] for tool in TOOL_SPECS if tool["function"]["name"] == name)


# ---------- 注册与描述 ----------


def test_only_the_two_registered_tools_exist():
    """本期就两个工具：树洞的 search_experience 不许留空壳误导模型（契约③ §3）。"""
    assert TOOL_NAMES == {"search", "query_table"}
    assert {tool["function"]["name"] for tool in TOOL_SPECS} == TOOL_NAMES


def test_tool_descriptions_carry_the_routing_rules():
    """模型只看描述选工具，判据必须写在描述里而不是藏在 prompt 里。"""
    search, table = spec("search"), spec("query_table")

    assert "办理条件与流程" in search["description"] and "这门课讲什么内容" in search["description"]
    assert "不要用它回答学分" in search["description"]
    assert "往年卷" in table["description"] and "不是官方依据" in table["description"]
    assert set(table["parameters"]["properties"]) == {"kind", "conditions", "sort", "limit"}


def test_unregistered_tool_is_reported_not_raised():
    outcome = run_tool("search_experience", {})

    assert outcome.ok is False and "没有注册这个工具" in outcome.summary


# ---------- search 工具 ----------


def test_search_tool_groups_hits_into_materials(monkeypatch):
    def fake_search(query, top_k=3, filters=None):
        assert query == "补退选怎么操作" and filters is None
        return [{"text": "第一阶段候补抽签", "chunk_id": "a1", "doc_id": "d1", "heading": "",
                 "title": "选课通知", "source_url": URL_A, "section_path": "教务部", "score": 0.6,
                 "domain": "jiaowu-web", "department": "教务部", "category": "课程",
                 "source_type": "official", "published_at": None, "fetched_at": None,
                 "access_required": False}]

    monkeypatch.setattr("server.agent.tools.search", fake_search)
    outcome = run_tool("search", {"query": "补退选怎么操作"})

    assert (outcome.ok, outcome.count) == (True, 1)
    assert outcome.materials[0]["citation_id"] == "1"
    assert "选课通知" in outcome.as_observation()


def test_search_tool_passes_domain_filter(monkeypatch):
    seen = {}

    def fake_search(query, top_k=3, filters=None):
        seen.update(filters or {})
        return []

    monkeypatch.setattr("server.agent.tools.search", fake_search)
    outcome = run_tool("search", {"query": "这门课讲什么", "domain": "course"})

    assert seen == {"domain": "course"}
    assert outcome.ok and outcome.count == 0
    assert "query_table" in outcome.as_observation()  # 空结果要告诉模型下一步怎么办


def test_system_failure_propagates_instead_of_looking_like_no_material(monkeypatch):
    def broken(query, top_k=3, filters=None):
        raise RetrievalError("unavailable", "检索数据库暂不可用", True)

    monkeypatch.setattr("server.agent.tools.search", broken)
    with pytest.raises(RetrievalError):
        run_tool("search", {"query": "补退选"})


def test_bad_arguments_become_tool_error_for_the_model_to_fix(monkeypatch):
    """参数类问题不能升级成整条请求失败：模型看到 ok=false 会自己改道（契约④ §2）。"""
    def unused(query, top_k=3, filters=None):
        raise AssertionError("空 query 不该打到检索层")

    monkeypatch.setattr("server.agent.tools.search", unused)
    assert run_tool("search", {"query": "  "}).ok is False
    assert run_tool("query_table", {"kind": "phone"}).ok is False
    assert run_tool("query_table", {"kind": "course", "conditions": {"teacher": "张三"}}).ok is False


def test_filters_at_the_wrong_level_are_rejected_not_ignored():
    """真实事故：course_id 挂在顶层被静默忽略，条件为空的查询退化成全表，
    模型据此回答"查不到高等代数（I）的往年卷"——而实际有 12 条。"""
    outcome = run_tool("query_table", {"kind": "material", "course_id": COURSE_WITH_MATERIALS,
                                       "type": "试卷"})

    assert outcome.ok is False
    assert "conditions" in outcome.summary and "course_id" in outcome.summary
    assert run_tool("search", {"query": "补退选", "top_k": 5}).ok is False


# ---------- query_table：课程与资料目录 ----------


def test_material_catalog_queries_the_delivered_plib_data():
    result = _query_table("material", {"course_id": COURSE_WITH_MATERIALS}, limit=5)

    assert result["kind"] == "material" and result["total"] > 0
    row = result["rows"][0]
    assert row["course_id"] == COURSE_WITH_MATERIALS and row["source_url"].startswith("https://e.pkuhub.cn/")
    assert len(result["rows"]) <= 5


def test_catalog_never_returns_material_body():
    """只返回元数据与原站链接，正文由用户自己登录原站下载（契约③ §2）。"""
    columns = _query_table("material", {"name": "理论力学"})["columns"]

    assert set(columns) == {"course_id", "course_name", "title", "type", "semester",
                            "downloads", "source_url"}
    assert "content" not in columns and "text" not in columns


def test_material_filter_by_type():
    result = _query_table("material", {"course_id": COURSE_WITH_MATERIALS, "type": "试卷"})

    assert result["rows"] and all("试卷" in row["type"] for row in result["rows"])
def test_semester_writing_variants_are_matched():
    """Plib 里学期写法不统一：「2025秋」要能对上「2025-2026学年第一学期」。"""
    broad = _query_table("material", {"course_id": COURSE_WITH_MATERIALS, "semester": "2025秋"})
    exact = _query_table("material", {"course_id": COURSE_WITH_MATERIALS,
                                      "semester": "2025-2026学年第一学期"})
    assert exact["total"] > 0 and broad["total"] >= exact["total"]
    assert _query_table("material", {"course_id": COURSE_WITH_MATERIALS,
                                     "semester": "2099-2100学年第一学期"})["total"] == 0


def test_downloads_sort_is_numeric_not_lexicographic():
    result = _query_table("material", {"course_id": COURSE_WITH_MATERIALS}, limit=3,
                          sort="downloads")

    downloads = [row["downloads"] for row in result["rows"]]
    assert downloads == sorted(downloads, reverse=True)


def test_unknown_kind_and_unknown_condition_are_parameter_errors():
    with pytest.raises(RetrievalError) as kind_error:
        _query_table("contact", {})
    assert kind_error.value.code == "unknown_kind"

    with pytest.raises(RetrievalError) as condition_error:
        _query_table("material", {"day_of_week": 3})
    assert condition_error.value.code == "invalid_filter"  # 精确查询不降级成语义检索


def test_query_table_result_becomes_one_citable_source():
    outcome = run_tool("query_table", {"kind": "material",
                                      "conditions": {"course_id": COURSE_WITH_MATERIALS}})
    source = outcome.materials[0]

    assert outcome.ok and outcome.count <= MAX_TABLE_ROWS
    assert (source["source_type"], source["access_required"]) == ("community", True)
    assert source["url"] == f"https://e.pkuhub.cn/course/{COURSE_WITH_MATERIALS}"
    assert source["chunk_id"] is None  # 目录条目不是 chunk，靠 doc_id + 条件追溯
    assert "需登录" in source["text"] and "自行鉴别" in source["text"]
    assert "e.pkuhub.cn/material/" in source["text"]  # 每条资料带原站链接


def test_course_query_lists_indexed_courses_only():
    result = _query_table("course", {"name": "理论力学"})

    assert result["rows"] and all(row["name"] for row in result["rows"])
    assert result["rows"][0]["material_count"] > 0  # 按收录资料数排序，热门的排前面
    assert "semester" not in result["columns"]  # 开课学期等字段等开课数据接入


def test_courses_without_an_8_digit_id_are_still_queryable():
    """Plib 有 67 组没有课程号（讲座合集、全校课表之类），按名称也要查得到、链得回。"""
    row = _query_table("course", {"name": "讲座与宣讲"})["rows"][0]

    assert row["course_id"] == "" and row["material_count"] > 0
    assert row["source_url"] == "https://e.pkuhub.cn/course/1969"
    assert row["department"]  # 院系从组内资料补齐，不是只有有课程号的课才有院系

    materials = _query_table("material", {"name": "讲座与宣讲"})
    assert materials["total"] == row["material_count"]
    assert materials["course_url"] == row["source_url"]


def test_full_course_name_does_not_pull_in_other_numbers():
    """归一化后「高等代数（I）」是「高等代数 (II )」的子串：报完整课名就只要那门课。"""
    result = _query_table("material", {"name": "高等代数（I）", "type": "试卷"})

    assert result["matched"] == "exact" and result["total"] > 0
    assert {row["course_name"] for row in result["rows"]} == {"高等代数（I）"}

    fuzzy = _query_table("material", {"name": "代数"})
    assert fuzzy["matched"] == "fuzzy"  # 没有同名课程时才退回包含匹配
    assert len({row["course_name"] for row in fuzzy["rows"]}) > 1


def test_source_label_follows_the_matched_course_not_the_first_row():
    """真实事故：按 updated 排序后第一行是 II 实验班，引用被挂到了另一门课上。"""
    outcome = run_tool("query_table", {"kind": "material",
                                       "conditions": {"name": "高等代数（I）", "type": "试卷"}})

    assert outcome.materials[0]["url"] == f"https://e.pkuhub.cn/course/{COURSE_WITH_MATERIALS}"
    assert outcome.materials[0]["title"].startswith("《高等代数（I）》")
    assert outcome.materials[0]["doc_id"] == f"plib-catalog-{COURSE_WITH_MATERIALS}"
    assert "门课" not in outcome.materials[0]["title"]  # 精确命中不写成「等 N 门课」


def test_fuzzy_catalog_says_it_spanned_several_courses():
    outcome = run_tool("query_table", {"kind": "material", "conditions": {"name": "代数"}})

    assert "跨" in outcome.summary and "course_name" in outcome.summary
    assert "门课" in outcome.materials[0]["title"]  # 标题承认这不是单门课的目录


def test_catalog_loads_once_and_groups_every_material():
    first = load_catalog()

    assert first is load_catalog()
    assert len(first.groups) == 551  # 课程分组全部进索引，包括没有课程号的那些
    assert len(first.materials) == 1929
    # 每份资料都归到一个分组下，否则目录查询会漏条目
    assert len(first.group_of_material) == len(first.materials)

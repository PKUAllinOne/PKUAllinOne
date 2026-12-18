"""契约②守门测试：清洗/切片产出必须通过 contracts/ 的 schema 校验。

契约是唯一裁判，这个文件就是裁判的哨——
schema 被改坏、产物字段丢失的 PR，在这里被拦下（规范见 AGENTS.md「测试」）。
不连数据库、不调 API，随便一台机器 `uv run pytest` 就能跑。
"""

import json
from datetime import UTC, datetime

import pytest
from jsonschema import Draft202012Validator, ValidationError

from core.config import CONTRACTS_DIR, ROOT
from pipeline.clean import CHUNK_VALIDATOR, DOC_VALIDATOR, chunk_markdown, clean_html

NOW = datetime.now(UTC).isoformat(timespec="seconds")
COURSE_VALIDATOR = Draft202012Validator(
    json.loads((CONTRACTS_DIR / "course.schema.json").read_text(encoding="utf-8")),
    format_checker=Draft202012Validator.FORMAT_CHECKER,
)
MATERIAL_VALIDATOR = Draft202012Validator(
    json.loads((CONTRACTS_DIR / "material.schema.json").read_text(encoding="utf-8")),
    format_checker=Draft202012Validator.FORMAT_CHECKER,
)

SAMPLE_DOCUMENT = {
    "doc_id": "test-001",
    "domain": "test",
    "source_url": "https://dean.pku.edu.cn/web/notice_details.php?id=999",
    "department": "教务部",
    "category": "办事流程",
    "title": "测试通知",
    "content": "# 测试通知\n\n正文内容",
    "raw_path": "data/raw/test/notice.html",
    "fetched_at": NOW,
    "cleaned_at": NOW,
    "extra": {},
}

SAMPLE_CHUNK = {
    "chunk_id": "test-001-c001",
    "doc_id": "test-001",
    "text": "正文内容",
    "heading": "测试通知",
    "section_path": "教务部 > 测试通知",
    "order_in_doc": 1,
    "extra": {},
}


def test_sample_document_passes_schema() -> None:
    DOC_VALIDATOR.validate(SAMPLE_DOCUMENT)


def test_sample_chunk_passes_schema() -> None:
    CHUNK_VALIDATOR.validate(SAMPLE_CHUNK)


def test_chunk_missing_required_field_is_rejected() -> None:
    broken = {k: v for k, v in SAMPLE_CHUNK.items() if k != "doc_id"}
    with pytest.raises(ValidationError):
        CHUNK_VALIDATOR.validate(broken)


def test_clean_and_chunk_pipeline_produces_valid_chunks() -> None:
    """跑一小段真实链路：clean_html → chunk_markdown → 逐块过 schema。

    标题与正文之间的换行由调用方拼接（同 pipeline.clean.main 的做法），
    clean_html 只负责段落后补空行。
    """
    raw = (
        '<div class="newsinfo_box">'
        "<p>补退选时间为每学期开学前两周。</p>"
        "<p>逾期退课需联系所在院系教务老师。</p></div>"
    )
    body = clean_html(raw)
    assert "补退选时间为每学期开学前两周" in body
    assert "<" not in body
    content = f"# 选课通知\n\n{body}"  # 标题由调用方拼接（同 main 的做法）

    chunks = chunk_markdown(content, department="教务部", doc_title="选课通知")
    assert chunks, "切块结果不应为空"

    for i, c in enumerate(chunks, start=1):
        CHUNK_VALIDATOR.validate(
            {
                "chunk_id": f"test-002-c{i:03d}",
                "doc_id": "test-002",
                **{k: c[k] for k in ("text", "heading", "section_path", "order_in_doc")},
                "extra": {},
            }
        )


def test_document_source_metadata_passes_schema() -> None:
    document = {
        **SAMPLE_DOCUMENT,
        "source_type": "official",
        "published_at": NOW,
        "content_hash": "sha256:test",
    }
    DOC_VALIDATOR.validate(document)

    with pytest.raises(ValidationError):
        DOC_VALIDATOR.validate({**document, "source_type": "unknown"})


def test_course_record_schema() -> None:
    course = {
        "course_id": "04830001",
        "semester": "2026-autumn",
        "name": "计算概论",
        "department": "信息科学技术学院",
        "teachers": ["测试教师"],
        "credits": 3,
        "course_type": "必修",
        "prerequisites": None,
        "schedule": [
            {
                "day_of_week": 2,
                "start_section": 3,
                "end_section": 4,
                "weeks": "1-16",
                "location": "理教 101",
            }
        ],
        "description_url": "https://portal.pku.edu.cn/",
        "source_url": "https://portal.pku.edu.cn/",
        "updated_at": NOW,
        "extra": {},
    }
    COURSE_VALIDATOR.validate(course)

    missing_semester = {k: v for k, v in course.items() if k != "semester"}
    with pytest.raises(ValidationError):
        COURSE_VALIDATOR.validate(missing_semester)


def test_material_record_schema() -> None:
    """Plib 资料索引条目：只含元数据与原站链接，不含资料正文（契约① §4 红线）。"""
    material = {
        "material_id": "1070",
        "title": "2025、2026 秋 高等数学 B 上期中试题",
        "course_id": "00130201",
        "course_name": "高等数学 (B) (一)",
        "department": "数学科学学院",
        "type": "试卷",
        "semester": "2025-2026学年第一学期",
        "uploader": "某同学",
        "downloads": 58,
        "source_url": "https://e.pkuhub.cn/material/1070",
        "source_type": "community",
        "access_required": True,
        "published_at": None,
        "updated_at": NOW,
        "extra": {"site": "plib"},
    }
    MATERIAL_VALIDATOR.validate(material)

    missing_title = {k: v for k, v in material.items() if k != "title"}
    with pytest.raises(ValidationError):
        MATERIAL_VALIDATOR.validate(missing_title)

    # 正文字段不在 schema 里——传进来会被 additionalProperties 拦下
    with pytest.raises(ValidationError):
        MATERIAL_VALIDATOR.validate({**material, "content": "试卷正文……"})

    # source_type 取值与 document.schema.json 保持一致
    with pytest.raises(ValidationError):
        MATERIAL_VALIDATOR.validate({**material, "source_type": "unknown"})


def test_demo_jsonl_artifacts_validate_and_link() -> None:
    clean_dir = ROOT / "data" / "clean"
    documents = [
        json.loads(line)
        for line in (clean_dir / "documents.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    chunks = [
        json.loads(line)
        for line in (clean_dir / "chunks.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert documents and chunks

    for document in documents:
        DOC_VALIDATOR.validate(document)
    for chunk in chunks:
        CHUNK_VALIDATOR.validate(chunk)

    doc_ids = {document["doc_id"] for document in documents}
    chunk_ids = [chunk["chunk_id"] for chunk in chunks]
    assert len(chunk_ids) == len(set(chunk_ids))
    assert all(chunk["doc_id"] in doc_ids for chunk in chunks)


def test_eval_questions_follow_agentic_rag_contract() -> None:
    lines = (ROOT / "eval" / "questions.jsonl").read_text(encoding="utf-8").splitlines()
    questions = [json.loads(line) for line in lines if line.strip()]
    assert questions

    for question in questions:
        assert question["expected_behavior"] in {"answer", "refusal", "clarify"}
        assert isinstance(question["source_urls"], list)
        assert question["answer_points"]
        if question["expected_behavior"] == "refusal":
            assert question["source_urls"] == []


def test_each_domain_has_ten_sample_questions() -> None:
    """每位数据域负责人交付本域 10 条示例问题（契约⑤ §本域示例问题的交付要求）。

    行为说明：一个域的题还没交时这道测试不报错（此时 by_domain 里没有该域）；
    一旦某个域开始交题，就必须交够至少 10 条且含至少 2 道拒答题，否则测试变红。
    也就是说——"谁欠多少题"在 CI 上是看得见的。
    """
    lines = (ROOT / "eval" / "questions.jsonl").read_text(encoding="utf-8").splitlines()
    questions = [json.loads(line) for line in lines if line.strip()]

    # 只统计两位数据域负责人交付的示例题，demo-* 是流程样例不算在内
    domain_questions = [q for q in questions if not q["qid"].startswith("demo-")]
    by_domain: dict[str, list[dict]] = {}
    for question in domain_questions:
        by_domain.setdefault(question["domain"], []).append(question)

    for domain, items in by_domain.items():
        assert len(items) >= 10, f"{domain} 域至少应有 10 条示例问题，实有 {len(items)}"
        # 应答的题必须给出来源，否则没法判召回命中
        for item in items:
            if item["expected_behavior"] == "answer":
                assert item["source_urls"], f"{item['qid']} 应答答案必须给出来源"
        # 至少两题拒答，用来测"该拒答时有没有乱答"
        refusals = [i for i in items if i["expected_behavior"] == "refusal"]
        assert len(refusals) >= 2, f"{domain} 域至少要有 2 道拒答题"


def test_course_schema_uses_standard_draft_and_optional_provenance():
    assert COURSE_VALIDATOR.schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    Draft202012Validator.check_schema(COURSE_VALIDATOR.schema)
    row = {"course_id": "00132321", "semester": "2025-2026学年第一学期", "name": "高等代数（I）",
           "source_url": "https://example.org/course/00132321", "updated_at": NOW, "extra": {}}
    COURSE_VALIDATOR.validate(row)
    COURSE_VALIDATOR.validate(row | {"source_type": "official", "access_required": False, "published_at": None})
    with pytest.raises(ValidationError):
        COURSE_VALIDATOR.validate(row | {"source_type": "unknown"})


def test_course_catalog_separate_schema_and_unknown_offering_facts_rejected():
    schema = json.loads((CONTRACTS_DIR / "course-catalog.schema.json").read_text("utf-8"))
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER)
    row = {"catalog_id": "plib:url-abc", "course_id": None, "name": "讲座合集", "department": None,
           "source_url": "https://example.org/course/internal", "updated_at": NOW,
           "material_ids": ["plib:1"], "source_type": "community", "access_required": True, "extra": {}}
    validator.validate(row)
    for changes in ({"semester": "2025秋"}, {"teachers": ["猜测教师"]}, {"credits": 3},
                    {"material_ids": ["plib:1", "plib:1"]}, {"source_type": "personal"}):
        with pytest.raises(ValidationError):
            validator.validate(row | changes)
    with pytest.raises(ValidationError):
        COURSE_VALIDATOR.validate(row)


def test_real_course_catalog_and_official_offerings_pass_contract():
    from pipeline.plib.validate import validate
    folder = ROOT / "data" / "clean" / "course"
    report = validate(folder)
    assert report["course_catalog"] == 551
    assert report["materials"] == 1929
    assert report["course_offerings"] > 0


def test_openapi_contract_surface_is_present_and_resolvable():
    """契约④机器版守门：第四阶段新增的接口、字段和错误码不能被实现顺手删掉。"""
    import re

    import yaml

    text = (CONTRACTS_DIR / "openapi.yaml").read_text(encoding="utf-8")
    spec = yaml.safe_load(text)

    for path in ("/api/attachments", "/api/me/usage", "/api/documents",
                 "/api/documents/facets", "/api/documents/{doc_id}"):
        assert path in spec["paths"], f"openapi 缺少 {path}"

    schemas = spec["components"]["schemas"]
    assert "attachments" in schemas["ChatRequest"]["properties"]
    assert "attachments" in schemas["Message"]["properties"]
    assert "usage" in schemas["Message"]["properties"]
    assert schemas["User"]["properties"]["plan"]["enum"] == ["free"]
    for name in ("Attachment", "TokenUsage", "QuotaWindowUsage", "QuotaUsage", "DocumentFacets"):
        assert name in schemas, f"openapi 缺少 schema {name}"
    assert "five_hour" in schemas["QuotaUsage"]["properties"]
    assert "weekly" in schemas["QuotaUsage"]["properties"]
    assert "five_hour" in schemas["QuotaUsage"]["required"]
    assert "weekly" in schemas["QuotaUsage"]["required"]

    codes = schemas["ApiError"]["properties"]["code"]["enum"]
    for code in ("quota_exceeded", "attachment_too_large", "unsupported_media_type"):
        assert code in codes, f"ApiError.code 缺少 {code}"

    missing = []
    for ref in sorted(set(re.findall(r'\$ref: "#/([^"]+)"', text))):
        node = spec
        for part in ref.split("/"):
            node = node.get(part) if isinstance(node, dict) else None
            if node is None:
                missing.append(ref)
                break
    assert not missing, f"openapi 存在无法解析的 $ref：{missing}"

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

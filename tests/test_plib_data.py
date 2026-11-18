import json

import pytest
from jsonschema import ValidationError

from crawler.plib.__main__ import MetadataParser
from pipeline.plib.build import build


def record(mid="1", course="00132321", description="资料介绍"):
    return {"material_id": f"plib:{mid}", "title": "同名课程试卷",
            "description": description, "course_id": course, "course_name": "同名课程",
            "source_course_url": f"https://example.org/course/{course}",
            "source_url": f"https://example.org/material/{mid}",
            "updated_at": "2026-11-16T00:00:00Z", "fetched_at": "2026-11-16T00:00:00Z",
            "raw_path": "data/raw/plib/metadata.jsonl"}


def rows(root, name):
    return [json.loads(line) for line in (root / f"{name}.jsonl").read_text("utf-8").splitlines()]


def test_parser_excludes_preview_comments_scripts_and_related_courses():
    parser = MetadataParser()
    parser.feed('''<meta name="description" content="全站宣传不是资料介绍">
    <h1 class="material-detail__title">主资料<b>标题</b></h1>
    <a href="/course/00132321">正确课程</a><a href="/department/1">正确院系</a>
    <dl class="material-detail__meta"><dt>资料类型</dt><dd><span>试卷</span></dd></dl>
    <div class="material-detail__section"><div class="prose">
    <p>第一段 &amp; 内容</p><p>第二段<script>secret-script</script></p></div></div>
    <div class="material-detail__section"><div class="material-preview">
    <div class="prose">secret-preview</div></div></div>
    <section class="material-comments"><div class="prose">secret-comment</div></section>
    <a href="/course/99999999">相关课程</a><a href="/department/99">相关院系</a>''')
    assert parser.title == "主资料标题"
    assert parser.course_name == "正确课程"
    assert parser.department == "正确院系"
    assert parser.fields == {"资料类型": "试卷"}
    assert "第一段 & 内容\n第二段" in parser.description
    assert "secret" not in parser.description
    assert "全站宣传" not in parser.description


def test_list_tracking_dedup_and_external_links():
    parser = MetadataParser()
    parser.feed('''<a href="/material/1?source=x">1</a>
    <a href="/material/1?source=y">1 again</a><a href="/material/2">2</a>
    <a href="https://evil.org/material/3">external</a>
    <a href="//evil.org/material/4">external</a><a href="/download/5">file</a>''')
    assert list(parser.links) == ["/material/1", "/material/2"]


def test_same_name_different_ids_never_merge(tmp_path):
    build([record("1", "00132321"), record("2", "00331501")], tmp_path)
    courses = rows(tmp_path, "courses")
    assert len(courses) == 2
    assert {c["course_id"] for c in courses} == {"00132321", "00331501"}


def test_same_course_aggregated_and_missing_id_preserved(tmp_path):
    missing = record("3", None)
    missing["source_course_url"] = "https://example.org/course/internal-id"
    build([record("1"), record("2"), missing], tmp_path)
    courses = rows(tmp_path, "courses")
    assert courses[0]["material_ids"] == ["plib:1", "plib:2"]
    assert courses[1]["course_id"] is None


def test_idempotency_and_stable_ids_when_order_changes(tmp_path):
    inputs = [record("1"), record("2")]
    build(inputs, tmp_path)
    ids = {d["source_url"]: d["doc_id"] for d in rows(tmp_path, "documents")}
    before = (tmp_path / "chunks.jsonl").read_bytes()
    build(inputs, tmp_path)
    assert (tmp_path / "chunks.jsonl").read_bytes() == before
    build(inputs[::-1], tmp_path)
    assert ids == {d["source_url"]: d["doc_id"] for d in rows(tmp_path, "documents")}


def test_long_description_preserved_and_chunk_foreign_keys(tmp_path):
    text = "甲乙丙" * 1000
    build([record(description=text)], tmp_path)
    doc = rows(tmp_path, "documents")[0]
    chunks = rows(tmp_path, "chunks")
    assert len(chunks) > 1
    assert {c["doc_id"] for c in chunks} == {doc["doc_id"]}
    assert len({c["chunk_id"] for c in chunks}) == len(chunks)
    assert [c["order_in_doc"] for c in chunks] == list(range(1, len(chunks)+1))
    prefix = "课程：同名课程\n资料：同名课程试卷\n"
    assert "".join(c["text"].removeprefix(prefix) for c in chunks) == doc["content"]


def test_missing_fields_and_extra_secrets_not_exported(tmp_path):
    item = record(description="")
    item.update(cookie="secret-cookie", password="secret-password", html="secret-preview")
    build([item], tmp_path)
    all_text = "".join(p.read_text("utf-8") for p in tmp_path.glob("*.jsonl"))
    assert "secret" not in all_text
    assert rows(tmp_path, "materials")[0]["extra"]["description"] == ""
    assert "资料介绍：" not in rows(tmp_path, "chunks")[0]["text"]


def test_schema_failure_preserves_previous_outputs(tmp_path):
    build([record()], tmp_path)
    before = {p.name: p.read_bytes() for p in tmp_path.glob("*.jsonl")}
    bad = record("2")
    bad["source_url"] = "not-a-url"
    with pytest.raises((ValidationError, ValueError)):
        build([record(), bad], tmp_path)
    assert before == {p.name: p.read_bytes() for p in tmp_path.glob("*.jsonl")}


def test_other_domains_never_overwritten(tmp_path):
    target = tmp_path / "documents.jsonl"
    target.write_text('{"doc_id":"official-course-1"}\n', "utf-8")
    before = target.read_bytes()
    with pytest.raises(ValueError, match="拒绝覆盖"):
        build([record()], tmp_path)
    assert target.read_bytes() == before
    assert not (tmp_path / "materials.jsonl").exists()


def test_schema_invalid_title_no_partial_output(tmp_path):
    item = record()
    item["title"] = ""
    with pytest.raises(ValidationError):
        build([item], tmp_path)
    assert list(tmp_path.glob("*.jsonl")) == []


def test_new_catalog_contract_is_not_an_offering(tmp_path):
    item = record()
    item["uploader"] = "来源展示名"
    build([item], tmp_path)
    catalog = rows(tmp_path, "course_catalog")[0]
    assert catalog["catalog_id"] == "plib:00132321"
    assert catalog["material_ids"] == ["plib:1"]
    assert catalog["source_url"] == item["source_course_url"]
    assert catalog["course_id"] == item["course_id"]
    assert not {"semester", "teachers", "credits", "schedule"} & catalog.keys()
    assert catalog["extra"] == {"provider": "plib", "metadata_only": True, "knowledge_access": "public"}
    material = rows(tmp_path, "materials")[0]
    assert material["uploader"] == "来源展示名"
    assert material["access_required"] is True
    assert material["extra"]["metadata_only"] is True
    assert material["extra"]["knowledge_access"] == "public"
    assert not (tmp_path / "course_offerings.jsonl").exists()


def test_url_digest_catalog_ids_stable_without_course_numbers(tmp_path):
    from pipeline.plib.build import build_course_catalog
    one, two = record("1", None), record("2", None)
    one["source_course_url"] = "https://example.org/course/internal-a"
    two["source_course_url"] = "https://example.org/course/internal-b"
    forward = build_course_catalog([one, two])
    assert forward == build_course_catalog([two, one])
    assert len({row["catalog_id"] for row in forward}) == 2
    assert all(row["catalog_id"].startswith("plib:url-") for row in forward)
    assert all(row["course_id"] is None for row in forward)


def test_catalog_only_generation_does_not_rewrite_frozen_outputs(tmp_path):
    from pipeline.plib.build import generate_course_catalog
    build([record()], tmp_path)
    before = {p.name: p.read_bytes() for p in tmp_path.glob("*.jsonl") if p.name != "course_catalog.jsonl"}
    report = generate_course_catalog([record(), record("2")], tmp_path)
    assert report == {"course_catalog": 1, "course_offerings": 0}
    assert before == {p.name: p.read_bytes() for p in tmp_path.glob("*.jsonl") if p.name != "course_catalog.jsonl"}
    assert rows(tmp_path, "course_catalog")[0]["material_ids"] == ["plib:1", "plib:2"]


def test_missing_catalog_facts_are_not_extracted_from_description(tmp_path):
    item = record(description="教师甲，学分3，周一上课")
    item["department"] = None
    build([item], tmp_path)
    course = rows(tmp_path, "course_catalog")[0]
    assert course["department"] is None
    assert not {"semester", "teachers", "credits", "schedule"} & course.keys()


def test_build_preserves_restricted_marker_without_granting_source_access(tmp_path):
    item = record()
    item.update(knowledge_access="restricted", deleted=True)
    build([item], tmp_path)
    material = rows(tmp_path, "materials")[0]
    assert material["extra"]["knowledge_access"] == "restricted"
    assert material["extra"]["deleted"] is True
    assert material["access_required"] is True
    document = rows(tmp_path, "documents")[0]
    assert document["extra"]["knowledge_access"] == "restricted"
    assert document["extra"]["deleted"] is True


def test_build_rejects_nested_body_disguised_as_description_before_writing(tmp_path):
    item = record(description={"body": "不能保存文件正文"})
    with pytest.raises(ValueError, match="嵌套正文"):
        build([item], tmp_path)
    assert list(tmp_path.glob("*.jsonl")) == []

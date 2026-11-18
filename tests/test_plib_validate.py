import json

import pytest

from pipeline.plib.build import build
from pipeline.plib.validate import validate


@pytest.fixture
def delivery(tmp_path):
    row = {"material_id": "plib:1", "title": "试卷", "course_name": "高代",
           "course_id": "00132321", "description": "矩阵"*800,
           "source_url": "https://e.pkuhub.cn/material/1",
           "fetched_at": "2026-11-17T00:00:00Z", "updated_at": "2026-11-17T00:00:00Z",
           "raw_path": "metadata.jsonl"}
    (tmp_path / "metadata.jsonl").write_text(json.dumps(row, ensure_ascii=False)+"\n", "utf-8")
    folder = tmp_path / "course"
    build([row], folder)
    return tmp_path, folder


def test_complete_delivery_validation(delivery):
    root, folder = delivery
    result = validate(folder, root)
    assert result["schema_and_integrity"] == "passed"
    assert result["chunks"] > 1
    assert result["coverage"] == "not_evaluated"


@pytest.mark.parametrize("problem", ["lost-text", "orphan", "duplicate", "source"])
def test_delivery_tampering_rejected(delivery, problem):
    root, folder = delivery
    path = folder / "chunks.jsonl"
    rows = [json.loads(line) for line in path.read_text("utf-8").splitlines()]
    if problem == "lost-text":
        rows[0]["text"] = rows[0]["text"][:-1]
    elif problem == "orphan":
        rows[0]["doc_id"] = "nonexistent"
    elif problem == "duplicate":
        rows.append(rows[0])
    else:
        docpath = folder / "documents.jsonl"
        doc = json.loads(docpath.read_text("utf-8"))
        doc["source_url"] = "https://e.pkuhub.cn/material/2"
        docpath.write_text(json.dumps(doc)+"\n", "utf-8")
    path.write_text("".join(json.dumps(row, ensure_ascii=False)+"\n" for row in rows), "utf-8")
    with pytest.raises(ValueError):
        validate(folder, root)


@pytest.mark.parametrize("problem", ["source", "course-id", "name", "department", "orphan", "missing", "duplicate"])
def test_catalog_tampering_rejected_against_real_snapshot(delivery, problem):
    from jsonschema import ValidationError
    root, folder = delivery
    path = folder / "course_catalog.jsonl"
    catalog = [json.loads(line) for line in path.read_text("utf-8").splitlines()]
    row = catalog[0]
    if problem == "source":
        row["source_url"] = "https://e.pkuhub.cn/course/99999999"
    elif problem == "course-id":
        row["course_id"] = "99999999"
    elif problem == "name":
        row["name"] = "猜测的课程"
    elif problem == "department":
        row["department"] = "猜测的院系"
    elif problem == "orphan":
        row["material_ids"] = ["plib:404"]
    elif problem == "missing":
        row["material_ids"] = []
    else:
        catalog.append(row)
    path.write_text("".join(json.dumps(r) + "\n" for r in catalog), "utf-8")
    with pytest.raises((ValueError, ValidationError)):
        validate(folder, root)


def test_material_extra_body_rejected(delivery):
    root, folder = delivery
    path = folder / "materials.jsonl"
    row = json.loads(path.read_text("utf-8"))
    row["extra"]["body"] = "文件正文不能进入目录"
    path.write_text(json.dumps(row) + "\n", "utf-8")
    with pytest.raises(ValueError, match="non-metadata"):
        validate(folder, root)


def test_validation_reports_zero_offerings_when_file_absent(delivery):
    root, folder = delivery
    report = validate(folder, root)
    assert report["course_catalog"] == 1
    assert report["course_offerings"] == 0

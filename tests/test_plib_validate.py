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

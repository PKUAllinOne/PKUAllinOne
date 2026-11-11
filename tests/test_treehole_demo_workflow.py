"""离线工作流与失败条件回归。"""

import json

import pytest

from scripts.treehole_demo import run


def test_offline_demo_files_and_preflight(tmp_path, monkeypatch):
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")

    def forbidden(*args, **kwargs):
        pytest.fail("合成演示不能联网或向量化")

    monkeypatch.setattr("scripts.treehole_demo.Client", forbidden)
    monkeypatch.setattr("core.embeddings.embed_texts", forbidden)
    monkeypatch.setattr("core.db.connect", forbidden)
    output = tmp_path / "demo"
    report = run(output, ["校园网", "中期退课", "放假"], synthetic=True)
    assert report["documents"] == 3
    assert report["rag_preflight"] == "passed"
    assert report["embedding"] == "not_run"
    docs = [json.loads(line) for line in (output / "documents.jsonl").read_text(encoding="utf-8").splitlines()]
    assert all(d["extra"]["synthetic"] for d in docs)
    assert (output / "preview.md").exists()


def test_refuse_existing_output(tmp_path):
    with pytest.raises(ValueError, match="尚不存在"):
        run(tmp_path, ["校园网"], synthetic=True)


@pytest.mark.parametrize("decision", ["keep", "drop", "error"])
def test_only_kept_documents_produce_chunks(tmp_path, monkeypatch, decision):
    def reviewer(doc):
        return {"decision": decision, "reasons": ["fixture"], "relevant": True,
                "useful": True, "privacy_risk": False, "time_context_ok": True}

    reviewer.model = "fixture-not-real-model"
    monkeypatch.setattr("scripts.treehole_demo.Reviewer", lambda: reviewer)
    report = run(tmp_path / "reviewed", ["校园网"], synthetic=True, review=True)
    assert report["documents"] == (1 if decision == "keep" else 0)
    assert bool(report["chunks"]) == (decision == "keep")
    assert report["manual_review"] == "not_performed"
    assert report["llm_review"]["reviewed"] == 1
    assert report["embedding"] == "not_run"

"""评测口径与批量报告的回归测试：真实来源命中不能冒充片段命中。"""

import json
from dataclasses import replace

import pytest

from eval import run
from server.retrieval.settings import RetrievalSettings
from server.retrieval.types import RetrievalError


def question(qid="q1", **extra):
    return {"qid": qid, "domain": "jiaowu-web", "question": "退课怎么办？",
            "source_urls": ["https://example.org/1"], "answer_points": ["退课"],
            "expected_behavior": "answer", "difficulty": "简单", "tags": [], **extra}


def hit(cid="c1", text="退课操作流程"):
    return {"chunk_id": cid, "text": text, "source_url": "https://example.org/1", "score": 0.8}


def trace(before, after, candidates=None, merged=None):
    return {"dense": before, "keyword": [], "merged": merged or candidates or before,
            "candidates": candidates or before, "before": before, "hits": after,
            "timings_ms": {"dense": 1, "keyword": 0, "rerank": 1}}


def test_url_hit_is_not_fragment_hit():
    hits = [hit(text="错误段落")]
    assert run.metrics(hits, [{"source_url": "https://example.org/1"}])["hit"]
    assert not run.metrics(hits, [{"text": "退课操作"}])["hit"]
    assert not run.metrics(hits, [{"chunk_id": "c1", "text": "退课操作"}])["hit"]
    result = run.metrics([hit(), hit("c2")], [{"chunk_id": "c2"}, {"chunk_id": "missing"}])
    assert result == {"hit": True, "recall": 0.5, "all_found": False, "mrr": 0.5,
                      "target_ranks": [2, None]}


@pytest.mark.parametrize("bad_trace,reason", [
    (trace([hit("other")], [hit("other")]), "not_recalled"),
    (trace([hit("other")], [hit("other")], merged=[hit()]), "fusion_truncated"),
    (trace([hit()], [hit("other")]), "rerank_missed"),
    (trace([hit("other")], [hit()], candidates=[hit("other"), hit()]), "success"),
])
def test_failure_reason_tracks_stage(monkeypatch, bad_trace, reason):
    monkeypatch.setattr(run, "search_with_trace", lambda *a, **kw: bad_trace)
    row = run.evaluate_question(question(), {"targets": [{"chunk_id": "c1"}]},
                                1, RetrievalSettings())
    assert row["reason"] == reason


def test_tool_errors_are_counted_and_batch_continues(monkeypatch, tmp_path):
    path = tmp_path / "questions.jsonl"
    path.write_text("\n".join(json.dumps(question(qid)) for qid in ("q1", "q2")), encoding="utf-8")
    count = 0

    def search(*args, **kwargs):
        nonlocal count
        count += 1
        if count == 1:
            raise RetrievalError("timeout", "sensitive response", True)
        return trace([hit()], [hit()])

    monkeypatch.setattr(run, "search_with_trace", search)
    output = tmp_path / "result.json"
    assert run.main(["--questions", str(path), "--output", str(output)]) == 1
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["summary"]["errors"] == 1
    assert report["summary"]["stages"]["hits"]["target"]["hit"] == 0.5
    assert len(report["questions_sha256"]) == 64 and len(report["questions"]) == 2
    assert "sensitive" not in output.read_text(encoding="utf-8")
    assert "Hit@3" in output.with_suffix(".md").read_text(encoding="utf-8")


def test_rerank_error_keeps_before_metrics(monkeypatch):
    def search(*a, **kw):
        exc = RetrievalError("timeout", "重排超时", True)
        exc.trace = trace([hit()], [])
        raise exc

    monkeypatch.setattr(run, "search_with_trace", search)
    row = run.evaluate_question(question(), {}, 3, RetrievalSettings())
    assert row["metrics"]["before"]["target"]["hit"]
    assert not row["metrics"]["hits"]["target"]["hit"]
    assert row["status"] == "error"


def test_behavior_questions_do_not_inflate_retrieval_accuracy(monkeypatch):
    monkeypatch.setattr(run, "search_with_trace", lambda *a, **kw: trace([hit()], [hit()]))
    row = run.evaluate_question(question(expected_behavior="refusal", source_urls=[]), {},
                                3, RetrievalSettings())
    assert "metrics" not in row
    assert run.summarize([row])["stages"]["hits"]["target"]["hit"] is None
    table = run.evaluate_question(question(required_tools=["query_table"]), {},
                                  3, RetrievalSettings())
    assert table["status"] == "incomplete"
    assert table["reason"] == "missing_table_queries"
    multi = question(history=[{"role": "user", "content": "退课"}])
    assert run.evaluate_question(multi, {}, 3, RetrievalSettings())["status"] == "incomplete"
    assert run.evaluate_question(multi, {"query": "完整退课问题"}, 3,
                                 RetrievalSettings())["status"] == "ok"


def test_input_validation_and_targets(tmp_path):
    path = tmp_path / "q.jsonl"
    path.write_text(json.dumps(question()), encoding="utf-8")
    qs = run.load_questions(path)
    target_file = tmp_path / "targets.jsonl"
    target_file.write_text(json.dumps({"qid": "q1", "targets": [{"text": "退课"}]}), encoding="utf-8")
    assert run.load_targets(target_file, qs)["q1"]["targets"] == [{"text": "退课"}]
    path.write_text(json.dumps(question(source_urls=[])), encoding="utf-8")
    with pytest.raises(ValueError, match="缺少来源"):
        run.load_questions(path)
    target_file.write_text(json.dumps({"qid": "unknown", "targets": []}), encoding="utf-8")
    with pytest.raises(ValueError, match="未知"):
        run.load_targets(target_file, qs)


def test_disabled_rerank_not_reported_as_rerank_failure(monkeypatch):
    monkeypatch.setattr(run, "search_with_trace", lambda *a, **kw:
                        trace([hit("other")], [hit("other")], candidates=[hit("other"), hit()]))
    row = run.evaluate_question(question(), {"targets": [{"chunk_id": "c1"}]}, 1,
                                replace(RetrievalSettings(), rerank_mode="none"))
    assert row["reason"] == "top_k_missed_without_rerank"

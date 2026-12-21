"""离线验证三路线、完整题集覆盖与报告口径，不触碰真实 DB/模型。"""

import json
import sys
from types import ModuleType

import pytest

from eval import run
from server.retrieval.settings import RetrievalSettings
from server.retrieval.types import RetrievalError


def question(qid="q1", **extra):
    return {"qid": qid, "question": "查课程资料", "domain": "course", "difficulty": "简单",
            "source_urls": ["https://example.org/material/1"], "answer_points": ["仅供人工核验"],
            "tags": [], "expected_behavior": "answer", **extra}


def search_trace(hits):
    return {stage: hits for stage in run.STAGES}


def table_annotation(**extra):
    return {"table_queries": [{"kind": "material", "conditions": {"course_id": "00132301"}}],
            **extra}


@pytest.fixture(autouse=True)
def isolate_services(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("不得调用真实数据库或模型")

    monkeypatch.setattr(run, "search_with_trace", forbidden)
    monkeypatch.setattr(run, "query_table", forbidden)
    monkeypatch.setattr(run, "run_agent", forbidden)
    monkeypatch.setattr(run, "database_snapshot", forbidden)
    monkeypatch.setattr(run, "embedding_observation", lambda: None)


def test_default_discovers_known_targets_and_reports_extra():
    questions = run.load_questions(run.ROOT / "eval/questions.jsonl")
    targets, paths, ignored = run.discover_targets(questions)
    assert len(questions) == 23
    assert len(targets) == 20
    assert {p.name for p in paths} == set(run.DEFAULT_TARGETS)
    assert [r["qid"] for r in ignored] == ["jww-0011"]
    assert targets["crs-0002"]["table_queries"][0]["conditions"]["type"] == "试卷"
    assert len(targets["crs-0007"]["table_queries"]) == 2
    assert "query" in targets["crs-0006"] and "query" in targets["crs-0008"]
    assert targets["crs-0010"]["table_queries"][0]["conditions"]["record_type"] == "offering"
    with pytest.raises(ValueError, match="未知"):
        run.discover_targets(questions, strict=True)


def test_full_default_coverage_with_contract_mocks(monkeypatch, tmp_path):
    questions = run.load_questions(run.ROOT / "eval/questions.jsonl")
    targets, _, _ = run.discover_targets(questions)
    by_query = {targets.get(q["qid"], {}).get("query", q["question"]): q for q in questions}
    records = {r["material_id"]: r for r in run.read_jsonl(run.ROOT / "data/clean/course/materials.jsonl")
               if r.get("material_id") in {"plib:2100", "plib:2107", "plib:2138"}}
    seen = []

    def search(query, top_k, filters, *, settings):
        q = by_query[query]
        hits = [{"chunk_id": str(i), "source_url": t["source_url"], "text": t["text"]}
                for i, t in enumerate(targets.get(q["qid"], {}).get("targets", []))]
        return search_trace(hits)

    def table(kind, conditions, limit=20, sort=None, user_context=None, *, deadline=None, stop=None):
        seen.append((kind, conditions, limit, sort))
        matches = [] if kind == "course" else [
            {**r, "record_type": "metadata"} for r in records.values()
            if all(r.get(k) == v for k, v in conditions.items())]
        return {"kind": kind, "rows": matches, "total": len(matches)}

    monkeypatch.setattr(run, "search_with_trace", search)
    monkeypatch.setattr(run, "query_table", table)
    output = tmp_path / "coverage.json"
    assert run.main(["--output", str(output)]) == 0
    report = json.loads(output.read_text())
    summary = report["summary"]
    assert summary["coverage"] == {"scope": "execution_coverage_not_accuracy", "total": 23,
                                    "complete": 23, "incomplete": 0, "errors": 0,
                                    "with_incomplete_annotation": 0}
    assert summary["scored_answers"] == 12
    assert summary["table"]["scored_answers"] == 6
    assert summary["table"]["observation_only"] == 2
    assert summary["stages"]["hits"]["target"]["recall"] == 1
    assert summary["table"]["metrics"]["all_found"] == 1
    assert summary["tools"]["search"]["required_questions"] == 15
    assert summary["tools"]["query_table"]["required_questions"] == 8
    assert summary["tools"]["query_table"]["attempted_calls"] == 9
    assert len(seen) == 9
    assert summary["table"]["by_kind"]["material"]["required_questions"] == 7
    assert summary["table"]["by_kind"]["course"]["coverage"] == 1
    assert report["database_snapshot"]["status"] == "not_collected"
    assert report["config"]["generation_model_requested"] is False
    assert report["config"]["retrieval_mode"] in {"dense", "hybrid"}
    assert len(report["dataset_sha256"]) == 64
    assert isinstance(report["git"]["dirty"], bool)
    assert "eval/run.py" in report["retrieval_code_sha256"]
    assert "openai" in report["package_versions"]
    assert report["ignored_targets"][0]["qid"] == "jww-0011"
    assert report["ignored_targets"][0]["file"] == "eval/targets.jiaowu.jsonl"
    assert "eval/targets.course.jsonl" in report["targets_sha256"]
    rows = {r["qid"]: r for r in report["questions"]}
    assert rows["crs-0001"]["table_hits"][0]["semester"] is None
    assert rows["crs-0008"]["table_observation"]["fields"][0]["values"]["extra.description"] == {
        "present": True, "value": ""}
    assert rows["crs-0009"]["table_observation"]["fields"][0]["values"]["body"]["present"] is False
    assert rows["crs-0010"]["table_observation"]["empty_observed"] is True
    assert "metrics" not in rows["crs-0009"] and "table_metrics" not in rows["crs-0009"]
    md = output.with_suffix(".md").read_text()
    assert "执行覆盖（不是准确率）" in md and "query_table（独立分母" in md
    assert "jww-0011" in md and "人工" in md


def test_table_exact_targets_multiple_calls_preserve_fields(monkeypatch):
    q = question(required_tools=["query_table"])
    annotation = {"table_queries": [
        {"kind": "material", "conditions": {"material_id": "m1"}, "limit": 2, "sort": "downloads"},
        {"kind": "material", "conditions": {"material_id": "m2"}}],
        "table_targets": [{"material_id": "m1", "extra": {"description": ""}},
                          {"material_id": "m2", "semester": None}],
        "inspect_fields": ["record_type", "semester", "body"]}
    seen = []

    def table(kind, conditions, limit=20, sort=None, user_context=None, *, deadline=None, stop=None):
        seen.append((kind, conditions, limit, sort))
        record = {"material_id": conditions["material_id"], "extra": {"description": ""},
                  "semester": None, "record_type": "metadata"}
        return {"rows": [record], "total": 1}

    monkeypatch.setattr(run, "query_table", table)
    row = run.evaluate_question(q, annotation, 3, RetrievalSettings())
    assert seen[0][2:] == (2, "downloads") and seen[1][2:] == (20, None)
    assert row["table_metrics"]["recall"] == 1
    assert "metrics" not in row and "trace" not in row
    assert "source_url" not in row["table_hits"][0]
    assert row["table_hits"][0]["record_type"] == "metadata"
    assert not run.table_metrics(row["table_hits"], [{"body": None}])["hit"]
    assert not run.table_metrics(row["table_hits"], [{"material_id": "M1"}])["hit"]
    assert not run.table_metrics(row["table_hits"], [{"extra": {"description": "非空"}}])["hit"]


def test_unannotated_history_and_table_do_not_fallback(monkeypatch):
    q = question(required_tools=["query_table"], history=[{"role": "user", "content": "资料1"}])
    row = run.evaluate_question(q, table_annotation(), 3, RetrievalSettings())
    assert row["status"] == "incomplete"
    assert row["reason"] == "history_requires_explicit_query"
    assert not row["tool_results"]["query_table"]["calls"]
    assert run.summarize([row])["table"]["by_kind"]["material"]["coverage"] == 0
    assert run.evaluate_question(question(required_tools=["query_table"]), None, 3,
                                 RetrievalSettings())["reason"] == "missing_table_queries"
    monkeypatch.setattr(run, "query_table", lambda *a, **kw: {"rows": []})
    row = run.evaluate_question(q, table_annotation(query="独立问题"), 3, RetrievalSettings())
    assert row["status"] == "ok"


def test_none_annotations_search_fallback_but_not_implicit_table(monkeypatch):
    seen = []
    monkeypatch.setattr(run, "search_with_trace", lambda *a, **kw: seen.append(a) or search_trace([]))
    row = run.evaluate_question(question(), None, 3, RetrievalSettings())
    assert len(seen) == 1 and row["scoring_basis"] == "source_url"
    row = run.evaluate_question(question(), table_annotation(), 3, RetrievalSettings())
    assert "table_calls" not in row and len(seen) == 2


def test_mixed_tools_do_not_mix_scoring_or_hide_incomplete(monkeypatch):
    monkeypatch.setattr(run, "search_with_trace", lambda *a, **kw: search_trace([]))
    monkeypatch.setattr(run, "query_table", lambda *a, **kw: {"rows": [
        {"source_url": "https://example.org/material/1"}]})
    q = question(required_tools=["search", "query_table"])
    row = run.evaluate_question(q, table_annotation(), 3, RetrievalSettings())
    summary = run.summarize([row])
    assert summary["stages"]["hits"]["target"]["hit"] == 0
    assert summary["table"]["metrics"]["hit"] == 1
    assert summary["scored_answers"] == summary["table"]["scored_answers"] == 1
    row = run.evaluate_question(q, {}, 3, RetrievalSettings())
    assert row["status"] == "incomplete" and "metrics" in row
    assert run.summarize([row])["tools"]["query_table"]["coverage"] == 0
    rag = run.evaluate_question(q, table_annotation(), 3, RetrievalSettings(), mode="rag")
    assert rag["status"] == "incomplete" and "table_calls" not in rag


def test_table_error_keeps_denominator_and_continues_calls(monkeypatch):
    seen = []

    def table(*args, **kwargs):
        seen.append(args)
        if len(seen) == 1:
            raise RetrievalError("timeout", "密钥和连接串不可出现在报告", True)
        return {"rows": [{"material_id": "m2"}]}

    monkeypatch.setattr(run, "query_table", table)
    annotation = {"table_queries": [
        {"kind": "material", "conditions": {"material_id": "m1"}},
        {"kind": "material", "conditions": {"material_id": "m2"}}],
        "table_targets": [{"material_id": "m1"}, {"material_id": "m2"}], "expect_empty": True}
    row = run.evaluate_question(question(required_tools=["query_table"]), annotation, 3, RetrievalSettings())
    summary = run.summarize([row])
    assert len(seen) == 2 and row["status"] == "error"
    assert summary["table"]["scored_answers"] == 1 and summary["table"]["metrics"]["recall"] == 0.5
    assert summary["tools"]["query_table"]["completed_calls"] == 1
    assert row["table_observation"]["empty_observed"] is None
    assert "密钥" not in json.dumps(row, ensure_ascii=False)


@pytest.mark.parametrize("behavior", ["refusal", "clarify"])
def test_refusal_and_missing_fields_are_only_tool_observations(monkeypatch, behavior):
    monkeypatch.setattr(run, "query_table", lambda *a, **kw: {"rows": []})
    row = run.evaluate_question(question(required_tools=["query_table"], expected_behavior=behavior,
                                         source_urls=[]), table_annotation(expect_empty=True), 3, RetrievalSettings())
    assert row["table_observation"]["scope"] == "tool_only_not_agent_correct"
    assert "table_metrics" not in row and "metrics" not in row
    summary = run.summarize([row])
    assert summary["table"]["observation_only"] == 1
    assert summary["agent"]["behavior_accuracy"] is None


def test_agent_uses_original_history_and_manual_judge(monkeypatch):
    history = [{"role": "user", "content": "原始上下文"}]
    seen = []

    def agent(q, h):
        seen.append((q, h))
        return {"answer": "仅供人工核验 [1]", "sources": [
            {"citation_id": "1", "url": "https://example.org/material/1"}], "tool_calls": 2}

    monkeypatch.setattr(run, "run_agent", agent)
    q = question(history=history, required_tools=["query_table"], expected_behavior="refusal")
    row = run.evaluate_question(q, {"query": "不得使用的人工改写"}, 3, RetrievalSettings(), mode="agent")
    assert seen == [(q["question"], history)]
    assert row["manual_judge"]["status"] == "required"
    assert row["citation_closure"]["closed"] is True
    assert row["required_tools_observation"]["status"] == "unverified_count_only"
    assert row["required_tools_observation"]["missing"] is None
    summary = run.summarize([row])
    assert summary["agent"]["manual_judge_required"] == 1
    assert summary["agent"]["answer_quality"] is None
    assert summary["scored_answers"] == summary["table"]["scored_answers"] == 0


def test_agent_citation_closure_and_tool_names_are_not_semantic_judgment(monkeypatch):
    monkeypatch.setattr(run, "run_agent", lambda *a: {
        "answer": "错误引用 [9] https://example.org/unknown", "sources": [],
        "tool_calls": 1, "tool_call_names": ["search"]})
    row = run.evaluate_question(question(required_tools=["query_table"]), {}, 3,
                                RetrievalSettings(), mode="agent")
    assert row["citation_closure"]["closed"] is False
    assert row["citation_closure"]["dangling_ids"] == ["9"]
    assert row["required_tools_observation"]["missing"] == ["query_table"]
    assert row["manual_judge"]["status"] == "required"


def test_agent_error_batch_warning_and_no_default_snapshot(monkeypatch, tmp_path, capsys):
    path, output = tmp_path / "q.jsonl", tmp_path / "report.json"
    path.write_text("\n".join(json.dumps(question(qid)) for qid in ("q1", "q2")))
    calls = []

    def agent(*args):
        calls.append(args)
        if len(calls) == 1:
            raise RuntimeError("秘密异常正文")
        return {"answer": "", "sources": [], "tool_calls": 0}

    monkeypatch.setattr(run, "run_agent", agent)
    assert run.main(["--questions", str(path), "--mode", "agent", "--output", str(output)]) == 1
    assert len(calls) == 2 and "生成模型额度" in capsys.readouterr().out
    report = json.loads(output.read_text())
    assert report["summary"]["agent"]["errors"] == 1
    assert report["summary"]["agent"]["manual_judge_required"] == 2
    assert "秘密" not in output.read_text()


def test_backend_requested_not_actual_and_observation_sanitized(monkeypatch):
    settings = RetrievalSettings()
    info = run.backend_observation({}, settings)
    assert info["verification"] == "unverified" and info["actual_backend"] is None
    assert run.backend_observation({"backend": "local"}, settings)["trace_backend_unverified"] == "local"
    nested = {"backend": {"rerank": "api", "embedding": {"backend": "api", "model": "BAAI/bge-m3"}}}
    assert run.backend_observation(nested, settings)["trace_backend_unverified"] == "api"
    monkeypatch.setattr(run, "embedding_observation", lambda: {"backend": "api", "model": "BAAI/bge-m3"})
    assert run.backend_observation({}, settings)["actual_backend"] == "api"
    monkeypatch.setattr(run, "embedding_observation", lambda: {
        "actual_backend": "local", "model": "BAAI/bge-m3", "api_key": "SECRET", "path": "PRIVATE"})
    info = run.backend_observation({}, settings)
    assert info["actual_backend"] == "local" and info["verification"] == "observed"
    assert "SECRET" not in json.dumps(info) and "PRIVATE" not in json.dumps(info)


@pytest.mark.parametrize("annotation", [
    {"table_queries": []}, {"table_queries": [{"kind": "wrong", "conditions": {}}]},
    {"table_queries": [{"kind": "material", "conditions": {}, "limit": True}]},
    {"table_queries": [{"kind": "material", "conditions": {}, "sort": "sql"}]},
    {"table_targets": [{}]}, {"missing_fields": "body"}, {"query": ""}, {"expect_empty": "yes"},
])
def test_invalid_table_annotations_rejected(annotation):
    with pytest.raises((ValueError, TypeError)):
        run.validate_annotation({"qid": "q1", **annotation})


def test_explicit_complete_targets_filter_and_strict_cli(monkeypatch, tmp_path, capsys):
    path, target, output = tmp_path / "q.jsonl", tmp_path / "targets.jsonl", tmp_path / "report.json"
    path.write_text(json.dumps(question()))
    target.write_text('\n'.join(json.dumps({"qid": qid}) for qid in ("q1", "extra")))
    monkeypatch.setattr(run, "search_with_trace", lambda *a, **kw: search_trace([]))
    assert run.main(["--questions", str(path), "--targets", str(target), "--output", str(output)]) == 0
    assert "extra" in capsys.readouterr().out
    report = json.loads(output.read_text())
    assert report["ignored_targets"][0]["qid"] == "extra"
    with pytest.raises(SystemExit) as exc:
        run.main(["--questions", str(path), "--targets", str(target), "--strict-targets"])
    assert exc.value.code == 2
    target.write_text('\n'.join(json.dumps({"qid": "extra"}) for _ in range(2)))
    with pytest.raises(ValueError, match="重复"):
        run.load_targets(target, [question()], strict=False)


def test_formal_table_wrapper_forwards_contract_without_catalog_fallback(monkeypatch):
    monkeypatch.undo()
    module = ModuleType("server.retrieval.table")
    seen = []

    def implementation(kind, conditions, limit=20, sort=None, user_context=None, *, deadline=None, stop=None):
        seen.append((kind, conditions, limit, sort, user_context, deadline, stop))
        return {"rows": []}

    module.query_table = implementation
    monkeypatch.setitem(sys.modules, module.__name__, module)
    assert run.query_table("material", {"material_id": "m"}, 4, "updated", {"id": "u"},
                           deadline=10, stop="stop") == {"rows": []}
    assert seen == [("material", {"material_id": "m"}, 4, "updated", {"id": "u"}, 10, "stop")]


def test_failed_search_does_not_report_stale_backend_or_trace_secrets(monkeypatch):
    observations = []

    def search(*args, **kwargs):
        exc = RetrievalError("timeout", "不可泄露的异常", True)
        exc.trace = {**search_trace([]), "backend": {"embedding": "local", "api_key": "SECRET"}}
        raise exc

    monkeypatch.setattr(run, "search_with_trace", search)
    monkeypatch.setattr(run, "embedding_observation", lambda: observations.append(True) or {
        "actual_backend": "local"})
    row = run.evaluate_question(question(), {}, 3, RetrievalSettings())
    assert not observations
    assert row["backend_observation"]["actual_backend"] is None
    assert row["backend_observation"]["trace_backend_unverified"] == "local"
    assert "SECRET" not in json.dumps(row)


def test_missing_formal_table_is_error_not_empty_or_catalog(monkeypatch):
    import builtins

    monkeypatch.undo()
    original = builtins.__import__

    def import_module(name, *args, **kwargs):
        if name == "server.retrieval.table":
            raise ModuleNotFoundError("未提供正式接口", name=name)
        return original(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", import_module)
    with pytest.raises(RetrievalError) as exc:
        run.query_table("material", {})
    assert exc.value.code == "unavailable"


def test_snapshot_reads_only_knowledge_counts_hashes_in_readonly_transaction(monkeypatch):
    from core import db

    monkeypatch.undo()
    statements = []

    class Cursor:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def execute(self, sql, params=None):
            statements.append((sql, params))

        def fetchone(self):
            sql, params = statements[-1]
            if sql == "SELECT to_regclass(%s)":
                return ("documents" if params == ("documents",) else None,)
            return (3, "abc")

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def cursor(self):
            return Cursor()

    monkeypatch.setattr(db, "connect", Connection)
    snapshot = run.database_snapshot()
    assert statements[0][0] == "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"
    assert snapshot["tables"]["documents"] == {"count": 3, "rows_md5": "abc"}
    assert snapshot["tables"]["material_catalog"]["status"] == "absent"
    assert snapshot["tables"]["course_catalog"]["status"] == "absent"
    assert len(snapshot["sha256"]) == 64
    assert not any("users" in sql or "sessions" in sql or "messages" in sql for sql, _ in statements)
    assert all(sql.startswith(("SET TRANSACTION", "SELECT")) for sql, _ in statements)


def test_db_snapshot_flag_is_explicit_and_failure_is_reported(monkeypatch, tmp_path):
    path, output = tmp_path / "q.jsonl", tmp_path / "report.json"
    path.write_text(json.dumps(question()))
    monkeypatch.setattr(run, "search_with_trace", lambda *a, **kw: search_trace([]))
    monkeypatch.setattr(run, "database_snapshot", lambda: {"status": "collected", "tables": {"documents": {"count": 2}}})
    assert run.main(["--questions", str(path), "--output", str(output), "--db-snapshot"]) == 0
    assert json.loads(output.read_text())["database_snapshot"]["status"] == "collected"

    def broken():
        raise RuntimeError("数据库连接串不能泄露")

    monkeypatch.setattr(run, "database_snapshot", broken)
    assert run.main(["--questions", str(path), "--output", str(output), "--db-snapshot"]) == 1
    assert json.loads(output.read_text())["database_snapshot"]["error"]["code"] == "internal_error"
    assert "连接串" not in output.read_text()

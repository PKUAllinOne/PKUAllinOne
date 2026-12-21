"""三条评测路线：tool（默认）、rag（仅检索）、agent（消耗生成模型额度）。"""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from collections import Counter
from datetime import UTC, datetime
from importlib import metadata
from pathlib import Path
from time import perf_counter

from server.retrieval.search import search_with_trace
from server.retrieval.settings import RetrievalSettings
from server.retrieval.types import RetrievalError

ROOT = Path(__file__).resolve().parents[1]
STAGES = ("dense", "keyword", "merged", "candidates", "before", "hits")
DEFAULT_TARGETS = ("targets.demo.jsonl", "targets.jiaowu.jsonl", "targets.course.jsonl")


def query_table(kind, conditions, limit=20, sort=None, user_context=None, *,
                deadline=None, stop=None):
    """只对接正式数据库接口；绝不回退 Agent 的 JSONL 目录实现。"""
    try:
        from server.retrieval.table import query_table as implementation
    except ModuleNotFoundError as exc:
        if exc.name != "server.retrieval.table":
            raise
        raise RetrievalError("unavailable", "正式 query_table 接口尚未提供") from None
    return implementation(kind, conditions, limit=limit, sort=sort,
                          user_context=user_context, deadline=deadline, stop=stop)


def run_agent(question, history):
    from server.agent.graph import run_agent as implementation

    return implementation(question, history)


def read_jsonl(path: Path) -> list[dict]:
    records = []
    for number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
            if not isinstance(record, dict):
                raise TypeError
        except (ValueError, TypeError) as exc:
            raise ValueError(f"{path.name}:{number} 必须是 JSON 对象") from exc
        records.append(record)
    return records


def load_questions(path: Path) -> list[dict]:
    questions, seen = read_jsonl(path), set()
    if not questions:
        raise ValueError("评测集为空")
    for q in questions:
        qid = q.get("qid")
        if (not isinstance(qid, str) or not qid.strip() or qid in seen
                or any(not isinstance(q.get(k), str) or not q[k].strip()
                       for k in ("question", "domain", "difficulty"))
                or q.get("expected_behavior") not in {"answer", "refusal", "clarify"}):
            raise ValueError("题目的必填文本、行为或唯一 qid 无效")
        seen.add(qid)
        for key in ("source_urls", "answer_points", "tags"):
            values = q.get(key)
            if (not isinstance(values, list)
                    or any(not isinstance(v, str) or not v.strip() for v in values)):
                raise ValueError(f"{qid}: {key} 必须是文本数组")
        if q["expected_behavior"] == "answer" and not q["source_urls"]:
            raise ValueError(f"{qid}: answer 题缺少来源，不能评分")
        if not q["answer_points"]:
            raise ValueError(f"{qid}: answer_points 不能为空")
        if "required_tools" in q and (
                not isinstance(q["required_tools"], list)
                or any(not isinstance(t, str) or not t.strip() for t in q["required_tools"])):
            raise ValueError(f"{qid}: required_tools 必须是文本数组")
        if "history" in q and (not isinstance(q["history"], list) or any(
                not isinstance(m, dict) or m.get("role") not in {"user", "assistant", "system"}
                or not isinstance(m.get("content"), str) for m in q["history"])):
            raise ValueError(f"{qid}: history 消息格式无效")
    return questions


def validate_annotation(row):
    qid = row["qid"]
    if "query" in row and (not isinstance(row["query"], str) or not row["query"].strip()):
        raise ValueError(f"{qid}: query 必须是独立的完整问题")
    fragments = row.get("targets", [])
    if not isinstance(fragments, list):
        raise TypeError(f"{qid}: targets 必须是数组")
    for fragment in fragments:
        if (not isinstance(fragment, dict) or not fragment
                or fragment.keys() - {"chunk_id", "text", "source_url"}
                or not (fragment.keys() & {"chunk_id", "text"})
                or any(not isinstance(v, str) or not v.strip() for v in fragment.values())):
            raise ValueError(f"{qid}: 每个片段需 chunk_id 或原文 text，可附 source_url")
    if "table_queries" in row:
        calls = row["table_queries"]
        if not isinstance(calls, list) or not calls:
            raise ValueError(f"{qid}: table_queries 必须是非空数组")
        for call in calls:
            if (not isinstance(call, dict) or call.get("kind") not in {"course", "material"}
                    or not isinstance(call.get("conditions"), dict)
                    or call.keys() - {"kind", "conditions", "limit", "sort"}
                    or type(call.get("limit", 20)) is not int
                    or not 1 <= call.get("limit", 20) <= 100
                    or call.get("sort") not in {None, "updated", "downloads"}):
                raise ValueError(f"{qid}: table_queries 的 kind/conditions/limit/sort 无效")
    if "table_targets" in row and (
            not isinstance(row["table_targets"], list)
            or any(not isinstance(t, dict) or not t for t in row["table_targets"])):
        raise ValueError(f"{qid}: table_targets 必须是非空条件对象数组")
    for field in ("missing_fields", "inspect_fields"):
        if field in row and (not isinstance(row[field], list)
                             or any(not isinstance(v, str) or not v for v in row[field])):
            raise ValueError(f"{qid}: {field} 必须是字段路径数组")
    if "expect_empty" in row and type(row["expect_empty"]) is not bool:
        raise ValueError(f"{qid}: expect_empty 必须是布尔值")


def report_path(path: Path) -> str:
    """仓库内文件统一记录相对路径，避免报告带上本机用户目录。"""
    return path.relative_to(ROOT).as_posix() if path.is_relative_to(ROOT) else path.as_posix()


def load_targets(path: Path | None, questions: list[dict], *, strict=True,
                 ignored: list | None = None) -> dict:
    """默认函数接口保持严格；CLI 可显式记录并忽略完整题集的额外 qid。"""
    targets, seen, known = {}, set(), {q["qid"] for q in questions}
    for row in read_jsonl(path) if path else []:
        qid = row.get("qid")
        if not isinstance(qid, str) or not qid.strip() or qid in seen:
            raise ValueError("标注包含无效或重复 qid")
        seen.add(qid)
        validate_annotation(row)
        if qid not in known:
            if strict:
                raise ValueError(f"标注包含未知 qid：{qid}")
            if ignored is not None:
                ignored.append({"file": report_path(path), "qid": qid, "reason": "unknown_qid"})
            continue
        targets[qid] = row
    return targets


def discover_targets(questions, paths=None, *, strict=False):
    automatic = paths is None
    paths = [ROOT / "eval" / name for name in DEFAULT_TARGETS] if automatic else paths
    targets, ignored, loaded = {}, [], []
    for path in paths:
        if automatic and not path.is_file():
            continue
        values = load_targets(path, questions, strict=strict, ignored=ignored)
        if targets.keys() & values.keys():
            raise ValueError("多个标注文件包含重复 qid")
        targets.update(values)
        loaded.append(path)
    return targets, loaded, ignored


def metrics(hits: list[dict], targets: list[dict]) -> dict:
    """片段 text 使用子串，其余字段精确匹配。"""
    ranks = [next((rank for rank, hit in enumerate(hits, 1)
                   if all(key in hit and (value in hit[key] if key == "text"
                                          else hit[key] == value)
                          for key, value in target.items())), None) for target in targets]
    return rank_metrics(ranks)


def rank_metrics(ranks):
    found = [r for r in ranks if r is not None]
    return {"hit": bool(found), "recall": len(found) / len(ranks) if ranks else None,
            "all_found": len(found) == len(ranks) if ranks else None,
            "mrr": 1 / min(found) if found else 0.0, "target_ranks": ranks}


def exact_conditions(hit, target):
    return all(key in hit and (exact_conditions(hit[key], value)
                              if isinstance(value, dict) and isinstance(hit[key], dict)
                              else hit[key] == value) for key, value in target.items())


def table_metrics(hits, targets):
    return rank_metrics([next((i for i, hit in enumerate(hits, 1)
                               if exact_conditions(hit, target)), None) for target in targets])


def field_observation(record, path):
    value = record
    for part in path.split("."):
        if not isinstance(value, dict) or part not in value:
            return {"present": False, "value": None}
        value = value[part]
    return {"present": True, "value": value}


def safe_error(exc):
    code = getattr(exc, "code", None)
    return {"code": code if isinstance(code, str) and re.fullmatch(r"[a-z_]{1,64}", code)
            else "internal_error", "retryable": bool(getattr(exc, "retryable", False))}


def embedding_observation():
    from core import embeddings

    observer = getattr(embeddings, "last_backend_info", None)
    return observer() if callable(observer) else None


def backend_observation(trace, settings, *, observe_embedding=True):
    # 请求配置不是运行时事实；不抄入 URL、key 或本机模型路径。
    requested = {"embedding": os.getenv("EMBEDDING_API_MODEL", "BAAI/bge-m3"),
                 "embedding_backend": "api_then_local",
                 "rerank": settings.rerank_model, "rerank_backend": settings.rerank_mode}
    result = {"requested_backend": requested, "actual_backend": None,
              "model_artifact_revision": None, "verification": "unverified"}
    try:
        info = embedding_observation() if observe_embedding else None
    except (ImportError, RuntimeError, TypeError, ValueError):
        info = None
    observed = info.get("actual_backend", info.get("backend")) if isinstance(info, dict) else None
    if observed in {"api", "local"}:
        result.update(actual_backend=observed, verification="observed",
                      observation_source="core.embeddings.last_backend_info")
        model = info.get("model")
        if model in {"BAAI/bge-m3", "Pro/BAAI/bge-m3"}:
            result["actual_model"] = model
    elif isinstance(trace.get("backend"), (str, dict)):
        info = trace["backend"]
        candidate = info if isinstance(info, str) else info.get("embedding")
        if isinstance(candidate, dict):  # search 的 trace 里 embedding 是 last_backend_info() 字典
            candidate = candidate.get("backend")
        if candidate in {"api", "local"}:
            result["trace_backend_unverified"] = candidate
    return result


def evaluate_search(row, q, annotation, top_k, settings):
    trace, error = {}, None
    try:
        trace = search_with_trace(row["query"], top_k, {"domain": q["domain"]}, settings=settings)
    except Exception as exc:  # noqa: BLE001 -- 批量评测隔离故障，异常正文不进入报告
        trace = getattr(exc, "trace", {})
        error = safe_error(exc)
    row["trace"] = {key: value for key, value in trace.items() if key in (*STAGES, "timings_ms")}
    row["backend_observation"] = backend_observation(trace, settings, observe_embedding=error is None)
    row["tool_results"]["search"] = {"status": "error" if error else "ok", "calls": 1,
                                     "completed_calls": 0 if error else 1}
    if error:
        row["tool_results"]["search"]["error"] = error
        row.update(status="error", reason="tool_error", error=error)
    if q["expected_behavior"] != "answer":
        return
    sources = [{"source_url": url} for url in dict.fromkeys(q["source_urls"])]
    fragments = annotation.get("targets", [])
    row["scoring_basis"] = "fragment" if fragments else "source_url"
    row["metrics"] = {stage: {"source": metrics(trace.get(stage, []), sources),
                              "target": metrics(trace.get(stage, []), fragments or sources)}
                      for stage in STAGES}
    if not error:
        m = row["metrics"]
        if m["hits"]["target"]["all_found"]:
            row["reason"] = "success"
        elif not m["merged"]["target"]["all_found"]:
            row["reason"] = "not_recalled"
        elif not m["candidates"]["target"]["all_found"]:
            row["reason"] = "fusion_truncated"
        else:
            row["reason"] = ("rerank_missed" if settings.rerank_mode != "none"
                             else "top_k_missed_without_rerank")


def evaluate_table(row, q, annotation):
    calls, hits = [], []
    for spec in annotation["table_queries"]:
        start = perf_counter()
        call = {"query": spec, "status": "ok"}
        try:
            result = query_table(spec["kind"], spec["conditions"],
                                 limit=spec.get("limit", 20), sort=spec.get("sort"))
            if (not isinstance(result, dict) or not isinstance(result.get("rows"), list)
                    or any(not isinstance(record, dict) for record in result["rows"])):
                raise RetrievalError("invalid_response", "query_table 返回格式无效")
            call["result"] = result
            # 保留真实 source_url、material 字段、record_type；不从查询条件补造字段。
            hits.extend(result["rows"])
        except Exception as exc:  # noqa: BLE001 -- 批量评测隔离故障，异常正文不进入报告
            call.update(status="error", error=safe_error(exc))
            row.update(status="error", reason="tool_error", error=call["error"])
        call["duration_ms"] = round((perf_counter() - start) * 1000, 3)
        calls.append(call)
    row["table_calls"], row["table_hits"] = calls, hits
    row["tool_results"]["query_table"] = {
        "status": "error" if any(c["status"] == "error" for c in calls) else "ok",
        "calls": len(calls), "completed_calls": sum(c["status"] == "ok" for c in calls)}
    fields = list(dict.fromkeys(annotation.get("inspect_fields", [])
                               + annotation.get("missing_fields", [])))
    row["table_observation"] = {
        "scope": "tool_only_not_agent_correct", "rows_returned": len(hits),
        "expected_empty": annotation.get("expect_empty"),
        "empty_observed": not hits if all(c["status"] == "ok" for c in calls) else None,
        "fields": [{"material_id": hit.get("material_id"), "source_url": hit.get("source_url"),
                    "values": {field: field_observation(hit, field) for field in fields}}
                   for hit in hits]}
    targets = annotation.get("table_targets") or [
        {"source_url": url} for url in dict.fromkeys(q["source_urls"])]
    if q["expected_behavior"] == "answer" and targets:
        row["table_scoring_basis"] = "exact_fields" if annotation.get("table_targets") else "source_url"
        row["table_metrics"] = table_metrics(hits, targets)
        if row["status"] != "error" and "metrics" not in row:
            row["reason"] = "table_targets_found" if row["table_metrics"]["all_found"] else "table_targets_missed"


def evaluate_agent(row, q):
    row["manual_judge"] = {"status": "required", "expected_behavior": q["expected_behavior"],
                           "answer_points": q["answer_points"],
                           "checks": ["behavior", "answer_semantics", "citation_entailment"]}
    try:
        result = run_agent(q["question"], q.get("history", []))
        answer, sources = result["answer"], result["sources"]
        if not isinstance(answer, str) or not isinstance(sources, list):
            raise TypeError
        row["agent_result"] = {"answer": answer, "sources": sources,
                               "tool_calls": result.get("tool_calls")}
        cited = set(re.findall(r"\[(\d+)\]", answer))
        available = {str(s["citation_id"]) for s in sources if s.get("citation_id") is not None
                     and isinstance(s.get("url"), str) and s["url"].startswith(("http://", "https://"))}
        links = set(re.findall(r"https?://[^\s)）,，、;；。！？：:\"'<>\[\]【】]+", answer))
        source_links = {s.get("url") for s in sources}
        row["citation_closure"] = {"scope": "syntax_only_not_semantic_quality",
                                   "closed": not (cited - available or links - source_links),
                                   "dangling_ids": sorted(cited - available),
                                   "unknown_urls": sorted(links - source_links)}
        names = result.get("tool_call_names")
        verified = isinstance(names, list) and all(isinstance(n, str) for n in names)
        row["required_tools_observation"] = {
            "status": "observed" if verified else "unverified_count_only",
            "required": q.get("required_tools", []), "observed_names": names if verified else None,
            "missing": sorted(set(q.get("required_tools", [])) - set(names)) if verified else None}
        row["reason"] = "manual_judge_required"
    except Exception as exc:  # noqa: BLE001 -- 批量评测隔离故障，异常正文不进入报告
        row.update(status="error", reason="agent_error", error=safe_error(exc))


def evaluate_question(q: dict, annotation: dict | None, top_k: int,
                      settings: RetrievalSettings, *, mode="tool") -> dict:
    """保留旧的四参数接口；未标注的表格题不会隐式改走 search。"""
    if mode not in {"tool", "rag", "agent"}:
        raise ValueError("未知评测模式")
    annotation = annotation or {}
    start = perf_counter()
    required = list(dict.fromkeys(q.get("required_tools") or ["search"]))
    row = {"qid": q["qid"], "domain": q["domain"], "tags": q["tags"],
           "question": q["question"], "expected_behavior": q["expected_behavior"],
           "source_urls": q["source_urls"], "targets": annotation.get("targets", []),
           "query": q["question"] if mode == "agent" else annotation.get("query", q["question"]),
           "history": q.get("history", []), "status": "ok", "mode": mode,
           "required_tools": required, "tool_results": {}, "incomplete_reasons": [],
           "table_queries": annotation.get("table_queries", []) if "query_table" in required else [],
           "reason": "behavior_requires_agent_evaluation"}
    if mode == "agent":
        evaluate_agent(row, q)
    else:
        if q.get("history") and "query" not in annotation:
            row["incomplete_reasons"].append("history_requires_explicit_query")
        for tool in required:
            issue = None
            if tool not in {"search", "query_table"}:
                issue = "unsupported_tool"
            elif tool == "query_table" and mode == "rag":
                issue = "table_not_in_rag_mode"
            elif tool == "query_table" and not annotation.get("table_queries"):
                issue = "missing_table_queries"
            elif q.get("history") and "query" not in annotation:
                issue = "history_requires_explicit_query"
            if issue:
                row["tool_results"][tool] = {"status": "incomplete", "reason": issue,
                                             "calls": 0, "completed_calls": 0}
                if issue not in row["incomplete_reasons"]:
                    row["incomplete_reasons"].append(issue)
            elif tool == "search":
                evaluate_search(row, q, annotation, top_k, settings)
                row["tool_results"][tool]["reason"] = row["reason"]
            else:
                evaluate_table(row, q, annotation)
                row["tool_results"][tool]["reason"] = (
                    "tool_error" if row["tool_results"][tool]["status"] == "error" else
                    "table_targets_found" if row.get("table_metrics", {}).get("all_found") else
                    "table_targets_missed" if "table_metrics" in row else "tool_observation_only")
        if len(required) > 1 and row["status"] == "ok":
            row["reason"] = "mixed_tool_observations"
        if row["incomplete_reasons"] and row["status"] != "error":
            row.update(status="incomplete", reason=row["incomplete_reasons"][0])
    row["duration_ms"] = round((perf_counter() - start) * 1000, 3)
    return row


def average_metrics(values):
    return {key: sum(v[key] for v in values) / len(values) if values else None
            for key in ("hit", "recall", "all_found", "mrr")}


def summarize(rows: list[dict]) -> dict:
    scored = [r for r in rows if "metrics" in r]
    result = {"total": len(rows), "scored_answers": len(scored),
              "errors": sum(r["status"] == "error" for r in rows),
              "skipped": sum(r["status"] == "skipped" for r in rows),
              "incomplete": sum(r["status"] == "incomplete" for r in rows),
              "fragment_annotated": sum(r.get("scoring_basis") == "fragment" for r in rows),
              "reasons": dict(Counter(r["reason"] for r in rows)), "stages": {}}
    durations = [r["duration_ms"] for r in rows if "duration_ms" in r]
    result["average_duration_ms"] = sum(durations) / len(durations) if durations else None
    result["coverage"] = {"scope": "execution_coverage_not_accuracy", "total": len(rows),
                          "complete": sum(r["status"] == "ok" for r in rows),
                          "incomplete": result["incomplete"], "errors": result["errors"],
                          "with_incomplete_annotation": sum(bool(r.get("incomplete_reasons")) for r in rows)}
    for stage in STAGES:
        result["stages"][stage] = {basis: average_metrics([r["metrics"][stage][basis] for r in scored])
                                   for basis in ("source", "target")}
    result["tools"] = {}
    for tool in sorted({t for r in rows if r.get("mode") != "agent" for t in r.get("required_tools", [])}):
        required = [r for r in rows if r.get("mode") != "agent" and tool in r.get("required_tools", [])]
        outcomes = [r["tool_results"].get(tool, {}) for r in required]
        attempted = sum(o.get("calls", 0) > 0 for o in outcomes)
        result["tools"][tool] = {
            "required_questions": len(required), "attempted_questions": attempted,
            "completed_questions": sum(o.get("status") == "ok" for o in outcomes),
            "incomplete_questions": sum(o.get("status") == "incomplete" for o in outcomes),
            "error_questions": sum(o.get("status") == "error" for o in outcomes),
            "attempted_calls": sum(o.get("calls", 0) for o in outcomes),
            "completed_calls": sum(o.get("completed_calls", 0) for o in outcomes),
            "coverage": attempted / len(required) if required else None}
    table_rows = [r for r in rows if "table_metrics" in r]
    result["table"] = {"scored_answers": len(table_rows),
                       "metrics": average_metrics([r["table_metrics"] for r in table_rows]),
                       "observation_only": sum("table_calls" in r and "table_metrics" not in r for r in rows),
                       "by_kind": {}}
    for kind in ("course", "material"):
        required = [r for r in rows if r.get("mode") != "agent" and
                    any(c["kind"] == kind for c in r.get("table_queries", []))]
        selected = [r for r in required if any(c["query"]["kind"] == kind for c in r.get("table_calls", []))]
        calls = [c for r in selected for c in r["table_calls"] if c["query"]["kind"] == kind]
        result["table"]["by_kind"][kind] = {
            "required_questions": len(required), "attempted_questions": len(selected),
            "coverage": len(selected) / len(required) if required else None,
            "attempted_calls": len(calls), "completed_calls": sum(c["status"] == "ok" for c in calls),
            "error_calls": sum(c["status"] == "error" for c in calls)}
    agents = [r for r in rows if r.get("mode") == "agent"]
    closures = [r["citation_closure"] for r in agents if "citation_closure" in r]
    result["agent"] = {"attempted": len(agents), "completed": sum(r["status"] == "ok" for r in agents),
                       "errors": sum(r["status"] == "error" for r in agents),
                       "reported_tool_calls": sum(r.get("agent_result", {}).get("tool_calls", 0)
                                                  for r in agents if type(r.get("agent_result", {}).get("tool_calls")) is int),
                       "citation_checks": len(closures),
                       "citation_closed": sum(c["closed"] for c in closures),
                       "required_tools_unverified": sum(r.get("required_tools_observation", {}).get("status")
                                                        == "unverified_count_only" for r in agents),
                       "manual_judge_required": len(agents), "manual_judge_completed": 0,
                       "behavior_accuracy": None, "answer_quality": None}
    return result


def write_markdown(report: dict, path: Path) -> None:
    summary, k = report["summary"], report["config"]["top_k"]

    def percentage(value):
        return "N/A" if value is None else f"{value:.1%}"

    lines = ["# 评测报告", "", f"时间：{report['created_at']}", "",
             (f"路线：{report['config'].get('mode', 'tool')}；题目 {summary['total']}；"
              f"RAG 应答分母 {summary['scored_answers']}；错误 {summary['errors']}；"
              f"incomplete {summary['incomplete']}。"), "",
             "## 执行覆盖（不是准确率）", "",
             "| 工具 | 所需题目分母 | 尝试题目 | 完成题目 | incomplete | 错误 | 调用/完成 | 覆盖率 |",
             "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    for tool, stats in summary["tools"].items():
        lines.append(f"| {tool} | {stats['required_questions']} | {stats['attempted_questions']} | "
                     f"{stats['completed_questions']} | {stats['incomplete_questions']} | "
                     f"{stats['error_questions']} | {stats['attempted_calls']}/{stats['completed_calls']} | "
                     f"{percentage(stats['coverage'])} |")
    lines += ["", "## RAG search（不含表格/Agent）", "",
              f"| 阶段 | 来源 Hit@{k} | 目标 Hit@{k} | 目标 Recall@{k} | 全部目标齐全 | MRR |",
              "| --- | --- | --- | --- | --- | --- |"]
    for stage, label in (("before", "重排前"), ("hits", "最终结果")):
        values = summary["stages"][stage]
        lines.append(f"| {label} | {percentage(values['source']['hit'])} | "
                     f"{percentage(values['target']['hit'])} | {percentage(values['target']['recall'])} | "
                     f"{percentage(values['target']['all_found'])} | {percentage(values['target']['mrr'])} |")
    table = summary["table"]
    lines += ["", "## query_table（独立分母，无 RAG stage）", "",
              (f"表格应答分母 {table['scored_answers']}；目标命中 {percentage(table['metrics']['hit'])}；"
               f"目标召回 {percentage(table['metrics']['recall'])}；全部目标齐全 "
               f"{percentage(table['metrics']['all_found'])}；仅工具观察 {table['observation_only']}。"),
              "缺字段、无数据及拒答题仅观察工具，不代表 Agent 拒答正确。"]
    for kind, stats in table["by_kind"].items():
        lines.append(f"- {kind}：所需题目分母 {stats['required_questions']}；尝试 "
                     f"{stats['attempted_questions']} 题；覆盖 {percentage(stats['coverage'])}；调用 "
                     f"{stats['attempted_calls']}，完成 {stats['completed_calls']}，错误 {stats['error_calls']}。")
    agent = summary["agent"]
    lines += ["", "## Agent（生成模型额度；人工语义判定）", "",
              (f"尝试 {agent['attempted']}；错误 {agent['errors']}；引用语法闭包 "
               f"{agent['citation_closed']}/{agent['citation_checks']}；工具名未验证 "
               f"{agent['required_tools_unverified']}；待人工 judge {agent['manual_judge_required']}。"),
              "行为准确率/答案语义质量：N/A；不以 answer_points 关键词命中替代语义判定。", "",
              "## 可追溯性", "",
              "请求后端不等于实际后端；缺少运行时 observation 时标 unverified。",
              "clean 文件/题集指纹不是数据库快照；DB 快照默认不采集。"]
    for ignored in report.get("ignored_targets", []):
        lines.append(f"- 忽略标注：{ignored['qid']}（{Path(ignored['file']).name}，未知 qid）。")
    lines += ["", "| qid | 状态 | RAG依据 | 表格依据 | 原因 | 耗时 ms |",
              "| --- | --- | --- | --- | --- | --- |"]
    for row in report["questions"]:
        qid = row["qid"].replace("|", "\\|").replace("\n", " ")
        lines.append(f"| {qid} | {row['status']} | {row.get('scoring_basis', '不评分')} | "
                     f"{row.get('table_scoring_basis', '不评分')} | {row['reason']} | "
                     f"{row.get('duration_ms', 'N/A')} |")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def fingerprint(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git_info():
    try:
        revision = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True,
                                  text=True, timeout=5, check=True).stdout.strip()
        status = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, capture_output=True,
                                text=True, timeout=5, check=True).stdout.splitlines()
        return {"revision": revision, "dirty": bool(status), "status": status}
    except (OSError, subprocess.SubprocessError):
        return {"revision": None, "dirty": None, "status": []}


def revision() -> str | None:
    return git_info()["revision"]


def database_snapshot():
    """显式选择时，只读取知识表计数和行哈希，不读取账号/凭据表。"""
    from core.db import connect

    tables = ("documents", "chunks", "course_catalog", "material_catalog", "course_offerings")
    counts = {}
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        for name in tables:
            cur.execute("SELECT to_regclass(%s)", (name,))
            if cur.fetchone()[0] is None:
                counts[name] = {"status": "absent"}
                continue
            # 表名固定白名单；所有原始字段留在 DB 内，结果只含计数和哈希。
            cur.execute(f"SELECT count(*), md5(COALESCE(string_agg(h, '' ORDER BY h), '')) "
                        f"FROM (SELECT md5(to_jsonb(t)::text) AS h FROM {name} t) rows")
            count, digest = cur.fetchone()
            counts[name] = {"count": count, "rows_md5": digest}
    return {"status": "collected", "scope": "knowledge_tables_only",
            "algorithm": "md5_of_sorted_row_md5", "tables": counts,
            "sha256": hashlib.sha256(json.dumps(counts, sort_keys=True).encode()).hexdigest()}


def package_versions():
    versions = {}
    for name in ("pku-all-in-one", "openai", "psycopg", "langgraph", "sentence-transformers", "transformers"):
        try:
            versions[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            versions[name] = None
    return versions


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--questions", type=Path, default=ROOT / "eval/questions.jsonl")
    parser.add_argument("--targets", type=Path, action="append", help="独立标注文件，可重复；默认自动发现")
    parser.add_argument("--strict-targets", action="store_true", help="额外未知 qid 立即报错，默认报告忽略项")
    parser.add_argument("--mode", choices=("tool", "rag", "agent"), default="tool")
    parser.add_argument("--db-snapshot", action="store_true", help="显式读取知识表计数/哈希（连接真实 DB）")
    parser.add_argument("--output", type=Path, help="独立 JSON 报告路径")
    parser.add_argument("--top-k", type=int, default=3)
    parser.add_argument("--domain", help="仅评测指定域")
    args = parser.parse_args(argv)
    try:
        if not 1 <= args.top_k <= 50:
            raise ValueError("top-k 必须为 1–50")
        questions = load_questions(args.questions)
        targets, target_paths, ignored = discover_targets(questions, args.targets, strict=args.strict_targets)
        protected = {args.questions.resolve(), *(p.resolve() for p in target_paths)}
        if args.output and (args.output.suffix.lower() != ".json"
                            or args.output.resolve() in protected
                            or args.output.with_suffix(".md").resolve() == ROOT / "eval/README.md"):
            raise ValueError("output 必须为独立的 .json 报告路径")
        settings = RetrievalSettings.from_env() if args.mode != "agent" else RetrievalSettings()
        selected = [q for q in questions if not args.domain or q["domain"] == args.domain]
        if not selected:
            raise ValueError("筛选后没有题目")
    except (OSError, ValueError, TypeError, RetrievalError) as exc:
        parser.exit(2, f"评测输入/配置错误：{exc}\n")
    if args.mode == "agent":
        print("警告：agent 路线将调用真实 run_agent，消耗生成模型额度；语义质量需人工 judge。", flush=True)
    for item in ignored:
        print(f"忽略标注 unknown qid：{item['qid']}（{Path(item['file']).name}）", flush=True)
    snapshot = {"status": "not_collected", "reason": "requires_explicit_db_snapshot_flag"}
    if args.db_snapshot:
        try:
            snapshot = database_snapshot()
        except Exception as exc:  # noqa: BLE001 -- 批量评测隔离故障，异常正文不进入报告
            snapshot = {"status": "error", "error": safe_error(exc)}
    rows = []
    for q in selected:
        row = evaluate_question(q, targets.get(q["qid"]), args.top_k, settings, mode=args.mode)
        rows.append(row)
        print(f"{q['qid']}: {row['status']} / {row['reason']}", flush=True)
    now, git = datetime.now(UTC), git_info()
    config = settings.public_config()
    config["retrieval_mode"] = config.pop("mode")
    config.pop("rerank_backend", None)
    report = {"format_version": 2, "created_at": now.isoformat(), "git_revision": git["revision"],
              "git": git, "python_version": sys.version.split()[0], "package_versions": package_versions(),
              "questions_sha256": fingerprint(args.questions),
              "targets_sha256": {report_path(p): fingerprint(p) for p in target_paths},
              "ignored_targets": ignored,
              "annotation_coverage": {"questions": len(selected),
                                      "annotated": sum(q["qid"] in targets for q in selected),
                                      "history_explicit_query": sum(bool(q.get("history")) and
                                                                    "query" in targets.get(q["qid"], {})
                                                                    for q in selected)},
              "config": {**config, "mode": args.mode, "top_k": args.top_k, "domain": args.domain,
                         "generation_model_requested": args.mode == "agent",
                         "embedding_model_requested": os.getenv("EMBEDDING_API_MODEL", "BAAI/bge-m3")},
              "clean_data_sha256": {report_path(p): fingerprint(p)
                                    for p in sorted((ROOT / "data/clean").rglob("*.jsonl"))},
              "database_snapshot": snapshot,
              "fingerprint_scope": "dataset_and_clean_files_are_not_database_snapshot",
              "retrieval_code_sha256": {
                  report_path(p): fingerprint(p)
                  for folder in ("server/retrieval", "server/agent", "core/config", "core/embeddings", "core/llm", "core/db", "eval")
                  for p in sorted((ROOT / folder).glob("*.py"))},
              "summary": summarize(rows),
              "by_domain": {d: summarize([r for r in rows if r["domain"] == d])
                            for d in sorted({r["domain"] for r in rows})},
              "by_tag": {t: summarize([r for r in rows if t in r["tags"]])
                         for t in sorted({t for r in rows for t in r["tags"]})}, "questions": rows}
    report["dataset_sha256"] = hashlib.sha256(json.dumps(
        {"questions": report["questions_sha256"], "targets": sorted(report["targets_sha256"].values())},
        sort_keys=True).encode()).hexdigest()
    output = args.output or ROOT / "eval/results" / now.strftime("%Y%m%dT%H%M%S%fZ.json")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                      encoding="utf-8")
    write_markdown(report, output.with_suffix(".md"))
    print(f"覆盖（非准确率）：{report['summary']['coverage']}")
    print(f"报告：{output}")
    return 1 if report["summary"]["errors"] or report["summary"]["incomplete"] or snapshot["status"] == "error" else 0


if __name__ == "__main__":
    raise SystemExit(main())

"""一键评测真实检索链路：python -m eval.run --help。"""

import argparse
import hashlib
import json
import subprocess
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter

from core.config import ROOT
from server.retrieval.search import search_with_trace
from server.retrieval.settings import RetrievalSettings
from server.retrieval.types import RetrievalError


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
                or not isinstance(q.get("expected_behavior"), str)
                or q["expected_behavior"] not in {"answer", "refusal", "clarify"}):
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
                or any(not isinstance(t, str) for t in q["required_tools"])):
            raise ValueError(f"{qid}: required_tools 必须是文本数组")
        if "history" in q and (not isinstance(q["history"], list) or any(
                not isinstance(m, dict) or m.get("role") not in {"user", "assistant", "system"}
                or not isinstance(m.get("content"), str) for m in q["history"])):
            raise ValueError(f"{qid}: history 消息格式无效")
    return questions


def load_targets(path: Path | None, questions: list[dict]) -> dict:
    """片段标注独立存放，保持契约⑤问题文件原样。"""
    targets, known = {}, {q["qid"] for q in questions}
    for row in read_jsonl(path) if path else []:
        qid = row.get("qid")
        if not isinstance(qid, str) or qid not in known or qid in targets:
            raise ValueError("片段标注包含未知或重复 qid")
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
        targets[qid] = row
    return targets


def metrics(hits: list[dict], targets: list[dict]) -> dict:
    """每个 target 内各条件同时满足；多个 target 表示多个必要证据。"""
    ranks = []
    for target in targets:
        ranks.append(next((rank for rank, hit in enumerate(hits, 1)
                           if all((value in hit.get("text", "") if key == "text"
                                   else hit.get(key) == value)
                                  for key, value in target.items())), None))
    found = [r for r in ranks if r is not None]
    return {"hit": bool(found), "recall": len(found) / len(targets),
            "all_found": len(found) == len(targets),
            "mrr": 1 / min(found) if found else 0.0, "target_ranks": ranks}


def evaluate_question(q: dict, annotation: dict, top_k: int,
                      settings: RetrievalSettings) -> dict:
    start = perf_counter()
    row = {"qid": q["qid"], "domain": q["domain"], "tags": q["tags"],
           "question": q["question"], "expected_behavior": q["expected_behavior"],
           "source_urls": q["source_urls"], "targets": annotation.get("targets", []),
           "query": annotation.get("query", q["question"]), "status": "ok"}
    tools = q.get("required_tools", [])
    if (tools and any(tool != "search" for tool in tools)) or (
            q.get("history") and "query" not in annotation):
        row.update(status="skipped", reason="unsupported_tool_or_history")
        return row
    trace = {}
    try:
        trace = search_with_trace(row["query"], top_k, {"domain": q["domain"]}, settings=settings)
    except RetrievalError as exc:
        trace = getattr(exc, "trace", {})
        row.update(status="error", reason="tool_error",
                   error={"code": exc.code, "retryable": exc.retryable})
    row["duration_ms"] = round((perf_counter() - start) * 1000, 3)
    row["trace"] = trace
    if q["expected_behavior"] != "answer":
        row.setdefault("reason", "behavior_requires_agent_evaluation")
        return row
    sources = [{"source_url": url} for url in dict.fromkeys(q["source_urls"])]
    fragments = annotation.get("targets", [])
    row["scoring_basis"] = "fragment" if fragments else "source_url"
    row["metrics"] = {}
    for stage in ("dense", "keyword", "merged", "candidates", "before", "hits"):
        hits = trace.get(stage, [])
        row["metrics"][stage] = {
            "source": metrics(hits, sources),
            "target": metrics(hits, fragments or sources),
        }
    if row["status"] != "error":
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
    return row


def summarize(rows: list[dict]) -> dict:
    scored = [r for r in rows if "metrics" in r]
    result = {"total": len(rows), "scored_answers": len(scored),
              "errors": sum(r["status"] == "error" for r in rows),
              "skipped": sum(r["status"] == "skipped" for r in rows),
              "fragment_annotated": sum(r.get("scoring_basis") == "fragment" for r in rows),
              "reasons": dict(Counter(r["reason"] for r in rows)), "stages": {}}
    durations = [r["duration_ms"] for r in rows if "duration_ms" in r]
    result["average_duration_ms"] = sum(durations) / len(durations) if durations else None
    for stage in ("dense", "keyword", "merged", "candidates", "before", "hits"):
        result["stages"][stage] = {
            basis: {key: (sum(r["metrics"][stage][basis][key] for r in scored) / len(scored)
                          if scored else None) for key in ("hit", "recall", "all_found", "mrr")}
            for basis in ("source", "target")
        }
    return result


def write_markdown(report: dict, path: Path) -> None:
    summary, k = report["summary"], report["config"]["top_k"]

    def percentage(value):
        return "N/A" if value is None else f"{value:.1%}"

    lines = ["# 检索评测", "", f"时间：{report['created_at']}", "",
             (f"题目 {summary['total']}；应答评分 {summary['scored_answers']}；"
             f"片段标注 {summary['fragment_annotated']}；工具错误 {summary['errors']}；"
             f"跳过 {summary['skipped']}。"), "",
             "拒答/澄清仅记录检索结果，不计入命中率，也不判定 Agent 行为。", "",
             f"| 阶段 | 来源 Hit@{k} | 目标 Hit@{k} | 目标 Recall@{k} | 全部目标齐全 | MRR |",
             "| --- | --- | --- | --- | --- | --- |"]
    for stage, label in (("before", "重排前"), ("hits", "最终结果")):
        values = summary["stages"][stage]
        lines.append(f"| {label} | {percentage(values['source']['hit'])} | "
                     f"{percentage(values['target']['hit'])} | "
                     f"{percentage(values['target']['recall'])} | "
                     f"{percentage(values['target']['all_found'])} | "
                     f"{percentage(values['target']['mrr'])} |")
    lines += ["", "目标优先使用片段标注，无片段标注时使用来源 URL；混合口径请看逐题评分依据。",
              "", "| qid | 评分依据 | 重排前 | 最终 | 原因 | 耗时 ms |", "| --- | --- | --- | --- | --- | --- |"]
    for row in report["questions"]:
        m = row.get("metrics", {})
        before = str(m["before"]["target"]["hit"]) if m else "N/A"
        after = str(m["hits"]["target"]["hit"]) if m else "N/A"
        qid = row["qid"].replace("|", "\\|").replace("\n", " ")
        lines.append(f"| {qid} | {row.get('scoring_basis', '不评分')} | {before} | {after} | "
                     f"{row['reason']} | {row.get('duration_ms', 'N/A')} |")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def fingerprint(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def revision() -> str | None:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True,
                              text=True, timeout=5, check=True).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--questions", type=Path, default=ROOT / "eval/questions.jsonl")
    parser.add_argument("--targets", type=Path, help="独立片段标注 JSONL；不提供时仅检查来源 URL")
    parser.add_argument("--output", type=Path, help="报告 JSON 路径；默认 eval/results/<UTC时间>.json")
    parser.add_argument("--top-k", type=int, default=3)
    parser.add_argument("--domain", help="仅评测指定域")
    args = parser.parse_args(argv)
    try:
        if not 1 <= args.top_k <= 50:
            raise ValueError("top-k 必须为 1–50")
        if args.output and (args.output.suffix.lower() != ".json" or
                            args.output.resolve() in {args.questions.resolve(),
                                                      args.targets.resolve() if args.targets else None}):
            raise ValueError("output 必须为独立的 .json 报告路径")
        questions = load_questions(args.questions)
        targets = load_targets(args.targets, questions)
        settings = RetrievalSettings.from_env()
        selected = [q for q in questions if not args.domain or q["domain"] == args.domain]
        if not selected:
            raise ValueError("筛选后没有题目")
    except (OSError, ValueError, TypeError, RetrievalError) as exc:
        parser.exit(2, f"评测输入/配置错误：{exc}\n")
    rows = []
    for q in selected:
        row = evaluate_question(q, targets.get(q["qid"], {}), args.top_k, settings)
        rows.append(row)
        print(f"{q['qid']}: {row['status']} / {row['reason']}", flush=True)
    now = datetime.now(UTC)
    report = {"format_version": 1, "created_at": now.isoformat(), "git_revision": revision(),
              "questions_sha256": fingerprint(args.questions),
              "targets_sha256": fingerprint(args.targets) if args.targets else None,
              "config": {**settings.public_config(), "top_k": args.top_k,
                         "domain": args.domain, "embedding_model": "BAAI/bge-m3"},
              "clean_data_sha256": {str(p.relative_to(ROOT)): fingerprint(p)
                                    for p in sorted((ROOT / "data/clean").rglob("*.jsonl"))},
              "retrieval_code_sha256": {
                  str(p.relative_to(ROOT)): fingerprint(p)
                  for folder in ("server/retrieval", "core/embeddings", "eval")
                  for p in sorted((ROOT / folder).glob("*.py"))},
              "summary": summarize(rows),
              "by_domain": {d: summarize([r for r in rows if r["domain"] == d])
                            for d in sorted({r["domain"] for r in rows})},
              "by_tag": {t: summarize([r for r in rows if t in r["tags"]])
                         for t in sorted({t for r in rows for t in r["tags"]})}, "questions": rows}
    output = args.output or ROOT / "eval/results" / now.strftime("%Y%m%dT%H%M%S%fZ.json")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                      encoding="utf-8")
    write_markdown(report, output.with_suffix(".md"))
    summary = report["summary"]
    for stage in ("before", "hits"):
        print(f"{stage} Hit@{args.top_k}: {summary['stages'][stage]['target']['hit']}")
    print(f"报告：{output}")
    return 1 if summary["errors"] or summary["skipped"] else 0


if __name__ == "__main__":
    raise SystemExit(main())

"""小样本：搜索 → 清洗 → RAG 基线切片 → 入库前置校验；不调用向量服务或数据库。"""

import argparse
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

from crawler.treehole.client import Client, LoginError, load_session, session_path
from crawler.treehole.threads import search_threads, thread
from pipeline.treehole.clean import make_document
from scripts.treehole_chunks import prepare_chunks
from scripts.treehole_review import Reviewer
from server.retrieval.ingest import _prepare


def dump_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def candidates(client, keywords, limit, max_comments, synthetic, target, max_posts, max_pages,
               progress, failures):
    seen, exhausted = set(), set()
    for page in range(1, (max_pages if target else 1) + 1):
        for number, keyword in enumerate(keywords, 1):
            if keyword in exhausted:
                continue
            if synthetic:
                items = [{"pid": number, "post": {
                    "text": f"【合成演示】{keyword}遇到问题应该找哪里确认？", "timestamp": 1700000000},
                    "comments": {"items": [{"text": "建议核对官方通知；这只是个人经验。"}],
                                 "complete": True, "reason": None}}] if page == 1 else []
                exhausted.add(keyword)
            elif target:
                try:
                    result = client.search(keyword, page=page, limit=limit)
                    progress["search_pages"] += 1
                    items = result["items"]
                    total = result.get("total")
                    if not items or (isinstance(total, int) and page * limit >= total):
                        exhausted.add(keyword)
                except LoginError:
                    failures.append({"keyword": keyword, "reason": "search_failed"})
                    exhausted.add(keyword)
                    continue
            else:
                try:
                    result = search_threads(client, keyword, limit, max_comments)
                    items = result["threads"]
                    failures.extend({"keyword": keyword, **f} for f in result["failures"])
                except LoginError:
                    failures.append({"keyword": keyword, "reason": "search_failed"})
                    continue
            for item in items:
                try:
                    pid = int(item["pid"])
                    if pid in seen:
                        continue
                    if target and progress["scanned_posts"] >= max_posts:
                        progress["stop_reason"] = "max_posts"
                        return
                    seen.add(pid)
                    progress["scanned_posts"] += 1
                    if target and not synthetic:
                        item = thread(client, pid, max_comments)
                    yield keyword, item
                except (LoginError, ValueError, KeyError, TypeError):
                    failures.append({"keyword": keyword, "reason": "thread_unavailable"})
            if len(exhausted) == len(set(keywords)):
                progress["stop_reason"] = "source_exhausted"
                # 当前页其他关键词可能尚未处理，因此循环自然结束后才返回。
        if len(exhausted) == len(set(keywords)):
            progress["stop_reason"] = "source_exhausted"
            return
    progress["stop_reason"] = "page_limit" if target else "sample_complete"


def run(output, keywords, limit=2, max_comments=10, synthetic=False, review=False,
        target_chunks=None, max_posts=30, max_pages=10):
    output = Path(output).expanduser().resolve()
    root = Path(__file__).resolve().parents[1]
    if output.is_relative_to(root) or output.exists():
        raise ValueError("输出必须为仓库外尚不存在的目录，避免入 Git 或覆盖旧样本")
    if not 1 <= limit <= 3 or not 1 <= max_comments <= 40:
        raise ValueError("演示每词限1–3帖、每帖限1–40条评论")
    if target_chunks is not None and (not review or not 1 <= target_chunks <= 100):
        raise ValueError("目标模式需要 --review，target-chunks范围1–100")
    if not keywords or not 1 <= max_posts <= 100 or not 1 <= max_pages <= 50:
        raise ValueError("关键词不能为空，max-posts范围1–100，max-pages范围1–50")
    reviewer = Reviewer() if review else None
    client = None
    if not synthetic:
        client = Client()
        client.token = load_session(session_path())
        if not client.token or client.status().get("success") is not True:
            raise LoginError("请先运行 crawler.treehole login")
    output.mkdir(parents=True)
    raw_dir = output / "raw"
    raw_dir.mkdir()
    documents, chunks, logs, failures, seen, reviews = [], [], [], [], set(), []
    seen_texts = set()
    progress = {"scanned_posts": 0, "search_pages": 0, "stop_reason": None}
    for keyword, item in candidates(client, keywords, limit, max_comments, synthetic,
                                    target_chunks, max_posts, max_pages, progress, failures):
        pid = item["pid"]
        if pid in seen:
            continue
        seen.add(pid)
        fetched = datetime.now(UTC).isoformat()
        path = raw_dir / f"{pid}.json"
        dump_json(path, item)
        # 不猜测深链接路由；真实入口 + thread_id 可供本人登录后定位。
        source = client.base + "/ch/web/pc/index" if client else "https://example.test/treehole"
        logs.append({"url": source, "thread_id": pid, "fetched_at": fetched,
                     "saved_path": str(path),
                     "status": "success" if item["comments"]["complete"] else "partial",
                     "content_hash": hashlib.sha256(path.read_bytes()).hexdigest(),
                     "note": item["comments"]["reason"] or ""})
        try:
            doc = make_document(item, keyword, path, source, fetched)
            doc["extra"]["synthetic"] = synthetic
            if reviewer:
                verdict = reviewer(doc)
                reviews.append({"doc_id": doc["doc_id"], "keyword": keyword,
                                "model": reviewer.model, **verdict})
                if verdict["decision"] != "keep":
                    continue
                doc["extra"].update(review_status="llm_kept", human_reviewed=False,
                                    review_model=reviewer.model)
            doc_chunks = prepare_chunks(doc)
            if target_chunks:
                accepted = []
                for chunk in doc_chunks:
                    fingerprint = hashlib.sha256(chunk["text"].strip().encode()).hexdigest()
                    if fingerprint in seen_texts:
                        continue
                    verdict = reviewer({**doc, "content": chunk["text"]})
                    reviews.append({"doc_id": doc["doc_id"], "chunk_id": chunk["chunk_id"],
                                    "keyword": keyword, "model": reviewer.model, **verdict})
                    if verdict["decision"] != "keep":
                        continue
                    seen_texts.add(fingerprint)
                    chunk["extra"].update(review_status="llm_kept", human_reviewed=False)
                    accepted.append(chunk)
                    if len(chunks) + len(accepted) >= target_chunks:
                        break
                doc_chunks = accepted
                if not doc_chunks:
                    continue
            _prepare([doc], doc_chunks)
            documents.append(doc)
            chunks.extend(doc_chunks)
            if target_chunks and len(chunks) >= target_chunks:
                progress["stop_reason"] = "target_reached"
                break
        except ValueError:
            failures.append({"keyword": keyword, "pid": pid, "reason": "clean_empty"})
    _prepare(documents, chunks)
    for name, records in (("documents", documents), ("chunks", chunks),
                          ("crawl_log", logs), ("reviews", reviews)):
        (output / f"{name}.jsonl").write_text(
            "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in records), encoding="utf-8")
    report = {"synthetic": synthetic, "keywords": keywords, "documents": len(documents),
              "chunks": len(chunks), "failures": failures,
              "target_chunks": target_chunks,
              "target_reached": len(chunks) >= target_chunks if target_chunks else None,
              "progress": progress,
              "limits": {"max_posts": max_posts, "max_pages_per_keyword": max_pages},
              "rag_preflight": "passed" if documents else "no_documents",
              "embedding": "not_run", "database": "not_used",
              "manual_review": "not_performed" if review else "pending",
              "llm_review": {"enabled": review, "reviewed": len(reviews),
                             "documents_kept": sum(r["decision"] == "keep" and "chunk_id" not in r
                                                   for r in reviews),
                             "chunks_kept": sum(r["decision"] == "keep" and "chunk_id" in r
                                                for r in reviews),
                             "unit": "document_and_chunk" if target_chunks else "document",
                             "kept": sum(r["decision"] == "keep" for r in reviews),
                             "dropped": sum(r["decision"] == "drop" for r in reviews),
                             "errors": sum(r["decision"] == "error" for r in reviews)},
              "handoff": "core.embeddings.embed_texts([c['text'] for c in chunks])",
              "warning": "access_required/restricted=true，当前共享检索会过滤；需RAG授权适配。"}
    dump_json(output / "report.json", report)
    preview = ["# 树洞清洗切片演示", "合成数据" if synthetic else "真实小样本，仅限内部演示",
               "尚未人工复核；社区讨论不能作为退课或放假时间的官方依据。"]
    for doc in documents:
        preview.extend([doc["content"], f"来源入口：{doc['source_url']}；帖子ID：{doc['extra']['thread_id']}"])
    (output / "preview.md").write_text("\n\n".join(preview), encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, help="仓库外的新目录（保存受限原文）")
    parser.add_argument("--keyword", action="append", help="可重复指定")
    parser.add_argument("--limit", type=int, default=2)
    parser.add_argument("--max-comments", type=int, default=10)
    parser.add_argument("--synthetic", action="store_true", help="不联网合成样例")
    parser.add_argument("--review", action="store_true", help="向配置的LLM发送清洗文本做自动初筛")
    parser.add_argument("--target-chunks", type=int, help="持续扫描直至得到n条逐块审核通过的chunk")
    parser.add_argument("--max-posts", type=int, default=30, help="最多读取的唯一帖子数")
    parser.add_argument("--max-pages", type=int, default=10, help="每个关键词最多搜索页数")
    args = parser.parse_args()
    try:
        report = run(args.output, args.keyword or ["校园网", "中期退课", "放假"],
                     args.limit, args.max_comments, args.synthetic, args.review,
                     args.target_chunks, args.max_posts, args.max_pages)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        if args.target_chunks:
            return 0 if report["target_reached"] else 2
        return 0 if report["documents"] else 1
    except (LoginError, ValueError, OSError, KeyError):
        print("演示失败：请检查登录、LLM配置及输出目录；未输出原文或认证响应。")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

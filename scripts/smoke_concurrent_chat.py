"""WP5 冒烟：检索/生成打桩后并发 POST /api/chat，观察成功率与耗时。

用法（仓库根目录，服务已在 8000 监听，或本脚本自起 TestClient）：

    python scripts/smoke_concurrent_chat.py

不依赖 Redis；仅打印摘要，退出码 0 表示全部成功。
压测打桩 Agent 上游，不打爆第三方 API。
"""

from __future__ import annotations

import os
import statistics
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from fastapi.testclient import TestClient

import server.agent.graph as agent_graph
from server.api.main import app

_URL = "https://dean.pku.edu.cn/web/notice_details.php?id=751"


def _fake_search(query, top_k=3, filters=None):
    return [{
        "text": "补退选分两个阶段：第一阶段候补抽签，第二阶段先到先得。",
        "chunk_id": "demo-001-c007", "doc_id": "demo-001",
        "heading": "选课通知", "title": "2026-2027学年第一学期本科生选课通知",
        "source_url": _URL, "section_path": "教务部 > 本科生选课",
        "score": 0.6332, "domain": "jiaowu-web", "department": "教务部",
        "category": "课程", "source_type": "official", "published_at": None,
        "fetched_at": "2026-10-03T14:42:19+00:00", "access_required": False,
    }]


def _fake_stream(messages):
    yield from ["补退选分两个阶段[1]。"]


agent_graph.search = _fake_search
agent_graph.chat_stream = _fake_stream


def _one(i: int) -> tuple[int, float, int]:
    t0 = time.perf_counter()
    with TestClient(app) as client:
        res = client.post(
            "/api/chat",
            json={"message": "补退选怎么操作？", "client_request_id": f"smoke-{i}"},
        )
        # 读完 body，避免未消费流
        _ = res.text
    elapsed = time.perf_counter() - t0
    return i, elapsed, res.status_code


def main() -> int:
    n = int(os.environ.get("SMOKE_CONCURRENCY", "20"))
    print(f"concurrency={n}（检索/生成已打桩）")
    latencies: list[float] = []
    codes: list[int] = []
    with ThreadPoolExecutor(max_workers=n) as pool:
        futs = [pool.submit(_one, i) for i in range(n)]
        for fut in as_completed(futs):
            _, elapsed, code = fut.result()
            latencies.append(elapsed)
            codes.append(code)
            print(f"  status={code} elapsed={elapsed:.2f}s")

    ok = sum(1 for c in codes if c == 200)
    limited = sum(1 for c in codes if c == 429)
    print(
        f"summary: ok={ok} rate_limited={limited} other={n - ok - limited} "
        f"p50={statistics.median(latencies):.2f}s "
        f"max={max(latencies):.2f}s"
    )
    # 允许部分 429（全局限流）；不允许 5xx / 挂死
    return 0 if ok + limited == n and ok > 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())

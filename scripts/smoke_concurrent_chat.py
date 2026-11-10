"""WP5 冒烟：MOCK 下并发 POST /api/chat，观察成功率与耗时。

用法（仓库根目录，服务已在 8000 监听，或本脚本自起 TestClient）：

    MOCK_LLM=1 MOCK_SEARCH=1 python scripts/smoke_concurrent_chat.py

不依赖 Redis；仅打印摘要，退出码 0 表示全部成功。
"""

from __future__ import annotations

import os
import statistics
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

os.environ.setdefault("MOCK_LLM", "1")
os.environ.setdefault("MOCK_SEARCH", "1")

from fastapi.testclient import TestClient  # noqa: E402

from server.api.main import app  # noqa: E402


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
    print(f"concurrency={n} MOCK_LLM={os.environ.get('MOCK_LLM')} MOCK_SEARCH={os.environ.get('MOCK_SEARCH')}")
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

"""BL-S-04 冒烟：打桩 Agent + 内存会话，并发 POST /api/chat。

用法（仓库根目录）：

    uv run python scripts/smoke_concurrent_chat.py

环境变量：
    SMOKE_CONCURRENCY  并发数，默认 20
    SMOKE_OUT          结果 JSON 路径（可选）

不连真库、不调真模型；允许部分 429，不允许 5xx。
"""

from __future__ import annotations

import json
import os
import secrets
import statistics
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime
from pathlib import Path

from _pytest.monkeypatch import MonkeyPatch
from fastapi.testclient import TestClient

from server.api.auth_tokens import create_access_token
from server.api.main import app
from tests.auth_fakes import MemoryStore


def _success(message, history=None, request_id="", user_context=None, *, deadline=None, stop=None):
    yield {"type": "token", "text": "补退选分两个阶段[1]。"}
    yield {
        "type": "sources",
        "items": [{
            "title": "2026-2027学年第一学期本科生选课通知",
            "source_url": "https://dean.pku.edu.cn/web/notice_details.php?id=751",
            "snippet": "补退选分两个阶段：第一阶段候补抽签，第二阶段先到先得。",
        }],
    }


def _refuse_db():
    raise OSError("冒烟禁止连接真实数据库")


def _one(i: int, headers: dict[str, str]) -> tuple[int, float, int]:
    t0 = time.perf_counter()
    with TestClient(app) as client:
        res = client.post(
            "/api/chat",
            headers=headers,
            json={"message": "补退选怎么操作？", "client_request_id": f"smoke-{i}"},
        )
        _ = res.text
    return i, time.perf_counter() - t0, res.status_code


def main() -> int:
    n = int(os.environ.get("SMOKE_CONCURRENCY", "20"))
    mp = MonkeyPatch()
    try:
        mp.setenv("APP_ENV", "ci")
        mp.setenv("JWT_SECRET", secrets.token_urlsafe(32))
        for target in (
            "server.api.main.db_connect",
            "server.api.sessions_repo.connect",
            "server.api.users_repo.connect",
            "core.db.connect",
        ):
            mp.setattr(target, _refuse_db)
        store = MemoryStore()
        store.install(mp)
        mp.setattr("server.api.agent_events.stream_reply", _success)

        user = store.create_user("smoke-user", "unused-hash")
        headers = {"Authorization": "Bearer " + create_access_token(user.id)}

        print(f"concurrency={n}（Agent 已打桩，内存会话，需登录）")
        latencies: list[float] = []
        codes: list[int] = []
        with ThreadPoolExecutor(max_workers=n) as pool:
            futs = [pool.submit(_one, i, headers) for i in range(n)]
            for fut in as_completed(futs):
                _, elapsed, code = fut.result()
                latencies.append(elapsed)
                codes.append(code)
                print(f"  status={code} elapsed={elapsed:.2f}s")

        ok = sum(1 for c in codes if c == 200)
        limited = sum(1 for c in codes if c == 429)
        other = n - ok - limited
        p50 = statistics.median(latencies) if latencies else 0.0
        mx = max(latencies) if latencies else 0.0
        summary = {
            "ran_at": datetime.now(UTC).isoformat(),
            "concurrency": n,
            "ok": ok,
            "rate_limited": limited,
            "other": other,
            "p50_s": round(p50, 3),
            "max_s": round(mx, 3),
            "status_codes": codes,
            "pass": ok + limited == n and ok > 0 and other == 0,
        }
        print(
            f"summary: ok={ok} rate_limited={limited} other={other} "
            f"p50={p50:.2f}s max={mx:.2f}s pass={summary['pass']}"
        )

        out = os.environ.get("SMOKE_OUT")
        if out:
            path = Path(out)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(f"wrote {path}")

        return 0 if summary["pass"] else 1
    finally:
        mp.undo()


if __name__ == "__main__":
    raise SystemExit(main())

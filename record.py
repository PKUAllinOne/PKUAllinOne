"""录制回放（docs/roles/06 §二 原则一）：真跑演示三问，把检索结果与生成流录成 fixtures。

前置：.env 两个 key 已填、pgvector 已起、已跑过 ingest（即冒险模式全链路可用）。
用法：uv run python record.py
之后 .env 里 MOCK_LLM=1 MOCK_SEARCH=1 即是放映模式（可重复稳定演示）。

注意（docs/roles/06 §二 mock 纪律）：q2 是拒答演示——录完建议手工打磨：
  - server/retrieval/fixtures/search/q2.json 的 chunks 置空（保持拒答画面干净）；
  - core/llm/fixtures/q2.stream.jsonl 的拒答措辞逐字校对。
"""

import json
import os
from datetime import datetime, timezone

os.environ["MOCK_LLM"] = "0"  # 录制必须用真实现（开关在调用时读 env，先改再干活）
os.environ["MOCK_SEARCH"] = "0"

from core.config import ROOT  # noqa: E402
from core.llm import chat_stream  # noqa: E402
from server.agent.prompts import render_context  # noqa: E402
from server.retrieval.search import search  # noqa: E402

SEARCH_FIXTURES = ROOT / "server" / "retrieval" / "fixtures" / "search"
LLM_FIXTURES = ROOT / "core" / "llm" / "fixtures"

# 演示脚本三问（docs/roles/06 §一）——问题文本同时是 fixtures 的匹配键，
# 现场演示请从网页上的问题按钮点选，保证与 fixtures 精确匹配。
QUESTIONS = [
    "补退选怎么操作？",
    "北大哪家食堂最好吃？",
    "大一下学期想退掉一门课，怎么办？",
]


def main() -> None:
    SEARCH_FIXTURES.mkdir(parents=True, exist_ok=True)
    LLM_FIXTURES.mkdir(parents=True, exist_ok=True)
    recorded = datetime.now(timezone.utc).isoformat(timespec="seconds")

    for i, q in enumerate(QUESTIONS, start=1):
        chunks = search(q, top_k=3)
        (SEARCH_FIXTURES / f"q{i}.json").write_text(
            json.dumps(
                {
                    "_meta": {
                        "mock": True,
                        "real": "pgvector 向量检索（server/retrieval/search.py）",
                        "owner": "开工后 RAG 架构岗接管替换",
                        "recorded_at": recorded,
                    },
                    "question": q,
                    "chunks": chunks,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

        messages = [
            {"role": "system", "content": "占位（record 不经 graph，直接用 render_context）"},
            {"role": "user", "content": q},
        ]
        tokens = []
        context = render_context(chunks)
        from server.agent.prompts import PROMPT_TEMPLATE  # noqa: E402

        messages[0]["content"] = PROMPT_TEMPLATE.format(chunks=context)
        for token in chat_stream(messages):
            tokens.append(token)

        lines = [
            json.dumps(
                {
                    "_meta": {
                        "mock": True,
                        "real": "DeepSeek 流式（core/llm/client.py）",
                        "owner": "开工后 Agent 与提示词岗接管替换",
                        "question": q,
                        "recorded_at": recorded,
                    }
                },
                ensure_ascii=False,
            )
        ]
        lines += [json.dumps({"text": t}, ensure_ascii=False) for t in tokens]
        (LLM_FIXTURES / f"q{i}.stream.jsonl").write_text(
            "\n".join(lines) + "\n", encoding="utf-8"
        )
        print(f"q{i} 录制完成：{len(chunks)} 条检索、{len(tokens)} 段生成")

    print("全部录制完成。提醒：q2 建议手工打磨（chunks 置空 + 拒答措辞逐字校对）。")


if __name__ == "__main__":
    main()

"""LangGraph 三节点固定流水线：retrieve → generate → format。

依赖方向（AGENTS.md 红线 #3）：agent → retrieval → core。
"""

from typing import TypedDict

from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph

from core.llm import chat_stream
from server.agent.prompts import PROMPT_TEMPLATE, render_context
from server.retrieval.search import search


class State(TypedDict):
    question: str
    chunks: list
    answer: str
    sources: list


def retrieve(state: State) -> dict:
    chunks = search(state["question"], top_k=3)
    return {"chunks": chunks}


def generate(state: State) -> dict:
    writer = get_stream_writer()
    context = render_context(state["chunks"])
    messages = [
        {"role": "system", "content": PROMPT_TEMPLATE.format(chunks=context)},
        {"role": "user", "content": state["question"]},
    ]
    tokens = []
    for token in chat_stream(messages):
        tokens.append(token)
        writer(("token", token))  # token 级流式：经 stream_mode="custom" 送到 api 层
    return {"answer": "".join(tokens)}


def format_node(state: State) -> dict:
    # sources：契约④必填 + 可选追溯字段；同一文档多块命中时按 url 去重
    seen: set[str] = set()
    sources = []
    for c in state["chunks"]:
        if c["source_url"] in seen:
            continue
        seen.add(c["source_url"])
        citation_id = str(len(sources) + 1)
        item = {
            "citation_id": citation_id,
            "title": c["title"],
            "url": c["source_url"],
            "snippet": c["text"][:80],
            # 检索层尚未统一给 source_type 时默认 official；有则透传（对接 feat/rag-baseline）
            "source_type": c.get("source_type") or "official",
        }
        for key in ("doc_id", "chunk_id", "section_path"):
            if c.get(key):
                item[key] = c[key]
        sources.append(item)
    return {"sources": sources}


def build_graph():
    g = StateGraph(State)
    g.add_node("retrieve", retrieve)
    g.add_node("generate", generate)
    g.add_node("format", format_node)
    g.add_edge(START, "retrieve")
    g.add_edge("retrieve", "generate")
    g.add_edge("generate", "format")
    g.add_edge("format", END)
    return g.compile()


graph = build_graph()

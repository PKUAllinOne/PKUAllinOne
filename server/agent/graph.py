"""LangGraph 四节点固定流水线：rewrite → retrieve → generate → format。

依赖方向（AGENTS.md 红线 #3）：agent → retrieval → core。
工具调用上限是结构性的：一次请求的检索条数有上限，不做无界重查。

rewrite / retrieve / format 都是无副作用的纯函数，便于脱离 Web 服务单测
（docs/roles/分工-Agent与提示词 §完成标准）。
"""

from __future__ import annotations

import logging
from typing import TypedDict

from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph

from core.llm import chat, chat_stream
from server.agent.prompts import build_messages, rewrite_messages
from server.agent.sources import group_by_source, to_sources
from server.retrieval.search import search

logger = logging.getLogger("server.agent.graph")

TOP_K = 3  # 单路检索条数
MAX_SOURCES = 4  # 一次回答最多拼几份资料


class State(TypedDict, total=False):
    question: str
    history: list
    search_query: str
    chunks: list
    answer: str
    sources: list


def rewrite(state: State) -> dict:
    """多轮指代补足：只有带历史时才多一次模型调用，改写失败回退原问题。"""
    question, history = state["question"], state.get("history")
    if not history:
        return {"search_query": question}
    try:
        rewritten = chat(rewrite_messages(question, history)).strip()
    except Exception:  # 改写只是加分项，不能因为它把整条问答搞挂
        logger.warning("query rewrite failed, fall back to original question", exc_info=True)
        return {"search_query": question}
    return {"search_query": rewritten or question}


def collect_hits(query: str) -> list[dict]:
    """检索官方资料。

    本期不接社区经验检索（树洞不采集，见 docs/roles/01 §4）；Plib 资料索引
    走 query_table(kind="material")，由 Agent 在工具层选择，不在这里混召回。
    """
    return list(search(query, top_k=TOP_K))


def retrieve(state: State) -> dict:
    query = state.get("search_query") or state["question"]
    return {"chunks": group_by_source(collect_hits(query))[:MAX_SOURCES]}


def generate(state: State) -> dict:
    writer = get_stream_writer()
    messages = build_messages(state["question"], state["chunks"], state.get("history"))
    tokens = []
    for token in chat_stream(messages):
        tokens.append(token)
        writer(("token", token))  # token 级流式：经 stream_mode="custom" 送到 API 层
    return {"answer": "".join(tokens)}


def format_node(state: State) -> dict:
    """只交实际被引用的资料；编号与正文 [N] 出自同一份 materials。"""
    return {"sources": to_sources(state["chunks"], state.get("answer", ""))}


def build_graph():
    g = StateGraph(State)
    g.add_node("rewrite", rewrite)
    g.add_node("retrieve", retrieve)
    g.add_node("generate", generate)
    g.add_node("format", format_node)
    g.add_edge(START, "rewrite")
    g.add_edge("rewrite", "retrieve")
    g.add_edge("retrieve", "generate")
    g.add_edge("generate", "format")
    g.add_edge("format", END)
    return g.compile()


graph = build_graph()

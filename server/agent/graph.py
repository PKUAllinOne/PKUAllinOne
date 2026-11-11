"""LangGraph 四节点固定流水线：rewrite → retrieve → generate → format。

依赖方向（AGENTS.md 红线 #3）：agent → retrieval → core。
工具调用上限是结构性的：一次请求最多两路检索（官方 + 社区），不做无界重查。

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

# 契约③的 search 默认只召回 official，社区经验必须显式带 filters 才查得到。
# 主观体验类问题才多走这一路，政策类问题不受影响，也省一次 embedding。
EXPERIENCE_HINTS = (
    "体验", "感受", "感觉", "推荐", "值不值", "卷不卷", "口碑", "攻略", "选课建议",
    "学长", "学姐", "同学", "大家", "树洞", "好不好", "怎么选", "怎么排",
)
EXPERIENCE_FILTERS = {"source_type": "community"}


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
    """两路检索、官方在前：Agent 和 record.py 共用，保证 fixtures 录的是线上真实路径。"""
    hits = list(search(query, top_k=TOP_K))
    if any(hint in query for hint in EXPERIENCE_HINTS):
        hits += search(query, top_k=TOP_K, filters=EXPERIENCE_FILTERS)
    # 稳定排序：官方一路在前、经验一路在后，各自保持检索给出的相关度顺序
    hits.sort(key=lambda hit: hit.get("source_type") != "official")
    return hits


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

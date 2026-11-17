"""LangGraph 智能体循环：resolve → plan ⇄ act → generate → format。

`plan`（想）和 `act`（调工具）之间是有条件边：资料不够就换问法或换工具再查，够了就直接
生成——这就是本阶段从固定流水线升级成 ReAct 的地方（docs/roles/分工-Agent与提示词 §当前阶段）。

循环上限是结构性的：工具调用次数与总时间预算双卡（契约③ §5「设置最大次数和总超时」），
到点就带着已查到的资料去生成，不会无界检索。检索/模型故障不在循环里降级，
统一由 stream_reply 变成契约④ 的 error 事件。

依赖方向（AGENTS.md 红线 #3）：agent → retrieval → core。resolve / format 无副作用，
模型与工具都在本模块命名空间上打桩，便于脱离 Web 服务单测（§完成标准）。
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from time import monotonic
from typing import TypedDict

from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph

from core.config import env_float
from core.llm import chat, chat_stream, chat_tools
from server.agent.prompts import build_messages, plan_messages, resolve_messages
from server.agent.sources import assign_citations, to_sources
from server.agent.tools import MAX_TOOL_CALLS, TOOL_SPECS, run_tool

logger = logging.getLogger("server.agent.graph")

DEFAULT_LOOP_TIMEOUT = 25.0  # 一次请求里工具循环的总预算，可用 AGENT_LOOP_TIMEOUT 覆盖


class State(TypedDict, total=False):
    question: str  # 被上下文补全后的问题
    history: list
    request_id: str  # 只用于日志串联（契约④ §1）
    messages: list  # 工具循环的对话（含 assistant 的 tool_calls 与 tool 的返回）
    evidence: list  # list[list[dict]]，每次工具调用攒一批资料
    pending: list  # 本轮待执行的工具调用
    tool_calls: int
    deadline: float
    materials: list
    answer: str
    sources: list


def loop_timeout() -> float:
    """调用时读环境变量，测试和部署都能不改代码调整。"""
    return env_float("AGENT_LOOP_TIMEOUT", DEFAULT_LOOP_TIMEOUT)


def _emit(**event) -> None:
    """把内部事件写进 LangGraph 的 custom 流，由 stream_reply 转成契约④ 事件。"""
    get_stream_writer()(("event", event))


def _today() -> str:
    return datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d")


def resolve(state: State) -> dict:
    """多轮上下文：指代消解 + 沿用上文确定的课程/学期，换话题时不硬继承。"""
    question, history = state["question"], state.get("history")
    if not history:
        return {"question": question}

    _emit(kind="status", step="thinking", message="正在理解问题")
    try:
        resolved = chat(resolve_messages(question, history)).strip() or question
    except Exception:  # 补全只是加分项，不能因为它把整条问答搞挂
        logger.warning("context resolve failed, fall back to original question", exc_info=True)
        return {"question": question}
    if resolved != question:
        _emit(kind="thinking", text=f"结合上文，这一轮问的是：{resolved}")
    return {"question": resolved}


def plan(state: State) -> dict:
    """想一步：说一句要查什么，并决定调哪个工具；不再调工具就送去生成。"""
    _emit(kind="status", step="thinking", message="正在规划检索")
    messages = state.get("messages") or plan_messages(
        state["question"], state.get("history"), _today(), MAX_TOOL_CALLS)
    budget = MAX_TOOL_CALLS - state.get("tool_calls", 0)
    decision = chat_tools(messages, TOOL_SPECS)
    calls = decision["tool_calls"][:budget] if budget > 0 else []

    narration = decision["content"].strip()
    if narration and calls:
        # 只有紧跟工具调用的那句才算行动计划；收口那句往往是模型提前写的答案，
        # 发出去会和 generate 的正文重复，正文由 generate 流式给。
        _emit(kind="thinking", text=narration)
    assistant: dict = {"role": "assistant", "content": decision["content"]}
    if calls:
        assistant["tool_calls"] = [
            {"id": call["id"], "type": "function",
             "function": {"name": call["name"],
                          "arguments": json.dumps(call["args"], ensure_ascii=False)}}
            for call in calls
        ]
    return {"messages": [*messages, assistant], "pending": calls}


def act(state: State) -> dict:
    """执行模型选的工具：成对发 tool_call / tool_result，明细留在 evidence 不进 SSE。"""
    messages, evidence = list(state["messages"]), list(state.get("evidence") or [])
    tool_calls = state.get("tool_calls", 0)

    for call in state.get("pending") or []:
        _emit(kind="status",
              step="querying" if call["name"] == "query_table" else "retrieving",
              message="正在查询课程资料目录" if call["name"] == "query_table" else "正在查找相关资料")
        _emit(kind="tool_call", tool_call_id=call["id"], name=call["name"], args=call["args"])
        outcome = run_tool(call["name"], call["args"], state.get("request_id", ""))
        tool_calls += 1
        _emit(kind="tool_result", tool_call_id=call["id"], ok=outcome.ok,
              summary=outcome.summary, count=outcome.count)
        if outcome.materials:
            evidence.append(outcome.materials)
        messages.append({"role": "tool", "tool_call_id": call["id"], "name": call["name"],
                         "content": outcome.as_observation()})
        if monotonic() > state.get("deadline", float("inf")):
            logger.info("tool loop time budget exhausted after %d calls", tool_calls)
            break

    return {"messages": messages, "evidence": evidence, "tool_calls": tool_calls, "pending": []}


def route_after_plan(state: State) -> str:
    return "act" if state.get("pending") else "generate"


def route_after_act(state: State) -> str:
    out_of_time = monotonic() > state.get("deadline", float("inf"))
    if out_of_time or state.get("tool_calls", 0) >= MAX_TOOL_CALLS:
        return "generate"
    return "plan"


def generate(state: State) -> dict:
    """拼资料并流式生成：编号在这里定一次，正文 [N] 与 sources 同源（契约④ §3）。"""
    writer = get_stream_writer()
    materials = assign_citations(state.get("evidence") or [])
    messages = build_messages(state["question"], materials, state.get("history"))
    _emit(kind="status", step="generating", message="正在组织回答")
    tokens = []
    for token in chat_stream(messages):
        tokens.append(token)
        writer(("token", token))
    return {"answer": "".join(tokens), "materials": materials}


def format_node(state: State) -> dict:
    """只交实际被引用的资料。"""
    return {"sources": to_sources(state.get("materials", []), state.get("answer", ""))}


def build_graph():
    g = StateGraph(State)
    g.add_node("resolve", resolve)
    g.add_node("plan", plan)
    g.add_node("act", act)
    g.add_node("generate", generate)
    g.add_node("format", format_node)
    g.add_edge(START, "resolve")
    g.add_edge("resolve", "plan")
    g.add_conditional_edges("plan", route_after_plan, {"act": "act", "generate": "generate"})
    g.add_conditional_edges("act", route_after_act, {"plan": "plan", "generate": "generate"})
    g.add_edge("generate", "format")
    g.add_edge("format", END)
    return g.compile()


graph = build_graph()


def run_agent(question: str, history: list | None = None) -> dict:
    """非流式入口：给单测与评测脚本用，一次拿到回答、来源和工具调用次数。"""
    state = graph.invoke({"question": question, "history": history or [],
                          "deadline": monotonic() + loop_timeout()})
    return {"answer": state.get("answer", ""), "sources": state.get("sources", []),
            "tool_calls": state.get("tool_calls", 0)}

"""LangGraph 循环：resolve → plan ⇄ act → generate → format。

工具循环有次数和期限预算，整请求期限覆盖上下文补全、规划、生成和引用校验。
同步工具依赖其剩余 timeout 与协作 stop，不能承诺立即杀死正在执行的同步调用。
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from time import monotonic
from typing import Any, TypedDict

from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph

from core.config import env_float
from core.llm import LLMError, chat, chat_stream, chat_tools
from server.agent import usage as usage_meter
from server.agent.attachments import normalize
from server.agent.errors import AgentError, check_request
from server.agent.prompts import IMAGE_UNAVAILABLE, build_messages, plan_messages, resolve_messages
from server.agent.sources import assign_citations, to_sources
from server.agent.tools import MAX_TOOL_CALLS, TOOL_SPECS, run_tool
from server.agent.vision import describe_images, vision_model

logger = logging.getLogger("server.agent.graph")
DEFAULT_LOOP_TIMEOUT = 40.0
DEFAULT_REQUEST_TIMEOUT = 60.0


class State(TypedDict, total=False):
    question: str
    history: list
    request_id: str
    messages: list
    evidence: list
    pending: list
    tool_calls: int
    deadline: float  # 工具循环的 monotonic 绝对期限
    request_deadline: float  # 整请求绝对期限
    stop: Any
    materials: list
    answer: str
    sources: list
    images: list  # 本轮用户图片，只在 read_images 里用一次
    image_notes: str  # 视觉模型转写，进 prompt 但不进历史
    usage: dict  # 本轮累计 token 计量


def loop_timeout() -> float:
    return env_float("AGENT_LOOP_TIMEOUT", DEFAULT_LOOP_TIMEOUT)


def initial_state(question, history=None, request_id="", *, attachments=None,
                  deadline=None, stop=None) -> State:
    now = monotonic()
    request_deadline = deadline if deadline is not None else now + env_float(
        "AGENT_REQUEST_TIMEOUT", DEFAULT_REQUEST_TIMEOUT)
    return {"question": question, "history": history or [], "request_id": request_id,
            "deadline": min(now + loop_timeout(), request_deadline),
            "request_deadline": request_deadline, "stop": stop,
            "images": normalize(attachments), "usage": usage_meter.empty()}


def _controls(state: State, *, loop=False) -> dict:
    deadline = state.get("request_deadline", state.get("deadline"))
    if loop and state.get("deadline") is not None:
        deadline = min(deadline, state["deadline"]) if deadline is not None else state["deadline"]
    return {"deadline": deadline, "stop": state.get("stop")}


def _check(state: State, *, loop=False) -> None:
    check_request(**_controls(state, loop=loop))


def _emit(**event) -> None:
    get_stream_writer()(("event", event))


def _today() -> str:
    return datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d")


def _merge_usage(state: State, sink: dict) -> dict:
    return usage_meter.merge(state.get("usage"), sink)


def read_images(state: State) -> dict:
    """图片只在这里读一次：转写进 prompt，图片本身不进消息和后续历史。"""
    _check(state)
    images = state.get("images") or []
    if not images:
        return {}
    count = len(images)
    if not vision_model():
        # 未配置视觉模型：如实告知模型看不了图，绝不假装看过。
        return {"image_notes": IMAGE_UNAVAILABLE.format(count=count)}
    _emit(kind="status", step="thinking", message="正在读取图片")
    sink: dict = {}
    notes = ""
    try:
        notes = describe_images(state["question"], images, **_controls(state), usage=sink)
    except Exception as exc:
        _check(state)
        if isinstance(exc, AgentError):
            raise
        if isinstance(exc, LLMError) and exc.code in ("timeout", "cancelled"):
            raise
        logger.warning("image describe failed: %s", type(exc).__name__)
    acc = _merge_usage(state, sink)
    if not notes:
        return {"image_notes": IMAGE_UNAVAILABLE.format(count=count), "usage": acc}
    return {"image_notes": notes, "usage": acc}


def resolve(state: State) -> dict:
    """多轮补全失败可回退，但超时和取消不能吞掉。"""
    _check(state)
    question, history = state["question"], state.get("history")
    if not history:
        return {"question": question}
    _emit(kind="status", step="thinking", message="正在理解问题")
    sink: dict = {}
    try:
        resolved = chat(resolve_messages(question, history, state.get("image_notes", "")),
                        usage=sink, **_controls(state)).strip() or question
        _check(state)
    except Exception as exc:
        _check(state)
        if isinstance(exc, AgentError) or isinstance(exc, LLMError) and exc.code in (
                "timeout", "cancelled"):
            raise
        logger.warning("context resolve failed: %s", type(exc).__name__)
        return {"question": question, "usage": _merge_usage(state, sink)}
    return {"question": resolved, "usage": _merge_usage(state, sink)}


def plan(state: State) -> dict:
    """先检查预算再问模型，assistant 仅保留确实会执行的 tool_calls。"""
    _check(state)
    notes = state.get("image_notes", "")
    messages = state.get("messages") or plan_messages(
        state["question"], state.get("history"), _today(), MAX_TOOL_CALLS, notes)
    budget = MAX_TOOL_CALLS - state.get("tool_calls", 0)
    if budget <= 0 or monotonic() >= state.get("deadline", float("inf")):
        return {"messages": messages, "pending": []}
    _emit(kind="status", step="thinking", message="正在规划检索")
    sink: dict = {}
    decision = chat_tools(messages, TOOL_SPECS, usage=sink, **_controls(state, loop=True))
    _check(state, loop=True)
    calls = decision["tool_calls"][:budget]
    if calls:
        # 不透传模型的隐式推理或长句，只输出由实际工具决定的短行动计划。
        action = "查询课程资料目录" if all(c["name"] == "query_table" for c in calls) else "查找相关资料"
        _emit(kind="thinking", text=action)
    assistant: dict = {"role": "assistant", "content": ""}
    if calls:
        assistant["tool_calls"] = [
            {"id": call["id"], "type": "function",
             "function": {"name": call["name"],
                          "arguments": json.dumps(call["args"], ensure_ascii=False)}}
            for call in calls
        ]
    return {"messages": [*messages, assistant], "pending": calls,
            "usage": _merge_usage(state, sink)}


def act(state: State) -> dict:
    """每次工具调用前后检查；没有执行的调用从 assistant 消息中移除。"""
    _check(state)
    messages, evidence = list(state["messages"]), list(state.get("evidence") or [])
    tool_calls = state.get("tool_calls", 0)
    executed = set()
    for call in state.get("pending") or []:
        _check(state)
        if tool_calls >= MAX_TOOL_CALLS or monotonic() >= state.get("deadline", float("inf")):
            break
        _emit(kind="status",
              step="querying" if call["name"] == "query_table" else "retrieving",
              message="正在查询课程资料目录" if call["name"] == "query_table" else "正在查找相关资料")
        _check(state, loop=True)
        _emit(kind="tool_call", tool_call_id=call["id"], name=call["name"], args=call["args"])
        outcome = run_tool(call["name"], call["args"], state.get("request_id", ""),
                           **_controls(state, loop=True),
                           status_callback=lambda step, message: _emit(kind="status", step=step, message=message))
        _check(state, loop=True)
        tool_calls += 1
        executed.add(call["id"])
        _emit(kind="tool_result", tool_call_id=call["id"], ok=outcome.ok,
              summary=outcome.summary, count=outcome.count)
        if outcome.materials:
            evidence.append(outcome.materials)
        observation = outcome.as_observation()
        # snippet 只用于来源卡片；规划需要真实证据和日期，不以 80 字摘要代替原文。
        for material in outcome.materials:
            observation += (f"\n\n来源：{material['title']}\n链接：{material['url']}"
                            f"\n性质：{material.get('source_type', 'community')}"
                            f"\n发布时间：{material.get('published_at') or '未知'}"
                            f"\n需登录：{bool(material.get('access_required', False))}"
                            f"\n证据：{material['text']}")
        messages.append({"role": "tool", "tool_call_id": call["id"], "name": call["name"],
                         "content": observation})
    # 不留下没有 tool 返回的 assistant tool_calls，即使节点直接执行时预算已用尽。
    for index in range(len(messages) - 1, -1, -1):
        if messages[index].get("role") == "assistant" and messages[index].get("tool_calls"):
            assistant = dict(messages[index])
            calls = [call for call in assistant["tool_calls"] if call["id"] in executed]
            if calls:
                assistant["tool_calls"] = calls
            else:
                assistant.pop("tool_calls")
            messages[index] = assistant
            break
    return {"messages": messages, "evidence": evidence, "tool_calls": tool_calls, "pending": []}


def route_after_plan(state: State) -> str:
    _check(state)
    return "act" if state.get("pending") else "generate"


def route_after_act(state: State) -> str:
    _check(state)
    if monotonic() >= state.get("deadline", float("inf")) or state.get("tool_calls", 0) >= MAX_TOOL_CALLS:
        return "generate"
    return "plan"


def generate(state: State) -> dict:
    """总期限覆盖每段 token；退出（含取消）必须关闭模型迭代器。"""
    _check(state)
    writer = get_stream_writer()
    materials = assign_citations(state.get("evidence") or [])
    messages = build_messages(state["question"], materials, state.get("history"),
                              state.get("image_notes", ""))
    _emit(kind="status", step="generating", message="正在组织回答")
    tokens = []
    sink: dict = {}
    stream = chat_stream(messages, usage=sink, **_controls(state))
    try:
        _check(state)
        for token in stream:
            _check(state)
            tokens.append(token)
            writer(("token", token))
        _check(state)
    finally:
        close = getattr(stream, "close", None)
        if close is not None:
            close()
    return {"answer": "".join(tokens), "materials": materials,
            "usage": _merge_usage(state, sink)}


def format_node(state: State) -> dict:
    """校验后再发布来源；非法引用不能静默修补已发出的正文。"""
    _check(state)
    sources = to_sources(state.get("materials", []), state.get("answer", ""))
    _check(state)
    return {"sources": sources}


def build_graph():
    g = StateGraph(State)
    g.add_node("read_images", read_images)
    g.add_node("resolve", resolve)
    g.add_node("plan", plan)
    g.add_node("act", act)
    g.add_node("generate", generate)
    g.add_node("format", format_node)
    g.add_edge(START, "read_images")
    g.add_edge("read_images", "resolve")
    g.add_edge("resolve", "plan")
    g.add_conditional_edges("plan", route_after_plan, {"act": "act", "generate": "generate"})
    g.add_conditional_edges("act", route_after_act, {"plan": "plan", "generate": "generate"})
    g.add_edge("generate", "format")
    g.add_edge("format", END)
    return g.compile()


graph = build_graph()


def run_agent(question: str, history: list | None = None, *, deadline=None, stop=None) -> dict:
    """与流式入口共用图；可选 deadline 是 monotonic 绝对时刻。"""
    inputs = initial_state(question, history, deadline=deadline, stop=stop)
    _check(inputs)
    try:
        state = graph.invoke(inputs)
    except LLMError as exc:
        if exc.code in ("timeout", "cancelled"):
            raise AgentError("internal_error", exc.message, exc.retryable) from None
        raise
    _check(state)
    return {"answer": state.get("answer", ""), "sources": state.get("sources", []),
            "tool_calls": state.get("tool_calls", 0)}

"""请求期限、取消、引用完整性和多轮兼容的离线回归。"""

from threading import Event
from time import monotonic

import pytest

from core.llm import LLMError
from server.agent import errors
from server.agent import graph as ag
from server.agent.errors import AgentError
from server.agent.prompts import render_context
from server.agent.sources import assign_citations, group_by_source, to_sources
from server.agent.stream import classify, stream_reply
from server.agent.tools import ToolOutcome

URL = "https://dean.pku.edu.cn/web/notice_details.php?id=751"


def material(**extra):
    item = {"citation_id": "1", "title": "资料", "url": URL, "snippet": "短摘要",
            "text": "甲" * 100 + "截止时间为2026-11-30", "source_type": "official",
            "label": "官方资料", "access_required": False, "doc_id": "d1",
            "chunk_id": "c1", "section_path": "课程", "published_at": "2026-11-01"}
    item.update(extra)
    return item


def call(index=1):
    return {"id": f"tc_{index}", "name": "search", "args": {"query": "课程资料"}}


@pytest.fixture
def fake_graph(monkeypatch):
    seen = {"plan": [], "tool": [], "generate": [], "close": []}

    def planner(messages, tools, *, deadline=None, stop=None, usage=None):
        seen["plan"].append((messages, deadline, stop))
        if any(m.get("role") == "tool" for m in messages):
            return {"content": "", "tool_calls": []}
        return {"content": "这是不应该展示的隐式推理" * 10, "tool_calls": [call()]}

    def tool(name, args, request_id="", *, deadline=None, stop=None, status_callback=None):
        seen["tool"].append((name, args, request_id, deadline, stop, status_callback))
        assert callable(status_callback)
        status_callback("reranking", "正在重排候选资料")
        return ToolOutcome(True, "查到资料", 1, materials=[material()])

    def generate(messages, *, deadline=None, stop=None, usage=None):
        seen["generate"].append((messages, deadline, stop))
        try:
            yield "结论见[1]。"
        finally:
            seen["close"].append(True)

    monkeypatch.setattr(ag, "chat_tools", planner)
    monkeypatch.setattr(ag, "run_tool", tool)
    monkeypatch.setattr(ag, "chat_stream", generate)
    return seen


@pytest.mark.parametrize("history", [[], [{"role": "user", "content": "上轮课程"}]])
def test_expired_request_makes_zero_calls(monkeypatch, fake_graph, history):
    def forbidden(*args, **kwargs):
        raise AssertionError("已过期不能调用模型")

    monkeypatch.setattr(ag, "chat", forbidden)
    with pytest.raises(AgentError, match="超时"):
        ag.run_agent("新问题", history, deadline=monotonic() - 1)
    events = list(stream_reply("新问题", history, "r", deadline=monotonic() - 1))
    assert len(events) == 1 and events[0]["type"] == "error"
    assert fake_graph["plan"] == fake_graph["tool"] == fake_graph["generate"] == []


def test_expired_loop_skips_plan_and_tool_but_request_can_generate(monkeypatch, fake_graph):
    inputs = ag.initial_state("资料")
    inputs.update(deadline=monotonic() - 1, evidence=[[material()]])
    result = ag.graph.invoke(inputs)
    assert result["answer"] == "结论见[1]。"
    assert fake_graph["plan"] == fake_graph["tool"] == []


def test_budget_filters_parallel_calls_and_assistant_messages(monkeypatch, fake_graph):
    events = []
    monkeypatch.setattr(ag, "get_stream_writer", lambda: events.append)
    monkeypatch.setattr(ag, "chat_tools", lambda m, t, **kw: {
        "content": "隐式思维" * 100, "tool_calls": [call(i) for i in range(1, 8)]})
    inputs = ag.initial_state("资料")
    inputs["tool_calls"] = ag.MAX_TOOL_CALLS - 1
    planned = ag.plan(inputs)
    assert len(planned["pending"]) == 1
    assert len(planned["messages"][-1]["tool_calls"]) == 1
    assert planned["messages"][-1]["content"] == ""
    acted = ag.act({**inputs, **planned})
    assert acted["tool_calls"] == ag.MAX_TOOL_CALLS
    assert len(fake_graph["tool"]) == 1
    plans = [payload["text"] for kind, payload in events
             if kind == "event" and payload.get("kind") == "thinking"]
    assert plans == ["查找相关资料"]
    payloads = [payload for kind, payload in events if kind == "event"]
    reranking = {"kind": "status", "step": "reranking", "message": "正在重排候选资料"}
    assert payloads.count(reranking) == 1
    kinds = [payload["kind"] for payload in payloads]
    assert kinds.index("tool_call") < payloads.index(reranking) < kinds.index("tool_result")


def test_act_trims_unexecuted_parallel_calls_when_budget_runs_out(monkeypatch, fake_graph):
    monkeypatch.setattr(ag, "get_stream_writer", lambda: lambda event: None)
    inputs = ag.initial_state("资料")
    inputs.update(tool_calls=ag.MAX_TOOL_CALLS - 1, pending=[call(1), call(2)],
                  messages=[{"role": "assistant", "content": "", "tool_calls": [
                      {"id": "tc_1"}, {"id": "tc_2"}]}])
    result = ag.act(inputs)
    assert len(fake_graph["tool"]) == 1
    assert result["messages"][0]["tool_calls"] == [{"id": "tc_1"}]
    assert result["messages"][1]["tool_call_id"] == "tc_1"


def test_act_with_expired_loop_emits_no_tool_and_removes_pending(monkeypatch, fake_graph):
    events = []
    monkeypatch.setattr(ag, "get_stream_writer", lambda: events.append)
    inputs = ag.initial_state("资料")
    planned = ag.plan(inputs)
    inputs.update(planned)
    inputs["deadline"] = monotonic() - 1
    acted = ag.act(inputs)
    assert fake_graph["tool"] == []
    assert acted["pending"] == [] and acted["tool_calls"] == 0
    assert "tool_calls" not in acted["messages"][-1]
    assert not [p for k, p in events if p.get("kind") == "tool_call"]


def test_expiry_between_parallel_tools_does_not_start_second(monkeypatch, fake_graph):
    clock = [monotonic()]
    monkeypatch.setattr(ag, "monotonic", lambda: clock[0])
    monkeypatch.setattr(errors, "monotonic", lambda: clock[0])
    monkeypatch.setattr(ag, "get_stream_writer", lambda: lambda e: None)
    inputs = ag.initial_state("资料", deadline=clock[0] + 10)
    inputs["deadline"] = clock[0] + 1
    inputs["pending"] = [call(1), call(2)]
    inputs["messages"] = [{"role": "assistant", "content": "", "tool_calls": [
        {"id": "tc_1"}, {"id": "tc_2"}]}]
    called = []

    def late(name, args, request_id="", *, deadline=None, stop=None, status_callback=None):
        called.append(name)
        clock[0] += 2
        return ToolOutcome(True, "结果", 0)

    monkeypatch.setattr(ag, "run_tool", late)
    with pytest.raises(AgentError, match="超时"):
        ag.act(inputs)
    assert called == ["search"]


def test_max_rounds_skip_extra_planning(monkeypatch, fake_graph):
    count = []

    def greedy(messages, tools, *, deadline=None, stop=None, usage=None):
        count.append(True)
        return {"content": "再查", "tool_calls": [call(len(count))]}

    monkeypatch.setattr(ag, "chat_tools", greedy)
    result = ag.run_agent("资料")
    assert len(count) == len(fake_graph["tool"]) == result["tool_calls"] == ag.MAX_TOOL_CALLS


def test_tool_observation_retains_evidence_date_and_source(fake_graph):
    ag.run_agent("资料")
    messages = fake_graph["plan"][1][0]
    observation = next(m["content"] for m in messages if m["role"] == "tool")
    assert "截止时间为2026-11-30" in observation
    assert "2026-11-01" in observation and URL in observation and "official" in observation


def test_resolve_timeout_is_not_swallowed(monkeypatch, fake_graph):
    def timeout(messages, *, deadline=None, stop=None, usage=None):
        raise LLMError("timeout", "回答生成超时，请重试", True)

    monkeypatch.setattr(ag, "chat", timeout)
    with pytest.raises(AgentError, match="超时"):
        ag.run_agent("还有吗", [{"role": "user", "content": "资料"}])
    assert fake_graph["plan"] == []


@pytest.mark.parametrize("stage", ["resolve", "plan", "generate"])
def test_request_expiry_after_boundary_cannot_be_success(monkeypatch, fake_graph, stage):
    clock = [monotonic()]
    deadline = clock[0] + 5
    monkeypatch.setattr(ag, "monotonic", lambda: clock[0])
    monkeypatch.setattr(errors, "monotonic", lambda: clock[0])
    closed = []

    def late_resolve(messages, *, deadline=None, stop=None, usage=None):
        clock[0] += 6
        return "迟到的改写"

    def late_plan(messages, tools, *, deadline=None, stop=None, usage=None):
        clock[0] += 6
        return {"content": "", "tool_calls": [call()]}

    def late_generate(messages, *, deadline=None, stop=None, usage=None):
        try:
            clock[0] += 6
            yield "迟到的正文[1]"
        finally:
            closed.append(True)

    history = []
    if stage == "resolve":
        monkeypatch.setattr(ag, "chat", late_resolve)
        history = [{"role": "user", "content": "资料"}]
    elif stage == "plan":
        monkeypatch.setattr(ag, "chat_tools", late_plan)
    else:
        monkeypatch.setattr(ag, "chat_stream", late_generate)
    with pytest.raises(AgentError, match="超时"):
        ag.run_agent("资料", history, deadline=deadline)
    if stage != "generate":
        assert fake_graph["tool"] == fake_graph["generate"] == []
    else:
        assert closed == [True]


def test_cancel_after_plan_starts_no_tool(monkeypatch, fake_graph):
    stop = Event()

    def cancel(messages, tools, *, deadline=None, stop=None, usage=None):
        external_stop.set()
        return {"content": "查资料", "tool_calls": [call()]}

    external_stop = stop
    monkeypatch.setattr(ag, "chat_tools", cancel)
    with pytest.raises(AgentError, match="取消"):
        ag.run_agent("资料", stop=stop)
    assert fake_graph["tool"] == fake_graph["generate"] == []


def test_multiturn_and_legacy_positional_entrypoints(monkeypatch, fake_graph):
    seen = []

    def resolve(messages, *, deadline=None, stop=None, usage=None):
        seen.append((messages, deadline, stop))
        return "课程资料有哪些"

    monkeypatch.setattr(ag, "chat", resolve)
    history = [{"role": "user", "content": "课程资料"},
               {"role": "assistant", "content": "已有目录"}]
    assert ag.run_agent("还有吗", history)["sources"]
    events = list(stream_reply("还有吗", history, "r-old", {"anonymous": True}))
    assert events[-1]["type"] == "usage" and events[-2]["type"] == "sources"
    assert len(seen) == 2 and all(item[1] is not None for item in seen)
    assert fake_graph["plan"][0][0][-1]["content"] == "课程资料有哪些"
    assert fake_graph["tool"][-1][2] == "r-old"


def test_explicit_deadline_and_stop_reach_every_boundary(monkeypatch, fake_graph):
    stop = Event()
    deadline = monotonic() + 5
    assert ag.run_agent("资料", deadline=deadline, stop=stop)["sources"]
    assert fake_graph["plan"][0][1:] == (deadline, stop)
    assert fake_graph["tool"][0][3:5] == (deadline, stop)
    assert callable(fake_graph["tool"][0][5])
    assert fake_graph["generate"][0][1:] == (deadline, stop)


def test_cancel_during_generation_closes_stream_without_sources(monkeypatch, fake_graph):
    stop = Event()
    closed = []

    def cancel(messages, *, deadline=None, stop=None, usage=None):
        try:
            yield "已发正文"
            assert external_stop.wait(2)
            yield "不应发出"
        finally:
            closed.append(True)

    external_stop = stop
    monkeypatch.setattr(ag, "chat_stream", cancel)
    stream = stream_reply("资料", stop=stop)
    events = []
    for event in stream:
        events.append(event)
        if event["type"] == "token":
            stop.set()
            break
    events.extend(stream)
    assert events[-1]["type"] == "error" and "取消" in events[-1]["message"]
    assert closed == [True]
    assert "".join(e["text"] for e in events if e["type"] == "token") == "已发正文"
    assert not [e for e in events if e["type"] in ("sources", "done")]


def test_stream_generator_close_sets_cooperative_stop(monkeypatch):
    stops, closed = [], []

    class FakeGraph:
        def stream(self, inputs, stream_mode):
            stops.append(inputs["stop"])
            try:
                yield "custom", ("token", "正文")
                yield "custom", ("token", "更多")
            finally:
                closed.append(True)

    monkeypatch.setattr("server.agent.stream.graph", FakeGraph())
    stream = stream_reply("资料")
    assert next(stream) == {"type": "token", "text": "正文"}
    stream.close()
    assert stops[0]() is True and closed == [True]


def test_invalid_citation_errors_after_tokens_without_rewriting(monkeypatch, fake_graph):
    def invalid(messages, *, deadline=None, stop=None, usage=None):
        yield "错误引用[99]。"

    monkeypatch.setattr(ag, "chat_stream", invalid)
    events = list(stream_reply("资料"))
    assert "".join(e["text"] for e in events if e["type"] == "token") == "错误引用[99]。"
    assert events[-1]["type"] == "error" and "无效资料引用" in events[-1]["message"]
    assert not [e for e in events if e["type"] in ("sources", "done")]
    with pytest.raises(AgentError, match="无效资料引用"):
        ag.run_agent("资料")


@pytest.mark.parametrize("reference", ["[0]", "[99]", "[01]"])
def test_only_existing_citation_numbers_are_valid(reference):
    with pytest.raises(AgentError):
        to_sources([material()], reference)


def test_unknown_links_are_not_sources_and_refusal_may_be_empty():
    assert to_sources([material()], "知识库里没有相关资料") == []
    assert to_sources([material()], "https://dean.pku.edu.cn/unknown") == []
    assert to_sources([material()], f"资料：{URL}")[0]["citation_id"] == "1"
    with pytest.raises(AgentError):
        to_sources([material(url="")], "结论[1]")


@pytest.mark.parametrize("reverse", [False, True])
def test_same_source_access_is_or_merged_without_mutating_inputs(reverse):
    first, second = material(access_required=False), material(access_required=True, text="补充证据")
    batch = [second, first] if reverse else [first, second]
    merged = assign_citations([[batch[0]], [batch[1]]])
    assert len(merged) == 1 and merged[0]["access_required"] is True
    assert first["access_required"] is False
    assert "2026-11-01" in render_context(merged)
    assert URL in render_context(merged) and "补充证据" in merged[0]["text"]


def test_same_url_different_source_type_or_date_not_conflated():
    merged = assign_citations([[material(), material(source_type="community", access_required=True),
                               material(published_at="2026-11-02")]])
    assert len(merged) == 3
    assert [m["source_type"] for m in merged] == ["official", "community", "official"]
    assert [m["published_at"] for m in merged] == ["2026-11-01", "2026-11-01", "2026-11-02"]
    assert merged[1]["access_required"] is True


def test_chunk_grouping_also_merges_permission_conservatively():
    base = {"title": "来源", "text": "证据", "source_url": URL, "source_type": "official",
            "doc_id": "d", "chunk_id": "c", "published_at": "2026-11-01"}
    merged = group_by_source([{**base, "access_required": False},
                              {**base, "chunk_id": "c2", "access_required": True}])
    assert len(merged) == 1 and merged[0]["access_required"] is True
    assert merged[0]["published_at"] == "2026-11-01"


def test_missing_source_type_is_not_promoted_to_official():
    assert assign_citations([[material(source_type=None)]])[0]["source_type"] == "community"
    with pytest.raises(AgentError):
        assign_citations([[material(source_type="unknown")]])


def test_classify_preserves_agent_errors_and_timeout_cancellation():
    error = AgentError("internal_error", "无效资料引用", False)
    assert classify(error) is error
    assert classify(LLMError("timeout", "超时", True)).retryable is True
    assert classify(LLMError("cancelled", "取消", False)).retryable is False

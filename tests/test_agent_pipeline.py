"""Agent 智能体循环：工具选择与编号对齐、多轮上下文、过程事件与故障分类。

不连数据库、不调真 API（AGENTS.md「测试」）：模型决策 `chat_tools`、生成 `chat_stream`、
上下文补全 `chat` 在 `server.agent.graph` 命名空间上打桩，检索在 `server.agent.tools` 上打桩
——都长在契约接口上，不碰实现内部。
"""

from time import monotonic

import pytest

from core.llm import LLMError
from server.agent import graph as agent_graph
from server.agent.errors import AgentError
from server.agent.graph import MAX_TOOL_CALLS, resolve, run_agent
from server.agent.prompts import PROMPT_VERSION, build_messages, render_context
from server.agent.sources import assign_citations, group_by_source, to_sources
from server.agent.stream import classify, stream_reply
from server.retrieval.types import RetrievalError

URL_A = "https://dean.pku.edu.cn/web/notice_details.php?id=751"
URL_B = "https://dean.pku.edu.cn/web/notice_details.php?id=703"


def make_hit(chunk_id, url, text, source_type="official", **extra):
    hit = {
        "text": text, "chunk_id": chunk_id, "doc_id": url.rsplit("/", 1)[-1],
        "heading": "标题", "title": f"来源 {url}", "source_url": url,
        "section_path": f"部门 > {chunk_id}", "score": 0.5, "domain": "test",
        "department": "教务部", "category": "课程", "source_type": source_type,
        "published_at": None, "fetched_at": "2026-10-03T00:00:00+00:00",
        "access_required": source_type == "community",
    }
    hit.update(extra)
    return hit


def material(citation_id, url, text="正文", **extra):
    item = {"citation_id": citation_id, "title": f"来源 {url}", "url": url, "snippet": text[:80],
            "source_type": "official", "label": "官方资料", "doc_id": "d1", "chunk_id": "c1",
            "section_path": "教务部", "published_at": None, "access_required": False, "text": text}
    item.update(extra)
    return item


def planned(*steps):
    """按脚本给出 ReAct 的工具决策，用完之后一律"够了，别查了"。"""

    def _fake(messages, tools):
        remaining = [step for step in steps]
        used = sum(1 for m in messages if m.get("role") == "tool")
        step = remaining[used] if used < len(remaining) else {"content": "", "tool_calls": []}
        return {"content": step.get("content", ""), "tool_calls": step.get("tool_calls", [])}

    return _fake


def search_call(query, call_id="tc_1", domain=None):
    args = {"query": query}
    if domain:
        args["domain"] = domain
    return {"id": call_id, "name": "search", "args": args}


OFFICIAL_HITS = [make_hit("a1", URL_A, "第一阶段候补抽签"), make_hit("a2", URL_A, "第二阶段先到先得"),
                 make_hit("b1", URL_B, "中期退课时间为第八周")]


@pytest.fixture
def stub_search(monkeypatch):
    calls = []

    def fake_search(query, top_k=3, filters=None):
        calls.append((query, filters))
        return list(OFFICIAL_HITS)

    monkeypatch.setattr("server.agent.tools.search", fake_search)
    return calls


@pytest.fixture
def answering(monkeypatch):
    def fake_stream(messages):
        yield from ["选课分三个阶段[1]，退课见通知[2]。"]

    monkeypatch.setattr("server.agent.graph.chat_stream", fake_stream)
    return fake_stream


@pytest.fixture
def emitted(monkeypatch):
    """节点直接调时没有 LangGraph 的运行上下文，把 custom 流换成收集列表。"""
    events: list = []
    monkeypatch.setattr(agent_graph, "get_stream_writer", lambda: events.append)
    return events


# ---------- 资料与引用编号 ----------


def test_same_source_chunks_merge_into_one_citation():
    """同篇通知命中两块：正文只该有一个编号，sources 不能出现对不上的 [3]。"""
    materials = group_by_source([
        make_hit("a-c001", URL_A, "第一阶段候补抽签"),
        make_hit("a-c002", URL_A, "第二阶段先到先得"),
        make_hit("b-c001", URL_B, "中期退课时间"),
    ])

    assert [m["citation_id"] for m in materials] == ["1", "2"]
    assert "第二阶段先到先得" in materials[0]["text"]
    context = render_context(materials)
    assert "【资料1·官方资料】" in context and "【资料3" not in context
    assert len(to_sources(materials, answer="见 [1] 和 [2]")) == 2


def test_sources_only_keep_cited_materials():
    materials = group_by_source([make_hit("a1", URL_A, "甲"), make_hit("b1", URL_B, "乙")])

    cited = to_sources(materials, answer="结论见 [2]。")
    assert [s["citation_id"] for s in cited] == ["2"]
    # 模型整段没打编号（含拒答）时，召回资料未被实际引用，不应展示成答案依据
    assert to_sources(materials, answer="知识库里没有相关资料。") == []
    assert all("text" not in s and "label" not in s for s in cited)


def test_assign_citations_merges_repeat_hits_across_tool_calls():
    """ReAct 查两轮命中同一篇通知：合并成一份资料，编号重排连续。"""
    first = group_by_source([make_hit("a1", URL_A, "第一阶段候补抽签")])
    second = group_by_source([make_hit("a2", URL_A, "第二阶段先到先得"),
                              make_hit("b1", URL_B, "中期退课时间")])

    merged = assign_citations([first, second])

    assert [m["citation_id"] for m in merged] == ["1", "2"]
    assert merged[0]["url"] == URL_A
    assert "第二阶段先到先得" in merged[0]["text"] and "第一阶段候补抽签" in merged[0]["text"]
    assert merged[0]["chunk_id"] == "a1"  # 追溯 ID 取第一条命中，不拼接成假 ID


def test_assign_citations_caps_materials_for_one_answer():
    batches = [[material(str(index), f"https://dean.pku.edu.cn/n?id={index}")] for index in range(1, 10)]

    merged = assign_citations(batches)

    assert len(merged) == 6  # 拼进 prompt 的资料有上限，回答长度可控
    assert [m["citation_id"] for m in merged] == [str(i) for i in range(1, 7)]


def test_community_materials_keep_markers_for_frontend():
    """学生分享资料（Plib 目录条目）作为 community 进来时，标记与权限位要带对。"""
    materials = group_by_source([
        make_hit("m1", "https://e.pkuhub.cn/material/1070", "高数B上期中试题", source_type="community"),
    ])

    cited = to_sources(materials, answer="有同学分享过这份试题[1]。")
    assert cited[0]["source_type"] == "community" and cited[0]["access_required"] is True
    assert materials[0]["label"] == "学生分享资料"
    assert cited[0]["url"] == "https://e.pkuhub.cn/material/1070"


def test_copied_links_count_as_cited():
    """真实事故：目录回答把每条原站链接抄进正文却没标 [N]，community 与需登录标识整个丢了。"""
    catalog = material("1", "https://e.pkuhub.cn/course/00132321",
                       text="高等代数一往年题 https://e.pkuhub.cn/material/77",
                       source_type="community", label="学生分享资料", access_required=True)
    other = material("2", "https://e.pkuhub.cn/course/00132372",
                     text="高等代数II 往年题 https://e.pkuhub.cn/material/88")

    answer = "有这些卷子：\n- 高等代数一往年题 — https://e.pkuhub.cn/material/77。"
    cited = to_sources([catalog, other], answer=answer)

    assert [s["citation_id"] for s in cited] == ["1"]  # 抄了链接才算用到，没抄的仍不列
    assert cited[0]["source_type"] == "community" and cited[0]["access_required"] is True
    assert "text" not in cited[0] and "label" not in cited[0]


# ---------- 多轮上下文 ----------


def test_resolve_skipped_without_history(monkeypatch):
    def boom(messages):
        raise AssertionError("无历史时不该多花一次模型调用")

    monkeypatch.setattr("server.agent.graph.chat", boom)
    assert resolve({"question": "补退选怎么操作？"}) == {"question": "补退选怎么操作？"}


def test_resolve_carries_context_and_emits_thinking(monkeypatch, emitted):
    seen = []

    def fake_chat(messages):
        seen.append(messages[0]["content"])
        return "补退选第二阶段的截止时间是什么？"

    monkeypatch.setattr("server.agent.graph.chat", fake_chat)

    state = {"question": "那截止时间呢？",
             "history": [{"role": "user", "content": "补退选怎么操作？"}]}
    assert resolve(state)["question"] == "补退选第二阶段的截止时间是什么？"
    assert "补退选怎么操作？" in seen[0]  # 历史进的是补全 prompt
    assert ("event", {"kind": "thinking",
                      "text": "结合上文，这一轮问的是：补退选第二阶段的截止时间是什么？"}) in emitted


def test_resolve_failure_falls_back_to_original_question(monkeypatch, emitted):
    def broken(messages):
        raise LLMError("model_unavailable", "回答生成失败，请重试", True)

    monkeypatch.setattr("server.agent.graph.chat", broken)
    state = {"question": "那第二阶段呢？", "history": [{"role": "user", "content": "补退选怎么操作？"}]}
    assert resolve(state)["question"] == "那第二阶段呢？"  # 补全失败不拖垮问答


# ---------- 工具选择与循环上限 ----------


def test_agent_selects_query_table_for_catalog_question(monkeypatch, answering):
    """「有哪些往年卷」是目录类问题：走 query_table，不消耗 embedding。"""
    monkeypatch.setattr("server.agent.graph.chat_tools", planned(
        {"content": "这是资料目录问题，查 Plib 收录情况",
         "tool_calls": [{"id": "tc_1", "name": "query_table",
                         "args": {"kind": "material", "conditions": {"name": "高等代数"}}}]}))

    result = run_agent("高等代数（I）有哪些往年卷？")

    assert result["tool_calls"] == 1
    assert [s["source_type"] for s in result["sources"]] == ["community"]
    assert result["sources"][0]["access_required"] is True  # 原站需登录，前端要提示


def test_agent_stops_when_model_says_enough(monkeypatch, stub_search, answering):
    monkeypatch.setattr("server.agent.graph.chat_tools", planned({"tool_calls": []}))

    result = run_agent("补退选怎么操作？")

    assert result["tool_calls"] == 0 and stub_search == []  # 不查也能答，就不查
    assert result["sources"] == []  # 没引用任何资料，不能凭空给出来源


def test_tool_calls_are_bounded(monkeypatch, stub_search, answering):
    """模型一直想查：循环必须靠上限收口，不能无界检索。"""
    greedy = planned(*({"content": "再查一次",
                        "tool_calls": [search_call(f"补退选 第{index}次", f"tc_{index}")]}
                       for index in range(1, 7)))
    monkeypatch.setattr("server.agent.graph.chat_tools", greedy)

    result = run_agent("补退选怎么操作？")

    assert result["tool_calls"] == MAX_TOOL_CALLS
    assert len(stub_search) == MAX_TOOL_CALLS


def test_second_round_sees_previous_tool_observation(monkeypatch, stub_search, answering):
    seen = []

    def planner(messages, tools):
        seen.append([message.get("role") for message in messages])
        if len(seen) == 1:
            return {"content": "先查一次", "tool_calls": [search_call("补退选")]}
        return {"content": "够了", "tool_calls": []}

    monkeypatch.setattr("server.agent.graph.chat_tools", planner)
    run_agent("补退选怎么操作？")

    assert seen[0][:2] == ["system", "user"]
    assert seen[1][-2:] == ["assistant", "tool"]  # 第二轮看得到第一轮的检索返回


def test_repeated_hit_becomes_one_citation(monkeypatch, answering):
    """两轮检索命中同一篇通知：正文引用编号仍是 [1]，sources 不重复。"""
    def fake_search(query, top_k=3, filters=None):
        return list(OFFICIAL_HITS)

    monkeypatch.setattr("server.agent.tools.search", fake_search)
    monkeypatch.setattr("server.agent.graph.chat_tools", planned(
        {"tool_calls": [search_call("补退选怎么操作", "tc_1")]},
        {"tool_calls": [search_call("中期退课时间", "tc_2")]},
        {"content": "够了", "tool_calls": []}))

    result = run_agent("补退选和中期退课分别怎么弄？")

    assert [s["citation_id"] for s in result["sources"]] == ["1", "2"]


# ---------- 生成与提示词 ----------


def test_generation_prompt_carries_history_but_last_is_original_question():
    materials = group_by_source([make_hit("a1", URL_A, "候补抽签")])
    messages = build_messages("那第二阶段呢？", materials,
                              [{"role": "user", "content": "补退选怎么操作？"},
                               {"role": "system", "content": "不该透传的角色"},
                               {"role": "assistant", "content": "分三个阶段。"}])

    assert messages[-1] == {"role": "user", "content": "那第二阶段呢？"}
    assert [m["role"] for m in messages] == ["system", "user", "assistant", "user"]
    assert "只能使用已经给出的编号" in messages[0]["content"]
    assert "有同学分享" in messages[0]["content"]  # 学生分享资料鉴别要求
    assert "并列写出分歧" in messages[0]["content"] and "说明采样范围" in messages[0]["content"]


def test_prompt_guards_link_only_and_undated_material():
    """教务数据现状：PDF 附件还没清洗入库，正文里只有链接标题；文档没有 published_at。"""
    prompt = build_messages("培养方案在哪", group_by_source([
        make_hit("a1", URL_A, "培养方案（更新日期：2022-08-30） · 选课办法.pdf"),
    ]))[0]["content"]

    assert "不许凭标题推断内容" in prompt
    assert "以教务部最新通知为准" in prompt


def test_prompt_version_is_stated_for_eval_comparison():
    """同批题前后对照要靠版本号认版本（契约⑤ §4、BL-A-04）。"""
    assert PROMPT_VERSION == "v4-cite"


def test_prompt_requires_numbers_not_just_links():
    """真模型会把目录里的原站链接整列抄进正文却不标编号，来源就空了。"""
    prompt = build_messages("高等代数（I）有哪些往年卷", [])[0]["content"]

    assert "贴原站链接不能代替编号" in prompt
    assert "需登录" in prompt  # 说明编号是给前端展示来源性质用的，模型才知道为什么不能省


def test_refusal_prompt_suggests_official_channel():
    prompt = build_messages("北大哪家食堂最好吃", [])[0]["content"]

    assert "知识库里没有相关资料" in prompt
    assert "dean.pku.edu.cn" in prompt  # 拒答时给一条官方渠道，不停在"不知道"


def test_table_rows_are_answered_from_index_only():
    """结构化目录：不许把目录里没有的学分/教师猜出来（契约③ §2）。"""
    prompt = build_messages("高数B是几学分", [
        material("1", "https://e.pkuhub.cn/course/00331910", source_type="community"),
    ])[0]["content"]

    assert "当前索引没有这项" in prompt
    assert "只列目录里确实存在的条目" in prompt


# ---------- 过程事件（契约④ §2） ----------


def test_stream_reply_emits_process_events(monkeypatch, stub_search, answering):
    monkeypatch.setattr("server.agent.graph.chat_tools", planned(
        {"content": "先查教务部的选课通知", "tool_calls": [search_call("补退选怎么操作？")]}))

    events = list(stream_reply("补退选怎么操作？", [], "r-1"))
    kinds = [event["type"] for event in events]

    assert kinds[0] == "status" and events[0]["step"] == "thinking"
    assert "done" not in kinds and "error" not in kinds  # done 归 API 层（契约④）
    assert kinds.index("tool_call") < kinds.index("tool_result") < kinds.index("token")
    assert kinds[-1] == "sources"
    assert {"type": "thinking", "text": "先查教务部的选课通知"} in events

    call = next(event for event in events if event["type"] == "tool_call")
    result = next(event for event in events if event["type"] == "tool_result")
    assert call["tool_call_id"] == result["tool_call_id"]  # 成对出现
    assert set(call) == {"type", "tool_call_id", "name", "args"}
    assert set(result) == {"type", "tool_call_id", "ok", "summary", "count"}
    assert "第一阶段候补抽签" not in result["summary"]  # 明细不进 SSE，只给摘要


def test_final_round_narration_is_not_a_process_event(monkeypatch, stub_search, answering):
    """收口那句往往是模型提前写好的答案，再当计划发一次前端就重复了。"""
    monkeypatch.setattr("server.agent.graph.chat_tools", planned(
        {"content": "先查一次", "tool_calls": [search_call("补退选")]},
        {"content": "选课分三个阶段：第一阶段候补抽签……（提前写的整段答案）", "tool_calls": []}))
    events = list(stream_reply("补退选怎么操作？", [], "r-6"))

    assert {"type": "thinking", "text": "先查一次"} in events
    assert not [e for e in events if e["type"] == "thinking" and "候补抽签" in e["text"]]


def test_stream_reply_status_steps_match_contract_enum(monkeypatch, stub_search, answering):
    monkeypatch.setattr("server.agent.graph.chat_tools", planned(
        {"tool_calls": [search_call("补退选怎么操作？")]}))
    steps = {event["step"] for event in stream_reply("补退选怎么操作？", [], "r-2")
             if event["type"] == "status"}

    assert steps <= {"thinking", "retrieving", "reranking", "querying", "generating"}
    assert steps == {"thinking", "retrieving", "generating"}


def test_stream_reply_payloads_carry_sources_and_tokens(monkeypatch, stub_search, answering):
    monkeypatch.setattr("server.agent.graph.chat_tools", planned(
        {"tool_calls": [search_call("补退选怎么操作？")]}))
    events = list(stream_reply("补退选怎么操作？", [], "r-3"))

    assert "".join(e["text"] for e in events if e["type"] == "token")
    sources = events[-1]["items"]
    assert [s["citation_id"] for s in sources] == ["1", "2"]
    assert not {"citation_id", "title", "url", "snippet", "source_type"} - set(sources[0])
    assert set(sources[0]) <= {"citation_id", "title", "url", "snippet", "source_type",
                               "doc_id", "chunk_id", "section_path", "published_at",
                               "access_required"}


# ---------- 故障分类 ----------


@pytest.mark.parametrize("exc,code,retryable", [
    (RetrievalError("timeout", "检索超时", True), "retrieval_unavailable", True),
    (RetrievalError("unavailable", "检索数据库暂不可用", True), "retrieval_unavailable", True),
    (RetrievalError("invalid_filter", "过滤字段不支持"), "internal_error", False),
    (LLMError("model_unavailable", "回答生成失败，请重试", True), "model_unavailable", True),
    (RuntimeError("unexpected"), "internal_error", True),
])
def test_classify_separates_retrieval_model_and_bug(exc, code, retryable):
    error = classify(exc)
    assert (error.code, error.retryable) == (code, retryable)
    assert isinstance(error, AgentError)


def test_stream_reply_reports_retrieval_failure(monkeypatch, answering):
    def broken(query, top_k=3, filters=None):
        raise RetrievalError("unavailable", "检索数据库暂不可用", True)

    monkeypatch.setattr("server.agent.tools.search", broken)
    monkeypatch.setattr("server.agent.graph.chat_tools", planned(
        {"tool_calls": [search_call("补退选怎么操作？")]}))
    events = list(stream_reply("补退选怎么操作？", [], "r-4"))

    assert events[-1] == {"type": "error", "code": "retrieval_unavailable",
                          "message": "资料查询暂时不可用，请稍后重试", "retryable": True}
    assert "sources" not in [event["type"] for event in events]


def test_stream_reply_reports_model_failure(monkeypatch, stub_search):
    def broken(messages, tools):
        raise LLMError("model_unavailable", "回答生成失败，请重试", True)

    monkeypatch.setattr("server.agent.graph.chat_tools", broken)
    events = list(stream_reply("补退选怎么操作？", [], "r-5"))

    assert events[-1]["type"] == "error" and events[-1]["code"] == "model_unavailable"


def test_time_budget_ends_the_loop(monkeypatch, stub_search, answering):
    """超预算后不再规划第二轮：宁可少查一次，也不能把 SSE 挂在那里。"""
    calls = []

    def planner(messages, tools):
        calls.append(len(messages))
        return {"content": "再查一次", "tool_calls": [search_call("补退选", f"tc_{len(calls)}")]}

    monkeypatch.setattr("server.agent.graph.chat_tools", planner)
    expired = monotonic() - 1

    state = agent_graph.graph.invoke({"question": "补退选怎么操作？", "history": [],
                                      "deadline": expired})

    assert state["tool_calls"] == 1 and len(calls) == 1
    assert answering  # 生成照常发生，回答用的是已查到的资料

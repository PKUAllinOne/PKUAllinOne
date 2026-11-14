"""Agent 固定流水线：编号对齐、社区检索路由、多轮改写与故障分类。

不连数据库、不调真 API（AGENTS.md「测试」）；检索和生成都在 graph 模块命名空间上打桩。
"""

import pytest

from core.llm import LLMError
from server.agent.errors import AgentError
from server.agent.graph import collect_hits, rewrite
from server.agent.prompts import build_messages, render_context
from server.agent.sources import group_by_source, to_sources
from server.agent.stream import classify, stream_reply
from server.retrieval.types import RetrievalError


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


URL_A = "https://dean.pku.edu.cn/web/notice_details.php?id=751"
URL_B = "https://dean.pku.edu.cn/web/notice_details.php?id=703"


def test_same_source_chunks_merge_into_one_citation():
    """同篇通知命中两块：正文只该有一个编号，sources 不能出现对不上的 [3]。"""
    materials = group_by_source([
        make_hit("a-c001", URL_A, "第一阶段候补抽签"),
        make_hit("a-c002", URL_A, "第二阶段先到先得"),
        make_hit("b-c001", URL_B, "中期退课时间"),
    ])

    assert [m["citation_id"] for m in materials] == ["1", "2"]
    assert "第二阶段先到先得" in materials[0]["text"]  # 同来源的块拼进同一份资料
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


def test_search_only_queries_official_materials(monkeypatch):
    """本期不接社区经验检索（树洞不采集），检索只走官方一路。"""
    calls = []

    def fake_search(query, top_k=3, filters=None):
        calls.append(filters)
        return [make_hit("a1", URL_A, "官方", source_type="official")]

    monkeypatch.setattr("server.agent.graph.search", fake_search)
    assert len(collect_hits("补退选怎么操作？")) == 1
    assert calls == [None]

    calls.clear()
    collect_hits("这门课体验怎么样，选课建议有吗？")
    assert calls == [None]  # 不为体验类问题多花一次 embedding


def test_community_materials_keep_markers_for_frontend(monkeypatch):
    """学生分享资料（Plib 目录条目）作为 community 进来时，标记与权限位要带对。"""
    def fake_search(query, top_k=3, filters=None):
        return [
            make_hit("a1", URL_A, "官方资料", source_type="official", score=0.4),
            make_hit("m1", "https://e.pkuhub.cn/material/1070", "高数B上期中试题",
                     source_type="community", score=0.9),
        ]

    monkeypatch.setattr("server.agent.graph.search", fake_search)
    hits = collect_hits("高数B有哪些往年卷？")

    assert [h["source_type"] for h in hits] == ["official", "community"]
    materials = group_by_source(hits)
    assert materials[0]["label"] == "官方资料" and materials[1]["label"] == "学生分享资料"
    assert materials[1]["access_required"] is True
    assert "高数B上期中试题" in materials[1]["text"]


def test_rewrite_skipped_without_history(monkeypatch):
    def boom(messages):
        raise AssertionError("无历史时不该多花一次模型调用")

    monkeypatch.setattr("server.agent.graph.chat", boom)
    assert rewrite({"question": "补退选怎么操作？"}) == {"search_query": "补退选怎么操作？"}


def test_rewrite_uses_history_and_falls_back_on_failure(monkeypatch):
    state = {"question": "那第二阶段呢？",
             "history": [{"role": "user", "content": "补退选怎么操作？"},
                         {"role": "assistant", "content": "分三个阶段。"}]}
    seen = []

    def fake_chat(messages):
        seen.append(messages)
        return "补退选的第二阶段怎么操作？"

    monkeypatch.setattr("server.agent.graph.chat", fake_chat)
    assert rewrite(state)["search_query"] == "补退选的第二阶段怎么操作？"
    assert "补退选怎么操作？" in seen[0][0]["content"]  # 历史进的是改写 prompt

    def broken(messages):
        raise LLMError("model_unavailable", "回答生成失败，请重试", True)

    monkeypatch.setattr("server.agent.graph.chat", broken)
    assert rewrite(state)["search_query"] == "那第二阶段呢？"  # 改写失败不拖垮问答


def test_generation_prompt_carries_history_but_last_is_original_question():
    materials = group_by_source([make_hit("a1", URL_A, "候补抽签")])
    messages = build_messages("那第二阶段呢？", materials,
                              [{"role": "user", "content": "补退选怎么操作？"},
                               {"role": "system", "content": "不该透传的角色"},
                               {"role": "assistant", "content": "分三个阶段。"}])

    assert messages[-1] == {"role": "user", "content": "那第二阶段呢？"}  # fixtures 按它匹配
    assert [m["role"] for m in messages] == ["system", "user", "assistant", "user"]
    assert "只能使用下面已经给出的编号" in messages[0]["content"]
    # 学生分享资料交接要求：标明来源性质、分歧与采样范围
    assert "有同学分享" in messages[0]["content"]
    assert "并列写出分歧" in messages[0]["content"]
    assert "说明采样范围" in messages[0]["content"]


def test_prompt_guards_link_only_and_undated_material():
    """教务数据现状：PDF 附件还没清洗入库，正文里只有链接标题；文档没有 published_at。"""
    prompt = build_messages("培养方案在哪", group_by_source([
        make_hit("a1", URL_A, "培养方案（更新日期：2022-08-30） · 选课办法.pdf"),
    ]))[0]["content"]

    assert "不许凭标题推断内容" in prompt
    assert "以教务部最新通知为准" in prompt


@pytest.fixture
def wired(monkeypatch):
    """一次请求的桩：官方资料命中两篇通知，模型回答引用 [1][2]。"""

    def fake_search(query, top_k=3, filters=None):
        return [make_hit("a1", URL_A, "候补抽签"), make_hit("a2", URL_A, "先到先得"),
                make_hit("b1", URL_B, "退课时间")]

    def fake_stream(messages):
        yield from ["选课分三个阶段[1]，退课见通知[2]。"]

    monkeypatch.setattr("server.agent.graph.search", fake_search)
    monkeypatch.setattr("server.agent.graph.chat_stream", fake_stream)
    return fake_search


def test_stream_reply_events_match_contract(wired):
    events = list(stream_reply("补退选怎么操作，退课呢？", [], "r-1"))
    kinds = [event["type"] for event in events]

    assert events[0] == {"type": "status", "step": "retrieving", "message": "正在查找相关资料"}
    assert "done" not in kinds and "error" not in kinds  # done 归 API 层（契约④）
    assert kinds.count("status") == 2  # retrieving + generating，隐式思考不外泄
    assert kinds[-1] == "sources"
    assert "".join(event["text"] for event in events if event["type"] == "token")

    sources = events[-1]["items"]
    assert [s["citation_id"] for s in sources] == ["1", "2"]  # 同篇通知的两块已合并
    assert not {"citation_id", "title", "url", "snippet", "source_type"} - set(sources[0])
    assert set(sources[0]) <= {"citation_id", "title", "url", "snippet", "source_type",
                               "doc_id", "chunk_id", "section_path", "published_at",
                               "access_required"}


def test_community_sources_keep_markers_for_frontend():
    """学生分享资料进 sources 时要带社区标识与权限位（契约④ §3）。"""
    materials = group_by_source([
        make_hit("m1", "https://e.pkuhub.cn/material/1070", "高数B上期中试题",
                 source_type="community"),
    ])

    cited = to_sources(materials, answer="有同学分享过这份试题[1]。")
    assert cited and cited[0]["source_type"] == "community"
    assert cited[0]["access_required"] is True
    assert cited[0]["url"] == "https://e.pkuhub.cn/material/1070"


def test_history_reaches_the_graph(monkeypatch):
    queries = []
    prompts = []

    def fake_search(query, top_k=3, filters=None):
        queries.append(query)
        return [make_hit("a1", URL_A, "候补抽签")]

    def fake_chat(messages):
        prompts.append(messages[0]["content"])
        return "补退选第二阶段怎么操作？"

    def fake_stream(messages):
        yield "见 [1]。"

    monkeypatch.setattr("server.agent.graph.search", fake_search)
    monkeypatch.setattr("server.agent.graph.chat", fake_chat)
    monkeypatch.setattr("server.agent.graph.chat_stream", fake_stream)

    events = list(stream_reply("那第二阶段呢？",
                               [{"role": "user", "content": "补退选怎么操作？"}], "r-3"))

    assert "补退选怎么操作？" in prompts[0]  # 历史只进改写 prompt
    assert queries == ["补退选第二阶段怎么操作？"]  # 检索用的是改写后的完整问题
    assert events[-1]["items"][0]["citation_id"] == "1"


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


def test_stream_reply_reports_retrieval_failure(monkeypatch):
    def broken(query, top_k=3, filters=None):
        raise RetrievalError("unavailable", "检索数据库暂不可用", True)

    monkeypatch.setattr("server.agent.graph.search", broken)
    events = list(stream_reply("补退选怎么操作？", [], "r-4"))

    assert events[-1] == {"type": "error", "code": "retrieval_unavailable",
                          "message": "资料查询暂时不可用，请稍后重试", "retryable": True}
    assert "sources" not in [event["type"] for event in events]

"""第四阶段：图片多模态与 token 计量（契约④ §2.1/§2.2）。

视觉模型、工具决策、生成都在 `server.agent.graph` 命名空间打桩，不调真 API。
图片只允许作为本轮用户消息的输入；usage 只上报不扣额度。
"""

from __future__ import annotations

import pytest

from core.llm import LLMError
from server.agent import graph as agent_graph
from server.agent.prompts import IMAGE_UNAVAILABLE
from server.agent.stream import stream_reply

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 16
NOTES = "【图片1】表格：课程名称、退课截止日期。截止日期一栏无法辨认。"


def _stub(monkeypatch, *, vision_usage=(40, 0, 40), plan_usage=(100, 5, 105),
          generate_usage=(200, 20, 220), notes: str = NOTES, vision_error=None):
    seen = {"vision": [], "plan": [], "generate": []}

    def fake_describe(question, images, *, deadline=None, stop=None, usage=None):
        seen["vision"].append((question, images))
        if vision_error is not None:
            raise vision_error
        if usage is not None and vision_usage is not None:
            usage.update(dict(zip(("prompt_tokens", "completion_tokens", "total_tokens"),
                                  vision_usage)))
        return notes

    def fake_plan(messages, tools, *, deadline=None, stop=None, usage=None):
        seen["plan"].append(messages)
        if usage is not None and plan_usage is not None:
            usage.update(dict(zip(("prompt_tokens", "completion_tokens", "total_tokens"),
                                  plan_usage)))
        return {"content": "", "tool_calls": []}

    def fake_generate(messages, *, deadline=None, stop=None, usage=None):
        seen["generate"].append(messages)
        if usage is not None and generate_usage is not None:
            usage.update(dict(zip(("prompt_tokens", "completion_tokens", "total_tokens"),
                                  generate_usage)))
        yield "图片转写里的截止日期需要在资料中核实。"

    monkeypatch.setattr(agent_graph, "describe_images", fake_describe)
    monkeypatch.setattr(agent_graph, "vision_model", lambda: "vision-test")
    monkeypatch.setattr(agent_graph, "chat_tools", fake_plan)
    monkeypatch.setattr(agent_graph, "chat_stream", fake_generate)
    return seen


def _usage(event: dict) -> dict:
    return {key: event[key] for key in ("prompt_tokens", "completion_tokens",
                                        "total_tokens", "estimated")}


def test_image_notes_reach_prompts_and_usage_is_summed(monkeypatch):
    seen = _stub(monkeypatch)
    events = list(stream_reply("这张表什么时候截止？", [], "r-images",
                               attachments=[{"id": "a1", "mime": "image/png",
                                             "data": PNG}]))

    assert events[-1]["type"] == "usage"
    assert _usage(events[-1]) == {"prompt_tokens": 340, "completion_tokens": 25,
                                  "total_tokens": 365, "estimated": False}
    assert seen["vision"] and len(seen["vision"][0][1]) == 1

    plan_system = seen["plan"][0][0]["content"]
    answer_system = seen["generate"][0][0]["content"]
    assert NOTES in plan_system and NOTES in answer_system
    # 图片本身只进了视觉调用；后续消息只有文本，assistant 历史永远不会带图。
    for messages in (seen["plan"][0], seen["generate"][0]):
        for message in messages:
            assert isinstance(message["content"], str)
            assert "data:image" not in message["content"]


def test_usage_is_marked_estimated_when_upstream_omits_it(monkeypatch):
    _stub(monkeypatch, vision_usage=None, plan_usage=None, generate_usage=None)
    events = list(stream_reply("还有名额吗？", [], "r-estimate",
                               attachments=[{"id": "a2", "data": PNG}]))

    usage = events[-1]
    assert usage["type"] == "usage" and usage["estimated"] is True
    assert usage["total_tokens"] > 0
    assert usage["prompt_tokens"] > 0 and usage["completion_tokens"] > 0


def test_invalid_attachment_is_rejected_before_any_model_call(monkeypatch):
    seen = _stub(monkeypatch)
    events = list(stream_reply("看看这张图", [], "r-bad",
                               attachments=[{"id": "x", "data": b"not-an-image"}]))

    assert len(events) == 1 and events[0]["type"] == "error"
    assert events[0]["code"] == "unsupported_media_type"
    assert seen["vision"] == seen["plan"] == seen["generate"] == []


def test_vision_disabled_degrades_without_pretending_to_see(monkeypatch):
    seen = _stub(monkeypatch)
    monkeypatch.setattr(agent_graph, "vision_model", lambda: "")
    events = list(stream_reply("这张图里的截止日期是？", [], "r-off",
                               attachments=[{"id": "a3", "data": PNG}]))

    assert events[-1]["type"] == "usage"
    assert seen["vision"] == []
    note = IMAGE_UNAVAILABLE.format(count=1)
    assert note in seen["plan"][0][0]["content"]
    assert note in seen["generate"][0][0]["content"]


def test_vision_failure_degrades_and_still_reports_usage(monkeypatch):
    _stub(monkeypatch, vision_error=LLMError("model_unavailable", "读图失败", True))
    events = list(stream_reply("这张图里的截止日期是？", [], "r-vision-fail",
                               attachments=[{"id": "a4", "data": PNG}]))

    assert "error" not in {event["type"] for event in events}
    assert events[-1]["type"] == "usage" and events[-1]["estimated"] is True


def test_interrupted_generation_still_reports_usage(monkeypatch):
    def broken(messages, *, deadline=None, stop=None, usage=None):
        if usage is not None:
            usage.update({"prompt_tokens": 60, "completion_tokens": 0, "total_tokens": 60})
        yield "只写了一半"
        raise LLMError("timeout", "回答生成超时，请重试", True)

    _stub(monkeypatch)
    monkeypatch.setattr(agent_graph, "chat_stream", broken)

    events = list(stream_reply("这张图里的截止日期是？", [], "r-cut",
                               attachments=[{"id": "a5", "data": PNG}]))
    kinds = [event["type"] for event in events]
    assert kinds[-2:] == ["usage", "error"]
    assert events[-2]["estimated"] is True
    assert events[-2]["completion_tokens"] > 0


@pytest.mark.parametrize("data", [b"\xff\xd8\xff" + b"0" * 8,
                                  b"GIF89a" + b"0" * 8,
                                  b"RIFF1234WEBP" + b"0" * 8])
def test_supported_image_formats_are_accepted(monkeypatch, data):
    _stub(monkeypatch)
    events = list(stream_reply("这是什么？", [], "r-fmt",
                               attachments=[{"id": "f", "data": data}]))
    assert "error" not in {event["type"] for event in events}

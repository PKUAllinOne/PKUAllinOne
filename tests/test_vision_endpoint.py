"""chat_vision 的端点解耦：VISION_BASE_URL / VISION_API_KEY 优先，留空回退 DeepSeek。"""

from __future__ import annotations

from types import SimpleNamespace as NS

import pytest

from core.llm import LLMError, chat_vision
from core.llm import client as llm


def _install_fake(monkeypatch):
    created = []
    calls = []

    class FakeClient:
        def __init__(self, **kwargs):
            created.append(kwargs)
            self.closed = 0
            self.chat = NS(completions=NS(create=self._create))

        def _create(self, **kwargs):
            calls.append(kwargs)
            return NS(choices=[NS(message=NS(content="转写成功"))], usage=None)

        def close(self):
            self.closed += 1

    import openai

    monkeypatch.setattr(openai, "OpenAI", FakeClient)
    monkeypatch.setattr(llm, "DEEPSEEK_API_KEY", "deepseek-key")
    return created, calls


def test_vision_uses_dedicated_endpoint_when_configured(monkeypatch):
    created, calls = _install_fake(monkeypatch)
    monkeypatch.setattr(llm, "VISION_BASE_URL", "https://vision.example.com/v1")
    monkeypatch.setattr(llm, "VISION_API_KEY", "vision-key")

    assert chat_vision([{"role": "user", "content": "看图"}], model="vision-model") == "转写成功"
    assert created[0]["base_url"] == "https://vision.example.com/v1"
    assert created[0]["api_key"] == "vision-key"
    assert calls[0]["model"] == "vision-model"


def test_vision_falls_back_to_deepseek_when_blank(monkeypatch):
    created, calls = _install_fake(monkeypatch)
    monkeypatch.setattr(llm, "VISION_BASE_URL", "")
    monkeypatch.setattr(llm, "VISION_API_KEY", "")

    assert chat_vision([{"role": "user", "content": "看图"}], model="deepseek-flash") == "转写成功"
    assert created[0]["base_url"] == "https://api.deepseek.com"
    assert created[0]["api_key"] == "deepseek-key"
    assert calls[0]["model"] == "deepseek-flash"


def test_vision_blank_model_creates_no_client(monkeypatch):
    created, _ = _install_fake(monkeypatch)
    with pytest.raises(LLMError) as error:
        chat_vision([{"role": "user", "content": "看图"}], model="  ")
    assert error.value.code == "vision_unavailable"
    assert created == []

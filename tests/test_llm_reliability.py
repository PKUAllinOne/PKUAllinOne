"""模型 SDK 边界 FakeClient：禁止真实 API，验证总期限与资源回收。"""

from threading import Event
from time import monotonic
from types import SimpleNamespace as NS

import pytest

from core.llm import LLMError, chat, chat_stream, chat_tools
from core.llm import client as llm

MESSAGES = [{"role": "user", "content": "边界测试"}]


class FakeStream:
    def __init__(self, chunks=None):
        self.chunks = chunks or ["甲", "乙"]
        self.closed = Event()
        self.close_count = 0

    def __iter__(self):
        for text in self.chunks:
            if self.closed.is_set():
                return
            yield NS(choices=[NS(delta=NS(content=text))])

    def close(self):
        self.close_count += 1
        self.closed.set()


class FakeClient:
    def __init__(self, *, api_key, base_url, timeout, max_retries):
        self.config = {"timeout": timeout, "max_retries": max_retries}
        self.calls = []
        self.closed = Event()
        self.close_count = 0
        self.stream = FakeStream()
        self.create_hook = None
        self.completion = NS(choices=[NS(message=NS(content="完成", tool_calls=[]))])
        self.chat = NS(completions=NS(create=self.create))

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if self.create_hook:
            return self.create_hook(kwargs)
        return self.stream if kwargs["stream"] else self.completion

    def close(self):
        self.close_count += 1
        self.closed.set()


@pytest.fixture
def clients(monkeypatch):
    import openai

    created = []

    def factory(**kwargs):
        instance = FakeClient(**kwargs)
        created.append(instance)
        return instance

    monkeypatch.setattr(openai, "OpenAI", factory)
    monkeypatch.setattr(llm, "DEEPSEEK_API_KEY", "fake-boundary-key")
    monkeypatch.setenv("DEEPSEEK_TIMEOUT", "60")
    return created


@pytest.mark.parametrize("operation", [chat, lambda m, **kw: chat_tools(m, [], **kw),
                                       lambda m, **kw: list(chat_stream(m, **kw))])
def test_expired_deadline_creates_no_client(clients, operation):
    with pytest.raises(LLMError) as error:
        operation(MESSAGES, deadline=monotonic() - 1)
    assert error.value.code == "timeout"
    assert clients == []


@pytest.mark.parametrize("operation", [chat, lambda m, **kw: chat_tools(m, [], **kw),
                                       lambda m, **kw: list(chat_stream(m, **kw))])
def test_remaining_timeout_retries_and_close(clients, operation):
    deadline = monotonic() + 3
    operation(MESSAGES, deadline=deadline)
    instance = clients[0]
    assert 0 < instance.config["timeout"] <= 3
    assert instance.config["max_retries"] == 0
    assert 0 < instance.calls[0]["timeout"] <= instance.config["timeout"]
    assert instance.closed.wait(1)
    assert instance.close_count == 1
    if instance.calls[0]["stream"]:
        assert instance.stream.closed.wait(1)
        assert instance.stream.close_count == 1


def test_configured_timeout_caps_remaining(clients, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_TIMEOUT", "0.4")
    chat(MESSAGES, deadline=monotonic() + 20)
    assert clients[0].config["timeout"] == 0.4
    assert clients[0].calls[0]["timeout"] == 0.4


def test_pre_cancelled_creates_no_client(clients):
    stop = Event()
    stop.set()
    with pytest.raises(LLMError) as error:
        chat(MESSAGES, stop=stop)
    assert error.value.code == "cancelled"
    assert clients == []


def test_cancelled_stream_closes_both_resources(clients):
    stop = Event()
    stream = chat_stream(MESSAGES, deadline=monotonic() + 2, stop=stop)
    assert next(stream) == "甲"
    stop.set()
    with pytest.raises(LLMError) as error:
        next(stream)
    assert error.value.code == "cancelled"
    assert clients[0].closed.wait(1) and clients[0].stream.closed.wait(1)
    assert clients[0].close_count == clients[0].stream.close_count == 1


def test_generator_close_closes_client_and_stream(clients):
    stream = chat_stream(MESSAGES, deadline=monotonic() + 2)
    assert next(stream) == "甲"
    stream.close()
    assert clients[0].closed.wait(1) and clients[0].stream.closed.wait(1)
    assert clients[0].close_count == clients[0].stream.close_count == 1


def test_sdk_failure_is_sanitized_and_client_closed(clients, monkeypatch, caplog):
    original_create = FakeClient.create

    def broken(self, **kwargs):
        raise RuntimeError("private-key request-text")

    monkeypatch.setattr(FakeClient, "create", broken)
    with pytest.raises(LLMError, match="回答生成失败"):
        chat(MESSAGES)
    assert clients[0].closed.wait(1)
    assert "RuntimeError" in caplog.text
    assert "private-key" not in caplog.text and "request-text" not in caplog.text
    monkeypatch.setattr(FakeClient, "create", original_create)


def test_timeout_after_sdk_return_is_not_success(clients, monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(llm, "monotonic", lambda: clock[0])

    def late(self, **kwargs):
        clock[0] = 103.0
        return self.completion

    monkeypatch.setattr(FakeClient, "create", late)
    with pytest.raises(LLMError) as error:
        chat(MESSAGES, deadline=102.0)
    assert error.value.code == "timeout"
    assert clients[0].closed.wait(1)


def test_blocked_sync_sdk_wait_is_bounded(clients, monkeypatch):
    entered, finished = Event(), Event()

    def blocking(self, **kwargs):
        entered.set()
        try:
            self.closed.wait(2)
            return self.completion
        finally:
            finished.set()

    monkeypatch.setattr(FakeClient, "create", blocking)
    started = monotonic()
    with pytest.raises(LLMError) as error:
        chat(MESSAGES, deadline=started + 0.15)
    assert entered.is_set() and error.value.code == "timeout"
    assert monotonic() - started < 1.0
    assert clients[0].closed.wait(1) and finished.wait(1)


def test_cancel_during_blocked_create_returns_and_closes(clients, monkeypatch):
    stop = Event()
    finished = Event()

    def blocking(self, **kwargs):
        stop.set()
        try:
            self.closed.wait(2)
            return self.completion
        finally:
            finished.set()

    monkeypatch.setattr(FakeClient, "create", blocking)
    with pytest.raises(LLMError) as error:
        chat(MESSAGES, deadline=monotonic() + 2, stop=stop)
    assert error.value.code == "cancelled"
    assert clients[0].closed.wait(1) and finished.wait(1)


def test_late_stream_is_closed_even_after_waiter_cancelled(clients, monkeypatch):
    stop, returned = Event(), Event()

    def late(self, **kwargs):
        stop.set()
        self.closed.wait(2)
        returned.set()
        return self.stream

    monkeypatch.setattr(FakeClient, "create", late)
    with pytest.raises(LLMError):
        list(chat_stream(MESSAGES, deadline=monotonic() + 2, stop=stop))
    assert returned.wait(1)
    assert clients[0].stream.closed.wait(1)
    assert clients[0].stream.close_count == clients[0].close_count == 1


@pytest.mark.parametrize("arguments", ["[1]", "null", "{broken"])
def test_bad_tool_arguments_fail_and_close(clients, monkeypatch, arguments):
    def completion(self, **kwargs):
        call = NS(id="tc", function=NS(name="search", arguments=arguments))
        return NS(choices=[NS(message=NS(content="", tool_calls=[call]))])

    monkeypatch.setattr(FakeClient, "create", completion)
    with pytest.raises(LLMError):
        chat_tools(MESSAGES, [])
    assert clients[0].closed.wait(1)


def test_blocked_stream_next_is_bounded_and_closed(clients, monkeypatch):
    finished = Event()

    def blocking_iter(self):
        yield NS(choices=[NS(delta=NS(content="首段"))])
        try:
            self.closed.wait(2)
            yield NS(choices=[NS(delta=NS(content="迟到段"))])
        finally:
            finished.set()

    monkeypatch.setattr(FakeStream, "__iter__", blocking_iter)
    started = monotonic()
    stream = chat_stream(MESSAGES, deadline=started + 0.15)
    assert next(stream) == "首段"
    with pytest.raises(LLMError) as error:
        next(stream)
    assert error.value.code == "timeout" and monotonic() - started < 1.0
    assert clients[0].closed.wait(1) and clients[0].stream.closed.wait(1)
    assert finished.wait(1)


def test_stream_midflight_error_closes_and_sanitizes(clients, monkeypatch, caplog):
    def broken_iter(self):
        yield NS(choices=[NS(delta=NS(content="首段"))])
        raise RuntimeError("secret-request-content")

    monkeypatch.setattr(FakeStream, "__iter__", broken_iter)
    stream = chat_stream(MESSAGES, deadline=monotonic() + 2)
    assert next(stream) == "首段"
    with pytest.raises(LLMError, match="回答生成失败"):
        next(stream)
    assert clients[0].closed.wait(1) and clients[0].stream.closed.wait(1)
    assert "secret-request-content" not in caplog.text


def test_blocked_stream_close_does_not_block_client_close_or_waiter(clients, monkeypatch):
    entered, unblock, finished = Event(), Event(), Event()
    original_close = FakeStream.close

    def blocking_close(self):
        entered.set()
        try:
            unblock.wait(2)
            original_close(self)
        finally:
            finished.set()

    monkeypatch.setattr(FakeStream, "close", blocking_close)
    started = monotonic()
    try:
        assert list(chat_stream(MESSAGES, deadline=started + 0.2)) == ["甲", "乙"]
        assert monotonic() - started < 1.0
        assert entered.wait(1) and clients[0].closed.wait(1)
    finally:
        unblock.set()
    assert finished.wait(1) and clients[0].stream.close_count == 1


def test_multiturn_messages_are_passed_unchanged(clients):
    history = [{"role": "user", "content": "课程资料"},
               {"role": "assistant", "content": "已有目录"},
               {"role": "user", "content": "还有吗"}]
    assert chat(history) == "完成"
    assert clients[0].calls[0]["messages"] == history

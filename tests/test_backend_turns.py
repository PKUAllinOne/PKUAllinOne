"""后端轮次回归：外部接口全桩，数据库与模型均不联网。"""

import asyncio
import secrets
import threading
import time

import pytest
from fastapi.testclient import TestClient

from server.api import chat, sessions_repo
from server.api.auth_tokens import create_access_token
from server.api.errors import ApiHTTPError
from server.api.main import app
from tests.auth_fakes import MemoryStore
from tests.test_auth_sessions import _parse_sse


def _refuse_db():
    raise OSError("禁止连接真实数据库")


@pytest.fixture
def store(monkeypatch):
    monkeypatch.setenv("APP_ENV", "ci")
    monkeypatch.setenv("JWT_SECRET", secrets.token_urlsafe(32))
    for target in ("server.api.main.db_connect", "server.api.sessions_repo.connect",
                   "server.api.users_repo.connect", "core.db.connect"):
        monkeypatch.setattr(target, _refuse_db)
    memory = MemoryStore()
    memory.install(monkeypatch)
    monkeypatch.setattr("server.api.agent_events.stream_reply", _success)
    return memory


def _success(message, history=None, request_id="", user_context=None, *, deadline=None, stop=None):
    yield {"type": "token", "text": "回答"}
    yield {"type": "sources", "items": [{"title": "离线引用"}]}


def _identity(store, account="alice"):
    user = store.create_user(account, "unused-test-hash")
    return user.id, {"Authorization": "Bearer " + create_access_token(user.id)}


def _prepared(store, user_id=None, sid=None, key="key", message="问题"):
    user_id = user_id or _identity(store)[0]
    return chat.prepare_chat(user_id, sid, message, key)


def test_completed_replay_fixed_ids_no_agent(monkeypatch, store):
    _, headers = _identity(store)
    body = {"message": "问题", "client_request_id": "repeat"}
    with TestClient(app) as client:
        first = client.post("/api/chat", headers=headers, json=body)
        monkeypatch.setattr("server.api.agent_events.stream_reply",
                            lambda *a, **k: pytest.fail("重放不得调用Agent"))
        second = client.post("/api/chat", headers=headers, json=body)
    assert first.status_code == second.status_code == 200
    events = _parse_sse(first.text)
    assert _parse_sse(second.text) == [e for e in events if e[0] in ("token", "sources", "done")]
    sid = next(p["session_id"] for n, p in events if n == "done")
    assert len(store.messages[sid]) == 2
    assert store.messages[sid][1].id == next(p["message_id"] for n, p in events if n == "done")


def test_body_and_session_conflict_and_user_key_isolation(store):
    user_a, headers_a = _identity(store)
    _, headers_b = _identity(store, "bob")
    body = {"message": "原问题", "client_request_id": "same"}
    with TestClient(app) as client:
        a = client.post("/api/chat", headers=headers_a, json=body)
        sid = next(p["session_id"] for n, p in _parse_sse(a.text) if n == "done")
        for conflict in ({**body, "message": "另一问题"}, {**body, "session_id": sid}):
            res = client.post("/api/chat", headers=headers_a, json=conflict)
            assert res.status_code == 409
            assert res.json()["code"] == "request_conflict"
        b = client.post("/api/chat", headers=headers_b, json=body)
        assert b.status_code == 200
        foreign = client.post("/api/chat", headers=headers_b, json={**body, "session_id": sid})
        assert foreign.status_code == 404
    assert len(store.list_sessions(user_a)) == 1
    assert len(store.turns) == 2


def test_running_same_key_and_same_session_other_key_conflict(store):
    uid, headers = _identity(store)
    sid = store.create_session(uid).id
    turn = _prepared(store, uid, sid)
    assert [m.status for m in store.messages[sid]] == ["completed", "running"]
    with TestClient(app) as client:
        for key, code in (("key", "turn_running"), ("other", "session_busy")):
            res = client.post("/api/chat", headers=headers,
                              json={"message": "问题", "session_id": sid, "client_request_id": key})
            assert res.status_code == 409
            assert res.json()["code"] == code
    assert store.turns[turn.id]["active"]
    assert len(store.messages[sid]) == 2


def test_concurrent_prepare_one_winner(store):
    from concurrent.futures import ThreadPoolExecutor
    uid, _ = _identity(store)
    sid = store.create_session(uid).id
    barrier = threading.Barrier(2)

    def prepare(key):
        barrier.wait(timeout=2)
        try:
            return _prepared(store, uid, sid, key=key)
        except ApiHTTPError as exc:
            return exc.status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(prepare, ["one", "two"]))
    assert sum(isinstance(r, sessions_repo.PreparedTurn) for r in results) == 1
    assert 409 in results
    assert len(store.messages[sid]) == 2


def test_empty_id_compatible_not_cross_request_idempotent(store):
    _, headers = _identity(store)
    with TestClient(app) as client:
        for key in (None, "", "  "):
            res = client.post("/api/chat", headers=headers,
                              json={"message": "问题", "client_request_id": key})
            assert any(n == "done" for n, _ in _parse_sse(res.text))
    assert len(store.turns) == len(store.sessions) == 3


@pytest.mark.parametrize("terminal", ["failed", "cancelled"])
def test_terminal_replay_excluded_from_history(monkeypatch, store, terminal):
    uid, headers = _identity(store)
    sid = store.create_session(uid).id
    turn = _prepared(store, uid, sid)
    error = {"code": terminal, "message": "已终止", "retryable": False}
    assert store.finish_turn(turn.id, status=terminal, content="半截", sources=[], error=error)
    assert not store.finish_turn(turn.id, status="completed", content="错误覆盖", sources=[])
    assert store.load_history_for_agent(uid, sid) == []
    monkeypatch.setattr("server.api.agent_events.stream_reply",
                        lambda *a, **k: pytest.fail("失败取消重放不得调Agent"))
    with TestClient(app) as client:
        res = client.post("/api/chat", headers=headers,
                          json={"message": "问题", "session_id": sid, "client_request_id": "key"})
    assert _parse_sse(res.text) == [("token", {"text": "半截"}),
                                   ("error", {**error, "request_id": "key"})]
    next_turn = _prepared(store, uid, sid, key="new")
    assert next_turn.history == []
    assert len(store.messages[sid]) == 4


def test_history_preserves_whole_turns_and_legacy_without_pairing(store):
    uid, _ = _identity(store)
    sid = store.create_session(uid).id
    store.insert_message(sid, role="assistant", content="旧记录", status="completed")
    assert store.load_history_for_agent(uid, sid) == [{"role": "assistant", "content": "旧记录"}]
    for i in range(12):
        turn = _prepared(store, uid, sid, key=str(i), message=f"问{i}")
        store.finish_turn(turn.id, status="completed", content=f"答{i}", sources=[])
    history = store.load_history_for_agent(uid, sid)
    assert len(history) == 20
    assert history == [m for i in range(2, 12) for m in (
        {"role": "user", "content": f"问{i}"}, {"role": "assistant", "content": f"答{i}"})]


def test_stale_replay_no_automatic_reexecution_or_release(store):
    uid, _ = _identity(store)
    turn = _prepared(store, uid)
    store.turns[turn.id]["expires"] = time.monotonic() - 1
    replay = _prepared(store, uid)
    assert replay.status == "failed" and replay.error["code"] == "stale_turn"
    assert store.turns[turn.id]["active"]
    with pytest.raises(ApiHTTPError) as caught:
        _prepared(store, uid, turn.session_id, key="new")
    assert caught.value.status_code == 409
    with pytest.raises(ValueError):
        store.release_stale_turn(uid, turn.id)
    assert not store.release_stale_turn("foreign", turn.id, confirmed_stopped=True)
    assert store.release_stale_turn(uid, turn.id, confirmed_stopped=True)
    assert _prepared(store, uid, turn.session_id, key="new").history == []


def test_prepare_storage_failure_http_safe(monkeypatch, store):
    _, headers = _identity(store)
    def fail(*a, **k):
        raise OSError("内部连接细节不得回显")
    monkeypatch.setattr(sessions_repo, "prepare_turn", fail)
    monkeypatch.setattr("server.api.agent_events.stream_reply",
                        lambda *a, **k: pytest.fail("准备失败不得调Agent"))
    with TestClient(app) as client:
        res = client.post("/api/chat", headers=headers, json={"message": "问题"})
    assert res.status_code == 503
    assert res.json()["code"] == "storage_unavailable"
    assert "内部连接细节" not in res.text
    assert not store.turns


def test_finish_storage_failure_no_duplicate_insert(monkeypatch, store):
    uid, headers = _identity(store)
    def fail(*a, **k):
        raise OSError("内部存储细节")
    monkeypatch.setattr(sessions_repo, "finish_turn", fail)
    with TestClient(app) as client:
        res = client.post("/api/chat", headers=headers,
                          json={"message": "问题", "client_request_id": "save"})
    events = _parse_sse(res.text)
    assert [p["code"] for n, p in events if n == "error"] == ["storage_unavailable"]
    assert not any(n == "done" for n, _ in events)
    sid = store.list_sessions(uid)[0].id
    assert len(store.messages[sid]) == 2
    assert store.messages[sid][1].status == "running"
    assert store.load_history_for_agent(uid, sid) == []


def test_ambiguous_commit_replay_completed_without_duplicate(monkeypatch, store):
    _, headers = _identity(store)
    def committed_then_failed(*a, **k):
        store.finish_turn(*a, **k)
        raise OSError("提交回执丢失")
    monkeypatch.setattr(sessions_repo, "finish_turn", committed_then_failed)
    body = {"message": "问题", "client_request_id": "save"}
    with TestClient(app) as client:
        first = client.post("/api/chat", headers=headers, json=body)
        assert "event: done" not in first.text
        monkeypatch.setattr("server.api.agent_events.stream_reply",
                            lambda *a, **k: pytest.fail("提交后重放不得调Agent"))
        replay = client.post("/api/chat", headers=headers, json=body)
    assert "event: done" in replay.text
    assert len(next(iter(store.messages.values()))) == 2


class FakeRequest:
    disconnected = False
    async def is_disconnected(self):
        return self.disconnected


def _stream(turn, request, **kwargs):
    return chat.sse_chat_stream("问题", turn.session_id, "key", request, turn.history,
                                turn_id=turn.id, message_id=turn.assistant_message_id, **kwargs)


def test_cancelled_error_terminal_and_same_thread_close(monkeypatch, store):
    turn = _prepared(store)
    release, closed = threading.Event(), threading.Event()
    threads = []
    def blocking(*a, stop=None, **k):
        threads.append(threading.get_ident())
        try:
            yield {"type": "token", "text": "部分"}
            release.wait(timeout=2)
            yield {"type": "token", "text": "不会转发"}
        finally:
            threads.append(threading.get_ident())
            closed.set()
    monkeypatch.setattr("server.api.agent_events.stream_reply", blocking)
    monkeypatch.setenv("CHAT_STOP_GRACE", "0.02")

    async def run():
        consumed = asyncio.Event()
        async def collect():
            async for event in _stream(turn, FakeRequest()):
                if "event: token" in event:
                    consumed.set()
        task = asyncio.create_task(collect())
        try:
            await asyncio.wait_for(consumed.wait(), 1)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            t = store.turns[turn.id]
            assert t["prepared"].status == "cancelled"
            assert t["active"]
            assert not closed.is_set()
        finally:
            release.set()
            assert await asyncio.to_thread(closed.wait, 1)
    asyncio.run(run())
    assert len(threads) == 2 and threads[0] == threads[1]
    assert len(store.messages[turn.session_id]) == 2


def test_timeout_while_next_blocked_keeps_session_busy(monkeypatch, store):
    uid, _ = _identity(store)
    turn = _prepared(store, uid)
    release, closed = threading.Event(), threading.Event()
    captured = {}
    def blocking(*a, deadline=None, stop=None, **k):
        captured.update(deadline=deadline, stop=stop)
        try:
            release.wait(timeout=2)
            yield {"type": "token", "text": "晚到"}
        finally:
            closed.set()
    monkeypatch.setattr("server.api.agent_events.stream_reply", blocking)
    monkeypatch.setenv("CHAT_STOP_GRACE", "0.02")

    async def run():
        try:
            events = [e async for e in _stream(turn, FakeRequest(), deadline=time.monotonic() + .04)]
            error = next(p for n, p in _parse_sse("".join(events)) if n == "error")
            assert error["code"] == "request_timeout"
            assert captured["stop"].is_set()
            assert store.turns[turn.id]["prepared"].status == "failed"
            assert store.turns[turn.id]["active"] and not closed.is_set()
            with pytest.raises(ApiHTTPError) as caught:
                _prepared(store, uid, turn.session_id, key="new")
            assert caught.value.status_code == 409
        finally:
            release.set()
            assert await asyncio.to_thread(closed.wait, 1)
    asyncio.run(run())


def test_disconnect_explicit_cancel_no_done(monkeypatch, store):
    turn = _prepared(store)
    request = FakeRequest()
    request.disconnected = True
    async def run():
        return [e async for e in _stream(turn, request)]
    assert asyncio.run(run()) == []
    assert store.turns[turn.id]["prepared"].status == "cancelled"
    assert len(store.messages[turn.session_id]) == 2


def test_bounded_queue_backpressure_and_stop_owned_close():
    release = threading.Event()
    pulls, closed = [], []
    def generate():
        try:
            for i in range(1000):
                pulls.append(i)
                if i == 16:
                    release.set()
                yield i
        finally:
            closed.append(threading.get_ident())
    stop = threading.Event()
    producer = chat.SyncProducer(generate, stop)
    assert release.wait(timeout=1)
    assert producer.queue.maxsize == 16 and len(pulls) <= 17
    assert asyncio.run(producer.stop_and_wait())
    assert closed == [producer.thread.ident]


def test_prepare_and_finish_not_on_event_loop(monkeypatch, store):
    _, headers = _identity(store)
    observed = []
    original_prepare, original_finish = sessions_repo.prepare_turn, sessions_repo.finish_turn
    def capture(fn):
        def wrapper(*a, **k):
            try:
                asyncio.get_running_loop()
            except RuntimeError:
                observed.append(True)
            else:
                observed.append(False)
            return fn(*a, **k)
        return wrapper
    monkeypatch.setattr(sessions_repo, "prepare_turn", capture(original_prepare))
    monkeypatch.setattr(sessions_repo, "finish_turn", capture(original_finish))
    with TestClient(app) as client:
        res = client.post("/api/chat", headers=headers, json={"message": "问题"})
    assert "event: done" in res.text
    assert observed == [True, True]


def test_generator_exception_failed_terminal_and_no_history(monkeypatch, store):
    uid, _ = _identity(store)
    turn = _prepared(store, uid)
    closed = []
    def raises(*a, **k):
        try:
            yield {"type": "token", "text": "部分"}
            raise RuntimeError("内部实现细节")
        finally:
            closed.append(True)
    monkeypatch.setattr("server.api.agent_events.stream_reply", raises)
    async def run():
        return "".join([e async for e in _stream(turn, FakeRequest())])
    body = asyncio.run(run())
    assert "event: error" in body and "内部实现细节" not in body
    assert closed == [True]
    assert store.turns[turn.id]["prepared"].status == "failed"
    assert store.load_history_for_agent(uid, turn.session_id) == []


@pytest.mark.parametrize("mode", ["cancel", "timeout"])
def test_abandoned_prepare_finishes_without_agent(monkeypatch, store, mode):
    from server.api import main
    from server.api.deps import CurrentUser
    uid, _ = _identity(store)
    prepared, release, terminal = threading.Event(), threading.Event(), threading.Event()
    original = main.prepare_chat
    def slow(*a, **k):
        turn = original(*a, **k)
        prepared.set()
        release.wait(timeout=2)
        return turn
    def finish(*a, **k):
        changed = store.finish_turn(*a, **k)
        terminal.set()
        return changed
    monkeypatch.setattr(main, "prepare_chat", slow)
    monkeypatch.setattr(sessions_repo, "finish_turn", finish)
    monkeypatch.setenv("AGENT_REQUEST_TIMEOUT", ".05")
    monkeypatch.setattr("server.api.agent_events.stream_reply",
                        lambda *a, **k: pytest.fail("取消准备不得调Agent"))
    async def run():
        task = asyncio.create_task(main.chat(main.ChatRequest(message="问题"), FakeRequest(),
                                             CurrentUser(uid, "alice")))
        try:
            assert await asyncio.to_thread(prepared.wait, 1)
            if mode == "cancel":
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
            else:
                with pytest.raises(ApiHTTPError) as caught:
                    await task
                assert caught.value.status_code == 504
        finally:
            release.set()
            assert await asyncio.to_thread(terminal.wait, 1)
    asyncio.run(run())
    t = next(iter(store.turns.values()))
    assert t["prepared"].status == "cancelled" and not t["active"]
    assert len(next(iter(store.messages.values()))) == 2


def test_timeout_watchdog_runs_while_consumer_paused_at_yield(monkeypatch, store):
    turn = _prepared(store)
    saved, closed = threading.Event(), threading.Event()
    captured = {}
    def stream(*a, stop=None, **k):
        captured["stop"] = stop
        try:
            for _ in range(1000):
                yield {"type": "token", "text": "部分"}
        finally:
            closed.set()
    def finish(*a, **k):
        result = store.finish_turn(*a, **k)
        saved.set()
        return result
    monkeypatch.setattr("server.api.agent_events.stream_reply", stream)
    monkeypatch.setattr(sessions_repo, "finish_turn", finish)
    async def run():
        gen = _stream(turn, FakeRequest(), deadline=time.monotonic() + .05)
        try:
            assert "event: token" in await anext(gen)
            # 不拉下一个事件，模拟ASGI发送被浏览器反压阻塞。
            assert await asyncio.to_thread(saved.wait, 1)
            assert captured["stop"].is_set() and closed.is_set()
            assert store.turns[turn.id]["prepared"].status == "failed"
            assert not store.turns[turn.id]["active"]
            rest = "".join([e async for e in gen])
            assert "request_timeout" in rest and "event: done" not in rest
        finally:
            await gen.aclose()
    asyncio.run(run())


def test_repeated_cancellation_does_not_cancel_terminal_write(monkeypatch, store):
    turn = _prepared(store)
    saving, allow_save, saved = threading.Event(), threading.Event(), threading.Event()
    def finish(*a, **k):
        saving.set()
        allow_save.wait(timeout=2)
        result = store.finish_turn(*a, **k)
        saved.set()
        return result
    monkeypatch.setattr(sessions_repo, "finish_turn", finish)
    def stream(*a, **k):
        yield {"type": "token", "text": "部分"}
        threading.Event().wait(timeout=.1)
        yield {"type": "token", "text": "后续"}
    monkeypatch.setattr("server.api.agent_events.stream_reply", stream)
    async def run():
        consumed = asyncio.Event()
        async def collect():
            async for event in _stream(turn, FakeRequest()):
                if "event: token" in event:
                    consumed.set()
        task = asyncio.create_task(collect())
        try:
            await asyncio.wait_for(consumed.wait(), 1)
            task.cancel()
            assert await asyncio.to_thread(saving.wait, 1)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        finally:
            allow_save.set()
            assert await asyncio.to_thread(saved.wait, 1)
    asyncio.run(run())
    assert store.turns[turn.id]["prepared"].status == "cancelled"

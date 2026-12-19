"""事务式会话轮次与 SSE；同步生成器只由一个生产者线程持有。"""

from __future__ import annotations

import asyncio
import logging
import queue
import threading
import time
from collections.abc import AsyncIterator, Callable, Iterator

from fastapi import Request

from core.config import env_float
from server.api import sessions_repo
from server.api.agent_events import extract_sources_items, iter_agent_events
from server.api.errors import ApiHTTPError
from server.api.sse import format_sse

logger = logging.getLogger("server.api.chat")
PROCESS_KINDS = ("thinking", "tool_call", "tool_result")
_END = object()


def ensure_citation_ids(sources: list) -> list:
    items = []
    for i, raw in enumerate(sources, start=1):
        src = dict(raw) if isinstance(raw, dict) else {}
        if not src.get("citation_id"):
            src["citation_id"] = str(i)
        items.append(src)
    return items


def _title_from_message(message: str) -> str:
    text = message.strip().replace("\n", " ")
    return text if len(text) <= 40 else text[:40].rstrip() + "…"


def request_timeout() -> float:
    return max(0.01, env_float("AGENT_REQUEST_TIMEOUT", 90.0))


def prepare_chat(user_id: str, session_id: str | None, message: str,
                 client_request_id: str | None = None, *,
                 attachment_ids: list[str] | None = None) -> sessions_repo.PreparedTurn:
    try:
        return sessions_repo.prepare_turn(
            user_id, session_id, message, client_request_id,
            title=_title_from_message(message),
            lease_seconds=request_timeout() + max(1.0, env_float("CHAT_STALE_GRACE", 30.0)),
            attachment_ids=attachment_ids,
        )
    except ApiHTTPError:
        raise
    except Exception as exc:
        raise ApiHTTPError(503, "storage_unavailable", "会话存储暂不可用", retryable=True) from exc


class ClientDisconnected(Exception):
    pass


class SyncProducer:
    def __init__(self, factory: Callable[[], Iterator], stop: threading.Event,
                 on_stopped: Callable[[], None] | None = None):
        self.queue: queue.Queue = queue.Queue(maxsize=16)
        self.stop = stop
        self.finished = threading.Event()
        self.closed = threading.Event()
        self.factory = factory
        self.on_stopped = on_stopped
        # 无法强杀同步上游；daemon 不阻塞进程退出，DB 占用直到实际 close 或显式核实。
        self.thread = threading.Thread(target=self._run, name="chat-producer", daemon=True)
        self.thread.start()

    def _put(self, item) -> None:
        while not self.stop.is_set():
            try:
                self.queue.put(item, timeout=0.05)
                return
            except queue.Full:
                continue

    def _run(self) -> None:
        gen = None
        try:
            gen = iter(self.factory())
            while not self.stop.is_set():
                try:
                    item = next(gen)
                except StopIteration:
                    break
                self._put(("item", item))
        except Exception as exc:  # noqa: BLE001 同步生成器异常必须经队列交给SSE收口
            self._put(("exception", exc))
        finally:
            try:
                if gen is not None and hasattr(gen, "close"):
                    gen.close()
            except Exception:  # noqa: BLE001 任意close错误都保守保留执行占用
                logger.warning("生产者关闭失败")
            else:
                self.closed.set()
                if self.on_stopped:
                    try:
                        self.on_stopped()
                    except Exception:  # noqa: BLE001 存储边界不回显内部连接信息
                        logger.warning("执行占用释放失败，需租约核查")
            self.finished.set()
            self._put(("end", _END))

    async def next(self, deadline: float, request: Request):
        while True:
            if time.monotonic() >= deadline:
                raise TimeoutError
            if await request.is_disconnected():
                raise ClientDisconnected
            try:
                kind, item = self.queue.get_nowait()
            except queue.Empty:
                await asyncio.sleep(0.01)
                continue
            if kind == "exception":
                raise item
            return item

    async def stop_and_wait(self) -> bool:
        self.stop.set()
        boundary = time.monotonic() + max(0.0, env_float("CHAT_STOP_GRACE", 0.25))
        while not self.finished.is_set() and time.monotonic() < boundary:
            await asyncio.sleep(0.01)
        return self.closed.is_set()


def _error(code: str, message: str, retryable: bool = False) -> dict:
    return {"code": code, "message": message, "retryable": retryable}


def _usage_payload(payload) -> dict | None:
    """只把契约 TokenUsage 的四个字段透给前端；形状不对就整条丢弃。"""
    if not isinstance(payload, dict):
        return None
    try:
        counts = {name: int(payload[name])
                  for name in ("prompt_tokens", "completion_tokens", "total_tokens")}
    except (KeyError, TypeError, ValueError):
        return None
    if any(value < 0 for value in counts.values()):
        return None
    return {**counts, "estimated": payload.get("estimated") is True}


async def _finish(turn_id: str, status: str, content: str, sources: list,
                  error: dict | None, stopped: bool) -> bool:
    return await asyncio.shield(asyncio.create_task(asyncio.to_thread(
        sessions_repo.finish_turn, turn_id, status=status, content=content,
        sources=sources, error=error, execution_stopped=stopped,
    )))


async def replay_turn(turn: sessions_repo.PreparedTurn, request_id: str) -> AsyncIterator[str]:
    if turn.content:
        yield format_sse("token", {"text": turn.content})
    if turn.status == "completed":
        yield format_sse("sources", {"items": turn.sources or []})
        yield format_sse("done", {"message_id": turn.assistant_message_id,
                                 "session_id": turn.session_id, "request_id": request_id})
    else:
        error = turn.error or _error(turn.status, "该请求已终止，不会自动重新执行")
        yield format_sse("error", {**error, "request_id": request_id})


async def sse_chat_stream(message: str, session_id: str, request_id: str,
                          http_request: Request, history: list | None = None, *,
                          attachments: list | None = None,
                          turn_id: str | None = None, message_id: str | None = None,
                          deadline: float | None = None,
                          persist: bool = True) -> AsyncIterator[str]:
    if persist and not turn_id:
        raise ValueError("持久化流必须指定已准备轮次")
    deadline = deadline if deadline is not None else time.monotonic() + request_timeout()
    stop = threading.Event()
    producer = None
    sources, tokens, usage = [], [], None
    terminal = False
    terminal_status = None
    terminal_lock = asyncio.Lock()
    watchdog = None
    watchdog_fired = False

    async def finish(status, error=None, cited=None):
        nonlocal terminal, terminal_status
        async with terminal_lock:
            if terminal:
                if status == "completed" and terminal_status != "completed":
                    raise TimeoutError
                return
            stopped = await producer.stop_and_wait() if producer else True
            if persist:
                changed = await _finish(turn_id, status, "".join(tokens), cited or [], error, stopped)
                if not changed:
                    raise ApiHTTPError(409, "terminal_conflict", "轮次已终止，请重放原请求")
            terminal, terminal_status = True, status

    async def expire_stream():
        nonlocal watchdog_fired
        await asyncio.sleep(max(0.0, deadline - time.monotonic()))
        watchdog_fired = True
        stop.set()
        try:
            await finish("failed", _error("request_timeout", "请求已超时，等待旧执行确认退出"))
        except Exception:  # noqa: BLE001 独立看门狗的存储失败由租约和请求重放收口
            logger.warning("超时终态持久化失败，需租约核查 request_id=%s", request_id)

    try:
        if time.monotonic() >= deadline:
            raise TimeoutError
        if await http_request.is_disconnected():
            raise ClientDisconnected
        producer = SyncProducer(
            lambda: iter_agent_events(message, history or [], request_id,
                                      attachments=attachments,
                                      deadline=deadline, stop=stop), stop,
            (lambda: sessions_repo.release_execution(turn_id)) if persist else None,
        )
        # 即使浏览器反压令流停在yield处，也会独立触发停止与终态写入。
        watchdog = asyncio.create_task(expire_stream())
        while True:
            item = await producer.next(deadline, http_request)
            if item is _END:
                break
            kind, payload = item
            if kind == "status" or kind in PROCESS_KINDS:
                if isinstance(payload, dict):
                    yield format_sse(kind, payload)
            elif kind == "token" and isinstance(payload, dict):
                text = payload.get("text")
                if isinstance(text, str):
                    tokens.append(text)
                yield format_sse("token", payload)
            elif kind == "sources":
                sources = extract_sources_items(payload)
            elif kind == "usage" and isinstance(payload, dict):
                parsed = _usage_payload(payload)
                if parsed is not None:
                    usage = parsed
            elif kind == "error" and isinstance(payload, dict):
                error = _error(payload.get("code", "internal_error"),
                               payload.get("message", "回答生成失败，请重试"),
                               bool(payload.get("retryable", True)))
                await finish("failed", error)
                yield format_sse("error", {**error, "request_id": request_id})
                return
        cited = ensure_citation_ids(sources)
        await finish("completed", cited=cited)
        yield format_sse("sources", {"items": cited})
        if usage is not None:
            yield format_sse("usage", usage)
        done = {"message_id": message_id or sessions_repo.new_message_id(),
                "session_id": session_id, "request_id": request_id}
        if usage is not None:
            done["usage"] = usage
        yield format_sse("done", done)
    except (asyncio.CancelledError, GeneratorExit, ClientDisconnected) as exc:
        stop.set()
        if not terminal:
            async def cancel_finish():
                try:
                    await finish("cancelled", _error("cancelled", "请求已取消"))
                except Exception:  # noqa: BLE001 清理任务必须记录失败且不掩盖取消
                    logger.warning("取消终态持久化失败，需租约核查 request_id=%s", request_id)
            # ASGI取消域可能反复取消当前任务；终态写入交给独立任务继续完成。
            cleanup = asyncio.create_task(cancel_finish())
            try:
                await asyncio.shield(cleanup)
            except asyncio.CancelledError:
                pass
        if isinstance(exc, ClientDisconnected):
            return
        raise
    except Exception as exc:  # noqa: BLE001 流内任意业务异常统一转成SSE错误
        if isinstance(exc, TimeoutError):
            error = _error("request_timeout", "请求已超时，已请求停止；会话等待旧执行确认退出")
        elif isinstance(exc, ApiHTTPError):
            error = exc.as_body()
        else:
            error = _error("internal_error", "回答生成失败，请重试", True)
        if not terminal:
            try:
                await finish("failed", error)
            except Exception:  # noqa: BLE001 存储错误不得触发重复插入或泄露内部异常
                error = _error("storage_unavailable", "轮次存储失败，请稍后重放请求查询", True)
        yield format_sse("error", {**error, "request_id": request_id})
    finally:
        if producer:
            stop.set()
        if watchdog:
            if not watchdog_fired:
                watchdog.cancel()
            try:
                await asyncio.shield(watchdog)
            except asyncio.CancelledError:
                pass
        if producer:
            await producer.stop_and_wait()

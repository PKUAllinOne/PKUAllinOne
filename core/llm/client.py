"""模型边界：剩余期限、协作取消和资源回收；不记录请求或 SDK 异常正文。

同步 SDK 无法强杀。等待方按总期限退出并发起资源回收，SDK 与回收线程均为 daemon，
不会继续投递结果；网络单次等待也受剩余 timeout 约束。close 本身阻塞也不拖住等待方。
"""

import json
import logging
from queue import Empty, Full, Queue
from threading import Event, Lock, Thread
from time import monotonic

from core.config import (
    DEEPSEEK_API_KEY,
    DEEPSEEK_MODEL,
    VISION_API_KEY,
    VISION_BASE_URL,
    env_float,
)

logger = logging.getLogger("core.llm")
POLL_INTERVAL = 0.05


class LLMError(RuntimeError):
    """模型侧故障，与检索故障分开。"""

    def __init__(self, code: str, message: str, retryable: bool = False):
        super().__init__(message)
        self.code, self.message, self.retryable = code, message, retryable


def _stopped(stop) -> bool:
    return bool(stop is not None and (stop() if callable(stop) else stop.is_set()))


def _check(deadline, stop) -> None:
    if _stopped(stop):
        raise LLMError("cancelled", "请求已取消", False)
    if deadline is not None and monotonic() >= deadline:
        raise LLMError("timeout", "回答生成超时，请重试", True)


def _timeout(deadline=None, stop=None) -> float:
    _check(deadline, stop)
    configured = env_float("DEEPSEEK_TIMEOUT", 60.0)
    if not 0 < configured < float("inf"):
        raise LLMError("model_unavailable", "模型超时配置无效", False)
    remaining = configured if deadline is None else deadline - monotonic()
    if remaining <= 0:
        raise LLMError("timeout", "回答生成超时，请重试", True)
    return min(configured, remaining)


def _client(*, deadline=None, stop=None, base_url: str | None = None,
            api_key: str | None = None):
    timeout = _timeout(deadline, stop)
    from openai import OpenAI

    key = api_key or DEEPSEEK_API_KEY
    if not key:
        raise LLMError("model_unavailable", "未配置模型访问凭据", False)
    return OpenAI(api_key=key, base_url=base_url or "https://api.deepseek.com",
                  timeout=timeout, max_retries=0)


def _wrap(exc: Exception) -> LLMError:
    logger.warning("deepseek failed: %s", type(exc).__name__)
    return LLMError("model_unavailable", "回答生成失败，请重试", True)


def _close(resource) -> None:
    try:
        resource.close()
    except Exception as exc:  # noqa: BLE001 -- SDK 边界仅记录异常类型并收敛故障
        logger.warning("deepseek close failed: %s", type(exc).__name__)


def _usage_dict(raw) -> dict | None:
    """SDK usage → 契约 TokenUsage 的三个计数；拿不到就返回 None（由上层兜底估算）。"""
    if raw is None:
        return None
    try:
        return {"prompt_tokens": max(0, int(raw.prompt_tokens or 0)),
                "completion_tokens": max(0, int(raw.completion_tokens or 0)),
                "total_tokens": max(0, int(raw.total_tokens or 0))}
    except (AttributeError, TypeError, ValueError):
        return None


def _capture(sink: dict | None, raw) -> None:
    parsed = _usage_dict(raw)
    if sink is not None and parsed is not None:
        sink.update(parsed)


def _completion(messages, *, tools=None, streaming=False, deadline=None, stop=None,
                model=None, usage: dict | None = None,
                base_url: str | None = None, api_key: str | None = None):
    """单工作线程投递结果，等待方不会被同步 create / next 的阻塞拖过总期限。"""
    _check(deadline, stop)
    if deadline is None:
        deadline = monotonic() + _timeout(stop=stop)
    resources = []
    lock = Lock()
    abandoned = Event()
    results = Queue(maxsize=1)

    def track(resource):
        with lock:
            if not abandoned.is_set():
                resources.append(resource)
                return
        _close(resource)

    def release():
        with lock:
            owned = resources[:]
            resources.clear()
        for resource in reversed(owned):
            # 回收彼此独立：stream.close 卡住也不能阻止 client.close 或拖过请求期限。
            Thread(target=_close, args=(resource,), daemon=True).start()

    def send(kind, value=None):
        while not abandoned.is_set():
            _check(deadline, stop)
            try:
                results.put((kind, value), timeout=min(POLL_INTERVAL, _timeout(deadline, stop)))
                return
            except Full:
                continue

    try:
        client = _client(deadline=deadline, stop=stop, base_url=base_url, api_key=api_key)
        track(client)
        _check(deadline, stop)

        def produce():
            try:
                _check(deadline, stop)
                kwargs = {"model": model or DEEPSEEK_MODEL, "messages": messages,
                          "stream": streaming, "timeout": _timeout(deadline, stop)}
                if tools is not None:
                    kwargs["tools"] = tools
                if streaming:
                    # 末块 usage 是本轮计量的唯一上游口径（含图片换算 token）。
                    kwargs["stream_options"] = {"include_usage": True}
                response = client.chat.completions.create(**kwargs)
                if streaming:
                    track(response)
                _check(deadline, stop)
                if streaming:
                    for chunk in response:
                        _check(deadline, stop)
                        if abandoned.is_set():
                            return
                        _capture(usage, getattr(chunk, "usage", None))
                        if chunk.choices:
                            delta = chunk.choices[0].delta.content
                            if delta:
                                send("value", delta)
                else:
                    _capture(usage, getattr(response, "usage", None))
                    send("value", response)
                send("end")
            except Exception as exc:  # noqa: BLE001 -- SDK 边界仅记录异常类型并收敛故障
                if not abandoned.is_set():
                    try:
                        send("error", exc)
                    except LLMError:
                        pass  # 等待方会自行检测超时或取消
            finally:
                release()

        Thread(target=produce, daemon=True).start()
        while True:
            _check(deadline, stop)
            try:
                kind, value = results.get(timeout=min(POLL_INTERVAL, _timeout(deadline, stop)))
            except Empty:
                continue
            _check(deadline, stop)
            if kind == "end":
                return
            if kind == "error":
                raise value
            yield value
    except LLMError:
        raise
    except Exception as exc:  # noqa: BLE001 -- SDK 边界仅记录异常类型并收敛故障
        raise _wrap(exc) from None
    finally:
        abandoned.set()
        release()


def chat_stream(messages: list[dict], *, deadline=None, stop=None,
                usage: dict | None = None):
    """逐段生成，调用方 close 或 stop 后关闭 SDK stream 和 client。"""
    yield from _completion(messages, streaming=True, deadline=deadline, stop=stop,
                           usage=usage)


def chat(messages: list[dict], *, deadline=None, stop=None,
         usage: dict | None = None) -> str:
    """非流式短任务；调用前后均检查控制信号。"""
    with_stream = _completion(messages, deadline=deadline, stop=stop, usage=usage)
    try:
        completion = next(with_stream)
        answer = completion.choices[0].message.content or ""
        _check(deadline, stop)
        return answer
    except LLMError:
        raise
    except Exception as exc:  # noqa: BLE001 -- SDK 边界仅记录异常类型并收敛故障
        raise _wrap(exc) from None
    finally:
        with_stream.close()


def chat_tools(messages: list[dict], tools: list[dict], *, deadline=None, stop=None,
               usage: dict | None = None) -> dict:
    """返回短行动计划和结构化工具调用，不在这里生成最终答案。"""
    with_stream = _completion(messages, tools=tools, deadline=deadline, stop=stop,
                              usage=usage)
    try:
        completion = next(with_stream)
        message = completion.choices[0].message
        calls = []
        for index, call in enumerate(message.tool_calls or []):
            try:
                args = json.loads(call.function.arguments or "{}")
            except ValueError:
                raise LLMError("model_unavailable", "工具调用参数解析失败，请重试", True) from None
            if not isinstance(args, dict):
                raise LLMError("model_unavailable", "工具调用参数必须是对象，请重试", True)
            calls.append({"id": call.id or f"call_{index}",
                          "name": call.function.name, "args": args})
        _check(deadline, stop)
        return {"content": message.content or "", "tool_calls": calls}
    except LLMError:
        raise
    except Exception as exc:  # noqa: BLE001 -- SDK 边界仅记录异常类型并收敛故障
        raise _wrap(exc) from None
    finally:
        with_stream.close()


def chat_vision(messages: list[dict], *, model: str, deadline=None, stop=None,
                usage: dict | None = None) -> str:
    """多模态一次性调用（图片只在调用方拼好的 user 消息里，结果不回流成消息历史）。

    型号由 `.env` 的 `DEEPSEEK_VISION_MODEL` 经上层传入；留空表示本环境不启用图片问答。
    可选 `VISION_BASE_URL` / `VISION_API_KEY` 路由到独立多模态端点，留空回退 DeepSeek。
    """
    if not model.strip():
        raise LLMError("vision_unavailable", "当前环境未启用图片识别", False)
    with_stream = _completion(messages, deadline=deadline, stop=stop,
                              model=model.strip(), usage=usage,
                              base_url=VISION_BASE_URL.strip() or None,
                              api_key=VISION_API_KEY.strip() or None)
    try:
        completion = next(with_stream)
        text = completion.choices[0].message.content or ""
        _check(deadline, stop)
        return text
    except LLMError:
        raise
    except Exception as exc:  # noqa: BLE001 -- SDK 边界仅记录异常类型并收敛故障
        raise _wrap(exc) from None
    finally:
        with_stream.close()

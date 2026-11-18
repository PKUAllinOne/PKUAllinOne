"""共享调用控制：单调时钟期限、协作取消及同步调用的有界等待。"""

from contextvars import copy_context
from queue import Empty, Queue
from threading import Thread
from time import monotonic


def check(deadline=None, stop=None):
    if stop is not None and (stop() if callable(stop) else stop.is_set()):
        raise InterruptedError("请求已取消")
    if deadline is not None and monotonic() >= deadline:
        raise TimeoutError("请求预算已耗尽")


def timeout(configured, deadline=None, stop=None):
    check(deadline, stop)
    return configured if deadline is None else min(configured, max(0.001, deadline - monotonic()))


def call(function, *, deadline=None, stop=None):
    """等待方在期限内退出；执行方仍必须设置网络/数据库超时和检查 stop。

    Python 无法强杀同步线程，超时后的结果被丢弃，不能宣称远端调用立即停止。
    """
    check(deadline, stop)
    if deadline is None and stop is None:
        return function()
    result = Queue(maxsize=1)
    context = copy_context()

    def produce():
        try:
            result.put((True, context.run(function)))
        except Exception as exc:  # noqa: BLE001 -- 同步调用边界将任意异常原样交回等待方
            result.put((False, exc))

    Thread(target=produce, daemon=True).start()
    while True:
        check(deadline, stop)
        try:
            ok, value = result.get(timeout=timeout(0.05, deadline, stop))
        except Empty:
            continue
        check(deadline, stop)
        if ok:
            return value
        raise value

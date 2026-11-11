"""请求范围内的讨论串读取；不写文件，不缓存，不打印原文。"""

from .client import LoginError


def _data(response):
    if not isinstance(response, dict) or response.get("success") is not True:
        raise LoginError("帖子或评论不可访问：可能已删除、权限不足或会话失效。")
    data = response.get("data")
    if not isinstance(data, dict):
        raise LoginError("帖子或评论响应格式异常。")
    return data


def post(client, pid):
    if not isinstance(pid, int) or pid < 1:
        raise LoginError("帖子 ID 必须为正整数。")
    data = _data(client.request(client.base + f"/api/pku/{pid}"))
    if not isinstance(data.get("text"), str):
        raise LoginError("帖子正文缺失或格式异常。")
    return data


def comments(client, pid, max_comments=40):
    if not isinstance(pid, int) or pid < 1 or not 1 <= max_comments <= 200:
        raise LoginError("帖子 ID 必须为正整数，评论上限必须为 1–200。")
    rows, seen = [], set()
    # 页大小固定，最后一页不能缩小 limit，否则分页偏移会错位。
    for page in range(1, 11):
        try:
            data = _data(client.request(
                client.base + f"/api/pku_comment_v3/{pid}?page={page}&limit=20&sort=asc"
            ))
            # 真实接口：零回复时 success=true 且 data={}，没有分页字段。
            if not data and page == 1:
                return {"items": [], "complete": True, "reason": None}
            batch = data.get("data")
            last_page = data.get("last_page")
            if (not isinstance(batch, list) or any(not isinstance(c, dict) for c in batch)
                    or not isinstance(last_page, int) or last_page < page):
                raise LoginError("评论分页格式异常。")
            for comment in batch:
                key = comment.get("cid")
                if key is not None and key in seen:
                    continue
                if key is not None:
                    seen.add(key)
                rows.append(comment)
            if len(rows) > max_comments:
                return {"items": rows[:max_comments], "complete": False, "reason": "limit"}
            if page >= last_page:
                return {"items": rows, "complete": True, "reason": None}
            if len(rows) >= max_comments:
                return {"items": rows, "complete": False, "reason": "limit"}
            if not batch:
                raise LoginError("评论分页提前为空。")
        except LoginError:
            if not rows:
                raise
            return {"items": rows[:max_comments], "complete": False, "reason": "fetch_failed"}
    return {"items": rows[:max_comments], "complete": False, "reason": "page_limit"}


def thread(client, pid, max_comments=40):
    return {"pid": pid, "source_type": "community", "access_required": True,
            "post": post(client, pid), "comments": comments(client, pid, max_comments)}


def search_threads(client, keyword, limit=3, max_comments=40):
    """给后续 Agent 适配使用；调用方负责请求结束后不持有返回内容。"""
    result = client.search(keyword, limit=limit)
    threads, failures = [], []
    for item in result["items"][:limit]:
        try:
            pid = int(item["pid"])
            threads.append(thread(client, pid, max_comments))
        except (KeyError, ValueError, TypeError, LoginError):
            failures.append({"reason": "thread_unavailable"})
    return {"keyword": keyword, "threads": threads, "failures": failures}

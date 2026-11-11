"""合成帖子与评论分页，不访问树洞。"""

from types import SimpleNamespace

import pytest

from crawler.treehole.client import LoginError
from crawler.treehole.threads import comments, post, search_threads, thread


def client_with(responses):
    iterator = iter(responses)
    calls = []

    def request(url):
        calls.append(url)
        response = next(iterator)
        if isinstance(response, Exception):
            raise response
        return response

    return SimpleNamespace(base="https://example.test", request=request), calls


def page(rows, last=1):
    return {"success": True, "data": {"data": rows, "last_page": last}}


def test_post_and_comments_keep_full_text():
    text = "正文" * 500
    client, _ = client_with([
        {"success": True, "data": {"text": text}}, page([{"cid": 1, "text": text}]),
    ])
    result = thread(client, 12)
    assert result["post"]["text"] == text
    assert result["comments"]["items"][0]["text"] == text
    assert result["comments"]["complete"] is True


def test_fixed_page_size_and_limit():
    client, calls = client_with([
        page([{"cid": i} for i in range(20)], 2),
        page([{"cid": i} for i in range(20, 40)], 2),
    ])
    result = comments(client, 12, 25)
    assert len(result["items"]) == 25
    assert result["reason"] == "limit"
    assert all("limit=20" in url for url in calls)
    assert "page=2" in calls[1]


def test_duplicate_comments():
    client, _ = client_with([page([{"cid": 1}], 2), page([{"cid": 1}, {"cid": 2}], 2)])
    assert len(comments(client, 12)["items"]) == 2


def test_partial_failure_is_explicit():
    client, _ = client_with([page([{"cid": 1}], 2), LoginError("failed")])
    result = comments(client, 12)
    assert result["complete"] is False
    assert result["reason"] == "fetch_failed"


def test_no_comments():
    client, _ = client_with([page([])])
    assert comments(client, 12) == {"items": [], "complete": True, "reason": None}


def test_zero_replies_returns_empty_object():
    client, _ = client_with([{"success": True, "code": 20000, "data": {}}])
    assert comments(client, 12) == {"items": [], "complete": True, "reason": None}


def test_empty_object_mid_pagination_is_incomplete():
    client, _ = client_with([page([{"cid": 1}], 2), {"success": True, "data": {}}])
    result = comments(client, 12)
    assert result["complete"] is False
    assert result["reason"] == "fetch_failed"


def test_deleted_post():
    client, _ = client_with([{"success": False}])
    with pytest.raises(LoginError):
        post(client, 12)


def test_collect_skips_unavailable_thread():
    client, _ = client_with([{"success": False}])
    client.search = lambda *args, **kwargs: {"items": [{"pid": 12}]}
    result = search_threads(client, "校园网")
    assert result["threads"] == []
    assert len(result["failures"]) == 1

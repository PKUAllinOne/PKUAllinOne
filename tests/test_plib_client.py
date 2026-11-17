"""网络、时钟均在接口边界替换；不读取 .env，不等待真实20秒。"""
import io
from email.message import Message
from urllib.error import HTTPError

import pytest

from crawler.plib import client as module


@pytest.fixture
def transport(monkeypatch):
    monkeypatch.setenv("PLIB_BASE_URL", "https://example.org")
    monkeypatch.setenv("PLIB_LIST_URL", "https://example.org/materials?sort=latest")
    monkeypatch.setenv("PLIB_COOKIE", "session=synthetic-test-only")
    monkeypatch.setenv("PLIB_INTERVAL_SECONDS", "21")
    clock = [100.0]
    calls = []
    monkeypatch.setattr(module.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(module.time, "sleep", lambda seconds: clock.__setitem__(0, clock[0]+seconds))

    class Response(io.BytesIO):
        def __init__(self, body=b"<h1>OK</h1>", content_type="text/html"):
            super().__init__(body)
            self.headers = Message()
            self.headers["Content-Type"] = content_type

    class Opener:
        response = None
        error = None

        def open(self, request, timeout):
            calls.append((clock[0], request, timeout))
            if self.error:
                raise self.error
            return self.response or Response()

    opener = Opener()
    monkeypatch.setattr(module, "build_opener", lambda *args: opener)
    return module.Client(), opener, calls, Response


def test_actual_spacing_including_first_request(transport):
    client, _, calls, _ = transport
    for mid in (1, 2, 3):
        client.get(f"https://example.org/material/{mid}")
    assert [call[0] for call in calls] == [121.0, 142.0, 163.0]
    assert all(call[1].get_header("Cookie") == "session=synthetic-test-only" for call in calls)


@pytest.mark.parametrize("url", [
    "http://example.org/material/1", "https://evil.org/material/1",
    "https://example.org.evil.org/material/1", "https://user@example.org/material/1",
    "https://example.org/download/1", "https://example.org/preview/1",
    "https://example.org/material/1?token=private", "https://example.org/static/x",
    "https://example.org/login", "https://example.org/materials?page=2",
])
def test_url_rejected_before_network(transport, url):
    client, _, calls, _ = transport
    with pytest.raises(module.StopCollection):
        client.get(url)
    assert calls == []


def test_configured_listing_allowed(transport):
    client, _, calls, _ = transport
    client.get("https://example.org/materials?sort=latest")
    assert len(calls) == 1


def test_full_listing_whitelist(transport):
    client, _, calls, _ = transport
    client.get("https://example.org/materials?view=all&sort=newest&page=2")
    for suffix in ("&token=secret", "&course_id=1", "&sort=feed"):
        with pytest.raises(module.StopCollection):
            client.get("https://example.org/materials?view=all&sort=newest&page=2"+suffix)
    assert len(calls) == 1


@pytest.mark.parametrize("code", [301, 302, 307, 401, 403, 429, 500])
def test_http_failure_stops_without_retry_or_secret(transport, code):
    client, opener, calls, _ = transport
    opener.error = HTTPError("https://example.org", code, "secret-response", {}, None)
    with pytest.raises(module.StopCollection) as error:
        client.get("https://example.org/material/1")
    assert len(calls) == 1
    assert str(code) in str(error.value)
    assert "secret" not in str(error.value)


@pytest.mark.parametrize("marker", ["请输入密码", "图形验证", "已在其他设备登录"])
def test_login_and_challenge_stops(transport, marker):
    client, opener, calls, response = transport
    opener.response = response(marker.encode())
    with pytest.raises(module.StopCollection):
        client.get("https://example.org/material/1")
    assert len(calls) == 1


@pytest.mark.parametrize("body,ctype", [(b"PDF", "application/pdf"), (b"x"*2_000_001, "text/html")],
                         ids=["binary", "too-large"])
def test_binary_and_large_response_rejected(transport, body, ctype):
    client, opener, _, response = transport
    opener.response = response(body, ctype)
    with pytest.raises(module.StopCollection):
        client.get("https://example.org/material/1")


@pytest.mark.parametrize("interval", ["0", "19.99", "nan", "inf", "-inf", "bad"])
def test_invalid_interval(transport, monkeypatch, interval):
    monkeypatch.setenv("PLIB_INTERVAL_SECONDS", interval)
    with pytest.raises(ValueError):
        module.Client()


def test_redirect_handler_never_follows():
    assert module.NoRedirect().redirect_request(None, None, 302, "", {}, "https://evil.org") is None


def test_timeout_not_retried_and_next_request_still_spaced(transport):
    client, opener, calls, _ = transport
    opener.error = TimeoutError("synthetic timeout")
    with pytest.raises(TimeoutError):
        client.get("https://example.org/material/1")
    assert len(calls) == 1
    opener.error = None
    client.get("https://example.org/material/2")
    assert calls[1][0] - calls[0][0] >= 20

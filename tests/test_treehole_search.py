"""搜索协议使用合成响应验证，不访问外部服务。"""

from urllib.parse import parse_qs, urlparse

import pytest

from crawler.treehole.client import Client, LoginError


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    for key, value in {
        "TREEHOLE_BASE_URL": "https://example.test",
        "TREEHOLE_IAAA_URL": "https://login.example.test/auth",
        "TREEHOLE_APP_ID": "test", "TREEHOLE_TIMEOUT": "5",
    }.items():
        monkeypatch.setenv(key, value)
    return Client()


def test_search_keeps_complete_rows(client):
    row = {"pid": 123, "text": "完整正文" * 200, "timestamp": 123456}

    def request(url):
        query = parse_qs(urlparse(url).query)
        assert query["keyword"] == ["校园网"]
        assert query["page"] == ["2"]
        assert query["limit"] == ["5"]
        return {"code": 20000, "data": {"list": [row], "total": 6}}

    client.request = request
    result = client.search("校园网", page=2)
    assert result["items"] == [row]
    assert result["total"] == 6


def test_empty_search(client):
    client.request = lambda _: {"code": 20000, "data": {"list": [], "total": 0}}
    assert client.search("不存在的词")["items"] == []


@pytest.mark.parametrize("response", [
    {"code": 401}, {"code": 20000, "data": None},
    {"code": 20000, "data": {"list": [None]}},
])
def test_failed_or_malformed_search(client, response):
    client.request = lambda _: response
    with pytest.raises(LoginError):
        client.search("测试")


@pytest.mark.parametrize("keyword,page,limit", [(" ", 1, 5), ("词", 0, 5), ("词", 1, 21)])
def test_invalid_search(client, keyword, page, limit):
    with pytest.raises(LoginError):
        client.search(keyword, page, limit)


@pytest.mark.parametrize("keyword,success", [("校园网", True), (None, False)])
def test_cli_search_isolated(client, monkeypatch, capsys, keyword, success):
    from crawler.treehole import __main__ as cli

    monkeypatch.setenv("TREEHOLE_SESSION_FILE", "~/synthetic-session")
    monkeypatch.setattr(cli, "load_session", lambda _: "synthetic-token")
    monkeypatch.setattr(Client, "status", lambda _: {"success": True})
    monkeypatch.setattr(Client, "search", lambda *a, **kw: {"items": [], "total": 0})
    monkeypatch.setattr("sys.argv", ["treehole", "search"] + ([keyword] if keyword else []))
    assert cli.main() == (0 if success else 1)
    output = capsys.readouterr().out
    assert ('"items": []' in output) if success else ("关键词" in output)


def test_cli_expired_session_does_not_search(client, monkeypatch, capsys):
    from crawler.treehole import __main__ as cli

    monkeypatch.setenv("TREEHOLE_SESSION_FILE", "~/synthetic-session")
    monkeypatch.setattr(cli, "load_session", lambda _: "synthetic-token")
    monkeypatch.setattr(Client, "status", lambda _: {"success": False})

    def forbidden(*args, **kwargs):
        pytest.fail("失效会话不能发起搜索")

    monkeypatch.setattr(Client, "search", forbidden)
    monkeypatch.setattr("sys.argv", ["treehole", "search", "校园网"])
    assert cli.main() == 1
    assert "会话已失效" in capsys.readouterr().out

"""合成响应回放，不访问真实服务、不保存真实凭证。"""

import os
from urllib.error import HTTPError, URLError

import pytest

from crawler.treehole.client import Client, LoginError, load_session, save_session, session_path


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


def replay(client, responses):
    calls = []
    values = iter(responses)

    def request(url, data=None, redirect=False):
        calls.append((url, data))
        return next(values)

    client.request = request
    return calls


def test_sms_login(client):
    calls = replay(client, [
        {"success": True, "token": "temporary"},
        "https://example.test/callback?token=intermediate&other=value",
        {"success": False, "message": "请手机短信验证"},
        {"success": True}, {"success": True, "token": "final"}, {"success": True},
    ])
    answers = iter(["y", "123456"])
    assert client.login("test-user", "test-password", lambda _: next(answers)) == "final"
    assert calls[4][1] == {"valid_code": "123456"}


def test_password_failure(client):
    replay(client, [{"success": False}])
    with pytest.raises(LoginError, match="账号密码"):
        client.login("user", "wrong")


def test_cancel_sms(client):
    calls = replay(client, [
        {"success": True, "token": "temporary"}, "https://example.test/?token=first",
        {"message": "请手机短信验证"},
    ])
    with pytest.raises(LoginError, match="已取消"):
        client.login("user", "password", lambda _: "n")
    assert len(calls) == 3


def test_expired_session_cli(client, monkeypatch, tmp_path, capsys):
    from crawler.treehole.__main__ import main

    path = tmp_path / "session"
    save_session(path, "synthetic-token")
    monkeypatch.setenv("TREEHOLE_SESSION_FILE", str(path))
    monkeypatch.setattr("sys.argv", ["treehole", "whoami"])
    monkeypatch.setattr(Client, "status", lambda _: {"success": False})
    assert main() == 1
    assert "会话已失效" in capsys.readouterr().out


def test_token_login(client):
    replay(client, [
        {"success": True, "token": "temporary"}, "https://example.test/?token=first",
        {"message": "请进行令牌验证"},
        {"success": True, "data": {"token": "final"}}, {"success": True},
    ])
    assert client.login("user", "password", lambda _: "123456") == "final"


def test_invalid_sms(client):
    replay(client, [
        {"success": True, "token": "temporary"}, "https://example.test/?token=first",
        {"message": "请手机短信验证"}, {"success": True}, {"success": False},
    ])
    answers = iter(["y", "bad"])
    with pytest.raises(LoginError, match="验证码验证失败"):
        client.login("user", "password", lambda _: next(answers))


def test_session_roundtrip(tmp_path):
    path = tmp_path / "session"
    assert load_session(path) is None
    save_session(path, "synthetic-token")
    assert load_session(path) == "synthetic-token"
    if os.name == "nt":
        assert b"synthetic-token" not in path.read_bytes()


def test_session_must_be_outside_repo(monkeypatch):
    monkeypatch.setenv("TREEHOLE_SESSION_FILE", ".session")
    with pytest.raises(LoginError, match="仓库外"):
        session_path()


@pytest.mark.parametrize("failure, message", [
    (HTTPError("https://example.test", 401, "private", {}, None), "认证失效"),
    (URLError("private-token"), "网络请求失败"),
])
def test_transport_errors_are_redacted(client, failure, message):
    class BrokenOpener:
        def open(self, *args, **kwargs):
            raise failure

    client.opener = BrokenOpener()
    with pytest.raises(LoginError, match=message) as error:
        client.status()
    assert "private" not in str(error.value)


def test_logout_then_whoami(client, monkeypatch, tmp_path, capsys):
    from crawler.treehole.__main__ import main

    path = tmp_path / "session"
    save_session(path, "synthetic-token")
    monkeypatch.setenv("TREEHOLE_SESSION_FILE", str(path))
    monkeypatch.setattr("sys.argv", ["treehole", "logout"])
    assert main() == 0
    assert not path.exists()
    capsys.readouterr()
    monkeypatch.setattr("sys.argv", ["treehole", "whoami"])
    assert main() == 1
    assert "尚无本地会话" in capsys.readouterr().out

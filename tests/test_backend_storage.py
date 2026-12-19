"""事务SQL边界与部署静态校验，使用脚本化游标，不连接数据库。"""

from pathlib import Path

import pytest

from core.db import DDL_STATEMENTS
from server.api import sessions_repo
from server.api.errors import ApiHTTPError


class ScriptedConnection:
    def __init__(self, script):
        self.script = list(script)
        self.statements = []
        self.response = None
        self.commits = 0
        self.rolled_back = False

    def __enter__(self):
        return self

    def __exit__(self, kind, value, traceback):
        if kind:
            self.rolled_back = True

    def cursor(self):
        return self

    def execute(self, sql, params=None):
        compact = " ".join(sql.split())
        self.statements.append((compact, params))
        expected, response = self.script.pop(0)
        assert expected in compact
        if isinstance(response, Exception):
            raise response
        self.response = response

    def fetchone(self):
        return self.response

    def fetchall(self):
        return self.response

    def commit(self):
        self.commits += 1


def _connection(monkeypatch, script):
    conn = ScriptedConnection(script)
    calls = []
    def connect():
        calls.append(True)
        return conn
    monkeypatch.setattr(sessions_repo, "connect", connect)
    return conn, calls


def _new_script(*, turn_insert_result=None):
    return [
        ("SELECT id FROM users", ("u",)),
        ("UPDATE chat_turns", []),
        ("SELECT t.id", None),
        ("INSERT INTO sessions", None),
        ("SELECT u.content, a.content", []),
        ("SELECT m.role, m.content", []),
        ("SELECT COALESCE(MAX(ordinal)", (1,)),
        ("INSERT INTO messages", None),
        ("INSERT INTO chat_turns", turn_insert_result),
        ("UPDATE sessions", None),
    ]


def test_prepare_one_connection_transaction_fixed_placeholder(monkeypatch):
    conn, calls = _connection(monkeypatch, _new_script())
    turn = sessions_repo.prepare_turn("u", None, "问题", "key", title="问题", lease_seconds=120)
    assert calls == [True] and conn.commits == 1 and not conn.script
    assert turn.status == "running" and turn.history == []
    user_lock = conn.statements[0][0]
    assert "FOR UPDATE" in user_lock
    sql, params = next(s for s in conn.statements if "INSERT INTO messages" in s[0])
    assert "'assistant', '', 'running'" in sql
    assert params[3] == turn.assistant_message_id
    turn_sql, turn_params = next(s for s in conn.statements if "INSERT INTO chat_turns" in s[0])
    assert turn_params[0] == turn.id and turn_params[7] == turn.assistant_message_id
    assert "lease_expires_at" in turn_sql


def test_prepare_rolls_back_messages_when_turn_insert_fails(monkeypatch):
    script = _new_script(turn_insert_result=OSError("离线模拟存储失败"))[:-1]
    conn, calls = _connection(monkeypatch, script)
    with pytest.raises(OSError):
        sessions_repo.prepare_turn("u", None, "问题", "key", title="问题", lease_seconds=120)
    assert calls == [True] and conn.commits == 0 and conn.rolled_back
    assert sum("INSERT INTO messages" in sql for sql, _ in conn.statements) == 1


def test_ownership_checked_before_idempotent_lookup(monkeypatch):
    conn, _ = _connection(monkeypatch, [("SELECT id FROM users", ("u",)),
                                       ("SELECT id FROM sessions", None)])
    with pytest.raises(ApiHTTPError) as caught:
        sessions_repo.prepare_turn("u", "foreign", "问题", "key", title="问题", lease_seconds=120)
    assert caught.value.status_code == 404
    assert "user_id = %s FOR UPDATE" in conn.statements[-1][0]
    assert conn.commits == 0 and conn.rolled_back


@pytest.mark.parametrize("status", ["completed", "failed", "cancelled"])
def test_sql_terminal_replay_no_inserts(monkeypatch, status):
    fp = sessions_repo.request_fingerprint(None, "问题")
    previous = ("t", "s", "a", status, fp, "回答", [], {"code": status})
    conn, _ = _connection(monkeypatch, [("SELECT id FROM users", ("u",)),
                                       ("UPDATE chat_turns", []), ("SELECT t.id", previous)])
    turn = sessions_repo.prepare_turn("u", None, "问题", "key", title="问题", lease_seconds=120)
    assert turn.status == status and turn.assistant_message_id == "a"
    assert all("INSERT" not in sql for sql, _ in conn.statements)
    assert conn.commits == 1


def test_finish_conditional_update_no_insert(monkeypatch):
    conn, _ = _connection(monkeypatch, [("SELECT u.id FROM users", ("u",)),
                                       ("UPDATE chat_turns", ("a", "s")),
                                       ("UPDATE messages", ("a",)), ("UPDATE sessions", None)])
    assert sessions_repo.finish_turn("t", status="completed", content="回答", sources=[])
    assert all("INSERT" not in sql for sql, _ in conn.statements)
    assert "FOR UPDATE OF u" in conn.statements[0][0]
    assert "status = 'running'" in conn.statements[1][0]
    assert "execution_active = execution_active AND" in conn.statements[1][0]
    assert conn.commits == 1
    conn, _ = _connection(monkeypatch, [("SELECT u.id FROM users", ("u",)),
                                       ("UPDATE chat_turns", None)])
    assert not sessions_repo.finish_turn("t", status="cancelled", content="", sources=[])
    assert len(conn.statements) == 2


def test_finish_missing_placeholder_rolls_back(monkeypatch):
    conn, _ = _connection(monkeypatch, [("SELECT u.id FROM users", ("u",)),
                                       ("UPDATE chat_turns", ("a", "s")),
                                       ("UPDATE messages", None)])
    with pytest.raises(RuntimeError, match="占位状态不一致"):
        sessions_repo.finish_turn("t", status="completed", content="回答", sources=[])
    assert conn.commits == 0 and conn.rolled_back


def test_history_sql_completed_turns_and_explicit_legacy(monkeypatch):
    conn, _ = _connection(monkeypatch, [("SELECT id FROM sessions", ("s",)),
                                       ("SELECT u.content, a.content", [("新问", "新答")]),
                                       ("SELECT m.role, m.content", [("assistant", "旧孤立记录")])])
    history = sessions_repo.load_history_for_agent("u", "s")
    assert history == [{"role": "assistant", "content": "旧孤立记录"},
                       {"role": "user", "content": "新问"},
                       {"role": "assistant", "content": "新答"}]
    assert "t.status = 'completed'" in conn.statements[1][0]
    assert "ORDER BY t.ordinal DESC" in conn.statements[1][0]
    assert "NOT EXISTS" in conn.statements[2][0]
    assert conn.statements[2][1][-1] == 18


def test_stale_sql_terminal_preserves_execution_lock(monkeypatch):
    conn, _ = _connection(monkeypatch, [("UPDATE chat_turns", [("a",)]),
                                       ("UPDATE messages", None)])
    sessions_repo._expire_stale(conn, "u")
    stale_sql = conn.statements[0][0]
    assert "lease_expires_at < NOW()" in stale_sql
    assert "status = 'failed'" in stale_sql and "execution_active" not in stale_sql


def test_release_stale_requires_confirmation_and_user_scope(monkeypatch):
    with pytest.raises(ValueError):
        sessions_repo.release_stale_turn("u", "t")
    conn, _ = _connection(monkeypatch, [("SELECT id FROM users", ("u",)),
                                       ("UPDATE chat_turns", []), ("UPDATE chat_turns", ("t",))])
    assert sessions_repo.release_stale_turn("u", "t", confirmed_stopped=True)
    sql, params = conn.statements[-1]
    assert params == ("t", "u")
    assert "status <> 'running'" in sql and "lease_expires_at < NOW()" in sql


@pytest.mark.parametrize("before", [None, "cursor"])
def test_message_pagination_ordinal_and_owned_cursor(monkeypatch, before):
    from datetime import UTC, datetime
    monkeypatch.setattr(sessions_repo, "get_session_for_user", lambda u, s: object())
    now = datetime.now(UTC)
    rows = [("a", "assistant", "答", [], "running", now),
            ("u", "user", "问", [], "completed", now)]
    conn, _ = _connection(monkeypatch, [("SELECT m.id", rows),
                                       ("SELECT ma.message_id", [])])
    messages = sessions_repo.list_messages("owner", "session", before=before)
    assert [m.id for m in messages] == ["u", "a"]
    sql, params = conn.statements[0]
    assert "ORDER BY COALESCE(t.ordinal, 0) DESC" in sql
    assert "CASE WHEN m.role = 'user' THEN 0 ELSE 1 END DESC" in sql
    if before:
        assert "b.id = %s AND b.session_id = %s" in sql
        assert params == ("session", "cursor", "session", 50)
    else:
        assert params == ("session", 50)


def test_message_pagination_backfills_attachment_metadata(monkeypatch):
    from datetime import UTC, datetime, timedelta
    monkeypatch.setattr(sessions_repo, "get_session_for_user", lambda u, s: object())
    now = datetime.now(UTC)
    rows = [("u", "user", "看图", [], "completed", now)]
    attachment = [
        ("u", "att-1", "owner", "a.png", "image/png", 36, now, now + timedelta(hours=1), None),
        ("u", "att-2", "owner", "b.png", "image/png", 36, now, now - timedelta(seconds=1), None),
    ]
    conn, _ = _connection(monkeypatch, [("SELECT m.id", rows),
                                       ("SELECT ma.message_id", attachment)])
    messages = sessions_repo.list_messages("owner", "session")
    assert [a["id"] for a in messages[0].attachments] == ["att-1", "att-2"]
    assert [a["expired"] for a in messages[0].attachments] == [False, True]
    assert messages[0].attachments[0]["mime"] == "image/png"
    assert "data" not in messages[0].attachments[0]
    assert "ORDER BY ma.message_id, ma.position" in conn.statements[1][0]


def test_prepare_turn_links_owned_attachments(monkeypatch):
    script = _new_script()[:8] + [
        ("SELECT id FROM attachments", [("att-1",), ("att-2",)]),
        ("INSERT INTO message_attachments", None),
        ("INSERT INTO message_attachments", None),
    ] + _new_script()[8:]
    conn, _ = _connection(monkeypatch, script)
    turn = sessions_repo.prepare_turn(
        "u", None, "问题", "key", title="问题", lease_seconds=120,
        attachment_ids=["att-1", "att-2", "att-1"])
    assert turn.status == "running"
    links = [(sql, params) for sql, params in conn.statements
             if "INSERT INTO message_attachments" in sql]
    assert [params[1:] for _, params in links] == [("att-1", 0), ("att-2", 1)]
    assert links[0][1][0] == links[1][1][0]
    assert conn.commits == 1


def test_prepare_turn_rejects_foreign_or_expired_attachment(monkeypatch):
    script = _new_script()[:8] + [("SELECT id FROM attachments", [("att-1",)])] + _new_script()[8:]
    conn, _ = _connection(monkeypatch, script)
    with pytest.raises(ApiHTTPError) as caught:
        sessions_repo.prepare_turn(
            "u", None, "问题", "key", title="问题", lease_seconds=120,
            attachment_ids=["att-1", "att-foreign"])
    assert caught.value.status_code == 400 and caught.value.code == "invalid_request"
    assert not any("INSERT INTO message_attachments" in sql for sql, _ in conn.statements)
    assert conn.commits == 0 and conn.rolled_back


def test_turn_ddl_is_additive_and_idempotent():
    ddl = next(s for s in DDL_STATEMENTS if "CREATE TABLE IF NOT EXISTS chat_turns" in s)
    assert "UNIQUE (user_id, client_request_id)" in ddl
    assert "UNIQUE (session_id, ordinal)" in ddl
    for column in ("user_message_id", "assistant_message_id", "request_fingerprint",
                   "lease_expires_at", "execution_active", "error JSONB"):
        assert column in ddl
    assert not any("DROP " in s.upper() for s in DDL_STATEMENTS)


def test_deploy_secret_passthrough_readonly_data_and_no_auto_ingest():
    root = Path(__file__).resolve().parents[1]
    prod = (root / "deploy/docker-compose.prod.yml").read_text()
    local = (root / "deploy/docker-compose.yml").read_text()
    docker = (root / "deploy/Dockerfile").read_text()
    assert "JWT_SECRET: ${JWT_SECRET:?" in prod
    for param in ("AGENT_REQUEST_TIMEOUT", "AUTH_RATE_BURST", "AUTH_RATE_TTL",
                  "AUTH_RATE_MAX_ENTRIES", "CHAT_STOP_GRACE", "CHAT_STALE_GRACE"):
        assert f"{param}:" in prod
        for template in (".env.example", ".env.prod.example"):
            assert f"{param}=" in (root / "deploy" / template).read_text()
    for compose in (prod, local):
        assert "CLEAN_DATA_HOST_PATH" in compose and "read_only: true" in compose
        assert "create_host_path: false" in compose and "command:" not in compose
    assert "--no-dev --no-editable" in docker
    assert "--extra jiaowu" in docker and "COPY crawler/ crawler/" in docker
    assert "ingest" not in docker

"""结构化目录离线测试：纯 Index 与事务 fakeconnect，不连接外部服务。"""

import json
from copy import deepcopy
from pathlib import Path
from threading import Event
from time import monotonic

import pytest

from core.db import DDL_STATEMENTS
from server.retrieval import table
from server.retrieval.types import RetrievalError

NOW = "2026-11-17T00:00:00Z"


def material(mid="m1", course_id="00132321", name="高等代数（I）", **changes):
    return {"material_id": mid, "course_id": course_id, "course_name": name,
            "department": "数学科学学院", "title": "往年试卷", "type": "试卷",
            "semester": "2025-2026学年第一学期", "downloads": 12,
            "source_url": "https://example.org/material/" + mid, "updated_at": NOW,
            "source_type": "community", "access_required": True,
            "extra": {"provider": "plib", "metadata_only": True, "knowledge_access": "public",
                      "description": "矩阵与行列式的资料介绍"}, **changes}


def catalog(key="plib:00132321", course_id="00132321", name="高等代数（I）", ids=None, **changes):
    return {"catalog_id": key, "course_id": course_id, "name": name, "department": "数学科学学院",
            "material_ids": ["m1"] if ids is None else ids,
            "source_url": "https://example.org/course/" + (course_id or "internal"),
            "updated_at": NOW, "source_type": "community", "access_required": True,
            "extra": {"provider": "plib", "metadata_only": True, "knowledge_access": "public"},
            **changes}


def offering(**changes):
    return {"course_id": "00132321", "semester": "2025-2026学年第一学期", "name": "高等代数（I）",
            "department": "数学科学学院", "teachers": ["测试教师"], "credits": 3,
            "schedule": [{"day_of_week": 2, "start_section": 3, "end_section": 4}],
            "source_url": "https://example.org/official/course", "updated_at": NOW,
            "source_type": "official", "access_required": False,
            "extra": {"knowledge_access": "public"}, **changes}


class FakeDB:
    def __init__(self):
        self.state = {name: {} for name, _, _ in table.TABLES.values()}
        self.calls = []
        self.connections = []
        self.schema_calls = []
        self.fail_after = None
        self.writes = 0

    def connect(self, **kwargs):
        self.connections.append(kwargs)
        return FakeConnection(self)


class FakeConnection:
    def __init__(self, db):
        self.db = db
        self.snapshot = None
        self.schema_initialized = False

    def __enter__(self):
        self.snapshot = deepcopy(self.db.state)
        return self

    def __exit__(self, kind, exc, tb):
        if kind:
            self.db.state = self.snapshot

    def cursor(self):
        return FakeCursor(self.db, self)


class FakeCursor:
    def __init__(self, db, conn):
        self.db = db
        self.conn = conn
        self.selected = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def execute(self, sql, params=None):
        self.db.calls.append((sql, params))
        if sql.startswith("SELECT record FROM "):
            self.selected = sql.split()[-1]
        elif sql.startswith("INSERT INTO "):
            assert self.conn.schema_initialized, "同一连接必须先初始化 schema 再写入"
            self.db.writes += 1
            if self.db.fail_after and self.db.writes >= self.db.fail_after:
                raise OSError("模拟写库断线")
            name = sql.split()[2]
            self.db.state[name][tuple(params[:-1])] = deepcopy(params[-1].obj)
        elif sql in DDL_STATEMENTS:
            assert params is None
        else:
            assert sql == "SELECT set_config('statement_timeout', %s, true)"

    def fetchall(self):
        return [(deepcopy(row),) for row in self.db.state[self.selected].values()]


@pytest.fixture
def db(monkeypatch):
    fake = FakeDB()

    def init_schema(conn):
        assert conn.db is fake
        fake.schema_calls.append((conn, fake.writes))
        conn.schema_initialized = True

    monkeypatch.setattr(table, "connect", fake.connect)
    monkeypatch.setattr(table, "init_schema", init_schema)
    return fake


def test_structured_tables_have_jsonb_unique_keys_and_keep_chat_turns():
    ddl = "\n".join(DDL_STATEMENTS)
    for name in ("course_catalog", "course_offerings", "material_catalog", "users", "chat_turns"):
        assert f"CREATE TABLE IF NOT EXISTS {name}" in ddl
    assert "PRIMARY KEY (course_id, semester)" in ddl
    assert ddl.count("record JSONB NOT NULL") == 3


def test_real_query_reads_database_not_jsonl_and_does_not_cache(db, monkeypatch):
    table.ingest_structured_data([catalog()], [material()])
    monkeypatch.setattr(Path, "read_text", lambda *a, **k: pytest.fail("在线查询不得读 JSONL"))
    first = table.load_catalog()
    result = table.query_table("course", {"course_id": "00132321"})
    assert result["total"] == 1 and result["record_type"] == "catalog"
    assert result["metadata_table"] is True
    assert result["rows"][0]["material_count"] == 1
    assert not {"semester", "teachers", "credits", "schedule"} & result["rows"][0].keys()
    db.state["course_catalog"] = {}
    assert table.query_table("course", {})["total"] == 0
    assert table.load_catalog() is not first
    assert {sql for sql, _ in db.calls if sql.startswith("SELECT record")} == {
        "SELECT record FROM course_catalog", "SELECT record FROM course_offerings",
        "SELECT record FROM material_catalog"}


def test_offering_filter_never_falls_back_to_catalog(db):
    table.ingest_structured_data([catalog()], [material()])
    for conditions in ({"teacher": "测试教师"}, {"semester": "2025秋"}, {"credits": 3},
                       {"record_type": "offering"}, {"day_of_week": 2}):
        result = table.query_table("course", conditions)
        assert result["record_type"] == "offering" and result["total"] == 0
    table.ingest_courses([offering()])
    result = table.query_table("course", {"semester": "2025秋", "teacher": "测试教师", "credits": 3,
                                           "day_of_week": 2, "start_section": 3, "end_section": 4})
    assert result["total"] == 1
    assert result["rows"][0]["source_type"] == "official"
    assert result["rows"][0]["access_required"] is False
    assert table.query_table("course", {"semester": "2026春"})["total"] == 0


@pytest.mark.parametrize("short,full", [
    ("2025秋", "2025-2026学年第一学期"), ("2026春", "2025-2026第二学期"),
    ("2026-autumn", "2026-2027学年第一学期"), ("2026-spring", "2025-2026学年第二学期"),
])
def test_semester_is_strict_academic_season(short, full):
    assert table.normalize_semester(short) == table.normalize_semester(full)


@pytest.mark.parametrize("bad", ["2025", "2025-2026", "2025-2027第一学期", "春", "", "2025冬"])
def test_ambiguous_semester_is_rejected(bad):
    with pytest.raises(RetrievalError) as error:
        table.query_table("course", {"semester": bad})
    assert error.value.code == "invalid_filter"


def test_spring_and_autumn_do_not_mix():
    index = table.Index([catalog(ids=["m1", "m2"])], [material(), material("m2", semester="2025-2026学年第二学期")])
    assert [r["material_id"] for r in index.query("material", {"semester": "2025秋"})["rows"]] == ["m1"]
    assert [r["material_id"] for r in index.query("material", {"semester": "2026春"})["rows"]] == ["m2"]


@pytest.mark.parametrize("kind,conditions,limit,sort", [
    ("contact", {}, 20, None), ("course", [], 20, None), ("material", {"teacher": "甲"}, 20, None),
    ("course", {"teacher": 3}, 20, None), ("course", {"day_of_week": 8}, 20, None),
    ("course", {"start_section": 1.5}, 20, None), ("course", {"credits": True}, 20, None),
    ("course", {"credits": float("nan")}, 20, None), ("course", {}, False, None),
    ("course", {}, 0, None), ("course", {}, 201, None), ("course", {}, 20, "downloads"),
    ("course", {"record_type": "catalog", "teacher": "甲"}, 20, None),
    ("course", {"record_type": "unknown"}, 20, None), ("material", {"include_description": "yes"}, 20, None),
    ("course", {"start_section": 5, "end_section": 2}, 20, None),
])
def test_invalid_inputs_do_not_connect(db, kind, conditions, limit, sort):
    with pytest.raises(RetrievalError):
        table.query_table(kind, conditions, limit, sort)
    assert db.connections == []


def test_name_exact_before_other_filters_prevents_number_fallback():
    index = table.Index([], [material(type="笔记"), material("m2", "00132322", "高等代数（II）")])
    result = index.query("material", {"name": "高等代数 ( I )", "type": "试卷"})
    assert result["total"] == 0 and result["matched"] == "exact"
    assert index.query("material", {"name": "代数"})["matched"] == "fuzzy"


def test_schedule_conditions_must_match_same_entry():
    row = offering(schedule=[{"day_of_week": 2, "start_section": 1, "end_section": 2},
                             {"day_of_week": 3, "start_section": 3, "end_section": 4}])
    index = table.Index([], [], [row])
    assert index.query("course", {"day_of_week": 2, "start_section": 3})["total"] == 0
    assert index.query("course", {"day_of_week": 3, "start_section": 3})["total"] == 1


@pytest.mark.parametrize("marker", [
    {"knowledge_access": "restricted"}, {"knowledge_access": None}, {"deleted": True},
    {"restricted": True}, {"visibility": "personal"}, {"visibility": "restricted"},
    {"status": "deleted"}, {"index_status": "missing"},
])
def test_visibility_markers_hidden_even_for_admin(marker):
    m = material()
    m["extra"].update(marker)
    index = table.Index([catalog()], [m])
    assert index.query("material", {}, user_context={"role": "admin"})["total"] == 0
    row = index.query("course", {})["rows"][0]
    assert row["material_ids"] == [] and row["material_count"] == 0
    c = catalog()
    c["extra"].update(marker)
    assert table.Index([c], [material()]).query("course", {}, user_context={"role": "admin"})["total"] == 0


def test_personal_and_missing_public_marker_are_not_revealed():
    for changes in ({"source_type": "personal"}, {"extra": {"provider": "plib"}}):
        assert table.Index([], [material(**changes)]).query("material", {})["total"] == 0


def test_material_description_is_only_metadata_and_login_mark_is_preserved():
    index = table.Index([catalog()], [material()])
    row = index.query("material", {"material_id": "m1", "include_description": True})["rows"][0]
    assert row["description"] == "矩阵与行列式的资料介绍"
    assert row["access_required"] is True and row["source_type"] == "community"
    assert not {"content", "text", "body", "extra"} & row.keys()
    assert "description" not in index.query("material", {})["columns"]
    assert index.query("material", {"description": "行列式"})["total"] == 1


def test_stable_group_without_course_id_and_actual_source_link():
    index = table.Index([catalog("plib:url-digest", None, "讲座合集")], [material(course_id=None, name="讲座合集")])
    result = index.query("material", {"name": "讲座合集"})
    assert result["course_id"] is None
    assert result["course_url"] == "https://example.org/course/internal"
    assert result["course_name"] == "讲座合集"


def test_limits_totals_and_numeric_sort():
    index = table.Index([], [material("m1", downloads=9), material("m2", downloads=100), material("m3", downloads=None)])
    result = index.query("material", {}, limit=2, sort="downloads")
    assert result["total"] == 3
    assert [row["downloads"] for row in result["rows"]] == [100, 9]


def test_each_batch_initializes_same_connection_once_before_writes(db):
    report = table.ingest_structured_data([catalog()], [material()], [offering()])
    assert report.succeeded == db.writes == 3
    assert len(db.schema_calls) == 1
    first_conn, writes_at_init = db.schema_calls[0]
    assert first_conn.schema_initialized and writes_at_init == 0

    table.ingest_materials([material("m2")])
    assert len(db.schema_calls) == 2
    second_conn, writes_at_init = db.schema_calls[1]
    assert second_conn is not first_conn
    assert second_conn.schema_initialized and writes_at_init == 3
    assert db.writes == 4


def test_empty_batch_does_not_connect_or_initialize_schema(db):
    assert table.ingest_structured_data([], []).succeeded == 0
    assert db.connections == db.schema_calls == []
    assert db.writes == 0


def test_fake_cursor_accepts_all_schema_ddl(db):
    with db.connect() as conn, conn.cursor() as cur:
        for statement in DDL_STATEMENTS:
            cur.execute(statement)
    assert db.calls == [(statement, None) for statement in DDL_STATEMENTS]
    assert db.writes == 0


def test_batch_upsert_idempotent_updates_and_does_not_delete_unknown(db):
    table.ingest_materials([material("old")])
    report = table.ingest_structured_data([catalog()], [material()], [offering()])
    assert report.to_dict() == {"catalog_count": 1, "material_count": 1, "offering_count": 1,
                                "succeeded": 3, "failed": 0}
    table.ingest_structured_data([catalog()], [material(downloads=99)], [offering(semester="2025秋")])
    assert len(db.state["material_catalog"]) == 2
    assert len(db.state["course_offerings"]) == 1
    assert db.state["material_catalog"][("m1",)]["downloads"] == 99
    assert all("DELETE" not in sql for sql, _ in db.calls)
    assert all("ON CONFLICT" in sql and "%s" in sql for sql, _ in db.calls if sql.startswith("INSERT"))


@pytest.mark.parametrize("problem", ["duplicate-material", "duplicate-catalog", "duplicate-offering", "orphan",
                                     "duplicate-group", "ungrouped", "wrong-course", "wrong-name", "body", "extra-body"])
def test_whole_batch_validation_before_any_connection(db, problem):
    c, m, o = [catalog()], [material()], [offering()]
    if problem == "duplicate-material":
        m.append(material())
    elif problem == "duplicate-catalog":
        c.append(catalog())
    elif problem == "duplicate-offering":
        o.append(offering(semester="2025秋"))
    elif problem == "orphan":
        c[0]["material_ids"] = ["unknown"]
    elif problem == "duplicate-group":
        c.append(catalog("plib:other"))
    elif problem == "ungrouped":
        c[0]["material_ids"] = []
    elif problem == "wrong-course":
        m[0]["course_id"] = "other"
    elif problem == "wrong-name":
        m[0]["course_name"] = "不同课程"
    elif problem == "body":
        m[0]["content"] = "不得保存文件正文"
    else:
        m[0]["extra"]["body"] = "不得保存文件正文"
    with pytest.raises(RetrievalError) as error:
        table.ingest_structured_data(c, m, o)
    assert error.value.code == "invalid_input"
    assert db.connections == []


def test_mid_batch_failure_rolls_back_every_record(db):
    table.ingest_materials([material("old")])
    before = deepcopy(db.state)
    db.fail_after = db.writes + 2
    with pytest.raises(RetrievalError) as error:
        table.ingest_structured_data([catalog()], [material()])
    assert error.value.code == "unavailable"
    assert db.state == before


def test_deleted_and_restricted_updates_are_stored_then_hidden(db):
    table.ingest_structured_data([catalog()], [material()])
    deleted = material()
    deleted["extra"]["deleted"] = True
    table.ingest_materials([deleted])
    assert db.state["material_catalog"][("m1",)]["extra"]["deleted"] is True
    assert table.query_table("material", {})["total"] == 0
    restricted = catalog()
    restricted["extra"]["visibility"] = "restricted"
    table.ingest_course_catalog([restricted], [deleted])
    assert table.query_table("course", {})["total"] == 0


def test_safe_legacy_metadata_normalization_does_not_override_restrictions(db):
    row = material(extra={"provider": "plib", "description": "安全介绍"})
    table.ingest_materials([row])
    assert row["extra"] == {"provider": "plib", "description": "安全介绍"}
    assert table.query_table("material", {})["rows"][0]["access_required"] is True
    row["extra"]["knowledge_access"] = "restricted"
    table.ingest_materials([row])
    assert table.query_table("material", {})["total"] == 0


def test_sql_injection_inputs_never_become_sql(db):
    table.ingest_structured_data([catalog()], [material()])
    malicious = "x'; DROP TABLE material_catalog; --"
    assert table.query_table("material", {"keyword": malicious})["total"] == 0
    assert all(malicious not in sql for sql, _ in db.calls)
    title = material(title=malicious)
    table.ingest_materials([title])
    assert db.state["material_catalog"][("m1",)]["title"] == malicious


def test_database_failure_is_not_offline_fallback(monkeypatch):
    def broken(**kwargs):
        raise OSError("模拟数据库不可用")
    monkeypatch.setattr(table, "connect", broken)
    with pytest.raises(RetrievalError) as error:
        table.query_table("course", {})
    assert error.value.code == "unavailable" and error.value.retryable


def test_deadline_connect_and_statement_budget(db):
    deadline = monotonic() + 0.5
    table.query_table("course", {}, deadline=deadline)
    assert db.connections == [{"deadline": deadline}]
    timeout = next(params[0] for sql, params in db.calls if "set_config" in sql)
    assert 1 <= int(timeout) <= 500


def test_expired_or_cancelled_does_not_connect(db):
    with pytest.raises(RetrievalError) as expired:
        table.query_table("course", {}, deadline=monotonic() - 1)
    assert expired.value.code == "timeout"
    stop = Event()
    stop.set()
    with pytest.raises(RetrievalError) as cancelled:
        table.query_table("course", {}, stop=stop)
    assert cancelled.value.code == "cancelled"
    assert db.connections == []


def test_statement_timeout_translated(db, monkeypatch):
    def cancelled(self, sql, params=None):
        raise table.psycopg.errors.QueryCanceled()
    monkeypatch.setattr(FakeCursor, "execute", cancelled)
    with pytest.raises(RetrievalError) as error:
        table.query_table("material", {})
    assert error.value.code == "timeout"


def test_load_structured_only_course_domain_and_optional_offering(tmp_path):
    folder = tmp_path / "course"
    folder.mkdir()
    for filename, rows in (("course_catalog", [catalog()]), ("materials", [material()]),
                           ("courses", [{"not": "正式开课"}])):
        (folder / f"{filename}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), "utf-8")
    (tmp_path / "materials.jsonl").write_text("不是本域", "utf-8")
    c, m, o = table.load_structured_data(tmp_path)
    assert len(c) == len(m) == 1 and o == []
    assert table.load_structured_data(folder) == (c, m, o)
    (folder / "course_offerings.jsonl").write_text(json.dumps(offering()) + "\n", "utf-8")
    assert len(table.load_structured_data(tmp_path)[2]) == 1


def test_real_frozen_structured_delivery_loads_offline_with_official_offerings():
    root = Path(__file__).resolve().parents[1] / "data" / "clean"
    c, m, o = table.load_structured_data(root)
    assert (len(c), len(m)) == (551, 1929)
    assert o and all(row["source_type"] == "official" for row in o)
    assert all(row["access_required"] for row in m)
    assert table.Index(c, m, o).query("course", {"teacher": "未知"})["total"] == 0


@pytest.mark.parametrize("extra", [{"provider": {"body": "正文"}}, {"description": {"body": "正文"}},
                                   {"metadata_only": "true"}, {"deleted": "false"}])
def test_nested_or_mistyped_extra_rejected_before_connect(db, extra):
    row = material()
    row["extra"].update(extra)
    with pytest.raises(RetrievalError) as error:
        table.ingest_materials([row])
    assert error.value.code == "invalid_input" and db.connections == []


@pytest.mark.parametrize("changes", [{"source_type": "personal"}, {"extra": {"provider": "other"}},
                                     {"extra": {"provider": "plib", "metadata_only": False}}])
def test_normalization_only_applies_to_approved_public_metadata(db, changes):
    row = material(extra={"provider": "plib"})
    row.update(changes)
    table.ingest_materials([row])
    assert "knowledge_access" not in db.state["material_catalog"][("m1",)]["extra"]
    assert table.query_table("material", {})["total"] == 0


def test_cancellation_during_write_rolls_back_batch(db, monkeypatch):
    stop = Event()
    original = FakeCursor.execute

    def stop_after_write(self, sql, params=None):
        original(self, sql, params)
        if sql.startswith("INSERT"):
            stop.set()

    monkeypatch.setattr(FakeCursor, "execute", stop_after_write)
    with pytest.raises(RetrievalError) as error:
        table.ingest_structured_data([catalog()], [material()], stop=stop)
    assert error.value.code == "cancelled"
    assert all(not rows for rows in db.state.values())


def test_nonfinite_offering_credits_rejected_before_connect(db):
    with pytest.raises(RetrievalError) as error:
        table.ingest_courses([offering(credits=float("inf"))])
    assert error.value.code == "invalid_input" and not db.connections

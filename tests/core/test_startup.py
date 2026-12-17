"""資料庫版本檢查、migration、升級前自動備份。"""

import sqlite3
from contextlib import closing

import pytest
from sqlalchemy import inspect, text

from tooltrack.core import startup
from tooltrack.core.db import Base, make_engine
from tooltrack.core.startup import DatabaseTooNewError, UnknownDatabaseError, prepare_database


def _revision(db_path):
    with closing(sqlite3.connect(db_path)) as conn:
        return conn.execute("select version_num from alembic_version").fetchone()[0]


def test_revisions_are_sequential_numbers():
    assert startup.known_revisions() == ["0001", "0002", "0003", "0004", "0005", "0006", "0007", "0008", "0009"]
    assert startup.head_revision() == "0009"


def test_new_database_is_created_without_backup(db_path, backup_dir):
    result = prepare_database(db_path, backup_dir)
    assert result.action == "created"
    assert db_path.exists()
    assert _revision(db_path) == startup.head_revision()
    assert not backup_dir.exists()


def test_current_database_opens_without_backup(db_path, backup_dir):
    prepare_database(db_path, backup_dir)
    result = prepare_database(db_path, backup_dir)
    assert result.action == "current"
    assert result.backup_path is None
    assert not backup_dir.exists()


def test_older_database_is_backed_up_then_migrated(db_path, backup_dir):
    db_path.parent.mkdir(parents=True)
    engine = make_engine(db_path)
    startup.upgrade(engine, "0001")
    with engine.begin() as conn:
        conn.execute(text("insert into tools (tool_id, note) values ('T01', 'keep me')"))
    engine.dispose()
    assert _revision(db_path) == "0001"

    result = prepare_database(db_path, backup_dir)

    assert result.action == "migrated"
    assert (result.from_revision, result.to_revision) == ("0001", "0009")
    assert _revision(db_path) == "0009"
    # 備份是升級前的樣子
    assert result.backup_path.exists() and "pre-migration-0001" in result.backup_path.name
    assert _revision(result.backup_path) == "0001"
    # 原有資料還在，新表也建好了
    with closing(sqlite3.connect(db_path)) as conn:
        assert conn.execute("select note from tools").fetchone()[0] == "keep me"
        conn.execute("select count(*) from sat_items").fetchone()


def test_newer_database_is_refused_and_untouched(db_path, backup_dir):
    prepare_database(db_path, backup_dir)
    with closing(sqlite3.connect(db_path)) as conn:
        conn.execute("update alembic_version set version_num = '9999'")
        conn.commit()
    before = db_path.read_bytes()

    with pytest.raises(DatabaseTooNewError) as info:
        prepare_database(db_path, backup_dir)

    assert info.value.revision == "9999"
    assert db_path.read_bytes() == before


def test_foreign_database_is_refused(db_path, backup_dir):
    db_path.parent.mkdir(parents=True)
    with closing(sqlite3.connect(db_path)) as conn:
        conn.execute("create table something_else (x integer)")
        conn.commit()
    with pytest.raises(UnknownDatabaseError):
        prepare_database(db_path, backup_dir)


def test_default_rows_are_seeded(engine):
    with engine.connect() as conn:
        types = [row[0] for row in conn.execute(text("select name from party_types order by sort_order"))]
        reasons = conn.execute(text(
            "select name, party_type_id, requires_note from pending_reasons order by sort_order")).all()
    assert types == ["Fab", "Fabless", "ATE", "原廠"]
    assert [tuple(r) for r in reasons] == [
        ("等料", None, 0), ("等客戶（Fab）", 1, 0), ("等客戶（Fabless）", 2, 0),
        ("等 ATE 廠商", 3, 0), ("等原廠", 4, 0), ("其他", None, 1),
    ]


def test_models_match_migrated_schema(engine):
    """程式裡的資料表定義要和 migration 建出來的一致。"""
    inspector = inspect(engine)
    tables = set(inspector.get_table_names()) - {"alembic_version"}
    assert tables == set(Base.metadata.tables)
    for name, table in Base.metadata.tables.items():
        actual = {col["name"]: col for col in inspector.get_columns(name)}
        assert set(actual) == {col.name for col in table.columns}, name
        for col in table.columns:
            assert actual[col.name]["nullable"] == col.nullable, f"{name}.{col.name}"
        actual_fks = {(fk["constrained_columns"][0], fk["referred_table"])
                      for fk in inspector.get_foreign_keys(name)}
        model_fks = {(fk.parent.name, fk.column.table.name) for fk in table.foreign_keys}
        assert actual_fks == model_fks, name


def test_only_standard_sql_types_are_used(engine):
    inspector = inspect(engine)
    for name in Base.metadata.tables:
        for col in inspector.get_columns(name):
            assert str(col["type"]).upper() in {"INTEGER", "TEXT", "REAL"}, f"{name}.{col['name']}"


def test_foreign_keys_are_enforced(engine):
    with pytest.raises(Exception):
        with engine.begin() as conn:
            conn.execute(text("insert into parties (name, type_id) values ('x', 999)"))


# ---------------------------------------------------------------- 0.1 → 0.2 的資料轉換

def _database_at_0004_with_legacy_sat(db_path):
    db_path.parent.mkdir(parents=True)
    engine = make_engine(db_path)
    startup.upgrade(engine, "0004")
    with engine.begin() as conn:
        conn.execute(text("insert into tools (tool_id) values ('T01'), ('T02')"))
        conn.execute(text("insert into issues (id, tool_id, description, status, created_at, updated_at) "
                          "values (7, 'T01', 'overshoot', 'Open', '2026-12-07T05:00:00Z', '2026-12-07T05:00:00Z')"))
        conn.execute(text("insert into sat_sessions (id, tool_id, sat_date, status, note) values "
                          "(1, 'T01', '2026-12-07', 'In Progress', ''), (2, 'T02', '2026-12-08', 'Passed', '')"))
        conn.execute(text(
            "insert into sat_items (session_id, item_no, result, value, issue_id, note) values "
            "(1, '4.1.1', 'Pass', '1.2e-6 Torr', null, ''), "
            "(1, '4.1.2', 'Fail', 'overshoot 3um', 7, '需重測'), "
            "(1, '4.2.1', '', '', null, ''), "
            "(2, '5.1', 'NA', '', null, '')"))
    engine.dispose()


def test_legacy_sat_items_become_test_records(db_path, backup_dir):
    _database_at_0004_with_legacy_sat(db_path)

    result = prepare_database(db_path, backup_dir)

    assert (result.action, result.from_revision) == ("migrated", "0004")
    assert "pre-migration-0004" in result.backup_path.name
    with closing(sqlite3.connect(db_path)) as conn:
        tests = conn.execute(
            "select t.tool_id, c.name, t.title, t.status, t.result, t.result_note, t.description, t.issue_id, "
            "t.created_at, t.closed_at from sat_tests t join sat_categories c on c.id = t.category_id "
            "order by t.id").fetchall()
        assert tests == [
            ("T01", "SAT", "4.1.1", "Closed", "Pass", "1.2e-6 Torr", "", None,
             "2026-12-07T00:00:00Z", "2026-12-07T00:00:00Z"),
            ("T01", "SAT", "4.1.2", "Closed", "Fail", "overshoot 3um", "需重測", 7,
             "2026-12-07T00:00:00Z", "2026-12-07T00:00:00Z"),
            ("T01", "SAT", "4.2.1", "Open", "", "", "", None, "2026-12-07T00:00:00Z", None),
            ("T02", "SAT", "5.1", "Closed", "NA", "", "", None,
             "2026-12-08T00:00:00Z", "2026-12-08T00:00:00Z"),
        ]
        # 每筆都有開立紀錄，已完成的再多一筆關閉紀錄
        logs = conn.execute("select test_id, old_status, new_status from sat_test_log order by id").fetchall()
        assert logs == [(1, None, "Open"), (1, "Open", "Closed"), (2, None, "Open"), (2, "Open", "Closed"),
                        (3, None, "Open"), (4, None, "Open"), (4, "Open", "Closed")]
        # 舊表原封不動
        assert conn.execute("select count(*) from sat_items").fetchone()[0] == 4


def test_migrated_tests_work_with_the_new_rules(db_path, backup_dir):
    """轉換過來的資料要能照新規則繼續用：統計算得出來、狀態改得動。"""
    from tooltrack.core.db import make_session_factory
    from tooltrack.sat import service as sat

    _database_at_0004_with_legacy_sat(db_path)
    prepare_database(db_path, backup_dir)
    engine = make_engine(db_path)
    with make_session_factory(engine)() as s:
        rows = sat.list_tests(s, view="all")
        assert [(r["title"], r["status"], r["result"]) for r in rows] == [
            ("4.1.1", "Closed", "Pass"), ("4.1.2", "Closed", "Fail"), ("4.2.1", "Open", ""), ("5.1", "Closed", "NA")]
        open_id = rows[2]["id"]
        assert sat.get_detail(s, rows[0]["id"])["stats"].finished
        sat.change_status(s, open_id, "Closed", result="Pass")
        assert sat.aggregate_stats(s)["results"] == {"Pass": 2, "Fail": 1, "NA": 1, "": 0}
    engine.dispose()


def test_new_database_gets_default_test_categories(engine):
    with engine.connect() as conn:
        names = [row[0] for row in conn.execute(text("select name from sat_categories order by sort_order"))]
        assert names == ["SAT", "Qualification", "Verification", "Test case"]
        assert conn.execute(text("select count(*) from sat_tests")).scalar() == 0


# ---------------------------------------------------------------- 0.2 → 0.3：新增事件模組

def test_adding_the_events_module_keeps_existing_data(db_path, backup_dir):
    """從 0.2.0 的資料庫（0005）升級：只多出事件的表，原有的 issue 與測試原封不動。"""
    db_path.parent.mkdir(parents=True)
    engine = make_engine(db_path)
    startup.upgrade(engine, "0005")
    with engine.begin() as conn:
        conn.execute(text("insert into tools (tool_id) values ('T01')"))
        conn.execute(text("insert into issues (id, tool_id, description, status, created_at, updated_at) "
                          "values (1, 'T01', 'keep me', 'Open', '2026-12-07T05:00:00Z', '2026-12-07T05:00:00Z')"))
        conn.execute(text("insert into sat_tests (id, tool_id, category_id, title, status, created_at, updated_at) "
                          "values (1, 'T01', 2, 'Leak rate', 'Open', '2026-12-07T05:00:00Z', '2026-12-07T05:00:00Z')"))
    engine.dispose()

    result = prepare_database(db_path, backup_dir)

    assert (result.action, result.from_revision, result.to_revision) == ("migrated", "0005", "0009")
    assert "pre-migration-0005" in result.backup_path.name
    with closing(sqlite3.connect(db_path)) as conn:
        assert conn.execute("select description from issues").fetchall() == [("keep me",)]
        assert conn.execute("select title from sat_tests").fetchall() == [("Leak rate",)]
        assert conn.execute("select count(*) from events").fetchone()[0] == 0
        assert [r[0] for r in conn.execute("select name from event_types order by sort_order")] == [
            "量產準備", "Move-in", "pre-SAT", "SAT", "其他"]
        assert [r[0] for r in conn.execute(
            "select s.name from event_stages s join event_types t on t.id = s.type_id "
            "where t.name = 'Move-in' order by s.sort_order")] == ["規劃", "到廠", "安裝", "pre-SAT", "SAT", "交機"]


# ---------------------------------------------------------------- 0.5.1 → 0.5.2：新增 Actions 模組

def test_adding_the_actions_module_keeps_existing_data(db_path, backup_dir):
    """從 0.5.1 的資料庫（0006）升級：只多出 Actions 的四張表，原有資料原封不動。"""
    db_path.parent.mkdir(parents=True)
    engine = make_engine(db_path)
    startup.upgrade(engine, "0006")
    with engine.begin() as conn:
        conn.execute(text("insert into tools (tool_id) values ('T01')"))
        conn.execute(text("insert into issues (id, tool_id, description, status, created_at, updated_at) "
                          "values (1, 'T01', 'keep me', 'Open', '2026-12-07T05:00:00Z', '2026-12-07T05:00:00Z')"))
        conn.execute(text("insert into events (id, type_id, title, status, created_at, updated_at) "
                          "values (1, 2, 'move-in', 'Open', '2026-12-07T05:00:00Z', '2026-12-07T05:00:00Z')"))
    engine.dispose()

    result = prepare_database(db_path, backup_dir)

    assert (result.action, result.from_revision, result.to_revision) == ("migrated", "0006", "0009")
    assert "pre-migration-0006" in result.backup_path.name
    with closing(sqlite3.connect(db_path)) as conn:
        assert conn.execute("select description from issues").fetchall() == [("keep me",)]
        assert conn.execute("select title from events").fetchall() == [("move-in",)]
        for table in ("actions", "action_categories", "action_fields", "action_values"):
            assert conn.execute(f"select count(*) from {table}").fetchone()[0] == 0     # 分類與欄位都由使用者自己定義
        columns = [row[1] for row in conn.execute("pragma table_info(actions)")]
        assert columns == ["id", "tool_id", "category_id", "content", "owner", "due_date", "done", "done_at",
                           "created_at", "updated_at"]
        types = {row[2].upper() for table in ("actions", "action_categories", "action_fields", "action_values")
                 for row in conn.execute(f"pragma table_info({table})")}
        assert types <= {"INTEGER", "TEXT"}                                             # 只用標準型別


# ---------------------------------------------------------------- 0.5.2 → 0.5.3：跑貨紀錄記下最後更動時間

def test_runs_get_a_last_changed_time_from_existing_data(db_path, backup_dir):
    """從 0.5.2 的資料庫（0007）升級：runs 多一欄 updated_at，舊資料用結束時間（沒結束用開始時間）補上。"""
    db_path.parent.mkdir(parents=True)
    engine = make_engine(db_path)
    startup.upgrade(engine, "0007")
    with engine.begin() as conn:
        conn.execute(text("insert into tools (tool_id) values ('T01')"))
        conn.execute(text("insert into runs (id, wafer_id, tool_id, run_date, start_time, end_time, fail_die) values "
                          "(1, 'W1', 'T01', '2026-12-07', '2026-12-07T01:00:00Z', '2026-12-07T03:00:00Z', 2), "
                          "(2, 'W2', 'T01', '2026-12-08', '2026-12-08T01:00:00Z', NULL, 0)"))
        conn.execute(text("insert into actions (id, content, done, created_at, updated_at) "
                          "values (1, 'keep me', 0, '2026-12-07T05:00:00Z', '2026-12-07T05:00:00Z')"))
    engine.dispose()

    result = prepare_database(db_path, backup_dir)

    assert (result.action, result.from_revision, result.to_revision) == ("migrated", "0007", "0009")
    assert "pre-migration-0007" in result.backup_path.name
    with closing(sqlite3.connect(db_path)) as conn:
        assert conn.execute("select id, wafer_id, fail_die, updated_at from runs order by id").fetchall() == [
            (1, "W1", 2, "2026-12-07T03:00:00Z"), (2, "W2", 0, "2026-12-08T01:00:00Z")]
        assert conn.execute("select content from actions").fetchall() == [("keep me",)]
        column = [row for row in conn.execute("pragma table_info(runs)") if row[1] == "updated_at"][0]
        assert column[2].upper() == "TEXT"                                              # 只用標準型別


# ---------------------------------------------------------------- 0.5.4 → 0.5.5：新增探針卡模組

def test_adding_the_probe_card_module_keeps_existing_data(db_path, backup_dir):
    """從 0.5.4 的資料庫（0008）升級：只多出探針卡的四張表，原有資料原封不動。"""
    db_path.parent.mkdir(parents=True)
    engine = make_engine(db_path)
    startup.upgrade(engine, "0008")
    with engine.begin() as conn:
        conn.execute(text("insert into tools (tool_id) values ('T01')"))
        conn.execute(text("insert into runs (id, wafer_id, tool_id, run_date, start_time, fail_die, updated_at) values "
                          "(1, 'W1', 'T01', '2026-12-07', '2026-12-07T01:00:00Z', 2, '2026-12-07T02:00:00Z')"))
        conn.execute(text("insert into actions (id, content, done, created_at, updated_at) "
                          "values (1, 'keep me', 0, '2026-12-07T05:00:00Z', '2026-12-07T05:00:00Z')"))
    engine.dispose()

    result = prepare_database(db_path, backup_dir)

    assert (result.action, result.from_revision, result.to_revision) == ("migrated", "0008", "0009")
    assert "pre-migration-0008" in result.backup_path.name
    tables = ("probe_cards", "probe_card_fields", "probe_card_values", "probe_card_log")
    with closing(sqlite3.connect(db_path)) as conn:
        assert conn.execute("select wafer_id, updated_at from runs").fetchall() == [("W1", "2026-12-07T02:00:00Z")]
        assert conn.execute("select content from actions").fetchall() == [("keep me",)]
        for table in tables:
            assert conn.execute(f"select count(*) from {table}").fetchone()[0] == 0
        assert [row[1] for row in conn.execute("pragma table_info(probe_cards)")] == [
            "id", "card_no", "tool_id", "note", "is_active", "created_at", "updated_at"]
        assert [row[1] for row in conn.execute("pragma table_info(probe_card_log)")] == [
            "id", "card_id", "from_tool_id", "to_tool_id", "changed_at", "note", "created_at"]
        types = {row[2].upper() for table in tables for row in conn.execute(f"pragma table_info({table})")}
        assert types <= {"INTEGER", "TEXT"}                                             # 只用標準型別
        with pytest.raises(sqlite3.IntegrityError):                                     # 卡號不能重複
            conn.execute("insert into probe_cards (card_no, is_active, created_at, updated_at) "
                         "values ('PC-01', 1, 'x', 'x'), ('PC-01', 1, 'x', 'x')")

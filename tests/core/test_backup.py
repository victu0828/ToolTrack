import sqlite3
from contextlib import closing
from datetime import datetime

from tooltrack.core import backup


def _count_tools(path):
    with closing(sqlite3.connect(path)) as conn:
        return conn.execute("select count(*) from tools").fetchone()[0]


def test_backup_is_a_full_copy(engine, db_path, backup_dir):
    with engine.begin() as conn:
        conn.exec_driver_sql("insert into tools (tool_id) values ('T01')")
    path = backup.backup_database(db_path, backup_dir, "manual", datetime(2026, 12, 7, 20, 47, 5))
    assert path.name == "ToolTrack_20261207_204705_manual.db"
    assert _count_tools(path) == 1


def test_daily_backup_keeps_one_per_day(engine, db_path, backup_dir):
    backup.daily_backup(db_path, backup_dir, keep=10, now=datetime(2026, 12, 7, 9, 0, 0))
    latest = backup.daily_backup(db_path, backup_dir, keep=10, now=datetime(2026, 12, 7, 15, 0, 0))
    assert backup.list_backups(backup_dir, "ToolTrack", "auto") == [latest]


def test_only_the_newest_auto_backups_are_kept(engine, db_path, backup_dir):
    for day in range(1, 6):
        backup.daily_backup(db_path, backup_dir, keep=3, now=datetime(2026, 12, day, 9, 0, 0))
    names = [p.name for p in backup.list_backups(backup_dir, "ToolTrack", "auto")]
    assert names == [f"ToolTrack_202612{d:02d}_090000_auto.db" for d in (3, 4, 5)]


def test_manual_and_pre_migration_backups_are_never_pruned(engine, db_path, backup_dir):
    manual = backup.backup_database(db_path, backup_dir, "manual", datetime(2026, 1, 1))
    pre = backup.backup_database(db_path, backup_dir, "pre-migration-0001", datetime(2026, 1, 2))
    for day in range(1, 6):
        backup.daily_backup(db_path, backup_dir, keep=2, now=datetime(2026, 12, day, 9, 0, 0))
    assert manual.exists() and pre.exists()
    assert len(backup.list_backups(backup_dir, "ToolTrack", "auto")) == 2


def test_copy_database_creates_folder(engine, db_path, tmp_path):
    target = backup.copy_database(db_path, tmp_path / "elsewhere" / "copy.db")
    assert _count_tools(target) == 0

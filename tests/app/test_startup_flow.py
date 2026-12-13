"""從進入點 main() 跑完整的啟動流程。"""

import sqlite3
from contextlib import closing

import pytest

from tooltrack import main as entry
from tooltrack.core import qt_helpers as qh
from tooltrack.core import startup
from tooltrack.core.db import make_engine


@pytest.fixture
def home(tmp_path, monkeypatch, qapp):
    monkeypatch.setenv("TOOLTRACK_HOME", str(tmp_path))
    return tmp_path


def test_first_start_creates_database_and_config(home, dialogs):
    assert entry.main(["tooltrack", "--smoke-test"]) == 0
    assert (home / "ToolTrack.db").exists()
    assert (home / "config.json").exists()             # 關閉時存下視窗大小
    assert not (home / "backups").exists()             # 全新的資料庫不需要備份
    assert dialogs["error"] == []
    assert list(home.glob("selfcheck*")) == []         # 自我檢查寫出的報告與資料檔會清掉


def test_self_check_failure_is_reported(home, dialogs, monkeypatch):
    from tooltrack.app import report

    def broken(*args, **kwargs):
        raise RuntimeError("openpyxl missing")

    monkeypatch.setattr(report, "write_report", broken)
    assert entry.main(["tooltrack", "--smoke-test"]) == 3      # 打包漏東西時，build_exe.bat 會看到失敗


def test_second_start_makes_the_daily_backup(home, dialogs):
    assert entry.main(["tooltrack", "--smoke-test"]) == 0
    assert entry.main(["tooltrack", "--smoke-test"]) == 0
    assert len(list((home / "backups").glob("ToolTrack_*_auto.db"))) == 1


def test_old_database_is_upgraded_on_start(home, dialogs):
    engine = make_engine(home / "ToolTrack.db")
    startup.upgrade(engine, "0002")
    engine.dispose()
    assert entry.main(["tooltrack", "--smoke-test"]) == 0
    with closing(sqlite3.connect(home / "ToolTrack.db")) as conn:
        assert conn.execute("select version_num from alembic_version").fetchone()[0] == startup.head_revision()
    assert len(list((home / "backups").glob("*_pre-migration-0002.db"))) == 1


def test_newer_database_is_refused_with_a_message(home, dialogs):
    assert entry.main(["tooltrack", "--smoke-test"]) == 0
    with closing(sqlite3.connect(home / "ToolTrack.db")) as conn:
        conn.execute("update alembic_version set version_num = '9999'")
        conn.commit()
    assert entry.main(["tooltrack", "--smoke-test"]) == 2
    assert len(dialogs["error"]) == 1 and "9999" in dialogs["error"][0]
    assert qh.error is not None

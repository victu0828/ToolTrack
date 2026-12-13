"""啟動時的資料庫版本檢查與升級。

資料庫結構版本獨立於軟體版本，記在 Alembic 的 alembic_version 表，
revision 用流水號（0001、0002…）。

  沒有資料庫         → 建立新的
  版本相同           → 直接開啟
  資料庫比程式舊     → 先備份，再執行 migration
  資料庫比程式新     → 拒絕開啟（避免舊程式寫壞新資料）
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import inspect
from sqlalchemy.engine import Engine

from .backup import backup_database
from .db import make_engine

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"


class DatabaseTooNewError(Exception):
    def __init__(self, revision: str):
        super().__init__(revision)
        self.revision = revision


class UnknownDatabaseError(Exception):
    """檔案是 SQLite 但不是本程式建立的資料庫。"""


@dataclass
class StartupResult:
    action: str                       # created / current / migrated
    from_revision: Optional[str]
    to_revision: str
    backup_path: Optional[Path] = None


def alembic_config() -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    return cfg


def known_revisions() -> list[str]:
    """程式認得的所有版本，由舊到新。"""
    script = ScriptDirectory.from_config(alembic_config())
    return [rev.revision for rev in reversed(list(script.walk_revisions()))]


def head_revision() -> str:
    return ScriptDirectory.from_config(alembic_config()).get_current_head()


def current_revision(engine: Engine) -> Optional[str]:
    with engine.connect() as conn:
        return MigrationContext.configure(conn).get_current_revision()


def upgrade(engine: Engine, target: str = "head") -> None:
    cfg = alembic_config()
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, target)


def prepare_database(db_path: str | Path, backup_dir: str | Path) -> StartupResult:
    db_path = Path(db_path)
    head = head_revision()
    existed = db_path.exists() and db_path.stat().st_size > 0
    db_path.parent.mkdir(parents=True, exist_ok=True)

    engine = make_engine(db_path)
    try:
        current = current_revision(engine) if existed else None
        if current is None:
            if existed and inspect(engine).get_table_names():
                raise UnknownDatabaseError(str(db_path))
            upgrade(engine)
            return StartupResult("created", None, head)
        if current == head:
            return StartupResult("current", current, head)
        if current not in known_revisions():
            raise DatabaseTooNewError(current)

        engine.dispose()
        backup = backup_database(db_path, backup_dir, f"pre-migration-{current}")
        upgrade(engine)
        return StartupResult("migrated", current, head, backup)
    finally:
        engine.dispose()

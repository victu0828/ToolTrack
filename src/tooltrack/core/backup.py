"""資料庫備份。

SQLite 的資料庫是單一檔案，備份就是做出一份內容一致的副本。
這裡用 SQLite 內建的線上備份功能，程式開著時也能安全複製。

檔名：<資料庫名>_<YYYYmmdd>_<HHMMSS>_<標籤>.db
  auto            每日自動備份，只保留最近 N 份
  manual          手動備份，不會自動清除
  pre-migration-X 升級前備份，不會自動清除
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Optional

AUTO = "auto"


def copy_database(src: str | Path, dst: str | Path) -> Path:
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(str(src))) as source, closing(sqlite3.connect(str(dst))) as target:
        source.backup(target)
    return dst


def backup_database(db_path: str | Path, backup_dir: str | Path, label: str = "manual",
                    now: Optional[datetime] = None) -> Path:
    db_path = Path(db_path)
    stamp = (now or datetime.now()).strftime("%Y%m%d_%H%M%S")
    return copy_database(db_path, Path(backup_dir) / f"{db_path.stem}_{stamp}_{label}.db")


def list_backups(backup_dir: str | Path, stem: str, label: Optional[str] = None) -> list[Path]:
    """由舊到新（檔名內含時間，照檔名排序即可）。"""
    folder = Path(backup_dir)
    if not folder.is_dir():
        return []
    pattern = f"{stem}_*_{label}.db" if label else f"{stem}_*.db"
    return sorted(folder.glob(pattern))


def prune_backups(backup_dir: str | Path, stem: str, keep: int) -> list[Path]:
    """只清自動備份，保留最新的 keep 份。"""
    autos = list_backups(backup_dir, stem, AUTO)
    excess = autos[: max(0, len(autos) - max(1, keep))]
    for path in excess:
        path.unlink(missing_ok=True)
    return excess


def daily_backup(db_path: str | Path, backup_dir: str | Path, keep: int = 10,
                 now: Optional[datetime] = None) -> Path:
    """每天一份：同一天再次啟動時，用新的取代當天舊的。"""
    db_path = Path(db_path)
    now = now or datetime.now()
    new_path = backup_database(db_path, backup_dir, AUTO, now)
    today = now.strftime("%Y%m%d")
    for old in list_backups(backup_dir, db_path.stem, AUTO):
        if old != new_path and old.name.startswith(f"{db_path.stem}_{today}_"):
            old.unlink(missing_ok=True)
    prune_backups(backup_dir, db_path.stem, keep)
    return new_path

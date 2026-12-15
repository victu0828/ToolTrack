"""設定檔：存在 %APPDATA%\\ToolTrack\\config.json。

資料庫路徑不能存在資料庫裡，所以這些設定獨立成一個 JSON 檔。
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass, field, fields
from pathlib import Path

from ..version import APP_NAME

CONFIG_FILE = "config.json"
DB_FILE = f"{APP_NAME}.db"


def app_home() -> Path:
    """程式資料夾。可用環境變數 TOOLTRACK_HOME 覆寫（測試或可攜式使用）。"""
    override = os.environ.get("TOOLTRACK_HOME")
    if override:
        return Path(override)
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(base) / APP_NAME
    return Path.home() / ".config" / APP_NAME


@dataclass
class AppConfig:
    db_path: str = ""            # 空字串 = 預設位置
    timezone: str = "Asia/Taipei"
    language: str = "zh"         # zh / en
    stale_days: int = 7          # 久未更新門檻
    backup_on_start: bool = True
    backup_keep: int = 10
    backup_dir: str = ""         # 空字串 = 資料庫旁邊的 backups
    window_geometry: str = ""
    column_widths: dict = field(default_factory=dict)   # 手動調整過的欄寬：{表格名稱: [寬度…]}
    sort_orders: dict = field(default_factory=dict)     # 各清單記住的排序：{清單名稱: [欄位, "asc" 或 "desc"]}
    report_options: dict = field(default_factory=dict)  # 日報與週報各自記住的勾選：{"daily": {...}, "weekly": {...}}
    home: Path = field(default_factory=app_home, compare=False)

    def resolved_db_path(self) -> Path:
        return Path(self.db_path) if self.db_path else self.home / DB_FILE

    def resolved_backup_dir(self) -> Path:
        if self.backup_dir:
            return Path(self.backup_dir)
        return self.resolved_db_path().parent / "backups"

    @property
    def log_path(self) -> Path:
        return self.home / "tooltrack.log"


_SAVED = [f.name for f in fields(AppConfig) if f.name != "home"]


def load_config(home: Path | None = None) -> AppConfig:
    home = Path(home) if home else app_home()
    cfg = AppConfig(home=home)
    path = home / CONFIG_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return cfg
    if not isinstance(data, dict):
        return cfg
    for name in _SAVED:
        if name in data and isinstance(data[name], type(getattr(cfg, name))):
            setattr(cfg, name, data[name])
    return cfg


def save_config(cfg: AppConfig) -> Path:
    cfg.home.mkdir(parents=True, exist_ok=True)
    path = cfg.home / CONFIG_FILE
    data = {name: getattr(cfg, name) for name in _SAVED}
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return path

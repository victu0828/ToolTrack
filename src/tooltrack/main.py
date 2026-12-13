"""程式進入點。

啟動流程：讀設定 → 檢查資料庫版本（必要時備份並升級）→ 每日自動備份 → 開主視窗。
"""

from __future__ import annotations

import logging
import sys
import traceback
from typing import Optional

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from . import all_models  # noqa: F401  載入所有模組的資料表
from .core import qt_helpers as qh
from .core.backup import daily_backup
from .core.config import load_config
from .core.db import make_engine, make_session_factory
from .core.i18n import set_language, tr
from .core.startup import DatabaseTooNewError, UnknownDatabaseError, prepare_database
from .version import APP_NAME, __version__

log = logging.getLogger(APP_NAME)


def _setup_logging(cfg) -> None:  # noqa: ANN001
    try:
        cfg.home.mkdir(parents=True, exist_ok=True)
        logging.basicConfig(filename=str(cfg.log_path), level=logging.INFO, encoding="utf-8", force=True,
                            format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    except OSError:
        logging.basicConfig(level=logging.INFO)


def _install_excepthook() -> None:
    """沒預期到的錯誤：寫進記錄檔並跳出訊息，不讓程式無聲無息關掉。"""

    def hook(exc_type, exc, tb) -> None:  # noqa: ANN001
        detail = "".join(traceback.format_exception(exc_type, exc, tb))
        log.error("unhandled exception\n%s", detail)
        if QApplication.instance() is not None:
            qh.error(None, tr("發生未預期的錯誤，詳細內容已寫入記錄檔。") + "\n\n" + detail[-1500:])

    sys.excepthook = hook


def _self_check(cfg, Session, revision: str) -> None:  # noqa: ANN001, N803
    """打包後的自我檢查：確認時區資料、匯出、報告、資料轉移用到的東西都有被包進去。

    只讀資料庫，寫出來的檔案檢查完就刪掉。
    """
    from .app import report
    from .core import timeutil, transfer
    from .core.db import session_scope
    from .core.export import write_table

    timeutil.get_zone("Asia/Taipei")
    timeutil.get_zone("Asia/Tokyo")
    for name in ("selfcheck.xlsx", "selfcheck.csv"):
        write_table(cfg.home / name, ["check"], [[1]]).unlink()
    with session_scope(Session) as s:
        for kind in (report.DAILY, report.WEEKLY):
            data = report.build_report(s, report.ReportOptions(kind=kind), cfg.timezone, cfg.stale_days)
            report.write_report(cfg.home / f"selfcheck_{kind}.xlsx", data).unlink()
        path = cfg.home / "selfcheck_data.csv"
        counts = transfer.export_csv(s, path, revision, __version__)
        meta, tables = transfer.read_csv(path)
        path.unlink()
    if meta.get("schema") != revision or {name: len(rows) for name, (_c, rows) in tables.items()} != counts:
        raise RuntimeError("data export self-check mismatch")


def main(argv: Optional[list[str]] = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    smoke_test = "--smoke-test" in argv      # 開起來確認沒問題後自動關閉（打包後自我檢查用）

    cfg = load_config()
    _setup_logging(cfg)
    set_language(cfg.language)
    app = QApplication.instance() or QApplication(argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(__version__)
    _install_excepthook()

    db_path, backup_dir = cfg.resolved_db_path(), cfg.resolved_backup_dir()
    log.info("starting %s %s, database %s", APP_NAME, __version__, db_path)
    try:
        result = prepare_database(db_path, backup_dir)
    except DatabaseTooNewError as exc:
        qh.error(None, tr("這個資料庫是由較新版本的程式建立的（結構版本 {rev}），"
                          "目前的程式無法開啟。請升級 {app} 後再試。\n\n資料庫：{path}").format(
                              rev=exc.revision, app=APP_NAME, path=db_path))
        return 2
    except UnknownDatabaseError:
        qh.error(None, tr("這個檔案不是 {app} 的資料庫，為了避免寫壞資料，程式不會開啟它。\n\n檔案：{path}").format(
            app=APP_NAME, path=db_path))
        return 2
    except Exception as exc:  # noqa: BLE001
        log.exception("database startup failed")
        qh.error(None, tr("無法開啟資料庫：{detail}\n\n資料庫：{path}").format(detail=exc, path=db_path))
        return 1
    log.info("database %s: %s -> %s", result.action, result.from_revision, result.to_revision)

    if cfg.backup_on_start and result.action != "created":
        try:
            daily_backup(db_path, backup_dir, cfg.backup_keep)
        except Exception:  # noqa: BLE001  備份失敗不該擋住使用
            log.exception("daily backup failed")

    from .app.main_window import MainWindow

    engine = make_engine(db_path)
    factory = make_session_factory(engine)
    window = MainWindow(cfg, factory, result.to_revision)
    if cfg.window_geometry:
        window.show()
    else:
        window.showMaximized()    # 第一次開啟先放到最大，之後記住使用者調整的大小
    if result.action == "migrated" and not smoke_test:
        qh.info(window, tr("資料庫已升級（{old} → {new}）。升級前的備份：\n{path}").format(
            old=result.from_revision, new=result.to_revision, path=result.backup_path))
    if smoke_test:
        try:
            _self_check(cfg, factory, result.to_revision)
        except Exception:  # noqa: BLE001
            log.exception("self-check failed")
            return 3
        QTimer.singleShot(300, app.quit)
    code = app.exec()
    engine.dispose()
    return code


if __name__ == "__main__":
    sys.exit(main())
